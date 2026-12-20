# Where Fetchbox keeps things, and uninstalling

Fetchbox keeps everything in two folders: its **data folder** and its **downloads folder**.
Your library folders are yours: Fetchbox files movies, shows and music into them, and
never deletes them, uninstalling included.

## The data folder

Settings, the library database, logs, backups, installed plugins, and `config.toml` if
you made one. Copy this folder to move Fetchbox to another computer.

| Where Fetchbox runs | Data folder |
|---|---|
| Windows | `%LOCALAPPDATA%\Fetchbox` |
| macOS | `~/Library/Application Support/Fetchbox` |
| Linux (AppImage, plain build, pip) | `~/.local/share/fetchbox` (or `$XDG_DATA_HOME/fetchbox`) |
| Linux .deb (the service) | `/var/lib/fetchbox/data` |
| Docker | `/config` (a volume you choose) |

Settings → System shows the one in use. Start Fetchbox with `--data <folder>` or set
`FETCHBOX_DATA_DIR` to use another.

## The downloads folder

Where torrents download and seed (`Torrents/`), and, until you choose library folders in
Settings → Library, the library too (`Movies/`, `TV/`, `Music/`).

| Where Fetchbox runs | Downloads folder |
|---|---|
| Windows, macOS | `~/Downloads/Fetchbox` |
| Linux | your Downloads folder (XDG) + `/Fetchbox` |
| Linux .deb | `/var/lib/fetchbox/Downloads/Fetchbox` |
| Docker | `/data` (a folder you map) |

`FETCHBOX_DOWNLOADS_ROOT` changes it; Settings → Downloads can move the download folder
(`Torrents/`) somewhere else on its own. More in [Where downloads go](downloads.md).

## Small things in your library folders

- `.fetchbox-recycle`: files Fetchbox deleted (an upgrade's old copy, a removed title),
  kept for a while before they go for good.
- `.fetchbox-probe…`: tiny test files, made and removed at once, to check a folder can be
  written to and whether hard links work there.
- `….fetchbox-partial`: a file on its way in. It becomes the real file when it's
  complete; one left by an interruption is cleaned up.

## Uninstalling

Every uninstaller below asks about each folder on its own, and keeping is the default.
Keep the data folder if you might install Fetchbox again: it comes back as you left it.

### Windows

Settings → Apps → Fetchbox → Uninstall. It stops Fetchbox and removes the program, then
asks whether to delete the data folder, the downloads folder (with how many files and
how much space, and a warning if your library is in there), a download folder you moved,
and Fetchbox's recycle folders.

### macOS

Fetchbox's menu (the icon in the menu bar) → **Uninstall…**. It stops Fetchbox, asks
about the same folders, and moves the app to the Bin.

### Linux: the .deb

```
sudo apt remove fetchbox   # the program; settings, database and downloads kept
sudo apt purge fetchbox    # also the settings, the database and the fetchbox user
```

Downloads in `/var/lib/fetchbox/Downloads` are kept either way, since they may be your
library: `sudo rm -rf /var/lib/fetchbox` if you want them gone too.

### Linux: the AppImage or the plain build

```
./Fetchbox-*.AppImage uninstall     # or:  ./fetchbox uninstall
```

It stops Fetchbox, removes its start-at-login entry, and asks about each folder. Then
delete the AppImage (or the program's folder) yourself. With pip: `fetchbox uninstall`,
then `pip uninstall fetchbox`.

### Docker

A container can't remove itself, and `/data` is your media, so this is done from the
host:

```
docker rm -f fetchbox                      # the container
docker rmi ghcr.io/getfetchbox/fetchbox    # the image
docker volume rm fetchbox-config           # /config: settings and database
```

With compose: `docker compose down` (add `-v` to remove the named volumes too). Docker
never deletes a folder you mapped (like `/srv/media` for `/data`): delete it yourself only
if you want it gone. `fetchbox uninstall` inside the container only prints these commands.
