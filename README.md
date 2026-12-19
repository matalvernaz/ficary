# Ficary

Ficary downloads stories from fanfiction and fiction sites and turns
them into books you can keep — EPUB, HTML, plain text, or a chaptered
M4B audiobook. It can also read stories aloud itself, keep a whole
library of downloads up to date, and watch your favourite stories and
authors for new chapters.

It is built for screen-reader users first. The desktop app uses each
platform's native controls, so NVDA, JAWS, VoiceOver, and Orca read it
the same way they read any other app, and everything works from the
keyboard.

**Contents:**
[Sites](#what-you-can-download-from) ·
[Installing](#installing) ·
[Getting started](#getting-started) ·
[Searching](#searching-for-stories) ·
[Reading in the app](#reading-in-the-app) ·
[Your library](#your-library) ·
[Audiobooks](#audiobooks) ·
[Watching for new chapters](#watching-for-new-chapters) ·
[Command line](#using-the-command-line) ·
[Good to know](#good-to-know) ·
[Accessibility](#accessibility) ·
[For developers](#for-developers)

## What you can download from

**Fanfiction and original fiction:**
FanFiction.net · Archive of Our Own · FicWad · Royal Road ·
MediaMiner · Wattpad · Webnovel

**Erotica archives and story forums:**
Literotica · Adult-FanFiction.org · StoriesOnline · Nifty ·
SexStories · MCStories · Lushstories · Fictionmania · TGStorytime ·
Chyoa (interactive) · Dark Wanderer · GreatFeet · ReadOnlyMind ·
Giantess World · The Mousepad · Chastity Mansion · TicklingForum ·
BDSM Library

Paste a story link from any of these and Ficary works out the rest —
you never have to tell it which site a link belongs to. Most sites
can also be searched from inside the app; see
[Searching for stories](#searching-for-stories). (FicWad, MediaMiner,
and Webnovel are download-by-link only — no search.)

StoriesOnline shows only the start of a story unless you are signed
in. A free StoriesOnline account is enough: paste the Cookie header
from a browser signed in to it into Preferences → Downloads,
StoriesOnline cookie (or use `--storiesonline-cookie`), and Ficary gets
whole stories. Without one it saves the free part and says so.

One caveat: BDSM Library's own story database has been broken at the
source since July 2026 — the site serves blank pages for every story.
Ficary reports this clearly instead of saving an empty file, and will
simply start working again if the site recovers.

## Installing

### Windows (recommended)

Download `ficary-portable.zip` from the
[Releases page](https://github.com/matalvernaz/ficary/releases) and
unzip it anywhere you like. That's the whole install — the folder
contains everything Ficary needs, including its own Python and audio
tools. Run `ficary.exe` to start. When a new version comes out, the
app offers to update itself.

### macOS (Apple Silicon)

Download `ficary-macos-arm64.zip` from the Releases page and
double-click it to unpack `ficary.app`. Drag it to Applications, then
open it. The app isn't signed with an Apple developer certificate, so
the first launch needs right-click → Open (or **System Settings →
Privacy & Security → Open Anyway**). After that it opens normally.

For the command line, the binary lives inside the bundle:
`ficary.app/Contents/MacOS/ficary --help`.

### Linux (x86_64)

Download `ficary-linux-x86_64.tar.gz` from the Releases page, extract
it, and run `./ficary/ficary`. Any recent desktop distribution
(Ubuntu 22.04+, Fedora 38+, Debian 12+) already has the system
libraries it needs.

### For Python users (pip)

```bash
pip install "ficary[all] @ git+https://github.com/matalvernaz/ficary"
```

`[all]` installs every feature except the optional Cloudflare solver.
If you'd rather install only what you need, the pieces are:

- `epub` — EPUB export
- `audio` — audiobook creation (also needs `ffmpeg` on your PATH)
- `gui` — the desktop app
- `clipboard` — clipboard-watch mode
- `playback` — in-app read-aloud voices and soundscapes
- `announce` — has your screen reader say when a download finishes
- `cf-solve` — a browser-based fallback for the most stubborn
  Cloudflare-protected sites. It's a ~400 MB download (it includes a
  headless Chromium via `playwright install chromium`), which is why
  `all` leaves it out.

### On a server (Docker)

Every release is also published as a container image that serves a
small web page: paste a story link and get an EPUB, HTML or TXT file
back, or start an audiobook and download it when it's done. A text file
is made in the background too, with the page saying how far it has got,
and the browser saves it as soon as it's ready, so a long story is not
cut off by a proxy's time limit. It runs on 64-bit x86 and ARM.

```bash
docker run -d -p 8000:8000 -v ficary-data:/data ghcr.io/matalvernaz/ficary
```

Then open `http://localhost:8000`. The `/data` volume keeps the
download cache and the speaker-attribution models (BookNLP's large
model is about 1 GB) when the container is replaced. A folder mounted
there must be writable by user id 1000. The page has no sign-in of its
own, so put it behind one before exposing it to the internet.

BookNLP's large model can need several gigabytes on a long chapter. On
a server without that to spare, add
`-e FICARY_WEB_BOOKNLP_SIZES=small` to offer only the small one.

With `-e FICARY_VOICE_SERVER=http://...` the page also offers every
voice that speech server has (see **Voices** below). The page lets you
pick the engine and the narrator's voice, hear a sample, and choose
whether characters get voices from the narrator's engine, from every
engine, or none, the narrator reading the whole book.

Audiobooks are made one at a time, and a second one waits its turn; the
page says how many are ahead of it. On a server with memory for more,
`-e FICARY_WEB_MAX_AUDIO_JOBS=2` runs two at once. Text files have a
queue of their own, one at a time, so they never wait behind an
audiobook. A finished audiobook or file stays downloadable for a day
and is then removed from the server;
`-e FICARY_WEB_KEEP_AUDIOBOOKS_HOURS=72` keeps it for three. The page
remembers the audiobook it asked for, so it can be closed and opened
again later to collect it.

The server keeps its working files (audiobooks waiting to be downloaded
and a render's scratch files) in a folder named `ficary-web-work` under
`/tmp` in the container, and empties that folder each time it starts.
`-e FICARY_WEB_WORK_DIR=/some/folder` puts it somewhere with more room.

### Optional features

The desktop downloads come with every feature already included except
the Cloudflare solver. If you ever need a missing piece, open
**Edit → Optional Features...** in the app and install it from
there — no command line required. Features installed this way live
inside Ficary's own folder, so deleting the folder still deletes
everything.

## Getting started

Start Ficary — double-click the app, or run `ficary` with no
arguments. The main window has three tabs: **Library**, the list of
everything you've downloaded, where it opens; **Search**; and
**Watchlist**. Ctrl+Tab goes from one to the next, and each tab puts
the cursor back where it last was. To download a story:

1. Open **File → Add Story...** (Ctrl+D).
2. Paste a story link into the URL box.
3. Pick an output format — EPUB, HTML, plain text, or audiobook.
4. Press **Download**.

The first time Ficary opens it asks where your library folder should
live; press Cancel to decide later, and your first download asks
instead. After that, downloads are sorted into fandom
subfolders automatically (see [Your library](#your-library)), and the
new story appears in the library list behind the Add Story window.

A quick tour of the menus:

- **File** — open the Add Story window (Ctrl+D), update a single
  downloaded file with new chapters (Ctrl+Shift+F), re-download one
  from scratch (Ctrl+Shift+R), or add every story behind a listing
  page — an author profile, AO3 series, tag listing, FFN community or
  Wattpad reading list (Ctrl+Shift+L). **Stop downloads** (Ctrl+.)
  stops everything in progress: the story being downloaded stops at
  the end of its current chapter, or of the chapter the AI is checking
  for author's notes, downloads still waiting their turn are dropped,
  and an audiobook stops after the piece it is speaking. A search
  that is running stops too. A story stopped part-way is not saved.
  Chapters already fetched, and the AI's answers so far, are kept, so
  trying again carries on from there. The Add Story window's **Stop**
  button does the same.
- **Edit** — Preferences (Ctrl+,) and Optional Features.
- **Search** — find stories without leaving the app, on the Search
  tab; see the next section.
- **Library** — the list of everything you've downloaded is the main
  window's Library tab, and Go to Story List (Ctrl+L) puts the cursor
  on it. Find in Stories (Ctrl+F on the Library tab) looks for words in
  the text of every story, lists the stories that have them, most
  matches first, and opens the one you choose in the reader at its
  first match, where F3 goes on to the next.
  Import Existing Folder reads stories already in your library folder
  into the list, including ones Ficary didn't download; Rescan Library
  Folders reads the folders again and takes off the list any story
  whose file has gone. Download New Chapters (Ctrl+Shift+N) fetches the
  stories already known to have them, and Check All Stories for Updates
  (Ctrl+U) checks everything in one keystroke; Check for Updates with
  Options does it with Force recheck or Fresh copies, and Stop Library
  Update stops one without stopping your other downloads. Reorganize
  Library, Review Ambiguous Files and Manage Abandoned Stories
  (Ctrl+Shift+A) are here too, and Library Settings sets the library
  folder and how files are named (the Library tab of Preferences). One
  of these runs at a time, and each reports in the status pane and the
  status bar.
- **Reader** — read a downloaded story inside the app (Ctrl+R) on
  the Reader tab, and build ambient soundscapes for it. The open
  story's commands are here too: chapters, bookmarks, text size, the
  app voice, its soundscape and the sleep timer, and Close story
  (Ctrl+F4).
- **Watchlist** — follow stories, authors, or searches and get told
  when something new appears, on the Watchlist tab (Ctrl+W). Run All
  Watches Now (Ctrl+Shift+W) checks them all from any tab.
- **View** — Next Tab and Previous Tab (Ctrl+Page Down and Ctrl+Page
  Up, which work anywhere in the window, the status pane included),
  and the status pane's log level and log file.
- **Help** — this manual (F1) and Check for App Updates
  (Ctrl+Shift+U), which shows everything that changed since your
  version.

## Searching for stories

The **Search** menu shows the main window's Search tab on a site. The
tab searches one site at a time; its **Search in** box, or the same
keys pressed anywhere in the window, choose which:

- **FFN** (Ctrl+1) — the full FanFiction.net filter set: genre,
  rating, language, word count, status, world, up to four characters,
  pairing, and exclusions, plus category and community browsing.
- **AO3** (Ctrl+2) — Archive of Our Own search; when a result is part
  of a series with two or more parts, the parts collapse into one row
  so you can grab the whole series at once.
- **Royal Road** (Ctrl+3) — search by query, or browse the site's own
  lists: Rising Stars, Best Rated, Complete, Weekly Popular.
- **Wattpad** (Ctrl+4).
- **Erotic Story Search** (Ctrl+5) — one search across twenty sites
  at once; see below.

Results appear in a list you can arrow through; press Enter or the
Download button on a row to fetch it.

Each site keeps its own filters and results while another one is
showing, so you can go back and forth between sites without losing
anything, and its filters are remembered for next time. While a
search is running, its **Search** button says **Stop Search**: press
it to give up on a site that isn't answering. Stop downloads (Ctrl+.)
stops a search too, along with everything else. A search that
finishes while you're on another tab leaves the cursor where it is,
and the screen reader says what it found. A site's form that is too
tall for the window scrolls up and down.

### Browsing FanFiction.net

With FFN chosen on the Search tab, **Look for** selects Stories,
Communities, or Categories. Categories lists sections such as Books and
Anime / Manga. Open a section to see its complete fandom directory,
including smaller fandoms outside the site's mobile top 200. Filter
fandom names with the Query box and sort by name or story count. Enter
or **Open Selected** opens a fandom's stories. **Communities for
Fandom** opens its communities instead.

Choose Communities to search community names and descriptions, or leave
Query empty to browse categories and fandoms leading to their communities.
General communities are available from that category list as well.
Community directories sort by followers, story count, creation date, or
staff count. Keyword searches use FFN's relevance or creation-date order.
The community fandom directory sorts by name or community count.

Open a community to browse its stories. Sort by the date a story was
added to the community, last update, publication date, reviews, favorites,
or follows. The rating, genre, word count, completion, and time filters
apply; controls FFN does not support on community pages are disabled.
A query within a community filters story titles and summaries as pages
are fetched, so a narrow query may take longer. A community URL can also
be pasted directly into the Community URL field in Stories mode.

Story and community sorting happens on FFN before pages are fetched.
**Load More** keeps the same scope and ordering. **Back** restores the
previous results, filters, selected row, and checked stories without
fetching them again. Directory rows open when activated; story rows
retain the usual download action.

### The Erotic Story Search

One window searches every erotica site in parallel — the eighteen
dedicated archives and forums, plus AO3 (explicit works only) and
Wattpad's mature section — and brings the results together in a
single list. You can:

- **Search by words, tags, or both.** The Tags box browses by
  category on the sites that support it (for example
  `bdsm, hypnosis`).
- **Scope to one site** with the site dropdown when you already know
  where you want to look.
- **Browse with no query at all.** Pick a site, press Search, and you
  get that site's natural listing — its newest or most popular
  stories. Works for every site except Adult-FanFiction.org, which
  has no site-wide listing (fill in a fandom there).
- **Sort by newest.** The "Sort by" dropdown switches from
  grouped-by-site order to newest-first, using the "Updated" date
  shown on each row.
- **Load More** keeps walking each site's results as far as they go.

Rows show the story's site, title, author, summary, word count, and
last-update date wherever the site publishes them.

## Reading in the app

Ficary doesn't just fetch stories — it can read them. Open a
downloaded story with Enter on it in the story list, or with
**Reader → Open reader** (Ctrl+R). It opens on the Reader tab, after
the Watchlist, with the cursor where you left off. The tab is there
while a story is open: Ctrl+Tab moves between it and the other tabs,
and **Reader → Close story** (Ctrl+F4) puts the story away and takes
you back to the tab you opened it from. One story is open at a time;
opening another puts the first away, its place saved.

The reader's commands are on the Reader menu. `[`, `]`, Ctrl+F, F3
and Shift+F3 (Find), Ctrl+. (Stop reading), Ctrl+Shift+A (the story's
soundscape) and Ctrl+F4 work on the Reader tab; on the other tabs `[`
and `]` type themselves, Ctrl+. stops downloads, Ctrl+Shift+A is
Manage Abandoned Stories, and on the Library tab Ctrl+F is Find in
Stories. Play/Pause (Ctrl+P) and the sleep timer work
from any tab, so the app voice can read on while you look through your
library.

- **Read with your own screen reader.** The whole story sits in one
  plain read-only view, so say-all reads from one chapter straight
  into the next, and line/word/character navigation, Ctrl+Home and
  Ctrl+End, and select all and copy work exactly as they do in any
  standard text field, over the whole story. `]` and `[` go to the
  next and previous chapter, and Ctrl+T to the chapter list, on the
  chapter you're in. Jump to, adjustable font, and light / dark /
  high-contrast themes.
- **Find.** Ctrl+F searches the whole story from where you are, with
  Match case, Match whole word and regular expressions, as Paperback
  does, and Up or Down and Wrap around, as Notepad does. F3 and
  Shift+F3 find the next and previous match, and Find All lists every
  paragraph with a match to go to.
- **Your place is saved.** Reading position and bookmarks are stored
  per story and restored when you come back.
- **Or let the app read aloud.** Switch the reading mode to App voice
  and Ficary reads with Edge or Piper voices, highlighting the text
  as it goes and flowing into the next chapter automatically.
- **Soundscapes.** Give a story an ambient audio bed — rain, tavern,
  engine hum — built in the Soundscape editor (Reader menu). The bed
  fades in while you read, ducks under the narration, and fades out
  when you leave.
- **Sleep timer.** Stop reading after 5 to 120 minutes; a shortcut
  tells you how long is left.

App-voice reading and soundscapes need the `playback` feature —
already included in the desktop downloads, or one click away in
**Edit → Optional Features...**. On Linux they also need the system's
OpenAL library (`sudo apt install libopenal1` on Debian or Ubuntu).
Running `ficary --check-reader-audio` says whether sound can play on
your computer, and what is missing if it cannot. Without the feature,
reading with your own screen reader and audiobook export work exactly
the same.

## Your library

Point Ficary at a folder of downloaded stories and it becomes a
library: every story is indexed with its title, author, fandom, and
source, and a set of tools builds on top of that. Set your library
folder in **Library → Library Settings**, then read it in once with
**Library → Import Existing Folder** (or run
`ficary --scan-library ~/Fanfic`). That also picks up stories Ficary
didn't download.

### Browsing

The main window lists every story in the library, with a live search
box above the list. Arrow through the list and the two boxes under it
follow: Summary holds the selected story's summary, and Details its
title, author, fandom, word and chapter counts, format, file path, and
source link. Enter opens a story in the reader, Shift+Enter opens it
in the program your computer uses for that kind of file, and Alt+Enter
has your screen reader say its summary without leaving the list. Alt+U
goes to the Summary box and Alt+D to Details. While a library update runs,
each story shows its new chapters and date as soon as it is saved.

Everything else that can be done to a story is in the story's own
menu: right-click the story, press Shift+F10 or the Applications key
on it, or use the **Story Actions** button under the list. From the
menu you can check the story for updates or download a fresh copy of
it, re-export it to another format, open its folder or its page on the
site, open its file in the program your computer uses for that kind of
file (Open in Default Program: a web browser for HTML, your EPUB
reader for an EPUB), copy its path or its link, mark it adult or
abandoned, or delete it. The Delete key on a story asks the same
question as Delete in the menu.

**Author's Favourites** in a story's menu lists the stories its author
liked, as the site keeps them: their Favorite Stories on
FanFiction.net, their public bookmarks on AO3, their Favorites on Royal
Road, and on Wattpad, which has no favourites, their reading lists (you
choose which list when there's more than one). Tick the ones you want
and download them as from an author's page.

**Library → Rescan Library Folders** reads the folders again and takes
off the list any story whose file is no longer there.

### Automatic sorting

With a library folder set, new downloads file themselves into fandom
subfolders. Ficary understands each site's own category labels —
FanFiction.net's `Books > Harry Potter` style, AO3's crossover
listings (multi-fandom stories go to the misc folder), and plain
fandom names. Royal Road counts as original fiction, so its downloads
land in an `Original Works/` folder rather than being mixed in with
fandoms.

### A separate adult library

Adult-site downloads can go to a completely separate folder — a
different drive, an unsynced or encrypted location, wherever. Set
"Adult library folder" in Library → Library Settings. The story list
keeps adult titles hidden until you tick "Show adult", and Scan
Library covers both folders in one pass. Until it is ticked, an
update also leaves out of the status pane what went wrong for adult
stories: it says how many there were, and the log file has the lines.

### Keeping stories up to date

- **When Ficary opens** it quietly asks each site how many chapters
  your unfinished stories now have and says in the status pane how many
  have new chapters. How often a story is asked goes by how recently it
  last updated: daily if in the last month, weekly if in the last six
  months, monthly if longer ago. Nothing is downloaded until you choose
  Library → Download New Chapters (Ctrl+Shift+N), which fetches exactly
  those without asking the sites again. The check takes turns with
  your own downloads, stops if you press Stop downloads or Ctrl+U, and
  can be switched off in Preferences → General.
- **Check everything at once:** Library → Check All Stories for
  Updates (Ctrl+U) in the app asks the sites about every story and
  downloads what's new, or
  `ficary -U ~/Fanfic --recursive` on the command line. Stories that
  haven't changed cost one quick check each; finished stories are
  skipped by default.
- **Update one file:** File → Update File (Ctrl+Shift+F), or
  `ficary -u "Path/To/Story.epub"`.
- **Every story has a status.** The Details box under the story list
  says Complete, Abandoned or In progress.
- **Dead WIPs stop costing time.** An unfinished story that hasn't
  updated on its site for two years goes on the abandoned list on its
  own (change how long, or turn it off, in Library → Library Settings),
  and update checks skip it. Library → Check Abandoned Stories for
  Updates asks about them when you want, as far back as you choose
  (stories that last updated within 3, 5 or 10 years, or all of them),
  and takes the ones with new chapters off the list. Mark Abandoned on
  a story's Story Actions puts one there by hand. Library → Manage
  Abandoned Stories (Ctrl+Shift+A) lists them for reviewing and
  reviving; a story revived by hand stays off the list. The same works
  from the command line (`--list-abandoned`, `--revive-abandoned`, and
  `--scan-library DIR --abandoned-after-days DAYS`).
- **Large libraries** have extra speed levers — see
  [Using the command line](#using-the-command-line).

### Finding things

- **Narrow the story list down** with the three dropdowns under its
  search box: Story status (complete, in progress or abandoned),
  Updated (in the last week, month, 3 or 6 months, or year) and Length
  (in words). Each starts on Any. Library → Library Settings can have
  the list remember its sort and filters between sessions, and Show
  adult on a setting of its own, and has a button that puts the list
  back as it first comes.
- **Search your library's details** — title, author, fandom, or
  link: `ficary --library-find "time travel"`.
- **Search the text of every story in your library:** Library →
  Find in Stories (Ctrl+F on the Library tab), or
  `ficary --library-search "orphanage scene"`. It finds exactly what
  the reader's Find would find in each story, and takes the same
  options: `--match-case`, `--whole-word` and `--regex`. Each story
  with a match is listed with how many it has and up to three of the
  paragraphs they're in, the stories with the most matches first. The
  first search reads every story into a search index, which takes a
  while in a big library (11 to 16 minutes for 838 stories on a small
  ARM computer); after that, each search reads only the stories that
  are new or have changed.
  `ficary --populate-search ~/Fanfic` reads a library in again from
  scratch. A search is found as typed, or as a regular expression
  with `--regex`; wildcards (`dragon*`) and AND / OR / NOT aren't
  special any more.
- **Search one story file:** `ficary --find-in story.epub "the
  dragon"` lists every paragraph with a match, as the reader's Find
  All does.
- **Find duplicate copies of the same story from different sites**
  (the same fic on FanFiction.net and AO3, say):
  `ficary --find-mirrors ~/Fanfic`. It only flags a pair when at
  least two signals agree — matching title, matching author,
  overlapping first chapter — so common titles don't cause false
  alarms. It reports; it never deletes anything.
- **Spot silent edits.** Authors sometimes fix typos or rewrite
  scenes without adding a chapter. `ficary --populate-hashes ~/Fanfic`
  once, then `ficary --scan-edits ~/Fanfic` any time for a report of
  chapters whose text changed under you.

### Housekeeping

Every file Ficary saves is written whole or not at all: it goes to a
hidden temporary file beside the real one and replaces it only once
complete, so a crash or a power cut leaves the old file or the new
one, never half of one. On Linux and Mac, new books and audiobooks get
the same permissions as any other new file on the computer, so a media
server such as Audiobookshelf or Jellyfin running under another
account can read them; a book that is updated keeps the permissions
its file already had. Settings, cookies and API keys are only ever
readable by your own account.

`ficary --doctor` checks the library index, the watchlist, and the
download cache for problems and explains what it finds. Add `--heal`
to apply the safe fixes. Anything that would delete data is a
separate, explicit opt-in (`--heal-drop-missing`,
`--heal-prune-stale`, `--heal-drop-watches`, or `--heal-all`), and
every destructive heal saves a snapshot first —
`ficary --doctor-restore-last` undoes the most recent one in a single
command.

Upgrading from a 1.x install? Version 2.0 changed where
FanFiction.net and Royal Road downloads are filed.
`ficary --reorganize ~/Fanfic` prints the moves it would make;
add `--apply` to do them.

## Audiobooks

Pick the audiobook format (or `-f audio` on the command line) and
Ficary reads each chapter with text-to-speech voices and assembles a
proper M4B audiobook — chapter markers, embedded cover art, resumable
in any audiobook player. A finished audiobook can upload straight to
an Audiobookshelf server (Preferences → Audiobookshelf, or
`--send-to-abs`).

The desktop downloads include everything audiobooks need. A pip
install needs `ffmpeg` and `ffprobe` on the PATH.

Each finished chapter's audio is kept in Ficary's cache folder, so a
render that failed part-way carries on from where it stopped, and
making a book again after new chapters arrive only voices the new
ones. Chapter audio that no render has used for 30 days is deleted at
the end of the next render. Set the environment variable
`FICARY_CHAPTER_AUDIO_KEEP_DAYS` to another number of days, or to
`forever` to keep it all.

### Voices

Three voice providers are built in, and you can use any of them:

- **edge** — Microsoft's Edge neural voices. Online, free, no
  account or key, with broad coverage of English accents (US, UK,
  Australian, Canadian, Indian, Irish, NZ) plus every major language.
  This is the default.
- **piper** — fully offline voices that run on your own machine.
  Install the Piper engine with one click in the audio toolbar (or
  `--install-piper`); each voice downloads the first time it speaks.
  Covers UK, Scottish, Irish, Welsh, Australian, and Indian English
  plus French, Spanish, German, Italian, Russian, Japanese, Polish,
  Portuguese, Dutch, and Swedish.
- **server** — every voice a speech server on your network offers.
  Set `FICARY_VOICE_SERVER` to its address (for example
  `http://voices:8000`). Ficary speaks OpenAI's speech API to it, so a
  server built for OpenAI's clients works, and lists its voices from
  `GET /v1/audio/voices`. A voice listed with a `locale`, a `gender`
  and a `group` (its engine) can be given to characters of the right
  gender and language; one without a gender only to characters whose
  gender isn't known. A server that can speak faster than OpenAI's
  limit of 4 times normal says so with `max_speed` in that list.

Voice names carry their provider as a prefix —
`edge:en-US-AvaNeural`, `piper:en_GB-alan-medium`,
`server:eloquence-en-us-reed`. Each story
remembers its voice casting in a small file next to the audiobook
(`.ficary-voices-<id>.json`), which you can edit by hand; your
choices survive re-renders.

### Giving characters their own voices

Ficary can work out who's speaking each line of dialogue and give
each character a distinct voice. Four ways to do it, from lightest to
smartest — pick with `--attribution` or in the GUI's audio toolbar:

- **builtin** — pattern-based dialogue detection. No extra
  downloads. The default.
- **fastcoref** — a small neural model (~90 MB) that resolves more
  "he said / she said" correctly.
- **booknlp** — a heavyweight literary NLP model (~150 MB small,
  ~1 GB big).
- **AI** (`--attribution llm`) — sends each chapter to an AI
  language model, which reads the scene and decides who's talking. Point it at a local
  Ollama (free, offline) or a remote provider — OpenAI, Anthropic, or
  anything OpenAI-compatible such as Groq, OpenRouter, or vLLM. In
  published evaluations, well-prompted AI models beat BookNLP's best
  model at this. Set the provider, model, and key under "AI settings..."
  in the audio toolbar (or `--llm-provider`, `--llm-model`,
  `--llm-api-key`, `--llm-endpoint`). With a Claude plan and no API
  key, see "AI on a Claude plan" below.

With AI speaker detection on, Ficary goes further than naming speakers.
It reads the story and builds, per character: an emotion cue for each
quote (whispers whisper, shouts shout), a profile (gender, age,
accent, tone) used to cast a fitting voice, an accent map so a
Scottish character gets a Scottish voice instead of pot luck, and a
pronunciation guide for made-up names and fandom terms. It also
suggests a narrator voice to match the story's tone. Each of these
lives in a small editable file next to the audiobook, your hand edits
are never overwritten, and results are cached — re-rendering a story
or adding one new chapter doesn't re-spend AI requests on the rest.

### Skipping author's notes

`--strip-notes` removes recognisable author's notes from any export
format. Add `--llm-strip-notes` to also catch the disguised ones —
outros, beta thanks, review shout-outs — using the same AI settings
as above, one request per chapter, cached per story. In the Add Story
window this is "Use AI to catch missed A/N".

### AI on a Claude plan

If you have a Claude plan (Pro, Max, Ultra, Team or Enterprise), the AI
features can run on it instead of on an API key. Choose **Claude Code**
as the provider in "AI settings..." (or `--llm-provider claude-code`).
Ficary then runs the Claude Code program installed on your computer
for each request, signed in as you are, and never sees the sign-in
itself.

Install Claude Code and sign in first: see
<https://code.claude.com/docs/en/setup>, then run `claude` once in a
terminal. "Test connection" in AI settings then checks it end to end
by asking the model one short question. Model names are Claude Code's
own: `sonnet`, `haiku`, `opus`. Ficary starts with `sonnet`; `haiku`
answers sooner and uses less of the plan. Requests count against the
plan's usage limits, not against any API credit.

Requests are made on the plan or not at all. An API key or another
address in the environment is not passed on to Claude Code, which
would otherwise use it in place of the plan. Before the first chapter
goes to it, Ficary asks it one short question with no story in it;
Claude Code's answer says how the request was signed in, and if that
was with a key or through another service, no story is sent. Every
answer after that is checked the same way. On Windows only
`claude.exe` itself is run: with an npm install, the program npm
keeps beside its batch file is used.

This is for the desktop app and the command line. The web version does
not offer it: a plan sign-in is for its owner's own use, and the web
page can be used by other people.

## Watching for new chapters

The watchlist follows things so you don't have to check:

- **a story** — tell me when it updates;
- **an author** — tell me when they post anything new;
- **a saved search** — tell me when a new story matches.

When something changes you get a notification — Pushover, Discord, or
email, set up in Preferences — or Ficary can just download the update
straight into your library (`--watchlist-auto-download`, or the
matching checkbox in the app).

Manage watches in the app on the main window's Watchlist tab
(**Watchlist → Manage Watchlist**, Ctrl+W), or from the command line:

```bash
ficary --watchlist-add https://www.fanfiction.net/u/1234/Name
ficary --watchlist-add-search ao3 "time travel" --watchlist-label "TT watch"
ficary --watchlist-add https://... --watchlist-auto-download
ficary --watchlist-run          # check everything once — cron friendly
```

## Using the command line

Everything the app does works from a terminal too. The most common
jobs:

```bash
# Download one story — paste any supported site's link, or a bare
# FanFiction.net story id.
ficary https://www.fanfiction.net/s/12345
ficary 12345
ficary https://www.literotica.com/s/example-story

# A whole list: one link per line, sites can be mixed freely.
ficary -b urls.txt

# Choose the output format.
ficary -f html  https://archiveofourown.org/works/1234
ficary -f audio https://www.royalroad.com/fiction/26727

# HTML with the classic flat title page instead of the modern one.
ficary --html-style classic https://...

# FanFiction.net, but fast: fetch the whole story in one request from
# FicHub's shared cache instead of ~6 seconds per chapter. First-time
# downloads only; automatically falls back to a normal download.
ficary --fichub https://www.fanfiction.net/s/12345

# Stories that need you logged in — AO3 restricted works, Webnovel
# chapters your account owns. Paste your browser's "Cookie:" header;
# the FICARY_AO3_COOKIE / FICARY_WEBNOVEL_COOKIE environment
# variables work too.
ficary --ao3-cookie "$COOKIE" https://archiveofourown.org/works/1234
ficary --webnovel-cookie "$COOKIE" https://www.webnovel.com/book/...
ficary --storiesonline-cookie "$COOKIE" https://storiesonline.net/s/12345

# Everything an author has written.
ficary -a https://www.fanfiction.net/u/1234/Name
ficary -a https://archiveofourown.org/users/Name/works
ficary -a https://storiesonline.net/a/AuthorName

# List pages — an author profile, an AO3 tag or series, an FFN
# community, a Wattpad reading list. Print every story link the page
# contains, or download them all.
ficary --extract https://archiveofourown.org/tags/Time%20Travel/works
ficary --bulk https://archiveofourown.org/tags/Time%20Travel/works --max-results 50

# An AO3 series merged into a single book.
ficary --merge-series https://archiveofourown.org/series/1234

# Search.
ficary -s "time travel" --site ffn --sort favorites
ficary -s "dungeon" --site royalroad --rr-tags progression,magic
ficary --rr-list "rising stars"          # browse a Royal Road list
ficary -s "werewolf" --site literotica

# The erotica search, same as the app's: all twenty sites at once,
# or scoped to one. Tags browse by category; no query needed.
ficary -s "cruise ship" --site erotica
ficary --site erotica --tags bdsm,hypnosis --sort date
ficary --site erotica --erotica-site readonlymind --sort date

# Update an existing file with new chapters.
ficary -u "Path/To/Story.epub"

# Update a whole library folder.
ficary -U ~/Fanfic --recursive

# Only some chapters.
ficary --chapters 1-5,10,50- https://...

# Email an EPUB to your Kindle when it's done.
ficary --send-to-kindle you@kindle.com https://...

# Send a finished audiobook to Audiobookshelf.
ficary --abs-list-libraries      # find your library and folder ids
ficary -f audio --send-to-abs https://...
```

`ficary --help` lists everything.

### Speed levers for big libraries

Three flags keep `-U` / `--update-library` fast when your library has
thousands of stories:

- `--recheck-interval 3600` — don't re-check a story checked within
  the last hour (any number of seconds works). Makes a second update
  run minutes after the first nearly instant.
- `--skip-stale-complete 365` — skip stories that are finished *and*
  untouched for that many days. Gentler than skipping all finished
  stories: a fic completed yesterday still gets checked in case of an
  epilogue.
- Abandoned stories are skipped automatically until you revive them
  (`--revive-abandoned URL`, or with no URL to revive everything).

`--force-recheck` overrides the first two when you want a full pass.
Abandoned stays abandoned until revived — a forced pass doesn't
un-abandon anything.

## Good to know

Things Ficary handles for you, so you know what's normal:

- **It paces itself.** Downloads start fast and back off automatically
  when a site pushes back, then speed up again. FanFiction.net is the
  exception — it bans fast crawlers, so Ficary holds a steady
  6 seconds per chapter there. For a long FFN fic, `--fichub` skips
  the wait entirely on first download.
- **Some sites download several chapters at once** (Royal Road,
  FicWad, MediaMiner) when they tolerate it.
- **Interrupted downloads resume.** Every fetched chapter is kept in
  a local cache, so a dropped connection or closed laptop doesn't
  start you over, and update checks only fetch what actually changed.
- **Cloudflare-protected sites usually just work** — Ficary presents
  itself like a normal browser. For the rare site that still blocks
  it, the optional `cf-solve` feature opens an invisible real browser
  once, passes the site's check, and remembers the result for a day.
- **Deleted story?** Add `--use-wayback` and Ficary tries the
  Internet Archive's most recent snapshot before giving up.
- **Series are understood.** AO3 series show as one row in search and
  can merge into one book. A multi-part Literotica story downloads as
  one book with real chapters — and Literotica's "Page 2 / Page 3"
  splits inside a single part are joined back together rather than
  pretending to be chapters.
- **Royal Road "stubs" are labelled honestly.** When an author has
  removed most chapters for a paid edition, the status says so
  (`Complete (Stubbed)` and similar) instead of a bare `Stub`.
- **One window at a time.** Starting Ficary while it's already open
  brings the open window back to the front instead of opening a
  second copy, which would fight the first over its settings and
  library. A second install with its own folder still opens on its
  own.

## Accessibility

Ficary is built and tested with screen-reader users as a first-class
audience:

- **Windows** — tested with NVDA. Lists that can be multi-selected
  (search results, pickers, watchlist entries) repeat their checked
  state in the row's text, so the state is always spoken reliably.
- **The reader** is a native read-only text view — say-all and
  line/word/character navigation behave exactly as in any standard
  text field, with no custom widget in the way.
- **macOS** — native Cocoa controls; VoiceOver reads Ficary with the
  same commands as Safari or Mail.
- **Linux** — native GTK controls; Orca reads it through the standard
  accessibility bus, active by default on GNOME and KDE.
- **Finished downloads are announced.** When a download, a batch, a
  library update or an audiobook finishes, your screen reader says so
  wherever you are working, after whatever it is saying and without
  cutting in. It works with NVDA, JAWS, VoiceOver and Orca 49 or
  later, not yet with Narrator, and never uses the computer's own
  voice. Switch it off in Preferences → General.
  `ficary --check-announcements` tests it.
- **The command line** prints plain text, one line per event — no
  animated progress bars, no cursor tricks. Works in any terminal a
  screen reader can read.

## Translations

Ficary can show its windows in another language, chosen in
Preferences → General. No language comes with it yet, and so far the
menus, the Add Story window and Preferences are ready to translate. A
translation is one file made in a text editor, and Ficary checks it
for you: [TRANSLATING.md](TRANSLATING.md) says how.

## For developers

```bash
git clone https://github.com/matalvernaz/ficary
cd ficary
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all,dev]"
pytest
```

Tests run offline against saved page fixtures — no network needed.

## Changelog

See [CHANGELOG.md](CHANGELOG.md). In the app: **Help → Check for App
Updates** shows every change since the version you're running.
