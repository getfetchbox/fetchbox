# Where downloads go

Fetchbox's own downloads (the built-in torrent engine and direct downloads) never happen
inside your library. They happen in a **download folder** of their own, and your library
only ever gets the finished files: nothing half-done, hidden or extra.

## The short version

1. **While it downloads**, a torrent is in the download folder:
   `Downloads/Fetchbox/Torrents/Movies` (or `TV`, `Music`, and so on).
2. **When it finishes**, Fetchbox puts only the files it keeps into your library, named
   properly: the video (or an album's tracks) and the subtitles it keeps. Samples, `.nfo`
   files, pictures and the like stay behind.
3. **When it's done with the download**, the torrent stops and its folder in the download
   folder is deleted, everything in it. Your library's file stays.

Your library file never moves out of the download folder: Fetchbox *links or copies* the
finished file into the library, then deletes the download's own copy.

## Checked before it goes in

A release's name can say nothing about its language, and a copy can be cut short. So before
a film or episode goes into your library, Fetchbox reads the file itself (the running time
and audio languages written in it, read in a moment, without playing it):

- **Language:** when its audio tracks are labelled and none is a language its quality
  profile allows (the film's original language, by default), it's the wrong copy.
  Unlabelled tracks never count against it.
- **Length:** clearly shorter than the copy it would replace (more than 5%, and at least
  two minutes), or than TMDB's running time (a film's: more than 15%; an episode's: under
  half, as those can be rough), it's a clip or cut.
- **Picture:** smaller than its name says (a "1080p" that's really 720p), it's a fake or a
  bad copy. A widescreen film's shorter picture still counts as what it is.

A copy that fails isn't imported. The file you already have stays, the release is blocked
so it isn't grabbed again, Fetchbox searches for another copy, and Activity says why
(*Didn't import … audio is Spanish. Searching for another copy*). In a season pack, only
the episodes that fail are searched for again.

## Link or copy

How the file gets into the library depends on whether the download folder and the
library folder are on the same drive. Fetchbox works this out by itself.

| | What the library gets | Extra space |
|---|---|---|
| **Same drive** | A *hard link*: the same file showing up in two folders, made instantly | None |
| **Another drive** (a NAS, a second disk) | A *copy* | The file's size, until the download's own copy is deleted |

A copy is made under a temporary name (`….fetchbox-partial`) and only gets its real name
once it's complete and checked, so Plex, Jellyfin and Emby never see half a file. If
Fetchbox stops in the middle, the unfinished copy is deleted when it starts again, and
the import is tried again. While a big copy goes, the queue shows **Copying to library**
with how far it is.

Settings > Downloads says which case you're in: *your library folders are on the same
drive* or *a library folder is on another drive*.

## Seeding

Seeding means sharing a torrent with others after you have it. It's set on the built-in
engine (Settings > Downloads > Built-in > Edit > **Keep seeding after download**).

- **Seeding off (the default):** the torrent stops as soon as its file is in the library,
  and its folder in the download folder is deleted straight away. One copy, nothing left.
- **Seeding on:** the torrent goes on sharing *from the download folder* until its goal:
  **Stop at ratio** (say 1.0: you've uploaded as much as you downloaded) or **after
  minutes**, whichever comes first. Then it's removed, with its files in the download
  folder. Your library's file stays.
- **Private trackers:** a torrent from a private tracker (one marked private) always seeds
  until it has shared as much as it downloaded (ratio 1.0) or for 3 days, whichever comes
  first, even with seeding off. That's those trackers' usual rule, so your account there
  isn't put at risk. After that, the setting above applies. The built-in engine,
  qBittorrent (5 or later), Transmission and Deluge all report the flag.

With seeding on and a library on another drive, the file takes up room twice while it
seeds (the library's copy, and the torrent's). Set a goal to keep that short: with no
limit, the second copy stays for as long as it seeds, and Settings warns you of it.

Stopping a finished download yourself (the queue's **Stop seeding**) works the same way:
the torrent stops, its files in the download folder go, and the library's file stays.

## Managing downloads in the Queue

The Queue's **Finished** list shows what the built-in downloader is really doing with
each download: **Downloaded · seeding** while it still shares, **seeding paused**,
**Checking files**, or just **Downloaded** once the torrent is gone. A download whose
torrent is gone but whose files are still in the download folder says **Files left**.

Each row's **⋯** menu has what fits it:

- **Pause seeding** / **Resume seeding**, and **Stop seeding** (the torrent is removed
  and its download-folder copy deleted).
- **Check files**: verifies the data against the torrent.
- **Show files**: each file, its size and where it is.
- **Delete download files**: a copy left in the download folder once the torrent is gone.
  The library's copy stays. If the download isn't in your library, you're told it's the
  only copy first.

Tick several finished downloads to stop them or delete their files at once. A download
still under way has **Move to top**, **Check files** and **Show files** too.

Fetchbox checks the downloader's own list on every pass: a torrent still sharing for a
download that was meant to have stopped is taken through its seeding goal again, so it
stops (and its copy goes) as it should. When it deletes a copy it makes sure the files
are gone, by the torrent's real folder on disk, not the release's name.

### Upgrades to confirm

**Look for upgrades** (Settings > Quality & rules > All types) decides what happens to
better copies of what you already have:

- **Off** (the default): nothing more is downloaded once you have a file, so no bandwidth
  goes on upgrades. For a better copy of one thing, use **Unlock** or **Download a
  different release** on its page.
- **Ask first**: Fetchbox keeps looking, and lists what it finds at the top of the Queue
  under **Upgrades to confirm**: what you have and what it found (*WEBDL-720p →
  Bluray-1080p*), the release and its size. Download or Dismiss each one, or tick several
  (or Select all) and do them at once. One whose item is downloading right now waits until
  that's done. A dismissed copy isn't offered again; a better one later is.
- **Automatically**: downloaded as soon as it's found.

Activity says when a better copy is found, dismissed, grabbed (*upgrade*) and filed
(*Upgraded*).

## Deleting from your library

Removing a title with its files (or a file going after it's watched, with **Keep until
watched**) also stops a torrent still seeding it and deletes its copy in the download
folder: there's nothing left to keep it for. A season pack goes on seeding while any of
its episodes is still in your library.

## Changing the download folder

Settings > Downloads > **Download folder**. Leave it empty for the default,
`Downloads/Fetchbox/Torrents` (in Docker, `/data/Torrents`).

- It can't be a library folder, or a folder inside or around one.
- A new folder is used by new downloads. Downloads already under way, or seeding, finish
  where they are.
- Direct downloads use the same folder.
- For hard links (no extra space), keep it on the same drive as your library.

## Room on the drive

Before a download starts, Fetchbox checks that the download folder's drive has room for
it, with 1 GB to spare after what the other running downloads there still need. If not,
it waits in the queue saying so (*waiting for space: needs …, … free*) and starts by
itself once there's room. It doesn't fail halfway through.

Health warns when the download folder's drive is low on space, when the folder is missing
or can't be written to, and, in Docker, when it isn't on a mapped volume.

## NAS

A library on a NAS works well with a download folder on the computer Fetchbox runs on:
the download runs at full speed on the local drive, then goes to the NAS in one straight
copy, which is easy work for a NAS. While seeding, the torrent shares from the local copy,
so the NAS can sleep.

If you'd rather have no second copy at all, put the download folder on the NAS too (the
same share as the library): then the library gets hard links.

## Docker

The image keeps the library and the download folder under `/data`: `/data/Movies`,
`/data/TV`, `/data/Music` and `/data/Torrents`. Map one folder of yours to `/data` (as in
`docker/compose.yaml`) and both are on the same volume, so the library gets hard links.

Keep the download folder on a mapped volume. Inside the container it would fill the
container's disk, and downloads would be lost when the container is recreated; Health
warns if that's the case.

## Not linked to anything

At the bottom of the Queue, shown only when there's something in it, as one line: how many
there are and how much space they take, with **Clean up** right there. Click the line to
see each one (the health warning's link opens it straight away):

- **In the downloader:** torrents the built-in downloader has that no download owns (one
  you removed whose torrent stayed, say). **Remove, keep files** or **Remove with files**.
  One in a library folder can only be removed with its files kept.
- **Leftover download files:** what a download that's over left behind (samples, `.nfo`
  files, pictures, unfinished pieces), in the download folder or in the hidden
  `.incomplete` folder an install from before 0.21.0 used inside each library folder.
  **Clean up** deletes them, after you confirm. They're deleted for good, not recycled.

Health tells you when there are leftovers, and links here.

Only real leftovers are listed. Never:

- anything a download still uses (downloading, seeding, paused, or finished and not yet
  in your library),
- anything written in the last 10 minutes,
- a folder another download client (qBittorrent and the like) uses,
- your library's own files.

While the built-in engine isn't running, nothing is listed: what it still uses can't be
told then.

## Other download clients

qBittorrent, Transmission, Deluge, SABnzbd and NZBGet keep their own download folders,
as before. When one of their downloads finishes, the library gets it as set in Settings >
Library (**Downloads from other clients**: a hard link where it can, a copy, and so on),
and the client deletes its own copy when its seeding goal removes the torrent.
