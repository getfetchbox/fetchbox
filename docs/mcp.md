# Fetchbox in your AI assistant

Ask your AI assistant about your library and have it get things for you, in plain words:

- "Do I have the new season of Severance?"
- "Get Arrival in 2160p."
- "Something cozy to watch tonight?" "A good horror film from the 80s?" "Chill music
  for working?"
- "What's popular this week?" "What's most downloaded on my indexers today?"
- "More like Dune." "What's left in the Mission: Impossible films?"
- "Who's in Arrival, and what's it about?" "What else did Denis Villeneuve direct?"
- "Which episodes of The Bear am I missing? Just get season 2."
- "Which Radiohead albums do I have? Get OK Computer."
- "Which actors turn up most in my films, and what of theirs am I missing?"
- "Get everything of Christopher Nolan's I'm missing, and tell me when they're in."
- "Albums by artists I've been playing that I don't have yet." "Who's in Portishead?"
- "Is anything stuck downloading?"
- "What quality is my copy of Dune? Is it HDR?" "How much space is left?"
- "That copy of Heat is bad: get another, and never that release again."
- "Open Severance season 2 in Plex." "Anything waiting from my watchlist?"
- "Just get Sour Times and Glory Box from Dummy." "Find missing subtitles for Dune."
- "Haven't I seen Heat already?"
- "What's downloading, and how long until it's done?" "Pause it."
- "Why didn't Oppenheimer download?" "Allow bigger files for it."
- "Find a smaller copy of Oppenheimer."
- "What's coming out this week?" "What arrived since Friday?"
- "Keep Dune for good." "What's leaving soon?"
- "Any requests waiting? Approve Sam's."

It works with any assistant that supports **MCP** (Model Context Protocol): Claude
Desktop, Claude Code, editors like VS Code and Cursor, and, with a little more setting up,
Claude's phone and web apps.

**It isn't a plugin:** there's nothing to install or turn on in Fetchbox (Settings >
Plugins doesn't list it). It's a small program, **fetchbox-mcp**, that your assistant runs
next to it, and it talks to Fetchbox the way an app does: with an API key. The key decides
what the assistant may do. It reaches all of Fetchbox's API, and **asks you before
anything that deletes or changes settings** (see [What it asks first](#what-it-asks-first)).

## Setup guide

**The quick way:** in Fetchbox, **Settings > Apps & API keys > Connect an AI assistant**
makes the assistant's key and shows its configuration with your Fetchbox's address and the
key filled in, ready to copy; it then says when an assistant has connected. The steps below
are the same thing by hand, with more detail.

About ten minutes. Steps 1 to 5 are done once; step 6 checks it works.

### 1. In Fetchbox: what's worth having set up

Nothing is required: with a fresh Fetchbox the assistant can already search, suggest and
add. These make more of it work:

| In Fetchbox | What it adds for the assistant |
|---|---|
| **Settings > Posters & info**: a TMDB key | Finding people (`person`: "what else was she in?"), Explore's fuller rows, and the cast's and crew's details |
| **Settings > Indexers**: Prowlarr or a feed | Choosing a release by hand ("find a smaller copy") and the most-downloaded lists |
| **Settings > Media servers**: Plex, Jellyfin or Emby | "Haven't I seen this?" and what was watched lately, so suggestions skip what you've seen |
| **Settings > Users & requests** | Friends and family who request, for their own assistants (see [For friends and family](#for-friends-and-family)) |
| **Settings > Plugins**: Comics, Books, … | The assistant finds and adds those kinds too |

### 2. Make an API key

1. In Fetchbox, open **Settings > Apps & API keys**.
2. Under **API keys**, type a name in the box (it says *What it's for*), like `Claude`.
3. Choose its access:
   - **Full access** lets the assistant add titles, get episodes, choose releases, pause
     downloads and answer requests, besides looking.
   - **Read only** lets it look and suggest, never change anything. It also can't show
     Fetchbox's status, Activity, requests, what was watched, releases to choose from or
     plugins' kinds.
4. Click **New key**, then **Copy**. The key (`fb_…`) is shown only this once: keep it
   for step 5, then click **Done**.

The key then shows in the list with when it was last used. **Revoke** beside it takes the
assistant's access away at any time.

### 3. Install uv

uv downloads and runs fetchbox-mcp for the assistant, so there's nothing else to install
or update by hand. On the computer where the assistant runs:

- **Windows:** `winget install astral-sh.uv` in a terminal
- **macOS:** `brew install uv`
- **Linux, or without those:** the one-line installer at
  [docs.astral.sh/uv](https://docs.astral.sh/uv/getting-started/installation/)

Then close and reopen the assistant, so it finds `uvx`.

### 4. Note Fetchbox's address

The address that computer opens Fetchbox at: `http://127.0.0.1:8787` when it's the same
computer, else like `http://192.168.1.10:8787` (the address in your browser's bar when you
use Fetchbox, without anything after the port).

### 5. Add Fetchbox to your assistant

Every assistant needs the same three things: the command `uvx`, its arguments (the
fetchbox-mcp address below), and two settings, `FETCHBOX_URL` (step 4) and
`FETCHBOX_API_KEY` (step 2).

**Claude Desktop:** Settings > Developer > **Edit Config** opens
`claude_desktop_config.json`. Put Fetchbox under `mcpServers` (keep anything else
already there), save, and quit and reopen Claude Desktop:

```json
{
  "mcpServers": {
    "fetchbox": {
      "command": "uvx",
      "args": [
        "--refresh-package",
        "fetchbox-mcp",
        "--from",
        "https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz",
        "fetchbox-mcp"
      ],
      "env": {
        "FETCHBOX_URL": "http://192.168.1.10:8787",
        "FETCHBOX_API_KEY": "fb_…"
      }
    }
  }
}
```

**Claude Code:**

```sh
claude mcp add fetchbox \
  -e FETCHBOX_URL=http://192.168.1.10:8787 -e FETCHBOX_API_KEY=fb_… \
  -- uvx --refresh-package fetchbox-mcp --from https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz fetchbox-mcp
```

**Other assistants:** add a **stdio** (local command) MCP server with:

| | |
|---|---|
| Command | `uvx` |
| Arguments | `--refresh-package` `fetchbox-mcp` `--from` `https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz` `fetchbox-mcp` |
| Environment | `FETCHBOX_URL` = Fetchbox's address, `FETCHBOX_API_KEY` = the key |

An assistant that only connects to an address (**Streamable HTTP**) can use one
fetchbox-mcp left running, then `http://127.0.0.1:8790/mcp`:

```sh
FETCHBOX_URL=http://192.168.1.10:8787 FETCHBOX_API_KEY=fb_… \
  uvx --refresh-package fetchbox-mcp --from https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz \
  fetchbox-mcp --http --port 8790
```

It listens on that computer only. `--host 0.0.0.0` opens it to your network, and anyone
who can reach it can then use Fetchbox through it with your key: only on a network you
trust.

### 6. Check it works

Ask the assistant: **"Which version of Fetchbox am I running?"** (with a Read only key:
**"What's in my library?"**). The first time, it asks to use Fetchbox's tool: allow it.
It answers from your Fetchbox, and in **Settings > Apps & API keys** the key now says
*Used just now*.

If it doesn't, see [When something's wrong](#when-somethings-wrong).

## For friends and family

Someone who requests rather than adds (see [Requests](requests.md)) can connect their own
assistant as themselves: steps 3 to 6, but with their Fetchbox username and password in
place of an API key (no key to make):

```json
"env": {
  "FETCHBOX_URL": "http://192.168.1.10:8787",
  "FETCHBOX_USERNAME": "Sam",
  "FETCHBOX_PASSWORD": "…"
}
```

They get what their account allows, the same as in their browser: searching, suggestions
(trending, by mood or genre, more like a title), what's in a movie or show, asking for
titles ("Can I get Dune?"), and how their requests are going. They can't see your library
or add anything directly.

## On your phone

Claude's phone and web apps can't start a program on your computer: they connect to an
MCP server at an internet address, and each person signs in there. fetchbox-mcp can be
that server.

1. **An always-on computer** with uv (the one running Fetchbox is fine).
2. **An HTTPS address for it**, through the reverse proxy you may already use for
   Fetchbox (Caddy, nginx, Nginx Proxy Manager, Cloudflare Tunnel): a name of its own,
   like `https://mcp.example.com`, sent on to `http://127.0.0.1:8790`. With Caddy that's:

   ```
   mcp.example.com {
       reverse_proxy 127.0.0.1:8790
   }
   ```

3. **Start fetchbox-mcp with that address**, and keep it running like Fetchbox (at
   start-up: a systemd service, a scheduled task, or your NAS's own way):

   ```sh
   FETCHBOX_URL=http://127.0.0.1:8787 \
     uvx --refresh-package fetchbox-mcp --from https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz \
     fetchbox-mcp --public-url https://mcp.example.com --port 8790
   ```

   No API key: each person signs in as themselves.
4. **Add it to Claude:** on claude.ai, Settings > Connectors > **Add custom connector**,
   with the address `https://mcp.example.com/mcp`.
5. **Sign in:** Claude opens a **Sign in to Fetchbox** page; sign in with your Fetchbox
   username and password. The connector then works in Claude's phone app too.

Good to know:

- Each person gets what their account allows: you, everything an admin can; a friend or
  family member who connects the same address, browsing, suggestions and their own
  requests.
- fetchbox-mcp keeps each sign-in's Fetchbox session (never the password) in
  `~/.fetchbox-mcp/state.json` (`--state` to put it elsewhere), readable only by you, so a
  restart doesn't sign anyone out. A sign-in lasts while it's used (60 days unused, then
  sign in again).
- Signing someone out of Fetchbox (a password change, say) ends their assistant's access
  too: Claude asks them to connect again.
- It only accepts `https://` addresses, so the password on the sign-in page never crosses
  the internet unencrypted.

## What it can do

| Tool | What it does | Key |
|---|---|---|
| `search` | Everything at once, as Add's search box does: movies, shows, artists, albums, songs, people and the plugins' kinds (comics, books), each saying if it's in the library; one kind alone if asked | Read |
| `library` | What's in the library, by name, type, year or status (as the Library page filters), sorted by added, name or year, with each title's status and totals | Read |
| `complete_collections` | What you've started and not finished: film series, a show's seasons, an artist's albums, with what's missing | Read |
| `follow_person`, `follow_series` | Follow a director, writer or actor (their new and upcoming work), or a film series | Full |
| `search_by_subject` | Movies, shows or albums about something ("food": Chef, The Menu; "christmas" albums), not by name | Read |
| `library_summary` | How many movies, shows and artists, how many are here, still wanted or not out yet, and episodes and albums here of how many | Read |
| `media_server_library` | What's on Plex, Jellyfin or Emby, by name and year, whether or not Fetchbox manages it | Read |
| `connections` | Indexers, download clients, media servers, watchlist accounts, plugins and people, each with the status Settings shows | Read |
| `better_copies`, `answer_better_copies` | Better copies waiting for your yes, and taking or turning them down | Full |
| `set_looking` | Stop looking for a movie or show (it stays in the library), or start again | Full |
| `download_again` | Try a failed or stuck download again | Full |
| `cancel_download`, `remove_title` | Cancel a download, or remove a title (its files kept unless you say): only after your yes | Full |
| `plugin_tools` | The tools plugins offer assistants (each also a tool of its own) | Read |
| `title` | One title: its episodes or albums, quality, dates, and why a search found releases but took none | Read |
| `recommend` | Explore's rows (trending, more like what you watched lately, popular on each streaming service, …), or more like one title, and the rest of its series | Read |
| `browse` | By mood (cozy, funny, thrilling, spooky, mind-bending, epic, …; music: chill, party, focus, …) or genre, for movies, shows and music | Read |
| `trending` | Popular (most watched, most listened) or most downloaded on your indexers, today or this week; anime on its own or left out | Read |
| `downloads` | The queue: progress, speed, time left, seeders and peers, and whether one looks stuck (and why) | Read |
| `calendar` | What's coming out in the days ahead | Read |
| `quality_profiles` | The qualities to add with (1080p, 2160p, …) | Read |
| `details` | Everything about any movie or show: the full description, tagline, cast and who they play, director and writers, runtime, rating, seasons, dates, trailer | Read |
| `person` | Someone's biography and work (acted in, directed, wrote, created), what of it you have first. Needs Fetchbox's TMDB key | Read |
| `episodes` | A show's seasons and episodes: here, being looked for, not out yet, or not wanted | Read |
| `albums` | An artist's albums: each one's type, year and status, how many of its songs are here, and its songs one by one | Read |
| `people_in_library` | The actors, directors or writers who turn up most across your movies or shows, and what of their work you don't have yet | Read |
| `artist_connections` | A band's members (with their years) or the bands a solo artist is in, and who they've made music with | Read |
| `whats_new` | What arrived, was upgraded or failed lately, and your unread notifications | Read |
| `leaving_soon` | What's on its way to being deleted (kept until watched, or for some days), and when | Read |
| `fetchbox_status` | Version, uptime, an update waiting, the computer it runs on (name, system, chip, memory, folders), and anything that needs attention | Full |
| `activity` | What happened, as far back as asked ("in December"), for everything or one title | Full |
| `requests` | Requests from friends and family | Full |
| `add_movie_or_show`, `add_artist`, `add_album_or_song` | Add to the library, in the quality your Quality & rules settings give its type (or one you name) | Full |
| `add_many` | Add several at once ("everything of Nolan's I'm missing"), with progress title by title, saying which were added, already here, or couldn't be | Full |
| `follow_acquisition`, `acquisition_status` | Follow what was added as Fetchbox looks for it, grabs, downloads and files it: each title's stage, how far it's downloaded, and whether it looks stuck | Read |
| `search_for_title` | Search again for what a title is missing | Full |
| `pause_download`, `resume_download` | Pause or resume a download | Full |
| `approve_request`, `decline_request` | Answer a request, with a reason if you like | Full |
| `get_season`, `get_episode`, `get_album` | Get a season, an episode or an artist's album, or stop looking for it (`add_movie_or_show` can add just one season) | Full |
| `allow_bigger_files` | Let a title take bigger files (just big enough for what was found, any size, or back to the usual): the fix for "found but not taken" | Full |
| `set_quality`, `add_version` | Change a title's quality, or keep a second copy in another (a 2160p beside the 1080p) | Full |
| `keep_forever` | Keep a title for good, so it stops leaving | Full |
| `find_releases`, `grab_release` | Search the indexers now and list what's there (quality, size, seeders, and why Fetchbox would turn one down), then download the one you choose | Full |
| `other_kinds`, `search_other`, `add_other` | Plugins' kinds: comics, books and others | Full |
| `watched`, `recently_watched` | Whether something was watched on your media server, and what was watched lately (by anyone there), so suggestions skip what you've seen. `watched` can ask about just you, when you're signed in as yourself with your media server account linked | Full |
| `listened_lately` | The artists played lately on your media server, each saying if they're in your library | Full |
| `files` | What you have of a title, file by file: size, quality, resolution, HDR, audio (codecs, channels, languages), subtitles, length | Read |
| `disk_space` | Each library folder's free and total space, and whether it's online or low | Read |
| `get_another_copy` | "This copy is bad": searches again and (by default) never takes that release again. Your file stays until the new one replaces it | Full |
| `block_release`, `blocked_releases`, `unblock_release` | Never take a release again, see which are blocked, or let one back | Full |
| `where_to_watch` | A link that opens a title, season or episode in Plex, Jellyfin or Emby | Full |
| `watchlist`, `answer_watchlist`, `sync_watchlists`, `follow_list` | What's come in from Plex and Trakt watchlists and lists, add or skip what's waiting, read them now, follow a new list | Full |
| `choose_album_songs` | Just some of an album's songs ("tracks 3 and 7"), as well as or instead of those wanted | Full |
| `plugin_actions`, `run_plugin_action` | Plugins' actions, like Subtitles' "Find missing subtitles" for a title or the whole library | Full |
| `mark_notifications_read` | Mark the bell's notifications read (or `whats_new` with `mark_read`) | Full |
| `request_music`, `request_other` | Ask for an album or a song, or a comic or book (a plugin's kind) | Requester |
| `savable`, `save_link` | What of a ready title you can save, and a link to save it (yours, for a day) | Requester with *Can save files* |
| `request`, `my_requests` | Ask for a title, and see your requests (someone signed in) | Requester |

Everything it does shows in Fetchbox's **Activity**, under the key's name (or the person's).

**Resources:** the library, the download queue, what's coming out in the next 14 days,
and each followed acquisition are also MCP resources (`fetchbox://library`,
`fetchbox://downloads`, `fetchbox://calendar`, `fetchbox://acquisitions/…`), for
assistants that read them; one that listens for changes is told when a followed
acquisition, or the queue, moves on.

**Quality:** nothing asks you which quality to use. Each type gets the default from
**Settings > Quality & rules** (movies, TV, music), unless you name one ("in 2160p").

**Ready-made prompts:** assistants that list an MCP server's prompts offer three under
Fetchbox: *Weekly roundup* (what arrived, failed and is
coming, and what's waiting), *What to watch tonight* (three picks you haven't seen, in a
mood if you like) and *Tidy-up check* (problems, stuck downloads, gaps, space).

### Everything else in the API

For anything the tools above don't cover (settings, logs, health, history, users,
indexers, download clients, naming, backups, and the rest of Fetchbox's API) the assistant
has three general tools:

| Tool | What it does | Key |
|---|---|---|
| `api_endpoints` | Finds the endpoints for what you ask, with what each takes and answers | Read |
| `api_call` | Calls one that reads, or changes something harmlessly (adds, searches, pauses, answers, tests, previews) | Read or Full |
| `api_call_destructive` | Calls one that deletes something or changes settings, users, keys, backups or files: only once you've said yes | Full |

## Statuses

Every status the web app shows comes through, in its words:

| In the web app | Through MCP |
|---|---|
| A title's ✓ Have it, Downloading, Looking for it (or episodes), Some episodes still to get, Still to get, Not out yet, Not monitored | `status` on every title (`library`, `title`, …), with `status_detail` as its hover text says it ("28 of 46 episodes in your library", "No digital or disc out yet · In cinemas …", "No release date yet", "TMDB no longer has it") |
| In Plex (Jellyfin, Emby): on the media server, added or not | `on_media_server` on every movie or show any tool names; `on_media_server_while_missing` for one added while the server had it; `media_server_library` lists them |
| Downloadable (violet), its seeders, when seen | `downloadable_now` on every movie, show or artist any tool names |
| Grabbed, Importing, Searching, Locked, Automatic search leaves it alone, last and next search | `title`'s `movie` (its wanted item) |
| Episodes and albums: each one's status | `episodes` (have, missing, downloading, still to get, not out yet, not wanted), `albums` |
| Versions: "2160p: 3 of 10" | `title`'s `versions` |
| Keep: Kept for good, until watched, for N days, Leaving soon / today / now, watched | `title`'s `keeping`, `leaving_soon` |
| Queue: Queued, Downloading, Paused, Failed, Removed, Seeding, Downloaded · seeding (paused), Checking files, Downloader error, Copying to library, Files left, Not in your library, Stalled, Looks stuck, Waiting for room | `downloads` (`include_finished` for the finished ones) |
| Imports needing attention, retrying in … | `downloads`' `imports_needing_attention` |
| Better copies waiting for a yes | `better_copies` (and its count in `downloads`) |
| Calendar: each entry's status | `calendar`'s `status` |
| Requests: Waiting for you / for approval, Approved, Declined, Cancelled, Removed, Ended (still in the library), Leaving soon, the title's own status; Kept for good, Kept (was here before), N days left, Asked to keep | `requests` and `my_requests`: `status`, `keeping`, `asked_to_keep`, `title_status` |
| Indexers: Enabled, Disabled, Backing off; clients; media servers; watchlist accounts' problems | `connections` |
| Plugins: Running, Not running, Paused, Settings needed, Update available, kept apart, refused calls | `connections`' `plugins` |
| People: Admin, Requester, Invite not used, Watchlist problem | `connections`' `people` |
| Health problems, Update available, the computer it runs on | `fetchbox_status` |
| The bell's unread notifications | `whats_new` |

The Import existing and Move from screens' own steps (Already imported, In library folder, not found in …) are read with `api_endpoints` and `api_call`.

## What it asks first

Anything that deletes (titles, files, versions, backups, downloads, requests), changes a
setting (indexers, download clients, quality and naming rules, notifications, the
library's folders), changes users or API keys, renames or moves files, restores a backup,
or resets Fetchbox goes through `api_call_destructive`, and three things guard it:

1. **What's harmless is a list, not a guess.** `api_call` takes reads and a reviewed list
   of harmless changes, nothing else; anything not on it (a new endpoint in a later
   Fetchbox too) is refused there. What's sent is looked at as well: a "delete files"
   anywhere, keeping that ends in deletion, or a Redownload that would delete the file
   all count as deleting.
2. **You confirm it.** The assistant has to tell you what will happen and get your yes.
   Assistants that support it (MCP "elicitation") also show you a **Fetchbox: …  Go
   ahead?** prompt from fetchbox-mcp itself, and nothing happens unless you accept. And
   because it's a tool of its own, Claude asks your permission for it separately: allowing
   the everyday tools "always" never lets this one through unasked.
3. **Your key has the last word.** A **Read only** key can't change anything through any
   tool.

Signing in and out, the desktop app's own calls, and live event streams aren't reachable
through these tools at all. Everything done shows in Fetchbox's **Activity**, under the
key's (or person's) name.

## When something's wrong

- **The assistant doesn't list Fetchbox's tools:** quit and reopen it after editing its
  settings. Check the settings file is valid JSON (a missing comma stops it all). If it
  says it can't start the server, it may not find `uvx`: put `uvx`'s full path in its place
  (`where uvx` on Windows, `which uvx` on macOS and Linux).
- **"Couldn't reach Fetchbox":** open `FETCHBOX_URL` in a browser on the same computer.
  Fetchbox on another computer must allow it: Fetchbox's desktop app has *Allow access
  from other devices* in its menu.
- **"Didn't accept the API key":** it was revoked or mistyped: make a new one (step 2).
- **"This API key isn't allowed to do that":** it's a Read only key: make one with Full
  access for that.
- **"Couldn't sign in to Fetchbox":** (friends and family) the username or password is
  wrong: the same ones as for Fetchbox's page.
- **Finding people says it needs a TMDB key:** add one in Settings > Posters & info.

## Good to know

- **Your words stay with your assistant.** fetchbox-mcp talks only to your Fetchbox. What
  you type, and what Fetchbox answers, goes to the assistant's own service the way
  anything you write in it does.
- **Taking access back:** **Revoke** the key in Settings > Apps & API keys, and the
  assistant can't reach Fetchbox any more.
- **Updating:** nothing to do. The address above is always Fetchbox's latest release, and
  `--refresh-package fetchbox-mcp` has uv check it each time the assistant starts (about
  a second), so a new fetchbox-mcp arrives with a new Fetchbox. (Set up before 0.21.103,
  with an address ending in `…-py3-none-any.whl`? Change it to this one, once.)
- **Away from home:** the assistant must be able to reach Fetchbox's address. Outside your
  network that means the same as for the web page: a VPN to home, or Fetchbox behind a
  reverse proxy with HTTPS (see the main README).
