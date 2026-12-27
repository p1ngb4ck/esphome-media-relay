"""VNC file transfer, both kinds x11vnc offers (libvncserver's rfbserver.c and tightvnc-filetransfer/):

UltraVNC (x11vnc -ultrafilexfer, which is -rfbversion 3.6 -permitfiletransfer: known by the server's
version 3.6): client message 7 / server message 7, a 12-byte header (type, content type, content
parameter, pad, size and length big-endian) and length bytes. Paths as Windows ones: "C:" before the
absolute path. A server that does not allow it drops the client on the first such message.

TightVNC (x11vnc -tightfilexfer): offered by the Tight security type's interaction capabilities;
client messages 130-136, server messages 130-133, big-endian; paths below the server's ftproot.

Neither: no file transfer message is ever sent.

The calls below block (run them off the event loop); one transfer at a time. The answers come on
the session's own thread (its loop()) and are handed over through a queue.
"""

from __future__ import annotations

from collections.abc import Callable
import queue
import struct
import threading
import time
import zlib

from .session import DesktopError

ULTRA = "ultra"
TIGHT = "tight"
BLOCK = 8192  # sz_rfbBlockSize
ANSWER_TIMEOUT_S = 30
UNPACKED_MAX = 1024 * 1024

# UltraVNC.
MSG_FILE_TRANSFER = 7
DIR_CONTENT_REQUEST, DIR_PACKET, FILE_TRANSFER_REQUEST, FILE_HEADER, FILE_PACKET = 1, 2, 3, 4, 5
END_OF_FILE, ABORT_FILE_TRANSFER, FILE_TRANSFER_OFFER, FILE_ACCEPT_HEADER = 6, 7, 8, 9
R_DIR_CONTENT = 1
A_DIRECTORY = 1
ATTRIBUTE_DIRECTORY = 0x10
FIND_DATA_FIXED = 44  # RFB_FIND_DATA before cFileName
FAILED = 0xFFFFFFFF

# TightVNC.
FILE_LIST_REQUEST, FILE_DOWNLOAD_REQUEST, FILE_UPLOAD_REQUEST, FILE_UPLOAD_DATA = 130, 131, 132, 133
FILE_LIST_DATA, FILE_DOWNLOAD_DATA, FILE_UPLOAD_CANCEL, FILE_DOWNLOAD_FAILED = 130, 131, 132, 133
TIGHT_SERVER_MESSAGES = (FILE_LIST_DATA, FILE_DOWNLOAD_DATA, FILE_UPLOAD_CANCEL, FILE_DOWNLOAD_FAILED)
TIGHT_CLIENT_CAPS = (FILE_LIST_REQUEST, FILE_DOWNLOAD_REQUEST, FILE_UPLOAD_REQUEST, FILE_UPLOAD_DATA)
LIST_ERROR = 0x80


def _ultra_path(path: str) -> bytes:
    return ("C:" + ("/" + path.lstrip("/"))).encode("utf-8")


def _unpacked(data: bytes) -> bytes:
    unpacker = zlib.decompressobj()
    chunk = unpacker.decompress(data, UNPACKED_MAX)
    if unpacker.unconsumed_tail:
        raise DesktopError("a block of the file is larger than is taken here")
    return chunk


class FileEntry:
    def __init__(self, name: str, directory: bool, size: int) -> None:
        self.name, self.directory, self.size = name, directory, size

    def as_dict(self) -> dict:
        return {"name": self.name, "dir": self.directory, "size": self.size}


class FileTransfer:
    """The file transfer of one VNC session: the kind the server showed in its handshake, if any."""

    def __init__(self, session) -> None:
        self._session = session
        self.mode = ""  # ULTRA, TIGHT, or none
        self._busy = threading.Lock()
        self._answers: queue.Queue = queue.Queue()
        self._listing: list[FileEntry] | None = None
        self._echoed = False

    @property
    def available(self) -> bool:
        return self.mode in (ULTRA, TIGHT)

    # --- the session's thread: the server's messages ----------------------------------------

    def handles(self, kind: int) -> bool:
        if self.mode == ULTRA:
            return kind == MSG_FILE_TRANSFER
        return self.mode == TIGHT and kind in TIGHT_SERVER_MESSAGES

    def message(self, kind: int) -> None:
        """A server message of this kind, its type byte read."""
        if kind == MSG_FILE_TRANSFER:
            self._ultra_message()
        else:
            self._tight_message(kind)

    def _ultra_message(self) -> None:
        read = self._session.read
        content, param, size, length = struct.unpack(">BBxII", read(11))
        data = read(length) if length else b""
        if content == FILE_HEADER and size != FAILED:
            read(4)  # the size's high 32 bits, written after the message when the file opened
        if content == DIR_PACKET:
            self._ultra_dir_packet(param, data)
            return
        self._answers.put((content, size, data))

    def _ultra_dir_packet(self, param: int, data: bytes) -> None:
        # The path asked for first (none: it cannot be read), then an RFB_FIND_DATA per entry, then
        # an empty one of content parameter 0.
        if self._listing is None:
            return
        if not self._echoed:
            self._echoed = True
            if not data:
                self._answers.put(("list", None))
            return
        if param == 0 and not data:
            self._answers.put(("list", self._listing))
            return
        if len(data) < FIND_DATA_FIXED:
            return
        attributes, size = struct.unpack_from("<I", data, 0)[0], struct.unpack_from("<I", data, 32)[0]
        name = data[FIND_DATA_FIXED:].split(b"\0", 1)[0].decode("utf-8", "replace")
        if name in (".", ".."):
            return
        directory = bool(attributes & ATTRIBUTE_DIRECTORY)
        self._listing.append(FileEntry(name, directory, 0 if directory else size))

    def _tight_message(self, kind: int) -> None:
        read = self._session.read
        if kind == FILE_LIST_DATA:
            flags, count, _data_size, compressed = struct.unpack(">BHHH", read(7))
            sizes = [struct.unpack_from(">II", read(8)) for _ in range(count)]
            names = read(compressed).split(b"\0") if compressed else []
            if flags & LIST_ERROR:
                self._answers.put(("list", None))
                return
            entries = []
            for i, (size, _mtime) in enumerate(sizes):
                name = names[i].decode("utf-8", "replace") if i < len(names) else ""
                entries.append(FileEntry(name, size == FAILED, 0 if size == FAILED else size))
            self._answers.put(("list", entries))
        elif kind == FILE_DOWNLOAD_DATA:
            _level, real, compressed = struct.unpack(">BHH", read(5))
            if real == 0 and compressed == 0:
                read(4)  # its modification time: the end
                self._answers.put((END_OF_FILE, 0, b""))
                return
            self._answers.put((FILE_PACKET, 0, read(compressed)))
        elif kind in (FILE_UPLOAD_CANCEL, FILE_DOWNLOAD_FAILED):
            (length,) = struct.unpack(">xH", read(3))
            reason = read(length).decode("latin-1", "replace")
            if kind == FILE_DOWNLOAD_FAILED:
                read(1)  # libvncserver's CreateFileDownloadErrMsg() sends the reason's NUL too
            self._answers.put((ABORT_FILE_TRANSFER, 0, reason.encode()))

    # --- the calls ---------------------------------------------------------------------------

    def _answer(self) -> tuple:
        try:
            return self._answers.get(timeout=ANSWER_TIMEOUT_S)
        except queue.Empty as err:
            raise DesktopError("the server did not answer the file transfer") from err

    def _start(self) -> None:
        if not self.available:
            raise DesktopError("the desktop's server offers no file transfer")
        while not self._answers.empty():
            self._answers.get_nowait()

    def list(self, path: str) -> list[FileEntry]:
        with self._busy:
            self._start()
            if self.mode == ULTRA:
                name = _ultra_path(path)
                self._listing, self._echoed = [], False
                try:
                    self._session.send(
                        struct.pack(">BBBxII", MSG_FILE_TRANSFER, DIR_CONTENT_REQUEST, R_DIR_CONTENT, 0, len(name))
                        + name
                    )
                    answer = self._answer()
                finally:
                    self._listing = None
            else:
                name = ("/" + path.lstrip("/")).encode("utf-8")
                self._session.send(struct.pack(">BBH", FILE_LIST_REQUEST, 0, len(name)) + name)
                answer = self._answer()
            if answer[0] != "list" or answer[1] is None:
                raise DesktopError(f"{path} cannot be listed")
            return sorted(answer[1], key=lambda e: (not e.directory, e.name.lower()))

    def download(self, path: str, sink: Callable[[bytes], None]) -> int:
        """The file's bytes into sink as they come; how many."""
        with self._busy:
            self._start()
            if self.mode == ULTRA:
                name = _ultra_path(path)
                self._session.send(
                    struct.pack(">BBBxII", MSG_FILE_TRANSFER, FILE_TRANSFER_REQUEST, 0, 0, len(name)) + name
                )
                kind, size, _data = self._answer()
                if kind != FILE_HEADER or size == FAILED:
                    raise DesktopError(f"{path} cannot be read")
                # Its header back: the server sends the file then.
                self._session.send(struct.pack(">BBBxII", MSG_FILE_TRANSFER, FILE_HEADER, 0, size, 0))
            else:
                name = ("/" + path.lstrip("/")).encode("utf-8")
                self._session.send(struct.pack(">BBHI", FILE_DOWNLOAD_REQUEST, 0, len(name), 0) + name)
            total = 0
            while True:
                kind, compressed, data = self._answer()
                if kind == FILE_PACKET:
                    chunk = _unpacked(data) if compressed == 1 else data
                    sink(chunk)
                    total += len(chunk)
                elif kind == END_OF_FILE:
                    return total
                else:
                    raise DesktopError(f"{path}: {data.decode('latin-1', 'replace') or 'the transfer was aborted'}")

    def upload(self, path: str, size: int, source: Callable[[int], bytes]) -> None:
        """size bytes from source(n) to the file."""
        with self._busy:
            self._start()
            if self.mode == ULTRA:
                stamp = time.strftime("%m/%d/%Y %H:%M", time.gmtime())
                name = _ultra_path(path) + b"," + stamp.encode()
                self._session.send(
                    struct.pack(">BBBxII", MSG_FILE_TRANSFER, FILE_TRANSFER_OFFER, 0, size & FAILED, len(name))
                    + name
                    + struct.pack(">I", size >> 32)
                )
                kind, status, _data = self._answer()
                if kind != FILE_ACCEPT_HEADER or status == FAILED:
                    raise DesktopError(f"{path} cannot be written")
                sent = 0
                while sent < size:
                    chunk = source(min(BLOCK, size - sent))
                    if not chunk:
                        break
                    self._session.send(
                        struct.pack(">BBBxII", MSG_FILE_TRANSFER, FILE_PACKET, 0, 0, len(chunk)) + chunk
                    )
                    sent += len(chunk)
                self._session.send(struct.pack(">BBBxII", MSG_FILE_TRANSFER, END_OF_FILE, 0, 0, 0))
                if sent < size:
                    raise DesktopError(f"{path}: {sent} of {size} bytes sent")
                return
            name = ("/" + path.lstrip("/")).encode("utf-8")
            self._session.send(struct.pack(">BBHI", FILE_UPLOAD_REQUEST, 0, len(name), 0) + name)
            sent = 0
            while sent < size:
                if not self._answers.empty() and self._answers.get_nowait()[0] == ABORT_FILE_TRANSFER:
                    raise DesktopError(f"{path} cannot be written")
                chunk = source(min(BLOCK, size - sent))
                if not chunk:
                    break
                self._session.send(struct.pack(">BBHH", FILE_UPLOAD_DATA, 0, len(chunk), len(chunk)) + chunk)
                sent += len(chunk)
            self._session.send(struct.pack(">BBHHI", FILE_UPLOAD_DATA, 0, 0, 0, int(time.time())))
            if sent < size:
                raise DesktopError(f"{path}: {sent} of {size} bytes sent")
