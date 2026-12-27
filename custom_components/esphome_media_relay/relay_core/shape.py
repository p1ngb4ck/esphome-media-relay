"""Keeps a picture's shape right while it plays: a TV channel changes its pixel aspect between programmes.

What ffmpeg and ffprobe say of the source becomes commands for the scale filter of the running ffmpeg. The whole
picture is always shown, nothing is cut off.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from fractions import Fraction
import re

LOOK_EVERY_PICTURES = 5
CLOCK_LOOKS = 10
COMMAND_AHEAD_S = 0.4
FASTEST = 20.0
COMMAND_MAX_CHARS = 200

TAG = re.compile(r"\[Parsed_showinfo_\d+ @ ")
NEW_GRAPH = "config in time_base:"
FRAME = re.compile(r"\bpts_time:\s*(-?[\d.]+) .*?\bsar:(\d+)/(\d+) s:(\d+)x(\d+) ")


def even(value: float | Fraction) -> int:
    return max(2, int(float(value) / 2 + 0.01) * 2)


def shape_filters(width: int, height: int) -> list[str]:
    """The filters that fit a whole source into width x height, with the look at it on the side."""
    return [
        f"split[picture][look];[look]select='not(mod(n,{LOOK_EVERY_PICTURES}))'",
        "showinfo=checksum=0",
        f"nullsink;[picture]scale@shape=w='max(2,trunc(min({width},{height}*dar)/2+0.01)*2)'"
        f":h='max(2,trunc(min({height},{width}/dar)/2+0.01)*2)':eval=frame",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:eval=frame",
        "setsar=1",
    ]


class ShapeKeeper:
    """One running ffmpeg's scale."""

    def __init__(self, width: int, height: int, command: Callable[[str, str, str], None]) -> None:
        """command(filter, option, value)."""
        self._width = width
        self._height = height
        self._command = command
        self._size = (0, 0)
        self._clock: deque[tuple[float, float]] = deque(maxlen=CLOCK_LOOKS)
        self._carried_aspect = Fraction(1)
        self._first_source: tuple[tuple[int, int], Fraction] | None = None
        self._source: tuple[tuple[int, int], Fraction] | None = None
        self._scaled: tuple[int, int] | None = None
        self._last_change: tuple[float, list[str]] = (0.0, [])

    def source(self, width: int, height: int, aspect: Fraction) -> None:
        """What the source itself says of its pictures from now on."""
        self._source = ((width, height), aspect)
        if self._first_source is None:
            self._first_source = self._source
        self._fit()

    def line(self, text: str, now: float) -> bool:
        """A line of ffmpeg's log; True: it was one of the looks."""
        if TAG.search(text) is None:
            return False
        if NEW_GRAPH in text:
            self._new_graph()
        elif (frame := FRAME.search(text)) is not None:
            self._clock.append((now, float(frame[1])))
            num, den, width, height = map(int, frame.groups()[1:])
            self._size = (width, height)
            self._carried_aspect = Fraction(num, den) if num and den else Fraction(1)
            self._fit()
        return True

    def _new_graph(self) -> None:
        """ffmpeg builds its filters anew for another picture size, without what was commanded."""
        self._size = (0, 0)
        self._scaled = None
        self._last_change = (0.0, [])
        self._clock.clear()

    def _aspect(self) -> Fraction:
        """The carried aspect may come from the container, which the source's pictures know nothing of: they count
        once they say something else than at first."""
        if self._source is None or self._source == self._first_source or self._source[0] != self._size:
            return self._carried_aspect
        return self._source[1]

    def _target(self, aspect: Fraction) -> tuple[int, int]:
        shape = Fraction(*self._size) * aspect
        return even(min(Fraction(self._width), self._height * shape)), even(min(Fraction(self._height), self._width / shape))

    def _fit(self) -> None:
        if self._size == (0, 0):
            return
        before = self._scaled or self._target(self._carried_aspect)
        self._scaled = self._target(self._aspect())
        if self._scaled == before:
            return
        picture_time = self._clock[-1][1] if self._clock else 0.0
        at = picture_time + self._lead()
        until, pending = self._last_change
        old = pending
        if not pending or until <= picture_time or max(map(len, pending)) > COMMAND_MAX_CHARS:
            old = [str(size) for size in before]
        new = [f"if(gte(t,{at:.3f}),{size},{rest})" for size, rest in zip(self._scaled, old)]
        self._last_change = (at, new)
        for option, value in zip("wh", new):
            self._command("scale@shape", option, value)

    def _lead(self) -> float:
        """Picture time that passes until both commands have arrived; ffmpeg may run faster than the clock."""
        if len(self._clock) < 2:
            return COMMAND_AHEAD_S
        clock = self._clock[-1][0] - self._clock[0][0]
        pictures = self._clock[-1][1] - self._clock[0][1]
        speed = pictures / clock if clock > 0 else 1.0
        return COMMAND_AHEAD_S * min(max(speed, 1.0), FASTEST)
