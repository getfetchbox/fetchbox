# fetchbox-mcp

Fetchbox for AI assistants: an MCP (Model Context Protocol) server over Fetchbox's HTTP
API. An assistant (Claude Desktop, Claude Code, an editor) starts it and can then search,
suggest (trending, by mood or genre, more like a title), tell what's in a movie or show
and who's in it, look at the library, episodes, the queue and the calendar, add titles,
choose a release, and answer or make requests. With `--public-url` it serves Claude's
phone and web apps, each person signing in with their Fetchbox account. What it may do is what its API
key (or the person signed in) may do, and it asks the person before anything that deletes
or changes settings (`api_call_destructive`).

```sh
FETCHBOX_URL=http://192.168.1.10:8787 FETCHBOX_API_KEY=fb_… \
  uvx --refresh-package fetchbox-mcp --from https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz fetchbox-mcp
```

Setting it up in each assistant: [docs/mcp.md](https://github.com/getfetchbox/fetchbox/blob/main/docs/mcp.md).
Its tests (`tests/test_mcp.py` in the repository) run it against a real Fetchbox.
