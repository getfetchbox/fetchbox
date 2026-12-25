# Statuses

What Fetchbox says about your movies, shows, music and plugin media (comics), and what each
word means. The same words are used everywhere: Library posters, title pages, Add's search
results, Trending and the Calendar.

## At a glance

Each status has its own icon, colour and short words, the same everywhere: Library, Add
(search results, Trending, Explore's rows), Requests, the Calendar's legend and a title's
page.

- **Posters:** the icon alone, in the top right corner.
- **Explore's banner:** the icon then the words, beside the title's year and rating; on a
  phone, the icon alone.
- **A poster's hover card, search results and the Add dialog:** the icon alone, to save
  space (beside the title's year and rating, or at the end of its release dates).
- **A title's page:** the icon and the words, on a phone too.

Hovering over an icon (or a long press) shows its words.

Each colour has one meaning:

- **Green:** you have it (*Have it*, *In Plex*).
- **Blue:** Fetchbox is on it (*Looking for it*, *Downloading*).
- **Orange:** your move: Fetchbox won't get it until you press **Search** (*Still to get*).
- **Grey:** nothing to do yet (*Not out yet*), or left out on purpose (*Not monitored*, faded).
- **Violet:** can be downloaded now, for something you haven't added (*Downloadable*).

With the usual settings, nothing is orange unless something needs you. Statuses of the same
colour are told apart by their icons: a magnifier (looking for it) or an arrow
(downloading); a clock (not out yet) or a dash (not monitored). *Still to get* is an empty
circle, like an unticked box beside *Have it*'s tick.

An album of an artist in your library shows the album's own status (Have it, Looking for
it, Downloading, Not out yet), not the artist's; one of theirs you don't want shows none.

| Wider screens | Phones | Hover text |
|---|---|---|
| <img src="img/status/acquired.svg" alt="Have it" height="24"> | <img src="img/status/acquired-phone.svg" alt="Have it" height="24"> | Have it |
| <img src="img/status/inplex.svg" alt="In Plex" height="24"> | <img src="img/status/inplex-phone.svg" alt="In Plex" height="24"> | In Plex (In Jellyfin, In Emby: whichever you use) |
| <img src="img/status/missing.svg" alt="Looking for it" height="24"> | <img src="img/status/missing-phone.svg" alt="Looking for it" height="24"> | Looking for it |
| <img src="img/status/waiting.svg" alt="Still to get" height="24"> | <img src="img/status/waiting-phone.svg" alt="Still to get" height="24"> | Still to get |
| <img src="img/status/downloading.svg" alt="Downloading" height="24"> | <img src="img/status/downloading-phone.svg" alt="Downloading" height="24"> | Downloading |
| <img src="img/status/upcoming.svg" alt="Not out yet" height="24"> | <img src="img/status/upcoming-phone.svg" alt="Not out yet" height="24"> | Not out yet |
| <img src="img/status/unmonitored.svg" alt="Not monitored" height="24"> | <img src="img/status/unmonitored-phone.svg" alt="Not monitored" height="24"> | Not monitored |
| <img src="img/status/downloadable.svg" alt="Downloadable" height="24"> | <img src="img/status/downloadable-phone.svg" alt="Downloadable" height="24"> | Downloadable (not in your library yet: [below](#downloadable)) |

## The setting: Monitored

Every movie, episode, album and plugin item has a **Monitored** tick box.

- **Ticked:** you want it. Fetchbox searches for it once it's out and downloads it. Better
  copies of what you have (upgrades) follow **Look for upgrades** in Settings > Download
  rules > Everything: **Off** (the default: a downloaded file stays as it is), **Ask first**
  (found, then listed in the Queue for you to confirm) or **Automatically**.
- **Unticked:** leave it alone. Fetchbox doesn't search for it.

Monitored is a setting, not a status: the statuses below say where things stand.

## One movie, episode, album or item

| Status | What it means |
|---|---|
| **Not out yet** | Monitored, not released yet. Fetchbox waits for the day it counts as out, then searches. Title pages add the date: *Not out yet (2027-03-16)*. For a movie, that day follows **Start searching** (in cinemas, digital or disc), so a passed cinema date is still *Not out yet* when you wait for digital. When TMDB has no digital or disc date for it yet, the title page says *No digital or disc out yet*, with its cinema date where TMDB has one (*No digital or disc out yet · In cinemas Dec 15, 2028*): Fetchbox never shows a guessed date. Automatic search still starts 90 days after cinemas then (it says so beside **Start searching**), so a film nobody recorded dates for isn't left waiting forever. A film with no release date of any kind yet (just announced) says *No release date yet*, and isn't searched for by itself until TMDB has a date, unless its **Start searching** is *As soon as announced* (a film TMDB marks released, with no dates, counts as out). |
| **Looking for it** | Monitored and out, but no file yet. Fetchbox searches for it by itself: when it's added, then every few hours (**Search again for what's missing every**), and again at once after a failed download. |
| **In Plex** (Jellyfin, Emby) | Held (added while your media server had it), and your media server still has it: you can watch it there. Only with a media server connected; checked again as you browse, so one it no longer has turns *Still to get*. |
| **Still to get** | Out and monitored, no file, and Fetchbox searches for it only when you press **Search**: **Search automatically** is off, or it's locked, or it's held and your media server doesn't have it (or there's none), or TMDB (MusicBrainz, for an artist) no longer has the title: removed, or merged into another. Then its hover text says so (*Still to get · TMDB no longer has it*), and its page has no TMDB link; it's back to normal once TMDB has it again. Shown instead of *Looking for it*, so a status never says Fetchbox is looking when it isn't. |
| **Searching** | Fetchbox is looking through your indexers right now (the same magnifier as *Looking for it*). |
| **Grabbed** | A release was picked and sent to the download client. |
| **Downloading** | That release is downloading. |
| **Importing** | Downloaded; being renamed and moved into your library folder. |
| **Have it** | The file is in your library folder. |
| **Not monitored** | Unticked, and no file: you've left it out. Fetchbox won't search for it. |

A file that's there is **Have it** whether it's ticked or not: unticking something you
have doesn't make it "Not monitored", it only stops upgrades.

## A whole title

Library posters, Add's search results and Trending sum a title up in one word:

| Status | What it means |
|---|---|
| **Have it** | Everything monitored that's out is downloaded (or, with nothing ticked, files are there). |
| **Looking for it** | Something monitored and out isn't downloaded, and Fetchbox is searching for it by itself. A show, artist or plugin title with some of it downloaded says **Looking for episodes**, **Looking for albums** or **Looking for items**. |
| **In Plex** (Jellyfin, Emby) | What's missing of it was held, and your media server has it (see above). |
| **Still to get** | Something monitored and out isn't downloaded, and Fetchbox searches for it only when asked (see above). With some of it downloaded: **Some episodes still to get** (albums, items). |
| **Downloading** | Some of it is being searched for, grabbed, downloaded or imported. |
| **Not out yet** | Monitored, and nothing of it is out yet: a movie before its start-searching day or with no release date yet, a show before its first episode airs (or announced with no episodes listed yet), an album with no release date yet. |
| **Not monitored** | Nothing ticked, and no files. |

On a show's page the header counts what's downloaded out of all its episodes: *3 of 19
episodes*. A show's or artist's page also counts what's out and not here, in the statuses'
words and colours: *Looking for 6*, *2 still to get*, *4 in Plex*. The Library's **status
filter** has an option for each of these (*Still to get* and *In Plex* when something is).

## Before you add something

These describe copies you already have elsewhere; they aren't statuses.

| Label | Where | What it means |
|---|---|---|
| **In Plex** (or Jellyfin, Emby) | Add's search results, Trending, Explore, related titles, the Add dialog (and, for something held, everywhere: above) | Your media server already has it, even one an older Plex agent matched by its IMDb or TVDB id (Fetchbox looks up its TMDB id; the first time takes a moment). The Add dialog leaves *Search for it right away* unticked, and Explore's rows for you leave it out. |
| **In library folder** | The Add dialog | Its folder is already in your library folder with video files in it (checked when the media server doesn't have it). |
| **Held** | The title's page | Added while your media server or library folder already had it: Fetchbox doesn't search for it, on its own or from new releases in your indexers' feeds, until you press **Search**. Its status is *In Plex* while your media server has it, else *Still to get*. New episodes of a show still come as they air. |
| **Already in Fetchbox** | Importing a library, watchlists | The title is already added to Fetchbox. Says nothing about its files. |

## Downloadable

A small violet arrow in a poster's top right corner <img src="img/status/downloadable-phone.svg" alt="Downloadable" height="20">
means that title can actually be downloaded right now. It's the status icon's corner: a
title you have shows its status there instead, never both. On search results, Trending's
list and friends' Explore page, where a status sits beside the title's name, the arrow sits
there too. Being out isn't enough: a film can
be out on digital with no good copies anywhere yet. Violet, because no status uses it (the
green of *Have it* would look like you already have it).

It's shown when a release of the title:

- is in your **default quality** for its type (Settings > Quality & rules): for movies and
  TV, any copy your default list takes in its resolution (a *1080p* list's HDTV, Blu-ray
  and WEB copies alike; *Any*: 1080p); for music, the top of its list (FLAC, say);
- passes your **Download rules** (*Never* words, *Must include*; cam and screener copies are
  never on a list);
- has at least your **Fewest seeders** (Quality & rules > Everything > Searching). A Usenet
  release has no seeders to count: it counts as it is, if you have a Usenet client.

The resolution isn't written on it: it's always your default. Hovering over it (or a long
press) says the rest: *Downloadable · 120 seeders · seen 2 hours ago*, the episode for a
show, the album for an artist.

| What | Marked when |
|---|---|
| A movie | a copy of it is downloadable, and it's out: on digital or disc by a date TMDB has (or in cinemas, if that's when you start searching). A film still in cinemas isn't marked, whatever's about: a "1080p WEB-DL" then is a fake or a recording. With no digital or disc date known (and without a TMDB key, none are), no mark |
| A show | its **newest episode** is (or a season pack with it) |
| An album | it is |
| An artist | an album of theirs from the last year is ("is the new one out?") |

**Where:** Explore's rows and banner, Add's search results, Trending, the related row on a
title's page, and friends' Explore page. Not on what you already have (in your library, or
on your media server).

**How Fetchbox knows:** from your indexers' newest releases, which it already reads every
hour for Trending (a release counts for 2 days after it was last seen there). And when an
admin's screen shows a poster of something not in the library (on the screen, or just below
it, about to be scrolled to), or they open its card or Add dialog, that title is checked
right then; a genre's or mood's page has its titles checked as it opens. The mark comes as
soon as one indexer has a release that counts (the others aren't waited for), and a slow
indexer is given 10 seconds. Each title is checked once in 3 hours, four at a time, and at
most 40 new ones a minute, so browsing never floods your indexers. Friends see the marks
but never start a search.

**No mark**, for an admin, on a poster that's been on the screen a moment means it isn't
downloadable right now (in your default quality, with enough seeders). Right after a page
opens, a poster may not have been checked yet: the arrow appears once it has. One that
couldn't be checked (indexers down, or many checked in the last minute) is tried again the
next time it's on your screen. For friends, who don't start searches, no mark only means
"not known to be".

## Requests (friends and family)

A request has its own short life, then its title uses the words above
([how requests work](requests.md)):

| Status | What it means |
|---|---|
| **Waiting for you** / **Waiting for approval** | Asked for; an admin hasn't decided yet. |
| **Approved** | Added: its title then says where it is (Not out yet, Looking for it, Downloading, Have it). |
| **Declined** | Not added; the requester sees the reason, if one was given. |
| **Cancelled** | The requester took it back while it was waiting. |
| **Leaving soon** | Its time is up within 3 days (they can ask to keep it). |
| **Removed** | Its time was up (or it was removed early): files to the recycle folder. |

## Downloads (the Queue)

The Queue is about downloads, not titles: **Queued**, **Downloading**, **Paused**,
**Seeding** (downloaded and sharing), **Failed** and **Removed**.
