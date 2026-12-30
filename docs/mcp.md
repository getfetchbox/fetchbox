# Fetchbox in your AI assistant

Ask your AI assistant about your library and have it get things for you, in plain words:

- "Do I have the new season of Severance?"
- "Get Arrival in 2160p."
- "Something cozy to watch tonight?" "A good horror film from the 80s?" "Chill music
  for working?"
- "What's popular this week?" "What's most downloaded on my indexers today?"
- "More like Dune." "What's left in the Mission: Impossible films?"
- "What's downloading, and how long until it's done?" "Pause it."
- "Why didn't Oppenheimer download?"
- "What's coming out this week?"
- "Any requests waiting? Approve Sam's."

It works with any assistant that supports **MCP** (Model Context Protocol), such as
Claude Desktop, Claude Code, and editors like VS Code and Cursor.
The assistant runs a small program, **fetchbox-mcp**, which talks to your Fetchbox with an
API key. That key decides what the assistant may do, and nothing in it removes titles or
deletes files: you do that in Fetchbox itself.

## What you need

1. **uv**, which runs fetchbox-mcp without a separate install. Get it from
   [docs.astral.sh/uv](https://docs.astral.sh/uv/getting-started/installation/): on
   Windows `winget install astral-sh.uv`, on macOS `brew install uv`, or the one-line
   installer on that page.
2. **An API key**: in Fetchbox, **Settings > Apps > API keys**, create one named after the
   assistant. Choose:
   - **Full access** to let it add titles, pause downloads and answer requests too.
   - **Read only** to let it look and suggest, never change anything. (A read-only key
     can't show Fetchbox's status, Activity or requests: those need full access.)

   The key (`fb_…`) is shown once: copy it.
3. **Fetchbox's address** as the computer running the assistant reaches it, like
   `http://192.168.1.10:8787`, or `http://127.0.0.1:8787` on the same computer.

## Connect it

Each assistant has its own place for MCP servers, but every one needs the same three
things: the command `uvx`, its arguments, and two settings (`FETCHBOX_URL`,
`FETCHBOX_API_KEY`).

### Claude Desktop

Settings > Developer > **Edit Config** opens `claude_desktop_config.json`. Add Fetchbox
under `mcpServers` (keep anything else that's there), save, and restart Claude Desktop:

```json
{
  "mcpServers": {
    "fetchbox": {
      "command": "uvx",
      "args": [
        "--from",
        "https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox_mcp-0.1.0-py3-none-any.whl",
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

Fetchbox's tools then show among the chat's tools, and Claude asks before it uses one.

If Claude says it can't start the server, it may not find `uvx`: replace `"uvx"` with its
full path (`where uvx` on Windows, `which uvx` on macOS and Linux).

### Claude Code

```sh
claude mcp add fetchbox \
  -e FETCHBOX_URL=http://192.168.1.10:8787 -e FETCHBOX_API_KEY=fb_… \
  -- uvx --from https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox_mcp-0.1.0-py3-none-any.whl fetchbox-mcp
```

### Other assistants

Add a **stdio** (local command) MCP server with:

| | |
|---|---|
| Command | `uvx` |
| Arguments | `--from` `https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox_mcp-0.1.0-py3-none-any.whl` `fetchbox-mcp` |
| Environment | `FETCHBOX_URL` = Fetchbox's address, `FETCHBOX_API_KEY` = the key |

An assistant that only connects to an address (**Streamable HTTP**) can use one
fetchbox-mcp left running:

```sh
FETCHBOX_URL=http://192.168.1.10:8787 FETCHBOX_API_KEY=fb_… \
  uvx --from https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox_mcp-0.1.0-py3-none-any.whl \
  fetchbox-mcp --http --port 8790
```

Then add `http://127.0.0.1:8790/mcp`. It listens on this computer only. `--host 0.0.0.0`
opens it to your network, and anyone who can reach it can then use Fetchbox through it
with your key, so open it only on a network you trust.

## For friends and family

Someone who requests rather than adds (see [Requests](requests.md)) can connect their own
assistant as themselves. Instead of an API key, use their Fetchbox username and password:

```json
"env": {
  "FETCHBOX_URL": "http://192.168.1.10:8787",
  "FETCHBOX_USERNAME": "Sam",
  "FETCHBOX_PASSWORD": "…"
}
```

They get what their account allows, the same as in their browser: searching, suggestions
(trending, by mood or genre, more like a title), asking for titles ("Can I get Dune?"),
and how their requests are going. They can't see your library or add anything directly.

## What it can do

| Tool | What it does | Key |
|---|---|---|
| `search` | Movies, shows, artists, albums and songs, each saying if it's in the library | Read |
| `library` | What's in the library, by name or type, with what of each is here | Read |
| `title` | One title: its episodes or albums, quality, dates, and why a search found releases but took none | Read |
| `recommend` | Explore's rows (trending, more like what you watched lately, popular on each streaming service, …), or more like one title, and the rest of its series | Read |
| `browse` | By mood (cozy, funny, thrilling, spooky, mind-bending, epic, …; music: chill, party, focus, …) or genre, for movies, shows and music | Read |
| `trending` | Popular (most watched, most listened) or most downloaded on your indexers, today or this week; anime on its own or left out | Read |
| `downloads` | The queue: progress, speed, time left, and why something waits | Read |
| `calendar` | What's coming out in the days ahead | Read |
| `quality_profiles` | The qualities to add with (1080p, 2160p, …) | Read |
| `fetchbox_status` | Version and anything that needs attention | Full |
| `activity` | What happened lately | Full |
| `requests` | Requests from friends and family | Full |
| `add_movie_or_show`, `add_artist`, `add_album_or_song` | Add to the library, in a quality you choose | Full |
| `search_for_title` | Search again for what a title is missing | Full |
| `pause_download`, `resume_download` | Pause or resume a download | Full |
| `approve_request`, `decline_request` | Answer a request, with a reason if you like | Full |
| `request`, `my_requests` | Ask for a title, and see your requests (someone signed in) | Requester |

Everything it does shows in Fetchbox's **Activity**, under the key's name (or the person's).

## Good to know

- **Your words stay with your assistant.** fetchbox-mcp talks only to your Fetchbox. What
  you type, and what Fetchbox answers, goes to the assistant's own service the way
  anything you write in it does.
- **Taking access back:** delete the key in Settings > Apps > API keys, and the assistant
  can't reach Fetchbox any more.
- **Updating:** the address above is Fetchbox's latest release. uv keeps the copy it
  fetched first; to get a newer one, add `"--refresh",` before `"--from"` in the arguments,
  restart the assistant once, then take it out again.
- **Away from home:** the assistant must be able to reach Fetchbox's address. Outside your
  network that means the same as for the web page: a VPN to home, or Fetchbox behind a
  reverse proxy with HTTPS (see the main README).
- **It says it can't reach Fetchbox:** check the address in a browser on the same
  computer. **It says the key isn't accepted:** the key was deleted or mistyped; make a
  new one.
