# The browser on the panel: its profile

The browser in the panel's Remote-Desktop app runs on the computer of Home Assistant. Its logins, cookies, bookmarks and history are kept there in a
folder, the **profile**. They are still there the next time.

## Before you log in to something

- Anyone at the panel can use what you are logged in to. Use accounts you are fine having on a panel.
- Anyone who can read Home Assistant's configuration folder or its backups can use these logins too. You can leave the folder out of your backups.
- On Home Assistant OS and Container the browser opens no files of the computer and cannot upload any. If you installed Home Assistant in another
  way, whoever uses the browser can open the files that Home Assistant's user can read.

## Where it is

`<config>/esphome_media_relay/browser/<panel's entry id>/<browser>`, for example
`/config/esphome_media_relay/browser/01JC.../chromium`. It is made the first time. Another browser gets a folder of its own, and the old one stays.

You can enter a folder of your own in the panel's settings under **Browser**. It must be empty or hold a profile of that browser, and Home Assistant
must be able to write to it. Two panels cannot use the same folder at the same time. On the panel itself only folders below
`<config>/esphome_media_relay/browser` can be entered.

On Home Assistant OS and Container the folder belongs to the user `nobody`, as whom the browser runs.

## Start over, or remove it

The folder grows with the browser's cache, some hundred MB are normal. The integration never empties or deletes it. To start over, close the browser
on the panel, wait until it has ended (10 minutes, or what you set under **Keep it running**) and empty the folder.

## Take over a profile from a computer

You can copy the profile of the same browser into the panel's folder:

- Chromium and Chrome: what is in the user data folder (Linux `~/.config/chromium`, Windows `%LOCALAPPDATA%\Google\Chrome\User Data`).
- Firefox: what is in one profile folder. `about:profiles` shows where it is.

Close the browser on the computer and on the panel first. Saved passwords usually do not come along, because browsers encrypt them with the
computer's own key. Cookies are encrypted the same way by some browsers. A browser may refuse a profile made by a newer version.
