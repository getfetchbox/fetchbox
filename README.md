# Fetchbox

Explore, discover, get and watch movies, TV and music, all in one self-hosted app: the
companion to Plex, Jellyfin and Emby. Browse what's trending, in cinemas and coming soon,
wander by genre or mood, and follow an actor or director through everything they've made.
When something catches your eye, one click gets it: Fetchbox finds it, downloads it, files
it in your library and hands it to your media server, ready to watch. Plugins add more:
subtitles, comics, or a kind of media of your own.

<img width="1920" height="960" alt="Screenshot 2026-12-08 201949" src="https://github.com/user-attachments/assets/e07809de-0e50-4123-a8f5-2c999fb6995e" />

**From discovery to your couch.** Fetchbox has its own torrent engine, so there's nothing
else to install, connect or keep running beside it. Pick a title and it's found,
downloaded and filed in your library folder; with Plex connected, it's showing there a
minute later, as Plex is asked to rescan just that folder. Already run qBittorrent or
SABnzbd? It works with those too.

What it does:

- **Explore:** the Add page opens on a banner of what's big right now and rows to browse:
  what's in your library, trending, popular on each streaming service, in cinemas, coming
  soon, top rated, more like what you watched or listened to lately, and what's missing
  from a film series you've started. Genre and mood tiles (cozy, funny, ...) go on as far as you scroll, music
  has its charts, genres and moods, and a poster's trailer plays right there (an album's or
  artist's best-known song, its video from YouTube).
- **Search by what it's about:** "food" finds Chef, The Menu and Ratatouille beside the
  titles called that (with a TMDB key); "christmas" in music, Christmas albums.
- **Complete your collections:** the Add page shows what you've started and not finished:
  film series ("Harry Potter: 5 of 7"), shows with seasons you don't have, artists with
  albums you don't have. Tick what's missing and get it in one go. What's already on Plex,
  Jellyfin or Emby counts as yours: never called missing.
- **Follow people and series:** follow a director, writer or actor from their page (or an
  artist's new albums), or a film series from its row: what's new and coming arrives like a
  followed list's.
- **A weekly digest:** what arrived, what's coming, what's stuck and what's leaving, once a
  week, through any notification channel that chooses it.
- **Discover people:** search finds actors, directors and writers as well as titles. Each
  one's page, a click away from any **Cast & Crew** (actors first, then the director and
  the rest of the crew), shows what's in your library with them first, then everything
  they acted in, directed, wrote or scored, ready to add.
- **Everything linked, music included:** a band's page shows its members (current first,
  then former, with their years), a solo artist's shows them and the bands they're in, and
  **Worked with** lists everyone credited with them (features, duets), most often first.
  Someone who's in both worlds is linked both ways, by ID through Wikidata, never by name:
  a composer's page has their albums and soundtracks (and the music you have of theirs),
  a musician's has their movies and shows. Every face links to their page.
- **No keys to start:** install it and it works. Shows come from TVmaze, movies from
  Wikidata and Wikipedia, music from MusicBrainz, and the built-in torrent engine downloads,
  all without an account or a key. For the full experience add two things: a free **TMDB**
  key (a poster for every movie, scenes behind the title, release dates by kind) and
  **Prowlarr** (your indexers, for mainstream releases). See [Built in, and optional extras](#built-in-and-optional-extras).
- **Movies, TV and music**, one workflow: find a title, choose its quality, and it's
  searched for, grabbed, downloaded, imported, renamed and filed. New episodes and albums
  are picked up as they're announced, and the Calendar shows what's coming.
- **A song, an album, or an artist:** search finds songs ("Song 2"), albums and artists.
  Adding a song downloads just that song: its single when there was one, else the album
  with only that track's file downloaded (torrents skip the rest). An album adds just
  that album; an artist, what you choose of theirs. Music is filed as
  `Artist/Album (Year)/01 - Track.flac`; Settings → Library can add a folder per type
  (`Artist/Single/Song 2 (1997)/…`: Album, EP, Single, Broadcast, Other).
- **Watch it, straight from Plex:** downloads go into the library folder itself and are filed in
  place, named the way Plex, Jellyfin and Emby match best, and the media server rescans just
  the folder that changed: no waiting for its next scheduled scan. Title pages open the movie,
  show, season or episode in Plex, Jellyfin or Emby, and a file whose name doesn't say which
  episode it is gets placed by the server's own matching.
- **English, Japanese or Russian:** each person picks their language (the theme button,
  top right), kept with their account. Emails and pushes to them, and each notification
  target, follow the language chosen for them. Japanese and Russian are a first pass, not
  yet reviewed by native speakers. Adding a language is two files (docs/translating.md).
- **Subtitles that come with a download are kept** beside the video in your languages
  (English unless you choose others in Settings → Library), named for Plex: `Movie.en.srt`,
  `Movie.en.forced.srt`, `Movie.en.sdh.srt`. Turn it off there to have them deleted with the
  rest of the download. The Subtitles plugin fills in the languages a download didn't have.
- **Trending on the Add page:** what's **popular** (TMDB's or Trakt's trending movies and
  shows, ListenBrainz's most-listened albums) and what's **most downloaded** on your own
  indexers right now (movies, TV, music and plugin types like comics), today or this
  week, with anime as its own list for TV. A tap opens the usual Add dialog (an episode's
  card can add just that episode); anything you have already says so, and *Not this?*
  sets a card to the right title.
- **Browse with the keyboard:** the arrows (or W A S D) move from poster to poster
  everywhere: along any row that scrolls sideways, across the Library's and other poster
  grids, and between Explore's rows (each poster's preview opening after a moment). With
  nothing picked yet, the first key starts from the poster under the mouse. Enter or Space
  opens a poster, Esc closes it again and leaves you on the same poster. On the Add page,
  ← → (or A D) also turn the banner.
- **Tidy the library in one go:** **Select** on the Library page ticks titles (click,
  or Space and Enter), and **Remove** takes them all out at once, their files too if you
  say so; Esc or **Cancel** leaves without changing anything.
- **Each title's page, your way:** its **⋯** menu has what fits it, in groups: open it in
  Plex (or Jellyfin, Emby); file info, file sizes and **Save a copy** of its files; refresh
  its info, **Change poster** and **Change background** (any of the title's wide pictures,
  shown dimmed behind its page); and Remove.
- **Search the indexers by any text:** when Add finds nothing, search your indexers
  instead. A release Fetchbox can't tie to a title can still be downloaded as it is, to an
  Other folder, outside your library.
- **Your Plex watchlist:** press *+ Watchlist* in any Plex app (TV, phone, plex.tv) and
  it's added and downloaded. Fetchbox uses the token your Plex server was added with, or
  Plex's own sign-in for anyone else in the household; optionally it asks you first.
  Public **Trakt** watchlists work the same way, for Jellyfin and Emby households too.
  So do public **lists**: a Letterboxd list or watchlist, a TMDB list or collection, and
  **people** (their new work as a director, writer or actor).
- **VPN guard:** the built-in engine can be limited to your VPN's connection. If the VPN
  drops, a kill switch pauses every torrent until it's back, and the health page says so;
  *Check* shows the address peers see next to your usual one.
- **Torrents and Usenet:** the built-in engine, or your own qBittorrent, Transmission or
  Deluge; and Usenet through SABnzbd or NZBGet. Indexers come from Prowlarr (torrent and
  Usenet alike), a Torznab feed or a Newznab indexer.
- **Download rules, in one place:** Settings → Quality & rules has an **All types** tab
  (what applies to everything: Never words, Release Pick Priority, searching, upgrades) and
  a tab per media type (Movies, TV, Music, and a plugin's, like Comics), each saying how far
  its settings reach: the default
  quality, each type's own quality profiles (sizes set on a slider per quality: smallest,
  ideal and largest, in the type's own terms: per movie, per episode, per album, per item),
  words in release names to prefer, require or never take (plus
  advanced patterns), and what a new title gets. A live preview shows what the rules make
  of real release names.
- **Found but not taken:** when a search finds well-seeded releases for something missing
  and turns them all down (too large, too small, a quality you don't take), the title page
  says why, with one tap to allow bigger files (or any size) for that title; a
  notification says so once.
- **Upgrades and repairs:** a better copy replaces the one you have, up to the quality you
  set. *Redownload* swaps a bad copy for another release, *Delete* removes a file, and the
  daily library check reports files that went missing from disk.
- **Your existing library:** *Import what's already here* adopts the media you have without
  moving it.
- **Easy to start:** a first-run setup walks through folders, Prowlarr, downloads and Plex,
  every step optional; a TMDB key is offered there too, and needed for nothing.
- **Music artwork, optional:** with a free fanart.tv personal key, artists get wide
  backgrounds behind their page and Explore's banner (like a film's scene), albums their
  disc peeking out from behind the cover, and more artist photos to pick from. Without it,
  music looks as before. See [Built in, and optional extras](#built-in-and-optional-extras).
- **Around it:** the Queue and Activity show what's happening (Activity leaves out
  Fetchbox's own housekeeping, such as starting up and health changes, unless you ask for
  it), and notifications go to email, Discord, a webhook, or (the desktop app) pop up on
  your computer, telling of new versions to start with. Settings → System shows what it
  runs on (the OS and its version, the processor, memory, how Fetchbox was installed), and
  the diagnostics you copy for a bug report carry the same.
- **In your AI assistant:** ask Claude (or any assistant that supports MCP) "something
  cozy to watch?", "what's most downloaded this week?", "get Arrival in 2160p" or "why
  didn't it download?". It answers from your Fetchbox, adds and requests with an API key
  that decides what it may do, and asks you before anything that deletes or changes
  settings. It reaches all of Fetchbox's API, and knows what's in every
  movie and show ("who's in it?"), finds episodes you're missing, says if you've seen
  something, and picks a smaller copy if you ask. On your phone too, through Claude's
  app. See [docs/mcp.md](docs/mcp.md).
- **Plugins** add subtitles, comics, or a kind of media or service of your own; see
  [Plugins](#plugins).

Status: early development — see [PLAN.md](PLAN.md) and the engineering specification.

## Getting started

```sh
uv sync
cd web && npm ci && npm run build && cd ..   # the web UI (Node 24); the build isn't checked in
uv run fetchbox serve --data ./data          # then open http://127.0.0.1:8787
```

On first run, choose the admin password in the browser. The terminal also prints a
one-time API key for scripts. Back up `data/secrets.key`: it encrypts stored passwords and
keys.

Other devices on your network open it at `http://<this computer's address>:8787` and sign
in (the first-run password can only be chosen on this computer). To keep it to this
computer only: `--host 127.0.0.1`, `host = "127.0.0.1"` in `data/config.toml`, or untick
"Allow access from other devices" in the desktop tray menu.

### Docker

```sh
docker run -d --name fetchbox --restart unless-stopped -p 8787:8787 -p 6881:6881 -p 6881:6881/udp \
  -e FETCHBOX_ADMIN_PASSWORD=change-me -e PUID=1000 -e PGID=1000 \
  -v fetchbox-config:/config -v /srv/media:/data ghcr.io/getfetchbox/fetchbox
```

`/config` holds the database and settings ([removing it](docs/uninstall.md#docker)). `/data` is the library (`Movies/`, `TV/`,
`Music/`) and the download folder (`Torrents/`). Downloads stay in `Torrents/` while they
download and seed; when one finishes, only its files go into the library, as hard links
(the same drive: one file in two places, no extra space). Keep the download folder on a
mapped volume (Health warns if it isn't): inside the container, downloads would be lost
when it's recreated. Set `PUID`/`PGID` to the owner of your media folder. The
password is only used on first start; change it in the web UI. A compose file is in
`docker/compose.yaml`.

Plugins: `-e FETCHBOX_PLUGINS=<wheel address>,…` installs them at start into `/config`, so
they come back after an image update; or copy a `.whl` into `/config/plugins/drop`. The plugins and their addresses: [Plugins](docs/plugin-list.md).

### Desktop apps

Each release has a Windows installer (and a portable .zip), macOS disk images (Apple
Silicon and Intel), and for Linux a .deb (a service), an AppImage and a plain binary.
Windows and macOS start in the tray / menu bar, open Fetchbox in your browser, and
update themselves from the tray menu. The Windows build is unsigned; the macOS one is
signed with Fetchbox's own certificate (the same every release, so macOS keeps its folder
permissions across updates), not Apple's. The bundled README.txt explains getting past
SmartScreen or Gatekeeper the first time. Building them yourself: `packaging/README.md`.
Where Fetchbox keeps its data, and uninstalling (it asks before deleting anything):
[Where Fetchbox keeps things](docs/uninstall.md).

### Recommended setup: a Mac, a NAS and Plex

The setup Fetchbox is used and tested with day to day: one always-on Mac runs Fetchbox
and Plex, and the media lives on a NAS.

```
  NAS (SMB shares)                    Mac (always on)
  ├─ Movies/  ◀──── downloads, ────── Fetchbox desktop app (menu bar)
  ├─ TV/            files, seeds        └─ built-in torrent engine
  └─ Music/                           Plex Media Server ◀── "rescan this folder"
                                      Prowlarr (this Mac or another machine)
```

1. **The Mac.** Install the macOS desktop app. In its menu bar menu, turn on **Start at
   login**, and keep **Allow access from other devices** on to use Fetchbox from a
   phone or another computer. In System Settings, stop the Mac from sleeping on its own
   (downloads and searches pause while it sleeps).
2. **The NAS.** Connect its shares in Finder (Go → Connect to Server, e.g.
   `smb://nas.local/Media`) and add them to your Login Items, so they're mounted at the
   same `/Volumes/...` path after every restart. Movies, TV and music can be on different
   shares.
3. **Library folders.** In Settings → Library, set the Movies, TV shows and Music folders
   to the folders on the NAS (e.g. `/Volumes/Media/Movies`). Already have media there?
   **Import what's already here** adds it without moving anything.
4. **Indexers.** In Settings → Indexers, add Prowlarr; optionally, a TMDB key in Settings →
   Posters & info (see [Built in, and optional extras](#built-in-and-optional-extras)). Leave the built-in download client on: it
   downloads straight into the library folder on the NAS, files the finished download in
   place and seeds from there, so there's one copy of each file and nothing to move
   between a download folder and the library.
5. **Plex.** Point Plex's libraries at the same NAS folders. In Settings → Media servers,
   add Plex with its address (`http://127.0.0.1:32400` on the same Mac)
   and its token (the form says where to find it), then **Test**. Fetchbox finds which
   Plex library holds each of its folders, even though Plex on a Mac may spell them
   `/Volumes/Macintosh HD/Volumes/...`, and asks Plex to rescan just the folder it
   changed after each import or rename.

What Fetchbox does for this setup by itself:

- **The NAS is off or disconnected:** its folders show as *unmounted* in Settings →
  Library and imports wait until it's back. Nothing is written to the Mac's own disk in
  its place.
- **macOS's `._` files** (written next to files on a share that can't keep a Mac file's
  extra details): Fetchbox doesn't create them for what it imports, never takes them for
  media, and clears leftovers from the library folders after each import and once a day.
- **At the Mac, once:** installing it and the first open ("Open Anyway"), and allowing the
  folders macOS asks about. It asks the first time Fetchbox uses each protected place
  (Downloads, Documents, the NAS), which can be later than installing (when you first
  add a library folder there), and only on the Mac's screen.
- **From anywhere after that, updates included:** **Install** in Settings → System (or
  the menu bar menu) works from any browser that reaches Fetchbox, a phone or another
  computer. It downloads the new version, replaces the app and restarts it, the server
  included, and no permission questions come back (the app is signed the same way every
  release). The Mac has to be on and logged in with Fetchbox running: turn on **Start at
  login** in its menu. You're needed at the Mac again only to allow a new protected place
  (a second network drive, say).

### Behind a reverse proxy

In Settings → Remote access, list the proxy's address (or its Docker network, e.g.
`172.18.0.0/16`) under **Trusted proxies**, so Fetchbox logs and limits failed sign-ins
by the visitor's real address. Pass the usual forwarding headers:

```nginx
location / {
    proxy_pass http://127.0.0.1:8787;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_http_version 1.1;                      # the live updates are a WebSocket
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

Caddy sends these by itself: `reverse_proxy 127.0.0.1:8787`.

**Single sign-on** (Authelia, Authentik, oauth2-proxy): turn on "Sign in whoever the
proxy says" with the header your proxy sets (`Remote-User` by default). Fetchbox then
skips its own sign-in for requests from a trusted proxy that carry that header. Only do
this when the proxy checks the login on every request and strips the header from what
visitors send, and make sure Fetchbox can't be reached without going through the proxy.

If Fetchbox is reachable from the internet, also consider **Only send webhooks to public
internet addresses** in the same place.

### Built in, and optional extras

**Nothing is required:** no account, no key. Fetchbox looks movies, shows and music up by
itself and downloads with its built-in engine. Everything below that isn't built in is
optional; two give the fuller experience and are recommended: a **TMDB key** and
**Prowlarr**. Every key goes in Settings → Posters & info, and can be removed there any
time.

| | What it's for | Where to get it |
| --- | --- | --- |
| Movie and show information | Finding titles, their years, episodes, cast and dates | Nothing: built in. Shows from [TVmaze](https://www.tvmaze.com), movies from [Wikidata](https://www.wikidata.org) and Wikipedia, no key needed |
| **TMDB API key** (optional, free, recommended) | The fuller experience: a poster for every movie (without it, movies Wikimedia has no free poster for get a generated one), scenes behind the title, release dates for cinemas, digital and disc, search in your language | [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api) (a free account; request a key for personal use); paste the API Key in Settings → Posters & info. Remove it there any time to go back to the built-in sources |
| MusicBrainz | Music: artists, albums and tracks | Nothing: built in, no key needed |
| Deezer search | Music search: songs, albums and artists ranked by popularity, with covers and artist photos (an artist's photo only from the Deezer page MusicBrainz links them to, so never a namesake's; what's added still comes from MusicBrainz) | Nothing: built in, no key; only the words you search for are sent |
| TheTVDB key (optional) | Anime released by absolute episode number (`Show - 1071`) | [thetvdb.com](https://thetvdb.com/api-information); Settings → Posters & info |
| fanart.tv personal key (optional, free) | Music artwork from [fanart.tv](https://fanart.tv): artists' wide backgrounds behind their page and Explore's banner, more artist photos, albums' disc images. It adds to the pictures above, never replaces them; only artists MusicBrainz identifies, by id | A free personal key at [fanart.tv/get-an-api-key](https://fanart.tv/get-an-api-key/) (Personal API keys); Settings → Posters & info. Fetchbox's releases carry the project key fanart.tv also asks for |
| **Prowlarr** (or Jackett; optional, recommended) | Mainstream movies, shows and music (and comics, with the plugin) | [Prowlarr](https://prowlarr.com), set up with the sites you use. In Settings → Indexers, add **Prowlarr** with the address you open it at (e.g. `http://192.168.1.10:9696`) and its API key (Prowlarr: Settings → General → Security). Every enabled Prowlarr indexer is searched, torrent and Usenet, including ones added later. For Jackett or a single feed, use **Torznab feed** with that feed's URL |
| Usenet (optional) | Releases from Usenet, alongside torrents | A Usenet indexer (add it as **Newznab**, or in Prowlarr) and a news server account, set up in **SABnzbd** or **NZBGet**; add that client in Settings → Download clients. Fetchbox sends it each NZB, files the finished download, then removes it from the client |
| Download client | Nothing: the built-in engine works on its own | Optional, your own: qBittorrent, Transmission or Deluge (torrents), SABnzbd or NZBGet (Usenet), in Settings → Download clients |

Without Prowlarr or Jackett, Fetchbox still works, but it searches only:

- **Internet Archive** (built in): films whose uploader marked them public domain or
  Creative Commons. Their releases don't state a quality, so add them with the **Any**
  profile. It's always on the Indexers list: disable it there if you don't want it.
- **Your own indexer definitions**: Fetchbox's YAML format for sites with a JSON or RSS
  API, added with `POST /api/v1/indexer-definitions`. The format is described in
  `src/fetchbox/providers/indexers/definition.py`. Fetchbox ships no definitions for
  other sites.

### Quality profiles

For movies and TV, **1080p** (the default), **2160p**, **720p** and **480p** each take only
that resolution, preferring better sources: Blu-ray over WEB over HDTV. **Any** also takes
releases that don't state a quality. For music, **Lossless** (FLAC, preferring 24-bit),
**High-quality lossy** (MP3 320 or V0) and **Any audio**. Profiles can be edited through
the API (`/api/v1/quality-profiles`). A plugin's kind of media (like comics) has its
qualities chosen on each title's page instead.

### Where files go

Until you set library folders in Settings → Library, files go to
`~/Downloads/Fetchbox/Movies`, `.../TV` and `.../Music` (Linux: your XDG Downloads
folder). Set `FETCHBOX_DOWNLOADS_ROOT` to change that starting point; in Docker it's `/data`.

Downloads in progress stay in the download folder, `~/Downloads/Fetchbox/Torrents` (change
it in Settings → Downloads), never in your library. When one finishes, only the files
Fetchbox keeps go into the library: a hard link when it's on the same drive (no extra
space), a copy when it's on another. What the download brought besides (samples, info
files, pictures) stays behind and is deleted with it: as soon as it's filed, or, with
seeding on, once its seeding goal is met. More in [Where downloads go](docs/downloads.md).

### Troubleshooting: "database is locked" or stalls

Start Fetchbox with `FETCHBOX_DB_GUARD=1` (and optionally `FETCHBOX_DB_GUARD_OUT=guard.txt`)
to record what holds the database: write transactions held over a second, a task waiting on
its own write, and any moment the server's event loop is blocked for over half a second,
each with the code responsible. Attach that file to a bug report.

## Documentation

Every guide in one place: [Fetchbox documentation](docs/README.md).

## Statuses

What *Have it*, *Looking for it*, *Still to get*, *Not out yet*, *Not monitored*, *In Plex*,
*Held* and the rest mean, and the Monitored tick box: [Statuses](docs/statuses.md).

## Friends and family

Friends and family can ask for movies, shows and music: you approve, Fetchbox downloads,
and they watch in your Plex, Jellyfin or Emby, or save it to their own device (no media
server needed). People you share Plex with sign in with Plex (their Plex watchlist becomes
requests); inviting someone who isn't on your server yet puts them on it (Plex's own
invite, or a Jellyfin or Emby account). What they ask for can be kept until they've watched
it, until they've saved it, for some days, or for good. See
[docs/requests.md](docs/requests.md) for both sides.

## Plugins

Plugins add to Fetchbox without changing it: subtitles, a new kind of thing to collect,
one more service. Install them in Settings > Plugins.

- [Plugins](docs/plugin-list.md): what there is, and each one's address to install from.
- [Writing Fetchbox plugins](docs/plugins.md): the guide. Start with `fetchbox plugin new hello`.
- [Plugin API reference](docs/plugin-api.md): every class and function plugins can use.

## Development

```sh
uv sync                     # Python 3.12 or 3.13
uv run fetchbox serve --data ./data   # run from the repo root
# API docs: http://127.0.0.1:8787/api/docs
uv run pytest
uv run ruff check . && uv run mypy && uv run lint-imports
```

The web UI lives in `web/` (SvelteKit, Node 24). `npm run build` writes it into
`src/fetchbox/static`, which `fetchbox serve` then serves at http://127.0.0.1:8787/.

```sh
cd web && npm ci
npm run dev        # live-reloading UI on :5173, API proxied to a running fetchbox serve
npm run build      # build into the Python package
npm run check      # type-check against the API's generated types
npm run gen        # after an API change: regenerate openapi.json + src/lib/schema.d.ts
```

License: MIT.
