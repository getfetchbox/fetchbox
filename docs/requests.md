# Requests from friends and family

Friends and family ask for movies, shows and music. You approve, Fetchbox downloads, and
they get it one of two ways, or both:

- **Watch** it on your Plex, Jellyfin or Emby.
- **Save** it to their computer or phone (**Can save files**). No media server needed.

- [Adding people](#adding-people)
- [Approving](#approving)
- [Each person's settings](#each-persons-settings)
- [For them: asking and getting it](#for-them-asking-and-getting-it)
- [Saving files](#saving-files)
- [How long things are kept](#how-long-things-are-kept)
- [Questions](#questions)

## Adding people

Everything is in **Settings → Users**.

**Already share Plex with them? Add from Plex.** Press **Add** beside their name. They sign
in with Plex. To let everyone you share Plex with sign in without adding them one by one,
switch on **Anyone I share Plex with can sign in** (under the list of people).

**Anyone else: Invite someone.** Type their name, then pick **Their Plex account** (or
Jellyfin, Emby):

| Pick | What happens |
|---|---|
| **Not on Plex yet: invite them** | Plex emails them an invite (their email is needed). They accept it, open their Fetchbox link and press **Sign in with Plex**. |
| **Not on Jellyfin / Emby yet** | They open their link and choose a username and password. Fetchbox makes their server account with the same login. |
| **Someone on your server** | They open their link and choose a password. |
| **None: they save files instead** | No server account. They open their link, choose a password, and save what they ask for. |

With no media server connected, there's no account to pick: everyone you invite saves
files.

**Can save files** is on by default. Switch it off in the form if they should only watch.

Press **Create invite**, then send the message Fetchbox writes (**Copy message**, **Share…**
or **Send by email**). The link works once, for 7 days.

Good to know:

- Only the libraries Fetchbox downloads into are shared on Plex.
- Plex plays away from home only with your Plex Pass (or their own Remote Watch Pass).
  Jellyfin and Emby have no such rule.
- Friends outside your home need a **Public address** (**Settings → Remote access**): your
  own domain or a Tailscale name. Fetchbox warns you when a link would only work at home.
- **Can't request** beside someone means they have no server account and can't save files.
  Open their row and pick their account, or switch on **Can save files**.

## Approving

The **Requests** tab lists what's waiting. For each: **Approve**, **Approve with changes…**
(another quality, other episodes, how long to keep it) or **Decline…** (they see your
reason).

To skip this for someone, set **When they request something** to **Approve it
automatically** in their row.

You can change how long anything is kept, or remove it, at any time.

## Each person's settings

Click someone in **Settings → Users**:

- **Plex** (or your server): their account there. Optional when they save files. Linked,
  they can keep things until they've watched them, and their Plex watchlist becomes
  requests (**Check now**, **Show titles**).
- **Requests**: ask me first or approve automatically; movies, TV, music; whether they can
  keep things for good; **Can save files**.
- **Notify them**: by email or ntfy, besides the bell in Fetchbox.
- **Account**: allowed to sign in, new password link, sign out everywhere, make admin,
  delete.

Requesters only see **Discover** and **My requests**: never your library, downloads,
settings, or other people's requests.

## For them: asking and getting it

1. Sign in: **Sign in with Plex**, or the username and password from your invite.
2. On **Discover**, find a movie, show, song, album or artist and press **Request**.
   Anything on your Plex watchlist is requested too.
3. The **bell** and **My requests** tell you when it's approved, declined, ready, or
   leaving soon.
4. When it's ready: watch it on Plex (or Jellyfin, Emby), or press **Save**.

## Saving files

- **Save** is on each ready request in **My requests**, and on anything in the library on
  **Discover** (**Ready to save**). Pick a version (1080p, 2160p), an episode, an album
  (one zip) or subtitles.
- Your browser downloads it. A dropped movie or episode picks up where it left off; an
  album starts again.
- Play it in [VLC](https://www.videolan.org/vlc/) or similar (iPhone: the Files app, and an
  app like VLC or Infuse for .mkv).
- Each Save link is yours alone and lasts a day. Two saves at a time.

**For the owner:**

- Files come from your home internet. A 2160p movie can be 20–60 GB.
- Big files through a **Cloudflare** tunnel or proxy break Cloudflare's terms and may stop
  partway. A port forward or Tailscale is fine.
- Saved copies are theirs to keep. Switching **Can save files** off stops their links at
  once.
- **Activity** shows who saved what; **Settings → Users** shows who's saving now. Nothing is
  removed while someone is saving it.

## How long things are kept

Chosen when requesting:

| Choice | Removed… |
|---|---|
| **Until I've watched it** | a week after they finish it (90 days if they never do). Needs a linked server account; not for music. |
| **Until I've saved it** | 2 days after they've saved all of it (90 days if they never do). Needs Can save files. |
| **For 30 / 90 days** | that long after it's ready. |
| **Keep it for good** | never. Only if you allow it for them. |

Three days before, they're told it's **leaving soon** and can **ask to keep it**. Nothing
is removed while another request keeps it, if you had it before, or if someone watched it
recently. Removed files go to the library's recycle folder first.

## Questions

**"This Plex account isn't invited to Fetchbox."** Add them (**Add from Plex**), or switch
on **Anyone I share Plex with can sign in**.

**"This Plex account can't see the Plex server."** Plex isn't shared with that account yet,
or they haven't accepted the invite.

**A watchlist title didn't become a request.** Plex already has it, or Plex doesn't say
which title it is. See their row → **Show titles**.

**Someone's watchlist isn't read.** If they never signed in with Plex themselves, their Plex
**Privacy → Watchlist** must be **Friends**.
