# Building apps for Fetchbox

Everything the Fetchbox web pages do goes through its HTTP API, so an app, a phone app,
a script or a dashboard can do the same. This is a short start; every endpoint, with
its options and exact responses, is in each Fetchbox's own interactive docs.

## The basics

- **Address:** `http://<your-fetchbox>:8787/api/v1/…`
- **Interactive docs:** `http://<your-fetchbox>:8787/api/docs`: every endpoint, with a
  *Try it out* button.
- **Machine-readable description:** `/api/v1/openapi.json` (OpenAPI 3). Generate a
  client from it for Swift, Kotlin, TypeScript and so on.
- Requests and responses are JSON.

## An API key

There's no shared key: each Fetchbox makes its own. In **Settings > Apps & API keys**,
create a key for your app and choose what it may do (everything, or only some areas,
read-only or not). It looks like `fb_…` and is shown once.

Send it with every request, either way:

```
Authorization: Bearer fb_…
X-Api-Key: fb_…
```

```sh
curl -H "X-Api-Key: fb_…" "http://192.168.1.10:8787/api/v1/system/status"
```

Never put a key in an address (`?key=`): addresses end up in logs.

**People rather than apps:** an app used by a friend or family member can sign them in
instead (`POST /auth/login` with `username` and `password`), so they get only what
their account allows: browsing and their own requests. Signed-in requests that change
something also send the `fb_csrf` cookie's value as an `X-CSRF-Token` header.

**AI assistants:** for Claude and other assistants that support MCP, Fetchbox has a
ready-made server over this API: [Fetchbox in your AI assistant](mcp.md).

## Endpoints to start with

| What | Endpoint |
|---|---|
| Version and status | `GET /system/status` |
| What needs attention | `GET /system/health` |
| The library | `GET /titles` (`filter[kind]=movie`, `series`, `music`) |
| One title, its files, its episodes | `GET /titles/{id}`, `/titles/{id}/files`, `/titles/{id}/episodes` |
| What's being looked for | `GET /wanted?state=missing` |
| Search movies or shows | `GET /discovery/search?q=dune&kind=movie` |
| A movie's or show's details | `GET /discovery/movies/{tmdb_id}`, `/discovery/series/{tmdb_id}` |
| Search artists | `GET /music/search?q=radiohead` |
| Explore's rows | `GET /trending/explore?kind=movie` |
| The download queue | `GET /downloads` |
| Coming out | `GET /calendar?start=2026-12-01&end=2026-12-31` |
| Requests | `GET /requests?state=pending` |
| Add a movie or show | `POST /titles` with `{"kind": "movie", "tmdb_id": 438631}` |
| Ask for one (a requester) | `POST /requests` with `{"kind": "movie", "tmdb_id": 438631, "name": "Dune"}` |
| Live updates | `GET /events/stream` (server-sent events; get a `?token=` from `POST /events/token` first). Each event comes under its type (`event: download.started`); add `?messages=true` to get every one as a plain message, its type in the JSON, which is what Fetchbox's own pages use. A reconnect sends `Last-Event-ID` and gets what it missed; `stream.gap` means it can't, so read everything again |

`POST /titles` takes more if you want: `profile_id` (its quality, from
`GET /quality-profiles`), `search` (look for it straight away), `monitor_mode` for
shows. Left out, Fetchbox uses the defaults from *Quality & rules*.

## Good to know

- **Lists come in pages:** `limit` sets the size; the answer's `next_cursor` is passed
  back as `cursor` for the next page (none: that was the last).
- **Errors** are `application/problem+json`: `title`, `status`, a readable `detail`,
  and `errors` with each field that was wrong.
- **Changing something safely:** a title has an `ETag`; send it back as `If-Match` when
  changing or removing it, and a `412` says someone changed it in between.
- **Removing a title:** `DELETE /titles/{id}` keeps its files; add
  `?delete_files=true` to delete them too (to the recycle folder).

## Web pages on another website

A web page on another website (your own app at `http://example.com:5874`, say) calling
Fetchbox from a browser is blocked by the browser unless Fetchbox allows it. In
**Settings > Apps & API keys > Websites that may use the API**, choose **Any website** or list
yours under **Only these websites**. An API key is still needed either way; the
browser's sign-in to Fetchbox is never shared with other websites. Apps, scripts and
phone apps don't need this: it's only for browsers.
