# Requests from friends and family

Friends and family can ask for movies, shows and music. You approve, Fetchbox downloads,
and they get it one of two ways (or both):

- **Watch it** in your media server (Plex, Jellyfin or Emby), as they already do.
- **Save it** to their own computer or phone (**Can save files**), and play it there. No
  media server needed, on either side.

Everyone who requests has at least one of these. With no media server connected, people
you invite save files (connect one under **Settings → Media servers** to let them watch
instead; [Jellyfin](https://jellyfin.org) is free).

- [For you (the owner)](#for-you-the-owner)
- [For them (friends and family)](#for-them-friends-and-family)
- [Saving files to your device](#saving-files-to-your-device)
- [How long things are kept](#how-long-things-are-kept)
- [Questions](#questions)

## For you (the owner)

### Letting someone in

**They use your Plex** (the easy way):

1. Share Plex with them: in Plex, **Manage Library Access** → **Grant Library Access** →
   their Plex username or email.
2. In Fetchbox, **Settings → Users → Add from Plex** → **Add** beside their name.

They sign in with Plex. That's it.

> Want to skip step 2? Switch on **Anyone I share Plex with can sign in** (Settings →
> Users). Then everyone you share Plex with can sign in by themselves.

**Anyone else: Settings → Users → Invite someone.** Their name, then **Their Plex account**
(or Jellyfin, Emby; not asked when no media server is connected):

- **Not on Plex yet: invite them** (the default): add their email. Plex emails them an
  invite to your Plex; they make a free Plex account if they need one, accept it, then open
  their Fetchbox link and press **Sign in with Plex**. Signing in with Plex on the sign-in
  page works too: their Plex email matches.
- **Not on Jellyfin (or Emby) yet**: they open their link and choose a username and
  password. Fetchbox makes their Jellyfin account with the same login.
- **Someone already on your server** (a managed Plex Home user, like a child's profile, or
  someone you shared with): pick them from the list. They open the link and choose a
  password.
- **None: they save files instead**: no account on your server. They open the link, choose
  a password, and save what they ask for to their device.

**Can save files** is on for everyone you invite (switch it off in the invite, or later in
their row). It lets them save copies of what's in your library to their own device, to
keep. See [Saving files to your device](#saving-files-to-your-device).

Only the libraries Fetchbox downloads into are shared. Then send them the message Fetchbox
writes: **Copy message**, **Share…**, or **Send by email** (when email is set up under
Settings → Notifications). The link works once, for 7 days.

> **Watching away from home on Plex:** Plex only plays for them outside your home network
> with your Plex Pass, or their own Remote Watch Pass. Fetchbox says so when you invite
> someone and your Plex account has no Plex Pass. Jellyfin and Emby have no such rule.

Someone with neither an account on your server nor Can save files (from before, or after
you switch servers) shows **Can't request** in Settings → Users. Open their row and pick
them under **Their Plex account**, or switch on **Can save files**.

### Approving requests

The **Requests** tab (it appears once someone can request) shows what's waiting for you
first. For each request: **Approve**, **Approve with changes…** (another quality, other
episodes, how long to keep it) or **Decline…** (they see your reason).

To skip approving for someone, open their row in Settings → Users and set **When they
request something** to **Approve it automatically**.

### Each person's settings

Click someone in **Settings → Users** to open their row:

| Group | What's there |
|---|---|
| **Plex** (or your server) | **Their Plex account**: who they are on your server. Needed to request; it also lets "keep until watched" follow what they watch, and makes their Plex watchlist their requests. "In Plex" counts only the libraries they can see. **Check now** reads their watchlist straight away. **Show titles** lists what's on it and what became of each title. |
| **Requests** | Ask me first or approve automatically; what they can request (movies, TV, music); whether they can keep things for good; **Can save files** (copies to their own device). |
| **Account** | Allowed to sign in; a new link (a forgotten password); sign out everywhere; make admin; delete. |

### What they can't see

Requesters only see **Discover** and **My requests** (and their notifications). They never
see your library, downloads, folders, settings, or other people's requests. Admins always
sign in with their password.

### Reaching Fetchbox from outside your home

Invite links and "Sign in with Plex" only work where people can open Fetchbox. If friends
are away from your home network, set **Settings → Remote access → Public address** to the
address they use (your own domain behind a reverse proxy, or a Tailscale name). Fetchbox
warns you when a link would only work at home.

## For them (friends and family)

### Signing in

- **Plex is shared with you:** go to the Fetchbox address and press **Sign in with Plex**.
  If you got a Plex invite, accept it first.
- **You got an invite link:** open it, choose a password, and sign in with that username
  and password from then on.

### Asking for something

1. On **Discover**, search, or pick from **Trending**. For music: a song, an album, or an
   artist. A song or an album asks for just that.
2. Press it, check the dialog (when it's out, which episodes, how long to keep it), and press
   **Request**.

**Using Plex?** Anything you add to your **Plex watchlist** is asked for too, unless your
Plex already has it.

### Hearing back

The **bell** tells you when a request is approved, declined, ready (to watch, or to save),
or leaving soon. **My requests** shows each one: waiting, on its way, in the library (or
**Ready to save**). Watch it in Plex (or Jellyfin, Emby) as usual, or press **Save**.

## Saving files to your device

With **Can save files** (the owner turns it on for you; it's on for people invited since
0.21.78):

- **Save** is on each ready request in **My requests**, and on anything already in the
  library on **Discover** (it says **Ready to save**). It lists what there is: each version
  of a movie (1080p, 2160p) with its size, each episode of a show, an album as one zip, and
  subtitle files beside a video.
- Press **Save** on one: your browser downloads it. A dropped download picks up where it
  left off. It's saved once all of it has arrived; **Saved** shows the date.
- Files play in [VLC](https://www.videolan.org/vlc/) or a similar player (iPhones save to
  the Files app; .mkv files need an app like VLC or Infuse).
- A Save link is only yours, and works for a day: press **Save** again for a new one. Two
  saves at a time.

**For the owner:**

- Files come from your home internet connection: a 2160p movie can be 20–60 GB, so it's
  slow for them, and your upload is busy meanwhile.
- They reach Fetchbox at its **Public address** (see above). Through a **Cloudflare tunnel
  or proxy**, big files are against Cloudflare's terms and may stop partway; a port forward
  or Tailscale is fine.
- You're giving them copies to keep, not a stream. Turn **Can save files** off for someone
  and their links stop working at once.
- **Activity** shows "Sam saved Dune (2021) 2160p.mkv"; **Settings → Users** shows who's
  saving right now. Nothing is removed while someone is saving it.

## How long things are kept

When you request something you choose how long it stays:

| Choice | It's removed… |
|---|---|
| **Until I've watched it** | a week after you finish it (or after 90 days if you never do). Only when the owner has linked you to your media-server account; never for music. |
| **Until I've saved it** | 2 days after you've saved all of it (time to save it again), or after 90 days if you never do. Only with Can save files. With both, watching or saving, whichever comes first. |
| **For 30 / 90 days** | that long after it's ready (a song or an album: just its files; the artist and anything else of theirs stay). |
| **Keep it for good** | never (only if the owner allows it for you). |

Three days before, you're told it's **leaving soon**, and you can **ask to keep it**. The
owner can keep anything for good, extend it, or remove it now. Nothing is removed while
someone else's request still keeps it, if the owner had it before, or if someone watched it
in the last few days. Removed files go to the library's recycle folder first (emptied after
the days set in Settings).

## Questions

**"This Plex account isn't invited to Fetchbox."** The owner hasn't added you yet (Add
from Plex), or hasn't switched on "Anyone I share Plex with can sign in". Ask them.

**"This Plex account can't see the Plex server."** Plex isn't shared with that account yet,
or the invite wasn't accepted.

**A watchlist title didn't become a request.** Your Plex already has it (nothing to
download), or Plex doesn't say which movie or show it is. The owner can see why under
**Settings → Users → your row → Show titles**.

**Someone's watchlist isn't read** (for a friend linked by the owner, without their own
Plex sign-in): their Plex **Privacy → Watchlist** must be **Friends**. Signing in with Plex
reads it even when private.
