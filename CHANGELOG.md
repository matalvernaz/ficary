# Changelog

## 2.28.2 — 2026-12-29

**Author's notes split into several pieces are taken out**

* Some authors close a chapter with several small notes, each under a line
  of its own: answers to reviewers, a list of their other stories, a
  cheerful goodbye and their name. Only the last piece was looked at, and
  when it had none of the usual phrases in it the whole lot stayed in the
  book. The end of a chapter is now read piece by piece, upwards, until the
  story starts. A joke scene (an omake) among the notes is kept.
* How an author signs off is learned from the whole book, so a goodbye
  that no other author uses is known for what it is.
* "Remove Author's Notes with AI" on a saved book does this too, so notes
  the AI passes over are still taken out. Audiobooks leave them out as well.
* When it isn't clear whether a line among the notes is the author's or the
  story's, it is left in. That is meant to keep a last short scene set
  between two notes, a picture, or a line of story under a note. It also
  means some notes stay: a list of spells, say, a count of votes, or a last
  remark about a character.
* A short note about the chapter above its first scene is taken out, and a
  song or a scene under it stays. This is not done in a story told as "I" or
  "you", which may well open on "This chapter begins with the day I left".
* In a story told any other way, a last scene that runs straight into a note,
  with no line between them, is less likely to be thrown away with it. Nor
  does "the next chapter of their lives" pass for a note any more.

## 2.28.1 — 2026-12-21

**Removing author's notes shows how far it has got**

* When you remove author's notes from a book, it now says as it starts that
  the AI checks every chapter and can take a few minutes, and the status
  pane shows which chapter it is on while it runs. Before, the only sign of
  life was a line under the list that a screen reader doesn't read out, so a
  long book looked as though it had frozen on the AI connection test when it
  was really working away.

## 2.28.0 — 2026-12-21

**Remove author's notes from a book you already have**

* A story's menu in the library has a new "Remove Author's Notes with
  AI..." next to Re-export. It reads the book back off the disk, has the
  AI read every chapter and take the author's notes out, and writes the
  book again in its place. The story is not downloaded again, so it works
  the same whether or not its site still has it. It needs a provider and
  model set in AI settings; without one the item says so and does
  nothing. It asks first, since it sends every chapter to the AI and, on
  a paid provider, costs money.
* The original is copied to a .bak file beside it before the book is
  overwritten, so nothing is lost if the AI gets something wrong. A .bak
  already there from an earlier run is the real original and is left
  alone. Only EPUB and web-page (HTML) books can be done this way, not
  plain text.
* On the command line, --remove-notes takes one or more saved books and
  does the same to each, in place: --remove-notes "Ring Maker.epub". It
  uses the app's AI settings, or --llm-provider and --llm-model to
  override them, and --no-backup leaves out the .bak copy.

## 2.27.0 — 2026-12-19

**Updates check The Mousepad's stories again**

* The Mousepad's site began refusing Ficary (403 Forbidden) some time
  after 15 December. Cloudflare, which stands in front of the site,
  started answering Python's own web client with its browser check.
  Ficary now asks The Mousepad the way it asks the other sites, and the
  site answers. Checking for new chapters, downloading, browsing and
  searching The Mousepad all ask this way.
* When the site does refuse, the story's line says so in plain words,
  for one: "The Mousepad's site (Tapatalk) answered with Cloudflare's
  browser check, which Ficary can't pass. It may answer again later."
  The tries in between go to the log file and not the status pane.

**One story's error no longer stops a whole update**

* An error of a kind Ficary didn't expect from a site ended the whole
  library update with "Update failed": no summary, the rest of the
  folder never checked, and nothing in the log file. That is what the
  refusals from The Mousepad did. Any error from checking a story is
  now that story's alone: its line says what went wrong, the log file
  says where, and the update goes on to the next story.
* An update that does stop on an error leaves the whole error in the
  log file, as well as its line in the status pane.

**While Show adult is unticked, the status pane leaves out what went wrong for adult stories**

* An update named the adult stories it had trouble with whether Show
  adult was ticked or not. While it is unticked, what goes wrong for an
  adult story is now written to the log file and not shown: it could
  not be checked or updated, it is gone from its site, its book is
  missing or can't be read, or it can't be checked for updates at all.
* The status pane gets one line in their place, saying how many there
  were, for one: "8 adult stories can't be checked for updates. They
  are not listed here because Show adult is not ticked; the log file
  has them." With Save log to file off there is no file to send you to,
  and the line says to tick Show adult and run the update again.
* The counts in an update's closing line still include those stories.
* An adult story that is checked or updated without trouble is reported
  as before. Only what goes wrong is left out.
* What is said about a whole site, such as a Cloudflare challenge and
  the stories skipped for it, is left out too when every story of that
  site in the update is an adult one.
* The same goes for Check Abandoned Stories for Updates, and for the
  warnings a site's code logs while Ficary checks for new chapters on
  its own.
* An adult story here is one the story list hides: marked adult, from
  an adult site, or in the adult library folder and not marked
  otherwise. Show adult counts as it was when the update started.

**Filters for the story list, and settings to remember them**

* Three new dropdowns under the search box on the Library tab narrow
  the story list down. Story status: Complete, In progress or
  Abandoned. Updated: in the last week, month, 3 months, 6 months or
  year, by when the story last updated on its site. Length: under
  10,000 words, 10,000 to 50,000, 50,000 to 100,000, or 100,000 or
  more. Each starts on Any, so the list is as it always was until one
  is changed. Their keys are Alt+Y, Alt+P and Alt+G.
* The line under the list says which filters are on ("Showing 12 of
  400 stories, only complete, updated in the last month"). When no
  story matches, the Details box says what is narrowing the list, and
  how many adult stories ticking Show adult would bring in, if any.
* A story whose file gives no update date, or whose word count isn't
  known yet, is left out while that filter is on. Library > Rescan
  Library Folders reads both from the files.
* New on the Library tab of Preferences: "Remember the story list's
  sort and filters between sessions", and, separately, "Remember
  whether Show adult is ticked between sessions". Both are off unless
  turned on, so adult stories still start hidden. What's typed in the
  search box is never remembered.
* Also there: Reset Story List Sort and Filters. It puts the list back
  straight away: sorted by title, the search box empty, every filter on
  Any and adult stories hidden.
* New at the bottom of Preferences: Restore All Preferences to
  Defaults. It asks first, then puts every setting on every tab back to
  how Ficary comes, apart from the library folders, site cookies, and
  Audiobookshelf and notification details. Nothing is saved until OK,
  and Cancel keeps the settings as they were.

## 2.26.0 — 2026-12-18

**Stories that stop updating go on the abandoned list, and a new check asks about them**

* Stories that stopped updating years ago were often never marked
  abandoned, and kept being checked for new chapters. The marking went
  by when the story's file last changed, and anything that rewrites the
  file (a fresh copy, copying the library to another drive) set that
  clock back to zero. It now goes by when the story last updated on its
  site. A story whose file gives no such date isn't marked, and updates
  keep checking it.
* The marking now runs on its own: before each check for new chapters
  (at launch and while Ficary is open), before each library update, and
  when the library is rescanned. An unfinished story with no update on
  its site for longer than the Library setting goes on the abandoned
  list, update checks skip it from then on, and the status pane says
  which stories were marked. The setting is "Mark unfinished stories as
  abandoned after (days; 0 = off)", and it is two years unless you
  change it (it used to be off unless set).
* New: Library > Check Abandoned Stories for Updates, also a button in
  Manage Abandoned Stories. It asks how far back to go: stories that
  last updated within 3, 5 or 10 years, or all of them, with how many
  stories each choice is. Stories with new chapters have them
  downloaded and come off the abandoned list, and the status pane names
  them. Stop Library Update stops it.
* Manage Abandoned Stories shows when each story last updated on its
  site and when it was last checked.
* A story brought back by hand (Revive or Revive All in Manage
  Abandoned Stories, or --revive-abandoned) stays off the list: the
  automatic marking leaves it alone from then on. Mark Abandoned puts it
  back. A story the new check brought back can go on the list again
  after another long silence.
* Stories already on the abandoned list stay there. Making the setting
  longer later doesn't take stories off the list; Manage Abandoned
  Stories does.

**Every story in the library has a status: Complete, Abandoned or In progress**

* The Library tab's Details box now has a Status line in place of
  "Abandoned: yes/no". A finished story says Complete, whatever words
  its site used ("Completed", "complete"). A story says Abandoned when
  it is on the abandoned list, with when it last updated on its site,
  or when its own status says so (Royal Road's "Dropped" included).
  Everything else says In progress, including stories with no status
  at all, and a story with new chapters waiting to download.
* Unfinished FanFiction.net stories had no status: the site only says
  "Status: Complete" once a story is finished, so their files had no
  Status line. New downloads and updates now write "In-Progress", and
  FicHub's "ongoing" and "complete" become "In-Progress" and "Complete"
  as well, so a story's title page says the same however it was
  fetched. Files already saved aren't rewritten; the library shows them
  as in progress anyway.
* The command line's --abandoned-after-days goes by the story's own
  last-updated date too, and overrides the Library setting for that
  scan. --library-stats counts stories by the same three statuses.

**The Docker image runs on Python 3.15**

* The web version's Docker image is built on Python 3.15, in place of
  3.12.

## 2.25.2 — 2026-12-16

**BookNLP works with PyTorch 2.16**

* With PyTorch 2.16, BookNLP stopped working: every story fell back to
  the built-in speech attribution, with a warning in the status log
  that the backend failed on "a checkpoint that is not in the zipfile
  format". A BookNLP add-on installed, or installed again, since that
  PyTorch came out has it. One installed earlier kept working.
* The cause was a download BookNLP never needed. Before loading its
  own model it fetched Google's base model, which is saved in a format
  PyTorch 2.16 no longer reads, and then replaced every number in it
  with its own. Ficary now has BookNLP build that base model from its
  small settings file instead, so Google's file is never fetched or
  read. The finished model is the same, number for number, and so are
  BookNLP's results.
* BookNLP's first use downloads less because of it: about 140 MB less
  for the small model and about 710 MB less for the big one.
* The Docker image for 2.25.1 was never published. The check that runs
  BookNLP inside each new image failed on this, so the image stayed at
  2.25.0.

## 2.25.1 — 2026-12-16

**The AI note check through Claude Code no longer fills the status log**

* With the AI provider set to Claude Code, every request put a long
  line in the status log: where the Claude Code program is, its
  version, how long it took, how many tokens it used and how the
  request was signed in. That was one line or more for each chapter
  checked, and two more before the first. Those lines go to the log
  file only now, and so does the line about the sign-in that the Test
  button in AI settings wrote there.
* On the command line, which keeps no log file, the same lines are
  printed only with `--verbose`.
* A request that fails is still shown, and each story's closing line
  ("AI note check: 3 chapters checked, notes removed from 1.") is
  unchanged.

## 2.25.0 — 2026-12-11

**New chapters are found while Ficary is open, and said at once**

* When Ficary opens, it says straight away how many stories have new
  chapters, from its last check, and how long ago that check was:
  "3 stories in your library have new chapters. Library > Download New
  Chapters (Ctrl+Shift+N) gets them. Last checked 5 hours ago." This
  used to come only after Ficary had asked the sites again, which took
  two minutes on a big FanFiction.net library.
* While Ficary is open it keeps checking, about once an hour and a
  couple of minutes after the computer wakes from sleep. Each time it
  asks only about the stories that are due, and the screen reader says
  so when it finds new chapters. It used to check only as Ficary opened.
* Stories that updated in the last 30 days are checked every 6 hours,
  where they were checked once a day. The new setting beside "Check the
  library for new chapters while Ficary is open", on the General page of
  Preferences, changes that to anything from 2 hours to 24 hours.
* Stories quiet for over two years are checked every 60 days instead of
  every month. Each story is also checked a little earlier or later
  than the others in its group, so stories that were all checked
  together, by Check All Stories for Updates, no longer all come up for
  checking again on the same day.
* Stop ends the check in progress, and the next one comes at its usual
  time. Switching the check off in Preferences stops it altogether.
  Updates, imports, reorganizing and rescanning the library each stop
  the check in progress, and it starts again once they are done.
* The library folder and the separate adult library folder are checked
  at the same time, so stories on other sites are no longer held up
  behind FanFiction.net's.

**Find in the reader**

* The reader has Find, on the Reader menu, with Ctrl+F on the Reader
  tab. It looks through the whole story, not only the chapters showing,
  starting from where you are reading. Find Next closes the window,
  selects the match and says the paragraph it is in, and the place you
  are reading moves there. Find All lists every paragraph with a match,
  starting at the first one after where you are, and Go or Enter goes
  to the one chosen.
* F3 finds the next match and Shift+F3 the one before (Cmd+G and
  Cmd+Shift+G on a Mac). Up or Down under Direction says which way F3
  goes, and Shift+F3 goes the other way. With Wrap around on, a search
  that reaches either end of the story goes on from the other end and
  says "No more results. Wrapping search."; with it off, it stops and
  says "No more matches."
* Match case, Match whole word and Use regular expressions work as they
  do in Paperback. A regular expression Ficary can't use says what is
  wrong with it, and one that would take a very long time stops after 5
  seconds and says so. A search can be up to 20,000 characters long,
  and a regular expression up to 1,000. Find what remembers the last 10
  searches, and starts with the text selected when that is a short
  piece of one line.
* While the app voice is reading, Find starts from where it has got to,
  and stops it.

**Searching the text of the whole library**

* `ficary --library-search` finds exactly what the reader's Find finds
  in each story, and takes the same options: `--match-case`,
  `--whole-word` and `--regex`. Each story with a match is listed with
  how many it has and up to three of the paragraphs they are in, the
  stories with the most matches first.
* The search index keeps itself up to date. Each search first reads
  any story that is new or has changed since the last one, follows
  stories that were moved without reading them again, and drops
  stories that are gone. The first search reads every story, which
  took 11 to 16 minutes for a library of 838 stories on a small ARM
  computer. `--populate-search` reads a library in again from scratch.
* Wildcards (`dragon*`) and AND, OR and NOT are no longer special in a
  library search: it is found as typed, or as a regular expression with
  `--regex`. A search written the old way that finds nothing says so.
* `ficary --find-in FILE QUERY` lists every paragraph of one story file
  with a match, as the reader's Find All does.
* The old search index, library-search.db in Ficary's settings folder,
  is no longer used. A library search says where it is and how big it
  is while it is there; it can be deleted, with any
  library-search.db-wal and library-search.db-shm beside it, while no
  copy of Ficary is open.

**Find in stories, on the Library tab**

* Library > Find in Stories, Ctrl+F on the Library tab, looks for words
  in the text of every story in the library, with the reader's Find
  options: Match case, Match whole word and Use regular expressions.
  Each story with a match is listed with how many matches it has and
  the words around the first one, the stories with the most matches
  first.
* Enter or Open opens the story in the reader at its first match and
  says the paragraph it is in. The search carries over, so F3 goes on
  to the next match in that story. Closing the story goes back to the
  Library tab, and Ctrl+F there shows the same results again, on the
  story last opened.
* The first search reads every story into the search, which takes
  several minutes on a big library. The window can be closed while it
  does: the search carries on, the status bar says how far it has got,
  and when it ends a line in the status pane says how it went, which
  the screen reader says too. Stop ends a search, and the stories read
  so far stay read for the next one.
* After that the search keeps itself up to date: stories downloaded or
  updated go into it as they are saved, and each search first reads
  any story that is new or has changed.
* Adult stories are listed only while Show adult is ticked, and the
  window has the same tick. While it isn't, the window says how many
  adult stories also match.
* A story that has changed since the search opens at the first match it
  has now, or says it has none.
* Ctrl+F is Find in Stories on the Library tab and the reader's Find on
  the Reader tab. F3 and Shift+F3 are the reader's only while the
  Reader tab shows.

## 2.24.0 — 2026-12-07

**The reader opens stories saved by other programs, and text files**

* The reader opened only the books Ficary made. It now opens a story
  file from other programs too: web pages saved by other downloaders,
  such as FanFiction Downloader, FicLab and FicHub, AO3's own
  downloads, and pages from eFiction archives; EPUB books from other
  programs; and plain text files. It works out the chapters from the
  file itself, from its headings, an EPUB's table of contents, or the
  lines of a text file that start a chapter ("Chapter 3: The Inn",
  "Prologue"). A title page, table of contents or copyright page ahead
  of the first chapter is left out, as it is from Ficary's own books.
* Text stories in the library open in the reader with Enter or Open
  in Reader. Re-export is still offered only for EPUB and web page
  stories.
* Open reader (Ctrl+R) offers text files, and All files. A file the
  reader can't read, such as a PDF or a Word document, gets a message
  saying what kind of file it is. So does a file far bigger than any
  story, rather than running the computer out of memory, and an EPUB
  book locked with DRM or a password.
* An EPUB book missing one of its pages opens without it, and the
  status pane says which page is missing.
* A file with the names of its chapters but none of their text says
  so, and that Update with Fresh Copy downloads the story again.
* A chapter too long to show at once is shown in parts, such as
  "Chapter 3, part 1 of 2".

## 2.23.0 — 2026-12-06

**The reader is a tab of the main window**

* The reader was a window of its own, without the main window's menus or
  keys. It is now the Reader tab, after the Watchlist, there while a
  story is open, and its commands are on the main window's Reader menu.
  Opening a story goes to the tab with the cursor where you left off,
  Ctrl+F4 closes the story and goes back to the tab it was opened from,
  and opening another story puts the first away with its place saved.
  The window's title names the story while the tab shows, and the status
  bar starts with the chapter being read.
* `[` and `]` change chapter, Ctrl+. stops reading and Ctrl+Shift+A
  picks the story's soundscape on the Reader tab only. On the other
  tabs `[` and `]` type themselves, and Ctrl+. and Ctrl+Shift+A stop
  downloads and manage abandoned stories as before. Play/Pause
  (Ctrl+P) and the sleep timer work from any tab. Ctrl+W is the
  Watchlist everywhere, and Alt+F4 on the Reader tab closes Ficary, as
  it does from the other tabs.
* The reader's replies, such as "No bookmarks yet.", are written in
  the status pane and said, as the other tabs' are.
* Some of the reader's Alt letters moved, since the main window's menus
  and labels already had them: Previous is Alt+I, Stop is Alt+O and
  Story text is Alt+Y on the Reader tab, and on the Reader menu the
  story's soundscape is D and the Soundscape editor is E.

## 2.22.3 — 2026-12-05

**Starting Ficary again brings up the open window, the Search in box keeps the cursor, and a full log file can't flood the status pane**

* Starting Ficary while it was already open opened a second copy,
  and the two wrote over each other's settings and library index and
  fought over the log file. Starting it again now brings the open
  window to the front instead, restored if it was minimized; on
  Windows, whichever of its windows was in use comes back, the reader
  included. Two installs with their own settings folders still open
  side by side, and a command-line run is not affected.
* Arrowing through the Search tab's Search in box moved the cursor
  into the form of the site it showed, so the next arrow key went to
  that site's query box and the box never got past the second site.
  The cursor now stays in the box, on Windows and on Linux.
* With two copies of Ficary open, the log file could not be started
  afresh once it was full, since Windows won't rename a file another
  program has open. Every line after that was left out of the log and
  showed in the status pane as a traceback instead, and each try
  deleted one of the log's older copies. Lines now go on into the same
  file, a new one is tried again every minute, the older copies are
  moved along only once the new file can be started, and the status
  pane says once what happened and what to do. A log file that can't
  be written to at all, such as one on a network drive that has gone,
  is said once as well, instead of a traceback for every line.

## 2.22.2 — 2026-12-05

**Royal Road's lists and search get through, and its form is easier to browse**

* A Royal Road search or list often ended at "HTTP 403" in the Windows
  download. The search asked as one browser, Chrome 152, which Royal
  Road's Cloudflare check challenged about four times in ten whatever
  was asked for, and it made one try. It now asks as a browser the
  check lets through, and when it is challenged it tries again as
  another, up to five times with a short wait between. Tried against
  the site that day, 24 searches and lists out of 24 came back, while
  the old way was challenged 9 times in the same minutes. When no try
  gets through, the message says to search again in a minute or two.
  Every challenge is written to the status pane and the log file.
* Only that check is asked for again as every browser. When Royal
  Road says it is getting too many requests (HTTP 429), the search
  stops there and says how long the site asked it to wait. When it
  says so for a story's own page, asked for to fill in a stubbed
  story's status, the results that have come are kept and nothing
  more is asked for. Any other refusal, and no answer at all, gets
  one more try as another browser, and then the search says what the
  last answer was.
* The Royal Road form has a Browse box and a Genre box straight after
  the query box. Browse chooses between searching all stories and one
  of Royal Road's lists, such as Trending, Best Rated and Rising
  Stars, and Genre narrows either to one genre. A list takes a genre
  and nothing else, so while one is chosen the query box and the
  other filters are switched off, a line under the box says so, and a
  screen reader is told once. They used to be sent with a list all
  the same, where the site took no notice of them, and a title typed
  with a list chosen put the Browse box back to the search without a
  word.
* Enter searches from the Browse and Genre boxes, as it does from the
  query box.
* Every Alt letter on the Royal Road form is its own: Alt+B Browse,
  Alt+G Genre, Alt+T Status, Alt+Y Type, Alt+O Sort by, Alt+W Min
  words, Alt+X Max words, Alt+I Min rating, Alt+N Warnings, Alt+K
  Pick tags and Alt+C Pick warnings. Status, Type and Sort by shared
  Alt+T and every Pick button had Alt+K, which on Windows only moves
  between the controls that share a letter and presses none of them.
* The Genres picker is the Genre box, which holds one genre: a second
  can be typed among the tags, where the search counts it the same.
  The Min pages and Max pages boxes are gone. Royal Road counts
  length in pages either way, and Min words and Max words are sent
  to it as pages. What an earlier version saved in those boxes moves
  to the ones that replace them.
* The lists go by Royal Road's own names (Ongoing Fictions, Popular
  This Week, Newest Fictions) and there is a Writathon list. Royal
  Road has dropped its monthly list: a saved Browse box that was on
  it goes to the weekly one, and asking for it by name is refused
  with the weekly one named.
* Royal Road's genres, tags, warnings, statuses and sorts are the
  ones the site has now. Warnings are searched as tags, which is how
  the site takes them. A tag the site has dropped is refused, and the
  nearest one it still has is named when there is one.
* A list's results show each story's star rating, which read "?", and
  the Complete list's stories say Complete, where they said
  In-Progress. Load More on Trending or Rising Stars, which are one
  page each, no longer adds the same page a second time.
* Royal Road results come twenty at a time, the size of the site's
  page, so a search is one request where it was two.
* Royal Road's tag and warning pickers leave in the box what was
  typed there that they have no tick box for.
* On every site, a search with nothing to search for says what to
  fill in, in the Summary box and through the screen reader. It used
  to write "Error: Please enter a search query." to the status pane,
  and on the form itself nothing happened.
* On the command line, a Royal Road list asked for with filters it
  takes no notice of prints which ones, `--status in-progress`
  reaches Royal Road as ongoing, and the help for the `--rr-` options
  says what the site takes now.

**A new download goes in the folder its fandom's stories are already in**

* A new story is sorted into a folder named after its fandom as the
  site names it. In a library whose folders were named by hand, a
  fandom's stories can all be in a folder of another name: the
  stories FanFiction.net files under "A Song of Ice and Fire" in a
  folder called "Game of Thrones". The next download of that fandom
  found no folder of the site's name, asked to make one, and a
  second folder for the same fandom appeared beside the first. The
  library's index knows which folder each story is in, so the story
  now goes where the fandom's other stories are, a line in the status
  pane says so, and nothing is asked.
* A folder is taken as a fandom's when it holds two or more of its
  stories and they are at least one in four of the folder's stories,
  or when it holds one and the two names agree, as "Game of Thrones"
  and "Game of Thrones (TV)" do. That covers the longer names Archive
  of Our Own gives fandoms, "A Song of Ice and Fire - George R. R.
  Martin" for one. One stray story in another fandom's folder does
  not take later downloads there. Crossovers are not counted, and the
  misc, adult and original stories folders are never a fandom's.
* Only a story whose file is still where the library's index has it
  is counted, so a folder a fandom's stories were moved out of since
  the last scan does not get the next one. If a fandom that has a
  folder is asked about all the same, Library > Rescan Library
  Folders brings the index up to date.
* A folder named after the fandom is still used when there is one. A
  library that already has both keeps sorting into that one until its
  stories are moved to the other folder and it is deleted.
* When no folder can be said to be the fandom's, the story is sorted
  by the site's name as before, and the main window still asks before
  it makes that folder.

## 2.22.1 — 2026-12-04

**Claude Code finds its sign-in**

* The Claude Code AI provider said "Not logged in" in the Windows
  download however the person was signed in to Claude Code. Ficary
  points its home folder at its own folder, so that BookNLP keeps its
  files there, and Claude Code, started from Ficary, looked for its
  sign-in in Ficary's folder and found none. Claude Code is now given
  the person's own home folder, and finds itself in its installer's
  folder there too. A first start after updating from an earlier
  version gets it right as well.

**Stories that can't be updated stop being offered**

* A story whose update fails in a way that would happen again, while
  its book stays as it is, is left out of later updates. That is a
  paywall over every new chapter (webnovel.com, Wattpad's Paid
  Stories), or a series book an update can't add to: one saved by
  another program, or one that doesn't say which parts it has. Such a
  story was counted at every launch as having new chapters, and
  Download New Chapters failed on it every time. Now the launch line
  doesn't count it, Download New Chapters and Check All Stories for
  Updates don't try it, and the list at the end of an update names it
  with the reason. It is tried again once its book changes, downloaded
  again say, or by Check for Updates with Options with Force recheck
  on (`--force-recheck` on the command line). A site blocking or
  slowing requests, or any other failure that may pass, still leaves
  the story to be tried next time.

## 2.22.0 — 2026-12-04

**The reader shows a story as one text**

* The reader shows the whole story as one continuous text, the way
  Paperback shows a book, where it showed one chapter at a time. A
  screen reader's say-all reads from one chapter straight on into the
  next. The chapter list, Jump to, Previous and Next, and bookmarks
  move to a place in that text, and the chapter list, Jump to and the
  status bar follow along as the story is read, so NVDA's Insert+End
  says which chapter it is.
* `]` goes to the start of the next chapter and `[` back to the start
  of this one, or of the one before when already at its start, and
  each says the heading it landed on. They were Ctrl+Right and
  Ctrl+Left, which move by word again. Ctrl+Home and Ctrl+End still go
  to the start and end of the story, even a long one that is loaded a
  stretch at a time.
* Ctrl+T goes to the chapter list, on the chapter being read, as it
  goes to the table of contents in Paperback. Enter there goes to the
  chapter picked, and Tab goes back to the text where it was. Ctrl+T
  was the key for Cycle theme, which stays in the Reader menu.
* Ctrl+A then Ctrl+C copies the whole story, a long one included, and
  what it copied stays on the clipboard after Ficary closes.
* A long story loads a stretch at a time, as in Paperback, so it opens
  in about the same time however long it is, and more is added as the
  reading gets near the end of it without losing the place. Places
  saved and bookmarks made before this still land on the same words.
* A chapter that can't be read shows a line saying so, and the story
  reads on past it, where the reader used to stop with a message.
* The text box is called Story text, where it was Chapter text.

**Ficary can be translated**

* Ficary's windows can show in another language, chosen in
  Preferences → General → Language, where the first choice follows
  the language the computer is set to. A language is one standard
  gettext .po file in the languages folder of Ficary's settings
  folder, read as it is: no build step, and nothing needed beyond a
  text editor. No language comes with Ficary yet. So far the menus,
  the main window's title and tabs, the Add Story window and
  Preferences are ready to translate, and the rest follows a part at
  a time. A new language shows from the next start, and Ficary offers
  to restart, asking first about anything still running, as closing
  does.
* `ficary --make-translation CODE` makes the file to translate, or
  brings one up to date with a new version's strings, keeping every
  translation. `ficary --check-translation CODE` says what in a file
  needs fixing, a line each with its line in the file: strings that
  would show in English because their translation would break, Alt
  letters lost or doubled, and two labels on one screen given the
  same Alt letter, which it finds by opening the windows, hidden, in
  English and in the translation. TRANSLATING.md says how it all
  works.
* A string whose translation would break when shown, such as one with
  a `{field}` Ficary doesn't fill in, stays in English while the rest
  of the file is used, and the status pane says how many and how to
  see which.
* Preferences' Audiobookshelf tab says "Found 1 library." or "Found 2
  libraries." where it said "library(ies)".

**Summaries in the story list, and a list that keeps up with an update**

* The story list has a Summary box beside its Details box, holding the
  summary of the story under the cursor. Alt+Enter on a story has the
  screen reader say its summary without leaving the list, and Speak
  Summary in the story's menu does the same; Alt+U goes to the box.
  For a story indexed by an earlier version, the summary is read from
  its file once the cursor rests on it, and Rescan Library Folders
  records every story's.
* During a library update, a story's row, Summary and Details show its
  new chapters, word count and date as soon as it is saved. They used
  to change only when the whole update had ended, which with a slow
  site could be most of an hour. The list keeps its order until the
  update ends, so nothing moves under the cursor, and is sorted again
  then.
* Shift+Enter on a story opens it in the program your computer uses
  for that kind of file, as Open in Default Program in its menu does,
  which now shows the key.
* The Details box says how many chapters the story's file holds.
* Re-export keeps the story's summary. The new file had none.
* On Windows, a path or link copied with Copy Path or Copy Link in a
  story's menu was gone from the clipboard once Ficary closed. It
  stays there now.
* With a saved Webnovel sign-in, a library update asked Webnovel about
  every locked chapter of a book in turn, about 45 minutes for a book
  with 3,190 paid chapters, while the rest of the update looked
  finished and closing Ficary still said an update was running. It now
  stops asking after 10 locked chapters in a row; a chapter unlocked
  out of order past those is left as a locked notice like the rest.
  When webnovel.com shows a book as it does to someone signed out
  although a sign-in is saved, and none of its locked chapters can be
  read, the book's error says the saved sign-in may have run out and
  how to save it again.
* Closing Ficary while a library update runs names what the update is
  doing in the question, such as which story and chapter it is on.
* On Windows, saving a file that something else has open for a moment
  tries again for half a second before failing. Windows refuses to
  replace a file another program has open, and the story list reading
  the library index while an update saved it was enough, as is a virus
  scanner looking at a new file. Reading the library index is tried
  again the same way: Windows refuses a read for the moment a save puts
  the new file in place, and a refused read would show the library as
  empty until the list's next refresh.

**Alt letters**

* Where two controls on one screen shared an Alt letter, Alt and the
  letter only moved the cursor between them and pressed neither. In
  the menus, the Add Story window, Preferences and the reader, each
  now has its own. The control people most likely use kept its
  letter, and the other moved:
* In the File menu, Add from URL list is now Alt+L. Update File keeps
  Alt+U.
* In the Add Story window, Mark scene breaks clearly is now Alt+C
  (Browse keeps Alt+B), and the AI settings button for AI speaker
  detection is Alt+E (Save to keeps Alt+S). Strip author's notes keeps
  Alt+A, Send to Audiobookshelf is now Alt+K, and Attribution is
  Alt+N, so Filename template, which had N, is Alt+M.
* In Preferences, on the Downloads tab, Combine a series into one book
  is now Alt+M (Mark scene breaks clearly keeps Alt+B), Fast
  fanfiction.net download via FicHub is Alt+D (Default HTML layout
  keeps Alt+H), and AO3 cookie is Alt+A (OK keeps Alt+O). On the
  Audiobookshelf tab, Folder is now Alt+D, and on the Logging tab,
  Browse is Alt+B, both because OK keeps Alt+O.
* In the reader, Previous is now Alt+V (Play / Pause keeps Alt+P) and
  Stop is Alt+S (Story text keeps Alt+T). Reading mode is Alt+M, so
  Alt+R opens the Reader menu. On Windows, Alt+R went to Reading mode
  and left the menu shut, since a label's letter wins over a menu's.
* Preferences' tab names have no Alt letter. On Windows their letters
  did nothing: Alt+W went to Warn before closing on the General tab,
  not to the Watchlist tab. Ctrl+Tab moves between the tabs.

## 2.21.3 — 2026-12-04

**BookNLP and fastcoref work in the Windows download**

* Remind Me Later puts the update prompt off for a day, where it was
  three days, and a Ficary that stays open checks for a new version
  every hour. The check used to run only when Ficary started, so
  someone who pressed Remind Me Later and kept it open was never asked
  again. What the hourly check finds waits until Ficary's window comes
  to the front, so the prompt never opens in the middle of typing, and
  it waits too while a dialog is open or a download or search is
  running. While the prompt is put off, the hourly check asks nothing.
* BookNLP and fastcoref, the add-ons that work out who is speaking in
  an audiobook, run in the Windows download. Up to 2.21.2 neither ever
  did there, and the builtin parser stood in with only a line in the
  log to say so. Four things were in the way, each hidden behind the
  one before: torch, which both use, needs parts of Python's standard
  library that the program leaves out; fastcoref could not be
  installed on a computer without Python's build tools; it then had no
  English model for spaCy, whose own download of one ends the job it
  is part of; and the datasets library it reads text through failed
  when it tried to fingerprint the add-ons' own code. If the spaCy
  model's download fails, pressing Install again now tries it again,
  where it used to take a restart. Both add-ons were installed and run
  in a Windows build of this version.
* Updating from inside Ficary on Windows clears out what the old
  version had and the new one does not. An update writes the new
  files over the old ones, so a copy updated from 2.21.1 to 2.21.2
  kept about 60 MB that 2.21.2 no longer used. Each download now
  carries a list of the files it puts in the program's own folder,
  _internal, and a list of what every earlier release had there. The
  first start after an update, once it has checked that every new
  file arrived whole, deletes a file only when an earlier version's
  list names it and the new version's does not. Anything else stays,
  even inside _internal, and settings, the chapter cache, add-ons,
  voices and everything else beside ficary.exe are never touched. A
  copy updated from 2.21.1 to this version ends up with the same
  program files as a fresh download.
* The Linux and Mac downloads carry the same small ffmpeg as the
  Windows one, built by Ficary from FFmpeg's own source with only the
  parts it uses, and each release carries that source beside the
  downloads. The Linux download used to carry a full ffmpeg, almost
  all of it video, and goes from 377 MB to 243 MB. The Mac download
  used to fetch its ffmpeg from a small website at every release, a
  site that renamed its files with each new FFmpeg and refused the
  2.21.2 build outright. Now nothing is fetched, the Mac download goes
  from 108 MB to 60 MB, and all three downloads can do the same things
  with sound, covers and audiobook files.
* On Linux with glibc 2.38, the system's C library, ffmpeg could not
  start, so no audiobook could be made. The old ffmpeg asked for
  libmvec, a part of glibc, and the download carried a copy of it built
  for glibc 2.39, which ffmpeg loaded instead of the computer's own.
  The new ffmpeg asks only for the parts of glibc that every Linux has
  and the download never carries, and was tried on glibc 2.38 and
  2.41. Nothing else in the download asks for a glibc newer than 2.38.

## 2.21.2 — 2026-12-03

**The Windows download is a fifth of its old size**

* The Windows download is about 42 MB where 2.21.1's was 200 MB, and a
  fresh copy unpacks to 90 MB where it was 488 MB. Updating from inside
  Ficary fetches the same smaller file.
* Most of the old download was ffmpeg, the program Ficary hands its
  sound work to: a stock build of it, with video, network and hundreds
  of other parts Ficary never calls. The download now carries one built
  from ffmpeg's own source with only the parts Ficary uses. It reads
  sound from every kind of file ffmpeg can get sound out of by itself,
  video files included, reads JPEG, PNG, GIF and WebP covers, and
  writes MP3, M4B and WAV. Audiobooks, speech from a voice server and
  the reader's sounds come out as before. Its licence is beside it in
  the download, and its source, with the recipe that builds it, is
  beside the download on its release page, as ficary-ffmpeg-source.tar.
* The rest of the saving is parts of the window toolkit and of Python
  that the download carried and Ficary never used.
* A copy updated from an earlier version comes to about 155 MB, because
  an update replaces files and removes none: 65 MB of the parts no
  longer used stay behind, where they do no harm.
* A voice server's answer with a picture in it, as music files carry
  their covers, is kept as sound alone. The picture used to be copied
  into the speech, and the new ffmpeg, which has no way to write one,
  would have stopped there.
* Each Windows build now runs every one of those sound jobs through its
  own ffmpeg, and opens its window from the unpacked download, before
  it is released.
* The Linux and macOS downloads are as they were.

## 2.21.1 — 2026-12-01

**Stories saved by other programs keep their titles**

* A story saved by FicLab was listed under its first chapter's heading,
  such as "Chapter 1" or "1. The Ritual", with no author, updated date,
  status or rating. FicLab puts the story's cover picture inside the
  file, ahead of its details, and Ficary read only the start of the
  file, which the picture filled. The picture is skipped now. A
  Literotica series saved by FicLab, whose address is only in those
  details, was not in the story list at all, only among the files
  Review Ambiguous Files lists; it is now. FicLab gives some of those
  series an address with the series' name in it rather than its number,
  which updates can't read yet: they skip those with a note saying so,
  rather than fail at every check.
* FicLab's dates, written like "August 5th, 2022", are read, and its
  FanFiction.net ratings, written like "Fiction T", read as T, as
  Ficary's own downloads do.
* The FanFiction Downloader's "Last updated" date, written like
  03/26/2021, is read, so its stories show when they were updated. So
  are the dates in AO3's own downloads ("Updated", or "Completed" for a
  finished work) and in FLAG's, FicLab's forerunner.
* Stories already in the library keep the old details until the files
  are read again: use Library > Rescan Library Folders once after
  updating.

## 2.21.0 — 2026-12-01

**Search and Watchlist are tabs of the main window**

* The main window has three tabs: Library, the story list, where it
  opens; Search; and Watchlist. The search window and the watchlist
  window are gone. Ctrl+1 to Ctrl+5 show the Search tab on their site,
  Ctrl+W the Watchlist tab and Ctrl+L the story list, from anywhere in
  the window. Ctrl+Tab, or View > Next Tab and Previous Tab (Ctrl+Page
  Down and Ctrl+Page Up, which also work from the status pane), go
  round the tabs, and each tab puts the cursor back where it last was.
* Watchlist > Run All Watches Now (Ctrl+Shift+W) checks every watch from
  any tab. What it finds is written in the status pane, and said by the
  screen reader when Preferences has it say when a download finishes, as
  for a download. In the watchlist's own window it was Ctrl+R, which is
  Open reader in the main window. On the Watchlist tab, F5 reads the
  watchlist again and Delete removes the watch chosen in its list.
* A search that finishes while another tab is showing leaves the cursor
  where it is, and the screen reader says what it found, when
  Preferences has it say when a download finishes.
* A site's search form too tall for the window scrolls up and down, so
  its results list is never squeezed out of sight, as FFN's was on a
  1024 by 768 screen with text at 150% (the known limit in 2.20.38).
* Closing the Add Story window puts the cursor back where it was when
  the window opened, on whichever tab.
* No button or check box on the tabs uses a menu's Alt letter. On
  Windows the tab's letter wins, so Alt+E pressed Search instead of
  opening the Edit menu, and on the Watchlist tab Alt+R pressed Remove
  Selected. Search is now Alt+A and Download Selected Alt+D on every
  site, and AO3's Single-chapter only is Alt+N. On the Watchlist tab,
  Add Story URL is Alt+O, Add Search Alt+C, Remove Selected Alt+M and
  Run Selected Alt+U; Refresh has no letter, since F5 refreshes. The
  search forms' labels keep their letters, so Alt+R still goes to
  Rating, and F10 reaches the menu bar from there. On AO3 and Royal
  Road a box already uses A (Author, Max pages): Alt+A goes to it
  first, and to the Search button when pressed again.
* Known limit: on a 1024 by 768 screen with text at 150%, FFN's search
  form is wider than the screen, and its right-hand end is cut off; a
  screen reader still reaches all of it.

**Fewer boxes to close**

* A command that finds nothing to do, or can't be done just now, says
  why in the status pane and through the screen reader, whatever the
  setting for finished jobs, instead of in a box to close. That covers
  Check for App Updates finding nothing newer, Preview Voices finding
  nobody speaking, Review Ambiguous Files with nothing to review,
  Reorganize Library with nothing to move, and a library command
  waiting for another to finish, which before only wrote a status pane
  line that nobody heard.
* On the story list it also goes on the line under the list: a story
  that left the library, or a command it no longer offers, while its
  menu was open; Open in Reader on a plain text story; an update asked
  for while another job runs; a second Re-export or Rescan; a Rescan
  waiting for a library job; and a delete whose story changed while
  the question was up.
* On the Search tab, Show Parts for a series with no parts loaded says
  so in the summary box. On the Watchlist tab, running a paused watch,
  or removing one that had already gone, says why on the tab's status
  line. Review Ambiguous Files says it has no more files on its own
  status line once the last is promoted.
* The reader has a status bar for them, which NVDA+End reads again: No
  bookmarks yet, Play in Screen reader mode, and the sleep timer being
  set, asked about or running out. The soundscape editor, the TTS
  providers dialog and Abandoned Stories have a status line for
  theirs: what was saved, Piper installed or every voice already
  downloaded, and what Revive did. Add from URL List says Paste a URL
  first and Tick at least one on its own status line.
* Downloading all Piper voices says when it has finished and how many
  came. Nothing said so before; the buttons just came back on.
* Questions are still boxes, and so are failures that need something
  done about them.

**A story's author's favourites, and its file in your own program**

* A story's menu has Author's Favourites: the stories its author liked,
  as the site keeps them (Favorite Stories on FanFiction.net, public
  bookmarks on AO3, Favorites on Royal Road, and reading lists on
  Wattpad, which has no favourites), in the usual list to tick and
  download. The author's page comes from the story's file, or from its
  page on the site when the file doesn't link it.
* A story's menu has Open in Default Program, which hands the file to
  the computer to open in the program set for that kind of file: a web
  browser for HTML, an EPUB reader for an EPUB. On Windows, a kind of
  file with no program set gets Windows' own Open with question.
* Wattpad reading lists could not be listed at all: Wattpad stopped
  answering the address Ficary asked for a list's stories. Ficary asks
  the one it answers now, so Add from URL list works with a reading
  list again.
* Royal Road splits a profile's longer lists into pages, a dozen
  stories to a page, and only the first page was read. Every page is
  read now, for an author's stories as for their favourites.

**No Library window**

* The Library window (Ctrl+L) is gone, and nothing it did. Its settings
  (the library folder, the separate adult library folder, the path
  template, the miscellaneous folder name and when an unfinished story
  counts as abandoned) are on a new Library tab of Preferences, which
  Library > Library Settings opens. Its buttons are on the Library menu,
  with four new items there: Check for Updates with Options (Force
  recheck and Fresh copies, asked each time), Stop Library Update
  (stops an update and nothing else), Reorganize Library and Review
  Ambiguous Files. Ctrl+L goes to the story list.
* A library job reports in the main window's status pane and status
  bar, beside downloads. One runs at a time, and Rescan Library Folders
  waits for it too; a command asked for meanwhile says why it waits.
* Quitting while a library update, import or reorganize runs asks
  first, unless Warn before closing during an active download is
  turned off in Preferences. Closing the Library window asked, but
  quitting Ficary with an update still checking the sites stopped it
  without a word. Downloads, audiobooks or searches running beside the
  job are asked about too.
* A library command with no library folder set asks for one, as a
  download does.
* Known limit: with larger text, Preferences' eight tabs no longer fit
  in its tab strip, which scrolls; Ctrl+Tab reaches every tab.

**Apostrophes in titles**

* An HTML story whose title, author or fandom had an apostrophe,
  ampersand or quotation mark in it was listed with the HTML code for
  it, so a screen reader read "Firebird&#39;s Fury". The details are
  decoded as they are read from the file now, and stories already in
  the library are put right when Ficary opens, with no rescan.

## 2.20.40 — 2026-12-01

**The cursor stays in the search form**

* In 2.20.38's search window, pressing Load More could leave the cursor
  in the Search in box, where an arrow key meant for the new results
  changed the site instead. Windows moves the cursor on, as Tab would,
  from a button that is switched off while it runs, and Load More is
  the last button in a site's form. The same happened to Download
  Selected during a batch download. The cursor now goes to the results
  list first (or the query box when there are no results), and Load
  More's new rows take it from there as they always did.

## 2.20.39 — 2026-12-01

**Updates no longer wait minutes to install**

* Installing an update could leave the updater waiting one to two
  minutes before it began. The check for new chapters that runs when
  Ficary opens went on asking FanFiction.net about every story left on
  its list, a few seconds apiece, after the window closed, and the
  update could not start until it was done. Choosing Update Now stops
  that check, and Ficary now ends within a few seconds of closing to
  install, whatever else is still running.
* The update that installs this version is run by the version you have
  now, so it can still wait the old way. To skip the wait, press Stop
  downloads (Ctrl+.) before choosing Update Now, or wait for the status
  line saying whether any stories have new chapters.

## 2.20.38 — 2026-12-01

**One search window**

* The Search menu opens one search window, showing one site at a time,
  instead of a window for each of its five sites. The new **Search in**
  box chooses the site, and so do Ctrl+1 to Ctrl+5, which now work
  inside the window as well. Each site keeps its filters and results
  while another one is showing, and its filters are still remembered
  for next time.
* While a search runs, its **Search** button says **Stop Search** and
  stops it, and the main window's Stop downloads (Ctrl+.) stops it too.
  Closing the site's window was the only way to give up on a site that
  had stopped answering.
* A search that finishes while another site or another window is in use
  leaves the cursor where it is and has the screen reader say what it
  found; a search that fails then says why, and its summary box keeps
  the reason, instead of a box popping up.
* A search asked for while a download or another search is running
  says why it has to wait, naming the search it waits for. It used to
  do nothing at all.
* A search that finds nothing says so, and so does a Load More that
  finds nothing new. Both were a line in the main window's status pane
  only.
* Known limit: on a 1024 by 768 screen with text at 150%, FFN's results
  list is squeezed out of sight (it was a sliver), as the Search in box
  takes a line.

## 2.20.37 — 2026-11-30

**Stop during the AI author's-note check**

* Stop (and a library update's Cancel) now stops a download while the
  AI checks its chapters for author's notes, as it does while the
  chapters arrive: the check ends after the chapter it is on, and the
  story is not saved, so an update leaves the file as it was. The
  chapters, and the answers the AI has given, are kept, so trying
  again carries on from there without paying for those answers twice.
  Until now the check went on to the last chapter and the story was
  saved whatever was pressed. An audiobook already stopped.

## 2.20.36 — 2026-11-30

**A rescan keeps what it should**

* Library > Rescan Library Folders took away every story's adult and
  abandoned marks, reset the date it was added, and forgot when the
  update check had last asked the site about it. A file given its
  story's address by hand in Review Ambiguous lost the address. All of
  that is kept now. Marks lost to an earlier rescan are no longer in
  the index, but an older copy of it may still have them: Ficary keeps
  up to ten, as library-index.json.backup-<date>.json beside the index,
  taken before a library repair or a reorganise (never before a
  rescan). `ficary --restore-index <copy>` puts one back, which also
  undoes every change since; a rescan afterwards adds the stories
  downloaded since.
* A rescan no longer drops the stories in a folder it cannot open: one
  it has no permission for, or one on a network drive that is away for
  a moment. They keep their place in the list, and a copy of a story
  in such a folder stays listed as a copy; the folder is named in the
  Status log. When the library folder itself could not be opened, a
  rescan emptied the whole list.
* A rescan or a re-export that failed with an error giving no reason
  was reported as having worked ("Re-exported ... to: None"). It now
  says it failed, and names the kind of error.

**The AI author's-note check says how far it has got**

* While the AI check runs, the status bar says which chapter it is on:
  "checking chapter 12 of 35 for author's notes". That holds for a
  download, a library update and an audiobook. It used to say "checking
  for author's notes, then saving" once and nothing more until the
  check was over, which for a book of 35 chapters was six and a half
  minutes.
* Nothing is added to the status log and nothing is spoken as the
  chapters go by. The log still has one line when the check starts and
  one when it ends, and the first now says that the status bar has the
  rest.
* For an audiobook the bar goes back to "Making the audiobook" once
  the check is over. Every chapter is checked before any is read
  aloud, and until now the bar still said whatever the download had
  last said.

**The story list: one Story Actions button, four columns, more in a story's menu**

* The seven buttons under the story list (Open in Reader, Check for
  Updates, Re-export, Copy Path, Mark Adult, Mark Abandoned, Delete)
  are replaced by one, **Story Actions** (Alt+N). It opens the menu of
  the story the cursor is on, the same one a right click, Shift+F10 or
  the Applications key on the story opens, and everything those buttons
  did is in that menu. The Tab key now makes seven stops in the main
  window where it made fourteen, and no two of the list's controls
  share an access key, where four letters were each claimed twice.
* **Rescan** has moved from under the list to **Library > Rescan
  Library Folders**. It says when it starts and when it has finished,
  how many stories it found and how many files or folders it could not
  read (the Status log names them), or that it failed. The Library
  menu's help lines say how it differs from Import Existing Folder:
  Rescan takes off the list any story whose file is no longer there,
  Import leaves the list as it is and adds to it.
* A story's menu has four more commands: **Update with Fresh Copy**
  (every chapter downloaded again, which until now was only under File
  and asked for the file), **Open Containing Folder** (the file's
  folder in the file manager, with the file picked out on Windows and
  macOS), **Open Story Page in Browser** and **Copy Story Link**. The
  last two are left out for a story that is not stored under a whole
  web address. Opening a folder or a page is reported as asked for,
  not as done: whether a window opened is not something Ficary is
  told. On Linux and macOS, a file manager that answers that it could
  not open the folder is reported.
* The **Delete** key on a story asks the same question as Delete in
  its menu. Delete with Shift, Ctrl or Alt held is left alone, and
  letter keys in the list still jump to a title.
* The list has four columns: Title, Author, Fandom and Story updated.
  Format, Library and Added are in the Details box, which also gives
  the story's **word count**, read from the story's file. A story
  added before this release shows its word count after Library >
  Rescan Library Folders; one whose file gives no count says so.
* The Details box is tall enough for ten lines, where it showed seven
  and a half. For a story whose title and fandom each fit on one line
  that leaves only the file's path and the story's address to
  scrolling.
* In a window too short for everything, as with larger text on a small
  screen, the Details box no longer ends up with no height at all. The
  list keeps room for four stories and the Details box has the rest;
  until now the list was given ten lines' worth first, whatever it
  held, and the box got what was left, which could be nothing.
* **Library > Browse Library (Ctrl+B)** and the Library window's
  **Open Story Browser** button are gone. They dated from when the
  story list was a window of its own, and since it moved into the main
  window each only put the cursor back on the list. Message boxes from
  the story list are titled "Library", no longer "Library Browser".

## 2.20.35 — 2026-11-30

**Author's notes: a chapter's title said twice, "To be concluded", and time skips**

* Some authors head every chapter with its title and then a line
  saying what happens in it: "Chapter Twenty: The Bridge", and under
  it "Chapter Twenty: The riders reach the river and find the bridge
  gone." or "Chapter Twenty Summary: …". The second line was left at
  the top of the chapter, being too long to be taken for a title. It
  now goes with the title when it is the very next line, names the
  same chapter, and is one line. On 891 saved chapters this removes 30
  such lines, all from one book, and nothing else.
* "To be concluded" ends a chapter as "To be continued" does, and
  both are recognised when written with the one-character ellipsis (…).
* With "Use AI to catch missed A/N" on, a line that only moves the
  story on in time ("Fifteen years later...", "Later that night…",
  "Meanwhile…") is never removed on a model's say-so, nor is what the
  model flagged along with it, and the sweep of an opening or closing
  block of notes does not pass over such a line. One book's epilogue
  opens "Nineteen Years Later...", then the narrator's joke about the
  number, then "Fifteen years later...". A cloud model flagged the
  joke and the second line as an author's note, the first was swept up
  with them, and the epilogue began with no sign that any time had
  passed. On the same 891 chapters (100,017 paragraphs) six lines
  count as a time skip, every one of them story.
* A model's answer for a chapter is saved as it was given, so the
  time-skip rule also puts right a chapter that was checked before
  this release, the next time the book is downloaded or updated with a
  fresh copy, without that chapter being sent to the model again. A
  chapter the built-in pass now shortens (by its second title line, or
  by "To be concluded") is a different text, and is sent again.
* A book already saved without those lines is not repaired where it
  sits: download it again, or use File > Update File with Fresh Copy
  (Ctrl+Shift+R) on it.

**Each story in the library has its own menu**

* Right-click a story in the library list, or press Shift+F10 or the
  Applications key with it focused, for a menu of what can be done to
  that story: Open in Reader, Check for Updates, Re-export, Copy Path,
  Mark Adult or Mark Not Adult, Mark Abandoned or Revive Story, and
  Delete. From the keyboard the menu opens under the story's row. A
  right click on empty space or on the column headings opens nothing.
  The buttons under the list are still there and do the same things.
* The menu holds only what applies to the story it was opened on. A
  plain-text story is offered neither the reader nor Re-export, which
  both need chapters. Re-export is greyed while another story is being
  re-exported.
* What is chosen is done to the story the menu was opened on, even
  when a download finishing has reloaded the list behind the open
  menu. If that story has left the library in the meantime, nothing is
  done and a message says so.

**The list keeps your place**

* Deleting a story, or marking one adult while adult stories are
  hidden, used to send the cursor back to the first story in the list.
  It now goes to the story after the one that left, or to the one
  before it at the end of the list. A new search still starts from its
  first match.
* Two copies of one story, one in the main library and one in the
  adult library, are no longer taken for each other when the list
  puts the cursor back after a reload.

**What was done to a story is said, and said correctly**

* Copy Path, Mark Adult, Mark Abandoned, Delete and Re-export wrote
  their result on the line under the list, where a screen reader does
  not speak it. The result now also goes into the status log, and the
  screen reader says a short form of it ("Path copied.", "Deleted" and
  the title) when "Have your screen reader say when a download
  finishes" is ticked in Preferences. Marking a story adult while
  adult stories are hidden says that it is hidden now, since it has
  just gone from under the cursor.
* Check for Updates on one story no longer puts up an "Update started"
  box to dismiss; that it was queued is said and shown instead. It
  used to say "Update started" even when the update could not start
  (a file with no source address in it, for one). That is now a message
  giving the reason.
* "Deleted" was wiped off the line under the list by the reload that
  followed it. It stays now.
* Marking a story abandoned said "Marked abandoned" even when nothing
  had changed, because the story already was. It now says so.
* The question before a delete names the story as well as its file,
  and nothing is deleted if the story's file changed in the library
  while the question was up.
* Copy Path says so when another program has the clipboard, where it
  used to do nothing.
* A second re-export or rescan can no longer be started while one is
  running. The buttons were greyed for it, but moving to another story
  lit them up again.

## 2.20.34 — 2026-11-27

**AI requests can run on a Claude plan, through Claude Code**

* AI settings has a new provider, "Claude Code". It runs the Claude
  Code program installed on the computer, on the Claude plan that
  program is signed in to. The AI note check and AI speaker detection
  then need no API key and are not billed per request; they count
  against the plan's usage limits instead.
* Claude Code has to be installed and signed in first
  (<https://code.claude.com/docs/en/setup>, then run `claude` in a
  terminal once). "Test connection" finds the program, says which plan
  it is signed in with, and asks the model one short question with the
  same command a chapter gets, so a problem shows before a download
  does.
* Each request is one question and nothing else. The model has no
  tools, and the CLAUDE.md, hooks, plugins, MCP servers and settings
  files of the Claude Code setup on the computer are left out of it.
  Ficary does not read or store the sign-in.
* A request is made on the plan or not at all. An API key or another
  address in the environment is not passed on, because Claude Code
  would use it in place of the plan. Before the first chapter goes to
  Claude Code, it is asked one short question with no story in it; its
  answer says whether a key was used and whether the request went to
  Anthropic, and if it went any other way, no story is sent and the
  check stops. Every answer after that is checked the same way. The
  question costs a few hundred tokens of the plan, once per run.
* The model starts as `sonnet`; `haiku` answers a little sooner and
  uses less of the plan. On two chapters of one book (482 paragraphs)
  neither removed any story; of seven note lines the built-in stripper
  had left, sonnet caught six and haiku four.
* From the command line: `--llm-provider claude-code`. `--llm-model`
  is `sonnet` unless given, and `--llm-endpoint` is the path to the
  `claude` program, for when it is not found by itself.
* Nobody signed in, a model the plan cannot use, or a Claude Code too
  old to know an option Ficary passes: each is said once, in plain
  words, and ends the AI check for that book. The book is still
  written, with the built-in note stripping.
* On Windows only the program itself, `claude.exe`, is run, never a
  batch file. Where Claude Code was installed with npm, which leaves a
  batch file on the search path, the program npm keeps beside it is
  used.
* A request that gets no answer within the time limit is stopped,
  along with anything it started.
* The web version does not offer this provider. A plan sign-in is for
  its owner's own use, and the web page can be used by other people.
* Tested against Claude Code 2.1.332 on Linux, and on Windows with a
  stand-in for the program. Not yet run against the real program on
  Windows. What Claude Code prints when a plan's usage limit is
  reached has not been seen, so that failure is not recognised as
  such: the check stops after three chapters in a row.
* Claude Code's manual says a later release will make its "bare" mode
  the default for requests like these, and bare mode does not use a
  plan sign-in. When that arrives, requests will answer "not signed
  in" until Ficary is updated.

**AI settings: the line under the fields stays wrapped**

* On Windows, changing the provider in AI settings left the line of
  explanation under the fields as one long line. The window grew to
  fit it, and with a long enough line reached the width of the screen
  with the end cut off. The line is wrapped again after every change.

## 2.20.33 — 2026-11-27

**The AI note check no longer takes story on a small model's word**

* With "Use AI to catch missed A/N" on and a local model (Ollama), a
  few wrong flags could remove a whole scene. A small model takes
  lines of dialogue for the author speaking, and the app kept every
  flag in the first 15% and last 30% of a chapter, then removed
  everything from the outermost of them to the chapter's edge. On one
  35-chapter book that took about 11,300 words of story to catch 30
  lines of notes: twelve flags in a 300-paragraph chapter became 96
  paragraphs removed.
* A local model's flags on lines of dialogue are now ignored. On that
  book, 91 of its 139 flags were on such lines.
* With any provider, the sweep from a flag to the chapter's edge is
  not made over two or more lines of dialogue, nor when the block it
  would remove is too big to be a note (the limits the built-in
  stripper uses). The flags themselves still stand. A closing note
  the model marked only here and there is still removed whole when
  it holds no more than one quoted line and is within those limits.
* On the same book, the same flags now cost 523 words of story for 24
  lines of notes. What is still lost is narration at the very start or
  end of a chapter that the model marks as a note; a larger model
  makes fewer of those mistakes.
* The status lines say when flags were dropped for being on lines of
  dialogue.
* A book made with the AI check and a local model before this version
  may be missing scenes. To have them back, download it again in
  full: File, then Update File with Fresh Copy (Ctrl+Shift+R) in the
  app, or `--refetch-all` on the command line.

## 2.20.32 — 2026-11-27

**Stripping author's notes no longer takes the story with it**

* With "Strip author's notes" on, a chapter could lose most or all of
  its text. One rule treated everything after a chapter's last scene
  divider as a closing note if a stock note phrase turned up anywhere
  in it. In a chapter whose only divider sits under its opening notes
  or an epigraph, that is the whole chapter: a closing "Check out my…"
  line with no divider above it, or a character saying "I subscribe
  to…", removed every word of the story. It needed neither the AI
  check nor an unusual site. Books, pages and audiobooks were all
  affected, from the app, the command line and the web page, in every
  version since 1.11.1.
* What a rule is about to remove is now looked at first:
  - Text with two or more lines of dialogue in it is story, wherever
    it sits. Of 323 removals on 891 downloaded chapters, two were
    whole chapters with over a hundred lines of dialogue each, and
    the other 321 held none at all.
  - A stock phrase spoken by a character does not count as a sign of
    a note. In those chapters, 13 of the 342 scenes that lie between
    two dividers hold one of the phrases.
  - Nothing over 1,000 words goes at once. A labelled paragraph or
    block may be 400 words. The text after the last divider may be
    600 words, and a third of the chapter.

  What fails stays in the book, and the debug log says what was left
  and why.
* The same mistake is closed in the other rules: a "Part 2" heading or
  a book's "Chapter One:" line taken for the chapter's own heading;
  "The End." closing a tale told inside the chapter; a wrapper, or a
  block of lines, whose first line is labelled as a note; a chapter
  posted as one paragraph that opens "Disclaimer:"; words in italics
  inside a sentence ("the end") read as a marker in chapters laid out
  with line breaks; a stock phrase in a line that had already been
  removed; and text in languages written without spaces counting as
  one word a paragraph.
* Updating a saved story no longer puts its saved chapters through the
  rules that go by position. Those are only right about a chapter as
  it was downloaded: with the chapter's real heading already gone, the
  next line that read like one was taken for it along with everything
  above it, and an update could take more each time. Saved chapters
  still lose paragraphs labelled as notes ("A/N:").
* Long notes can be left in where they used to be removed: over 1,000
  words above a chapter heading or under "The End", or over 600 words
  after the last divider.
* A chapter already saved without its text is not brought back by
  this update, because an update reuses the chapters in the saved
  file. To get it back, download the story again in full: File, then
  Update File with Fresh Copy (Ctrl+Shift+R) in the app, or
  `--refetch-all` on the command line.
* "Disclamer:", as it is often misspelt, is recognised at the start of
  a paragraph in the same way as "Disclaimer:".

## 2.20.31 — 2026-11-24

**Cleaner p's and s's from speech-server and Piper voices**

* The web page's Listen sample of a speech-server or Piper voice is
  uncompressed. As MP3 it smeared the sharp clicks of p and t and the
  hiss of s that formant voices such as Eloquence make.
* An audiobook with any speech-server or Piper voice in it is encoded
  at 96 kbps instead of 64, and its pieces at the best MP3 quality
  before that. Measured on Eloquence, the 2 to 5 kHz range, where those
  sounds are, comes through about twice as clean (30 dB against 15).
  Books read only by Edge voices stay at 64 kbps.

## 2.20.30 — 2026-11-24

**Audiobooks narrated by an 11 kHz voice are no longer muffled**

* A book took its sample rate from its first piece of speech, so one
  narrated by a voice made at 11 kHz (classic Eloquence, DECtalk and
  the other speech-server voices) was encoded at 11 kHz throughout,
  every voice in it included, and each piece lost its top on the way
  to MP3. Every piece is now made at 24 kHz, Edge's own rate, before
  the pieces are joined, and the book is always encoded at 24 kHz.
  Piper's 22 kHz voices are converted the same way.

## 2.20.29 — 2026-11-24

**Speed in times normal, and as fast as a screen reader**

* The web page's speech rate box is now Speed, in times normal: 1 is
  normal speed, 2 twice as fast. It goes up to 12, and the page
  remembers it. A percent change used to top out at twice normal for
  every voice, so a much larger number was quietly cut down to that.
* Each voice goes as fast as its provider can: Edge and Piper voices
  stop at twice normal, and the page says so beside the speed when it
  is set higher; a speech server's voices go as fast as the server says
  in its voice list (`max_speed`), past the 4 times OpenAI's API allows.
* Each sample and each audiobook job is logged with its voice and the
  speed asked for and used.

## 2.20.28 — 2026-11-24

**The voice sample follows the speech rate**

* Listen on the web page plays the sample at the speech rate in the
  form, as fast as the audiobook's narration will be. Changing the rate
  or the voice puts away a sample made before, and Listen makes a new
  one; it doesn't replay by itself, so it never talks over a screen
  reader reading out the number being typed.
* Choosing an engine starts on its main voice (the page's default for
  Edge, otherwise the engine's first adult voice in the browser's
  language) rather than the first name in the alphabet, which could be
  a child's voice.

## 2.20.27 — 2026-11-24

**Voices from a speech server, a voice picker on the web page, and one-voice audiobooks**

* A third voice provider, `server`, uses every voice a speech server on
  the network offers. Set `FICARY_VOICE_SERVER` to the server's
  address. It speaks OpenAI's speech API, so servers made for OpenAI's
  clients work, and reads each voice's language, gender and engine
  from the server's voice list.
* The web page lets you choose the narrator's voice, engine by engine,
  and hear a sample of it first. Characters get voices from the
  narrator's engine, from every engine on the server (taking turns, so
  one engine doesn't voice everyone), or none at all: the narrator
  reads the whole book in one voice, and speaker attribution is
  skipped since it would change nothing. The page remembers the
  choices.
* With one engine or one voice chosen, an audiobook keeps to that
  engine's provider, fallbacks included: a voice server that stops
  answering part-way through stops the audiobook with a message saying
  so, and the chapters already made are kept for the next try, instead
  of the rest of the book coming out in Edge's default voice.
* Characters whose accent isn't known get voices in the story's
  language again. Since 2.2.0 they drew from the whole voice list in
  alphabetical order, so the first speakers of an English story were
  given Afrikaans, Albanian and Amharic voices. The usual English
  character voices come first again, then the narrator's own accent,
  then the language's other accents. A character given an accent no
  voice has falls back to the story's language before any other.

**Every window works with larger system text**

* With the system's text set larger (Windows' larger text setting, or
  large text on Linux), windows sized in fixed pixels cut off buttons
  and lines of text, and some squeezed a list or a text box to nothing:
  Add saved-search watch lost its Channels list, the story picker's
  Find box shrank to a sliver on Linux, and AI settings hid its log.
  Each window now opens at its usual size and grows by whatever would
  otherwise be cut off or squeezed, and grows again when what it shows
  changes (Add Story's BookNLP size, AI settings' Ollama buttons, the
  reader's voice). At the usual text size only Add Story changes size:
  its speech rate box takes the width it needs, which on Linux gives
  it back its plus and minus buttons.
* Windows display scaling at 125% or 150% was never affected: Ficary
  isn't DPI-aware, so Windows draws its windows as at 100% and enlarges
  them, a little blurred.
* On a screen 768 pixels tall with text at 150%, the main window and
  the FFN search window don't have room for everything: the Details box
  and the search results list are squeezed to a sliver or less. A
  taller screen has room.
* Long notes in the Library, Reorganize and Add from URL List windows
  wrap; the folder path in Abandoned Stories shortens in the middle on
  screen (a screen reader still reads it whole); buttons that had fixed
  pixel widths size to their labels.
* The automatic tests now also check every window with text 50% larger.

## 2.20.26 — 2026-11-24

**Fewer lines to wade through in an update, sites by their names, chapter titles in the reader**

* Check All Stories for Updates no longer lists every story it skips as
  finished, abandoned or checked recently (hundreds of lines, many
  naming command-line options) before anything useful: its summary line
  counts them. A skip that means something is wrong with a book, such
  as a missing file, still has its own line, and stories an update
  can't check are listed once, at the end. The summary line no longer
  claims Force recheck includes the abandoned ones; with Force recheck
  on, it counts the abandoned stories it still skips.
* Library update lines no longer start with the site's code name, like
  "[royalroad]": each line names its story. Sites are named as they go
  by everywhere else too: "Checking 12 Royal Road stories", and in the
  main window's download lines.
* The reader's chapter list and Jump to show each chapter's heading,
  like "Chapter 3. The Inn", instead of just "Chapter 3".

## 2.20.25 — 2026-11-24

**Every window shows all of its text and controls**

* On Windows the Library window drew every control on top of the others
  in its top left-hand corner, from 2.20.20 on: it was never laid out
  until it was resized. A screen reader read it all as usual, so only
  someone looking at the screen saw it.
* Optional Features had its Install buttons past the right-hand edge and
  its log and Close button below the bottom, with nothing to scroll. It
  now scrolls, one feature to a block, with the log and Close always in
  view.
* Instructions cut off mid-sentence in Review Ambiguous Files, the story
  picker, the genre picker, a series' parts and TTS providers now wrap
  to the window, and wrap again when it is resized.
* The main window opens no bigger than the screen: 820 pixels tall, it
  ran under the taskbar of a 768-pixel laptop screen.
* The Add Story window is an ordinary shape instead of a strip over a
  thousand pixels wide: its options wrap onto more lines and its
  audiobook settings take two rows. It opens no bigger than the screen
  either.
* Buttons that wrap onto another line keep their own width (Rescan and
  AI settings were stretched to the end of their line), and on Linux the
  library list's last buttons and the story picker's Select None are no
  longer squeezed out of sight.
* TTS providers says what to do when it can't fetch the voice list, in
  place of a raw error naming an SSL object.
* Apart from that TTS providers line, nothing a screen reader meets has
  changed: every control is made in the same order with the same label.
* For checking: tools/visual_walk.py opens every window with a made-up
  library and saves a screenshot of each, and the Visual walk workflow
  runs it on Windows.

## 2.20.24 — 2026-11-24

**A book keeps the chapters its site took down, and gets only the new ones**

* Updates went by position: a book with 404 chapters was taken to have
  the site's first 404. Once a site takes chapters down, which Royal
  Road authors do, often most of a story when it goes to Kindle
  Unlimited, that stops being true: a new chapter could land at a
  position the book already covered and be skipped, and the site could
  have new chapters while having fewer than the book. Royal Road
  updates now match the book's chapters to the site's list: by the
  site's own id for each chapter, which books record from now on, and
  by title for books made before. Only chapters the book doesn't have
  are downloaded, each put in where the site has it, and every chapter
  the book has is kept.
* Titles are matched the way the book wrote them ("Chapter 3. Foo"
  comes back from a book as "Foo"), a renamed chapter is taken for the
  same chapter, and chapters whose titles say nothing (a bare number,
  or none) are matched by their place between the others. A chapter
  posted under the number of one the site took down, with a different
  title ("Chapter 5 - Rewritten" for "Chapter 5 - Ambush"), is a new
  chapter, not a rename: the book keeps the old one and gets the new
  one. A book none
  of whose chapters can be found on the site is updated by chapter
  count, as before, instead of failing every check.
* The check before an update says so: "up to date, 404 chapters; your
  copy keeps the 6 the site took down", or "2 new chapters, 400 on the
  site; ...".
* A fresh copy (re-download all chapters) keeps the chapters the site
  no longer has, on every site, matched by title where there are no
  ids, and says how many it kept. Where the site has fewer chapters
  and they have no titles of their own (several sites number untitled
  chapters by their place, so the numbers move when one goes), there
  is no telling which went: the fresh copy is refused and the book
  left as it was, rather than keeping the wrong one.
* Whatever an update does, a book is never written with fewer of its
  chapters: if it would be, it is left as it was and the status pane
  says which chapter would have been lost. This holds for the Library
  window, the command line and File > Update Existing File.
* Other sites are still updated by position, with the same guarantee
  that nothing the book has is lost.

## 2.20.23 — 2026-11-24

**A story whose site took chapters down stops saying it has new ones**

* A check that once saw more chapters than the book has marked the
  story as having new chapters, and a story marked that way is not
  asked about again: it is downloaded. When the site has since taken
  chapters down (Royal Road authors do, for one), the download found
  nothing, the mark stayed, and the story said it had new chapters at
  every launch and every update. An update that finds nothing new now
  counts the story as up to date and clears the mark, and the next
  scheduled check reads the site's count afresh.
* A story an update couldn't download is listed at the end with the
  reason, and the reason is in the log file too. The list said
  "download failed (see log above)", and the reason was only in the
  Library window's status pane.

## 2.20.22 — 2026-11-24

**Debug adds detail to the log file only**

* With View > Log Level set to DEBUG, the main window's status log
  showed Ficary's internal notes too, including a line for every
  FanFiction.net chapter. It keeps to the normal level now; DEBUG only
  adds detail to the saved log file.

**Literotica series saved as one book get their new parts**

* Literotica serials grow by adding parts to the series, and a series
  downloaded as one book was never checked for them: its address is the
  series', which updates couldn't read, so it failed at every check.
  Updates now ask the series page how many parts it has, and when there
  are new ones they download the series again and rebuild the book in
  place, the old parts' text coming from the cache. The status pane
  says it in parts ("1 new part, 6 on the site"), and if any part can't
  be downloaded the book is left exactly as it was.
* A book is never rebuilt with fewer parts than it has: if the series
  page no longer lists a part the book holds, the book is left as it
  was and the status pane says which part, rather than lose it.
* File > Update Existing File and Update in the library browser rebuild
  a merged series the same way, and say "Up to date. No new parts."
  when there are none. They used to fail with "Cannot parse Literotica
  story slug".

**Books an update can't check are skipped with a note**

* A SubscribeStar story saved from the creator's page, before Ficary
  kept one address per story, failed at every update and every check
  at launch, since its address doesn't say which story it is. It is
  skipped now, with a note saying to download it again from the
  creator's page (Add Story, then pick it) and delete the old copy.
* An AO3 series saved as one book is skipped the same way, with a note
  saying to download the series again to get new parts.
* The Library window lists such books again after the update's summary,
  under "Can't be checked for updates:", for Download New Chapters too,
  so the note isn't lost among the other skipped stories.

**The status bar keeps its sentence**

* While a menu was open, the status bar went blank: wx wrote the menu
  item's help text there, and Ficary's menu items have none. It is left
  alone now, and the bar puts its sentence back if anything else writes
  over it.

## 2.20.21 — 2026-11-24

**An update is over when it says so**

* After its summary, an update went on to rescan the whole library,
  reading every book. On a big library, or one in Dropbox where opening
  a book can mean downloading it first, that took minutes, with the
  Library window still busy and the computer slowed down until Ficary
  was closed. Only the books the update rewrote are refreshed in the
  index now, which takes a moment. The command line's library update
  works the same way.

**The status bar's key with NVDA's laptop layout**

* The line pointing at the status bar said only "NVDA+End reads it".
  With NVDA's laptop keyboard layout the key is NVDA+Shift+End;
  NVDA+End moves the review cursor to the end of the line, and reads
  its last character. The line names both now.

**Stories taken down by their site are not called failures**

* A story the site says no longer exists was counted as "failed" in
  every update and every check at launch, though nothing had gone
  wrong and the copy in the library is fine. It is counted apart now,
  "1 not found on the site", and listed after the summary with word
  that the copy is kept and that the next update asks again, in case
  the site was only having trouble.
* A cancelled update said "1 of 3 entry were not checked"; it says
  "1 of 3 stories was not checked" now, and no longer counts a story
  the site said was gone among the ones not checked.

## 2.20.20 — 2026-11-24

**Which story an update is on, said where it can be found**

* A library update put every chapter of every story in the status
  pane, with the story's details after them, and the line that started
  each download named the story by its number. With several stories
  updating, the name of the one being updated was lost among its
  chapters. Each story now gets one line when it starts and one when it
  ends, both naming it: "Updating 3 of 12: "Title", 5 new chapters."
  and "Updated "Title": 25 chapters, 5 new.", or why it could not be.
* The Library window and the main window have a status bar that says
  what is happening now: which story, and which chapter of it, or how
  many stories have been checked so far. NVDA+End reads it (Insert+Page
  Down in JAWS) without moving focus. Once a job is over it says how it
  went, until the next one starts.
* The check before an update gives each story one line with its
  answer ("up to date, 12 chapters", "3 new chapters, 15 on the site"),
  instead of saying it again in two more lines afterwards. Stories
  already known to have new chapters, which is all Download New
  Chapters fetches, are not listed as checked: they get their two
  lines when they download.
* The line before Check All Stories for Updates says what the run will
  do in plain words: how many stories it will ask about, how many are
  already known to have new chapters, and how many are skipped as
  finished, abandoned or checked in the last few hours. It used to say
  "TTL 6.0h: ... recently-probed story(ies) skipped, ... to probe",
  counting finished stories as recently checked.
* Downloads from the main window work the same way: their chapters go
  to the status bar instead of the status log, along with saving and,
  for an audiobook, the chapter being spoken. Stories picked from an
  author's page or bookmarks are named as they download, and a series
  says which part it is on.
* The AI author's-note check's line per chapter, a "cache hit" for
  every chapter already in the book on an update, stays out of the
  pane; its one-line tally at the end is still there.
* At the Debug log level the main window's status log showed the
  launch check's line for every story in the library, thousands in a
  big one, and would have shown each updated story's details; those go
  to the log file only now.
* An update cancelled while its last story was downloading was summed
  up as "complete". It says "cancelled" now.
* The command line keeps its line per chapter, since it has no status
  bar, and names each story the same way.

**The Library window's buttons fit in it**

* Its buttons were one row far wider than the window, so most of them
  (Check All Stories for Updates, Review Ambiguous, Open Story Browser,
  Cancel Update and Close) were drawn squeezed to nothing or past the
  right-hand edge. They wrap onto three lines now, and the window opens
  a little bigger (more on a screen scaled above 100%) so the status
  pane keeps its room. The keyboard order is unchanged.

## 2.20.19 — 2026-11-24

**Whole StoriesOnline stories with a free account**

* StoriesOnline shows only the start of a story to someone who is not
  signed in, so every StoriesOnline book stopped at "There is more of
  this story...". Preferences > Downloads has a new StoriesOnline cookie
  box (Alt+T): paste the Cookie header from a browser signed in to a
  StoriesOnline account (the site says a free one is enough) and Ficary
  downloads whole stories, including in library updates and the
  watchlist. On the command line it is `--storiesonline-cookie`, or the
  `FICARY_STORIESONLINE_COOKIE` environment variable.
* When a book still stops at the free part, the status pane says why:
  no cookie set, or the cookie may have run out.

**GreatFeet and StoriesOnline books lose the site's own lines**

* GreatFeet books ended with the site's navigation ("Back to the Story
  Gallery", "Great Feet Foot Fetish Menu"); they end with the story now.
* StoriesOnline books carried a line the site keeps hidden, "The source
  of this story is Storiesonline", which a screen reader or an
  audiobook read out; it is left out now.
* StoriesOnline shows only the start of a story to someone who is not
  signed in, and Ficary cannot sign in there, so the book stops where
  the free part does, at "There is more of this story...". The status
  pane now says so when it happens, instead of leaving it to be found
  at the end of the book.

**SexStories books are just the story**

* A SexStories book ended with the site's own page furniture: how many
  times the story was read, its rating, the full list of voters with
  "POSITIVE" after each name, a prompt to log in and rate it, and the
  readers' comments. An audiobook read the voters' names out. Ficary
  now leaves all of that out. A story downloaded before is read again
  from the site rather than taken from Ficary's chapter cache.

**More EPUBs pass the standard EPUB check**

* Links in a story that lead back to the story's own site (StoriesOnline
  links its cover to the story page) pointed at nothing inside the EPUB
  and made it invalid. They now keep their text without the link, as
  do `javascript:` links. Links to other web pages are kept.

## 2.20.18 — 2026-11-24

**The check at launch is quicker, and new chapters have their own command**

* The check for new chapters when Ficary opens asked every site about
  every unfinished story each day, at FanFiction.net's pace of about
  six seconds a story, so on a big library it took most of an hour.
  Asking faster is what gets a site to start blocking, so it now asks
  less: a story that updated in the last month is asked daily, in the
  last six months weekly, and longer ago monthly. A long-quiet story
  that updates is found within a month, or at once with Check All
  Stories for Updates.
* Library → Download New Chapters (Ctrl+Shift+N), also a button in the
  Library window (Alt+P), downloads the stories already known to have
  new chapters, found at launch or by an earlier check, without asking
  the sites about anything else. The launch check's line now points at
  it.
* Library → Check for Story Updates is now Check All Stories for
  Updates (Ctrl+U, as before; in the Library window, Alt+U): it asks
  the sites about every story and downloads what's new.

**EPUBs pass the standard EPUB check**

* Stories written in Word and pasted into AO3 carry Word's hidden
  bookmarks, and those made every EPUB of them invalid by the standard
  check (epubcheck). Amazon's Send to Kindle refuses invalid EPUBs, and
  strict readers can stumble on them. So did a script or a link to a
  note in another chapter. Ficary now tidies these when it makes an
  EPUB: scripts are removed, links to something that is not in the
  chapter keep their text without the link, and footnote links within
  a chapter keep working. The story's text is never removed.

**An address from a site Ficary does not support says so**

* Pasting an address from a site Ficary does not download from (a
  forum, say) used to give "Expected a URL like
  https://www.fanfiction.net/s/12345 or a numeric ID", whatever the
  site. It now says Ficary does not download from that site, and lists
  the sites it does.
* The list of sites at the end of `ficary --help` is made from the
  sites Ficary actually handles. It had fallen nine sites behind,
  ScribbleHub, SubscribeStar and Webnovel among them.

## 2.20.17 — 2026-11-24

**SubscribeStar: a subscribers-only post says so**

* A SubscribeStar post for the creator's subscribers used to be retried
  for a minute and reported as "Failed after 3 retries". Ficary now says
  at once that the post is only for subscribers, and that the
  SubscribeStar cookie in Preferences > Downloads is what lets a
  subscriber download it.

**Fictionmania books are just the story**

* A Fictionmania book had the site's menu at the start and its review
  prompts, copyright notice and disclaimer at the end, with the
  title box, links and synopsis box before the story, so an audiobook
  read the menu out first. Ficary now takes the story's own block of
  text and nothing around it. A story downloaded before keeps the old
  copy in Ficary's chapter cache; that copy is now noticed and the
  story read again from the site.
* A Fictionmania story number that does not exist used to make a book
  of one word by "Unknown Author". It now says there is no such story.

**Clearer command-line errors**

* An option that only changes what another command does, used without
  it, now says which command it belongs to: `ficary --heal` says it
  works together with `--library-doctor DIR`, `--watchlist-doctor` or
  `--doctor`, and the same for `--prune`, `--clear-library`, `--apply`,
  `--dry-run`, `--library-dir` and the others. Before, these fell
  through to downloading and answered "Expected a URL like
  https://www.fanfiction.net/s/12345 or a numeric ID".
* A folder given where a story address goes is called a folder, with
  the options that work on a library folder.

## 2.20.16 — 2026-11-23

**The web page no longer cuts off long stories**

* On the server's web page, an EPUB, HTML or TXT file is now made in
  the background, the way an audiobook is. The page says how far it
  has got, and the browser saves the file as soon as it is ready.
  Before, the file was made while the page's request waited, and a
  long story could outlast the 100 seconds a proxy such as Cloudflare
  allows one request. Text files have a queue of their own, so they
  never wait behind an audiobook. `POST /download` still makes a file
  while the request waits, for scripts that use it.

**The screen reader says when new chapters are waiting**

* When the check at launch finds stories with new chapters, the screen
  reader now says so as well as the status pane, for instance "3
  stories in your library have new chapters. Library > Check for Story
  Updates (Ctrl+U) downloads them." Nothing is said when there are
  none. The same switch as for finished downloads turns it off
  (Preferences > General, Alt+R).

**Members-only pages say so**

* When a site answers with its sign-in page, as forums do for threads
  only their members can read, Ficary now stops at once and says the
  page is only open to members who are signed in. Before, it retried
  for about a minute and then reported "Failed after 5 retries", and
  the command line added advice to slow down.

## 2.20.15 — 2026-11-23

**ScribbleHub: update checks work again; downloads are being blocked**

* ScribbleHub stopped serving the series address Ficary used, so every
  ScribbleHub download and update check failed with "Not found". Ficary
  now asks for an address the site sends on to the series page, so
  checking a story for new chapters works again. Stories already in a
  library keep the address they have, so none of them looks new.
* Downloads from ScribbleHub are still blocked for now: its Cloudflare
  protection turns away the request for the full chapter list, and
  Ficary will not save a book with chapters missing. The message now
  says that, instead of suggesting waiting and trying again.

**Settings survive a power cut**

* A power cut soon after Ficary saved its settings could leave the
  settings file empty or full of zeros. Ficary then started with every
  setting at its default (the library folder, cookies, keys and voices
  gone) and the next save made that permanent, without a word. Now
  Ficary keeps a copy of the settings file from each start where it
  was sound, beside it as "settings.last-good.ini". When the settings
  file turns out damaged, Ficary keeps the damaged one with
  "unreadable" in its name, puts the good copy back, and says so in the
  status pane. The copy is private to the account, like the settings
  file, and holds the same cookies and keys; it is replaced at the next
  start.

**A damaged library index no longer leaves the library stuck empty**

* When the library index (the file where Ficary keeps track of the
  stories in a library) cannot be read, because a power cut caught it
  part-way or it was cut off some other way, Ficary keeps the damaged
  file beside it with "unreadable" in its name and starts a new index.
  The status pane says so, and Library > Import Existing Folder adds
  the stories back. Before, the library looked empty, nothing could be
  saved to it, and nothing in the app said why; the only way out was a
  command-line option that did not stick.
* When the index cannot be opened at all, for instance because another
  program has it open, it is left alone and the status pane says so.
* Warnings found while the main window opens now appear in the status
  pane. They used to go only to the log file, which is off unless
  switched on.
* `ficary --discard-bad-index` now writes the new index, so the next run
  is not blocked by the same file again.
* An index made by a newer version of Ficary is copied into the index
  backups once, instead of each time the library was read, which could
  push older backups out.

**Damaged audiobook files no longer stop a render or get written over**

* A character voice list saved in another encoding (UTF-16, which
  Notepad uses when asked for "Unicode") or in the wrong shape no
  longer ends the audiobook with an error. Like a voice list that is
  cut off, it is kept beside the original with ".corrupt-" in its
  name, and a new one is started. An entry whose voice is not text is
  skipped.
* When the AI suggests pronunciations for a story whose pronunciation
  list cannot be read (a typing mistake in it, say), the list is left
  exactly as it is, and the status pane says why the suggestions were
  not added. Before, the suggestions replaced everything in it.
* Pronunciation lists and soundscapes are saved the same safe way as
  Ficary's other files, so a power cut or a full disk part-way through
  a save keeps the previous copy.

## 2.20.14 — 2026-11-23

**Your screen reader says when a download finishes**

* When a download, a batch, a library update or an audiobook finishes,
  your screen reader says so, wherever you are working, so there is no
  need to go to the status pane to find out: "Downloaded" and the
  story's title, "Audiobook finished:" and the title, the title and
  "is up to date. No new chapters." for an update with nothing new, or
  the same one-line summary the status pane gets for a batch or a
  library update. A failed download is said as "A download failed. The
  status pane says why." A download or batch you stop is not
  announced, since you already know.
* It is said after whatever your screen reader is saying, never
  cutting in, and only through a screen reader: NVDA, JAWS, VoiceOver,
  or Orca 49 or later. With no screen reader running, nothing is said,
  and Ficary never uses the computer's own voice. Narrator is not
  reached yet. The status pane still gets every line, as before.
* On by default. Preferences > General, "Have your screen reader say
  when a download finishes" (Alt+R), switches it off.
* `ficary --check-announcements` says whether announcements work on
  the computer, and with a screen reader running, has it say a test
  sentence. Installs with pip get announcements from the new
  `announce` extra, which `all` includes; the desktop downloads have
  them built in.

## 2.20.13 — 2026-11-23

**Ficary tells you when it opens which stories have new chapters**

* When Ficary opens with a library, it asks each site how many
  chapters your unfinished stories now have, and says in the status
  pane how many stories have new chapters, for instance "3 stories in
  your library have new chapters. Library > Check for Story Updates
  (Ctrl+U) downloads them." Nothing is downloaded until you press
  Ctrl+U, which then fetches exactly those stories without asking the
  sites again.
* A story is asked about at most once a day this way. The check takes
  turns with your own downloads on each site, so no site gets more
  requests at once than before, and the same safeguards as Ctrl+U
  apply (a site that starts challenging every request is left alone).
  It stops for Stop downloads, Ctrl+U, the Library window's update and
  closing Ficary.
* On by default. Preferences > General, "Check the library for new
  chapters on launch" (Alt+H), switches it off.

**The library: Import Existing Folder, and a library folder from the start**

* The Library window's Scan Library button is now Import Existing
  Folder (Alt+I), and it is on the main window's Library menu too. It
  does what Scan Library did: reads every story file in the library
  folder into the library, including ones Ficary did not download.
  Messages that said "run Scan Library" now name it. The command-line
  option `--scan-library` keeps its name.
* The first time Ficary opens with no library folder, it asks where
  the library should be. It asks once; Cancel leaves the question to
  the first download, as before. It does not ask in the same launch as
  the offer to use a library that was already scanned.

**Closing the Library window can no longer crash Ficary later**

* The Library window's status pane writes its lines on a timer, and
  the timer was meant to stop when the window closed. The check for
  "this is my window closing" never matched, so the timer kept running
  after the window was gone, and a later tick could crash Ficary. The
  library list had the same check for its delayed refresh. Both now
  stop as intended, and the main window stops its own timers the same
  way when it is destroyed.

**"AI" instead of "LLM"**

* The windows, status messages, command-line help and manual say "AI"
  where they said "LLM", which a screen reader spells out letter by
  letter: "Use AI to catch missed A/N", "AI settings", the "AI" choice
  for speaker detection, and "AI note check" in the status pane.
  Keyboard shortcuts stay as they were (Alt+L for the A/N checkbox),
  and the AI settings button in the Add Story window gains a usable
  one, Alt+G. Command-line options (`--llm-provider` and the rest),
  saved settings and environment variables keep their names, so
  nothing that already works changes.

**New books can be read by a media server; audiobooks survive a power cut**

* On Linux and Mac every new book was saved so that only its owner
  could read it, so a media server such as Audiobookshelf running under
  another account could not see a new book until its permissions were
  changed by hand. New books and audiobooks now get the same
  permissions as any other new file on the computer. A book that is
  updated keeps the permissions it had. Settings, cookies, API keys and
  caches stay readable by their owner only. Windows is unaffected.
* An audiobook was written straight to its final name, so a power cut
  or crash during the last step of making it left a cut-off audiobook
  that looked finished, and a re-make that failed at that step
  destroyed the good audiobook already there. It is now put together
  under a temporary name and swapped in only once complete, as every
  other book format already was. Cancelling during that step leaves
  the old audiobook untouched.

**Downloads can be stopped**

* Once a story download had started, nothing stopped it short of
  closing the program; a long FanFiction.net story takes ten minutes or
  more. The only stop button, Cancel render in the Add Story window,
  stopped audiobooks and nothing else.
* File > Stop downloads (Ctrl+., the same key as Stop reading in the
  reader) and the Add Story window's Stop button, which replaces Cancel
  render, stop everything in progress. The story being downloaded
  stops at the end of the chapter it is on; downloads still waiting
  their turn are dropped; a batch, series or author download stops with
  its current story and starts no more; an audiobook stops after the
  piece it is speaking; a running library update stops as its own
  Cancel would stop it. Nothing half-made is saved, and chapters
  already fetched are kept, so trying again carries on from there.
* The status pane says what was stopped. With nothing running it says
  so. The Stop button is always enabled, so it stays in the Tab order.
* A batch that is stopped ends with how far it got: saved, failed,
  stopped part-way and not started.

**Cancel in a library update stops the story being downloaded**

* Cancel used to drop the stories still waiting, report the update as
  cancelled and turn the window's buttons back on, while the story
  already downloading carried on to its last chapter. On
  FanFiction.net, at six seconds a chapter, that could be many minutes
  of chapter lines arriving after the update had said it was
  cancelled, and then the file was written anyway.
* That story now stops at the end of the chapter it is on. Its file is
  left as it was, the chapters already fetched stay in the download
  cache, and the next update carries on with it. The update says it is
  waiting for the story to stop, and only reports the update as
  cancelled once it has. The summary counts the story as stopped
  part-way, not as failed.
* A story started by hand that the update found already waiting in the
  queue, and so shared instead of queueing again, was cancelled along
  with the update. It is now left to finish.
* A site whose download code caught the stop and handed back the
  chapters it had would have had that short story saved over the book.
  A story stopped part-way is never saved.

## 2.20.12 — 2026-11-23

**An audiobook is no longer abandoned over a chapter the voices cannot speak**

* 2.20.11 stops a render when its voices stop working. It also stopped
  when a single chapter could not be spoken at all, for instance one in
  a language the chosen voices do not know. The voice service answers
  each piece of such a chapter with "no audio", and enough of those in
  a row were taken for the service being down. The book was then not
  made, where earlier versions made it with that chapter missing and
  said so. Only the service refusing requests or being out of reach,
  or a voice that is not installed, counts as the voices being out.
* A book whose first three chapters all come back with no audio is
  stopped there, with the reason, instead of every remaining chapter
  being tried.

**The update check explains GitHub's limit**

* GitHub answers 60 requests an hour from one internet connection
  without a sign-in, shared by every program and computer behind it.
  Past that it answers 403, which was shown as "Update check failed:
  HTTP Error 403". The message now says what is happening, when GitHub
  will answer again, and where the new version can be downloaded in
  the meantime. At launch it is one line in the status pane.
* Setting the environment variable `FICARY_SKIP_UPDATE_CHECK` skips the
  check at launch, whatever the preference says.

**Old audiobook chapter audio is cleared out**

* Every chapter of every audiobook ever made was kept in the cache
  folder, about 22 MB for each hour of audio, and nothing removed it.
  The cache is there so a render that failed part-way can carry on and
  a book can be made again when chapters are added; kept for ever, it
  took as much disk again as the audiobooks themselves.
* Chapter audio that no render has used for 30 days is now deleted at
  the end of a render, and the log says how many chapters and how much
  space. A chapter counts as used whenever a render reuses it, so a
  book that is still being added to keeps its audio.
* Nothing is deleted for the first 30 days after updating. Earlier
  versions did not record when a chapter was reused, so until then a
  chapter made long ago and reused last week cannot be told from one
  nobody has needed since.
* `FICARY_CHAPTER_AUDIO_KEEP_DAYS` changes the number of days.
  `forever` (or 0) keeps everything, as before.

## 2.20.11 — 2026-11-23

**The reader's app voice and soundscapes can play**

* On Windows, the download now includes the OpenAL sound library. It
  had been left out of every release, so in the in-app reader the App
  voice reading mode and soundscapes did nothing, whatever was
  installed.
* On a Mac, Ficary now finds the system's own OpenAL. It could not
  before, so the same two features were silent there as well.
* On Linux they use the system's OpenAL library (`libopenal1` on Debian
  and Ubuntu). The feature's description and the manual now say so.
* When sound cannot play, the reader says which thing is wrong: the
  audio feature is not installed, the sound library is missing, or no
  sound output could be opened, each with what to do about it. The old
  message named two causes at once and advised installing a feature
  the downloads already had.
* Pressing Play tries to start sound again before giving up, so
  speakers or headphones connected after the reader was opened are
  picked up without restarting.
* If the voice cannot speak at all, because the voice service refuses
  the request or the connection is down, the reader stops and says
  why. Before, it reported the chapter's sections as skipped, moved on
  to the next chapter and tried again, taking the reading position
  with it. A single section that fails is still skipped; three in a
  row end the chapter.
* The Edge voices now require edge-tts 7.3.1 or newer, because
  Microsoft's service has stopped accepting older versions. When
  running from source, reinstalling "Audiobook synthesis (edge-tts)"
  in Optional Features fetches a working one.
* `ficary --check-reader-audio` reports whether the reader can play
  sound on this computer, and what is missing if it cannot.
* Installing the reader's audio feature works with older versions of
  pip. Its requirement was written in a form they answer with "no
  matching distribution".

**The debug log no longer fills with story text**

* At the Debug log level, the LLM author's-note check copied the start
  of every paragraph it examined into the log. That was nearly the
  whole file: a megabyte for every thirty seconds of a download. The
  log keeps four megabytes, so one long story pushed out everything
  older, and with Debug selected the same lines poured into the status
  pane. It now logs only the paragraphs it flagged, which are the ones
  worth checking. Setting the environment variable
  `FICARY_LLM_LOG_PARAGRAPHS=1` brings the full copy back.
* The default log level, Info, never wrote these lines and is
  unchanged.

**The LLM author's-note check no longer hides its own failures**

* When the LLM provider turns a request away for a reason that applies
  to every request (no credit left on the account, a rejected API key,
  a model that does not exist), the check now stops after that one
  request and says why in the provider's own words. Before, it asked
  again for every remaining chapter, reported each one as "no A/N
  paragraphs found", and saved that as the chapter's result.
* Other failures (a busy provider, a slow model, an answer that cannot
  be read) skip the check for that chapter and try again on the next.
  After three chapters in a row the check stops for the rest of the
  book.
* The last status line of a download now says how the check went: how
  many chapters were checked and how many had notes removed, or how
  many went without the check, why, and that downloading the story
  again will check them.
* A failed check is no longer remembered. Results saved by earlier
  versions that say "no notes" are asked about once more the next time
  the story is downloaded from scratch, because some of them were saved
  failures. Results that did find notes are kept.
* Audiobooks follow the same rules. Before, a render asked the LLM
  again for every chapter however often it failed.
* A chapter the model declined to answer for, or whose answer was cut
  off, is reported as not checked instead of as clean, and the log says
  which it was.
* Anthropic's "overloaded" reply (HTTP 529) is retried like other
  temporary errors. A spent OpenAI quota is no longer retried, since
  waiting does not fix it.
* On the command line each status line now appears once. They were
  printed to both standard output and standard error, so a terminal
  showed every line twice and a screen reader read it twice. Status
  lines now go to standard output only.

**Audiobooks say everything, in the order it was written**

* Short narration is no longer moved or lost. To cut down on requests,
  any piece of narration under thirty characters ("Tom asked", "she
  said", "Two days later.") was added to the end of the nearest earlier
  narration, however many spoken lines stood in between. In a quick
  exchange the narrator read "Tom asked. said Margaret." before either
  line had been spoken.
* With scene dividers played as pauses, a short piece of narration
  near the start of a scene was not moved but dropped: nothing earlier
  in the scene was there to take it. A scene that opened "Two days
  later." lost the line, and so did every "he said" until the scene's
  first longer stretch of narration.
* Such narration now stays where it was written and is spoken on its
  own. A render makes more requests than before in dialogue-heavy
  chapters. Chapters already made keep the audio they have; a book has
  to be made again from scratch to pick this up.
* The narration after a quote no longer has a space before its full
  stop or comma ("Tom asked ." is "Tom asked.").

**An audiobook stops, and says why, when its voices stop working**

* When the voice service refused every request, or could not be
  reached, an audiobook render tried every piece of every chapter
  three times, showed progress as if all were well, and failed at the
  very end with "No chapter audio was generated". On a full-length
  book that took an hour or more. A render now stops once eight pieces
  of speech in a row have failed, says what went wrong and what to do
  about it, and keeps the chapters it had already made so the next try
  carries on from there.
* A connection that drops for a few seconds does not end a render.
  Unless the service is turning requests away outright, the failures
  have to go on for twenty seconds first.

**Royal Road, ScribbleHub, FicWad and MediaMiner downloads report and save as they go**

* A story from one of these four sites was fetched whole before any of
  it was reported. A long one showed "Downloading story..." and then
  nothing for minutes, after which every chapter line appeared at
  once. Chapters are now reported a few at a time, as they arrive.
* A chapter that failed part-way threw away every chapter fetched
  before it, so the next try started again from the first chapter.
  Chapters are now saved as they arrive, and the next try fetches only
  the ones still missing.
* A Royal Road story marked Inactive shows that as its status. It came
  out as "Unknown".

**The web page (Docker image) makes one audiobook at a time and cleans up**

* Audiobooks are made one at a time. Every request used to start
  straight away, and two renders together can need more memory than a
  small server has. A second request now waits its turn, and the page
  says how many are ahead of it. `FICARY_WEB_MAX_AUDIO_JOBS` raises
  the limit on a server with room to spare.
* A finished audiobook is removed from the server a day after it was
  made, and a failed one's files go at once.
  `FICARY_WEB_KEEP_AUDIOBOOKS_HOURS` changes how long. Before, every
  audiobook stayed inside the container until the container was
  replaced.
* The page tells a screen reader when an audiobook moves on: queued,
  waiting for another to finish, downloading the story, being made,
  ready to download, or failed and why. Each is said once. Before,
  nothing was announced and the progress had to be found and read by
  hand.
* The two forms on the page each have a heading, "Download a story"
  and "Make an audiobook".
* Asking for an audiobook the server has already cleared out says so,
  where it used to answer with a server error.
* A render cut short by the server restarting no longer leaves its
  files behind. The image keeps everything it writes while working in
  one folder and empties it at each start; `FICARY_WEB_WORK_DIR` moves
  that folder.
* The page keeps following an audiobook through a dropped connection
  or a server error. One failed check used to end the checking, and
  the page then said the job was lost when it was still being made.
  After several unanswered checks it says it has lost contact and
  keeps trying.
* Reloading the page, or opening it again later, picks the audiobook
  back up: its progress while it is being made, its download link once
  it is ready. Before, a reload lost sight of it for good.
* The page says how long the server will keep a finished audiobook.

**Smaller fixes**

* A search window opens even when its saved filters are damaged. A
  saved setting of the wrong shape, such as one written by a different
  version, stopped that site's search window from opening at all.
* Clipboard watch and Show Parts ask where to save, as every other way
  of starting a download does. With no library folder chosen yet, they
  saved into whichever folder the program was running from. Turning
  the clipboard watch on now asks for the folder first.
* A site gets one download at a time, however the downloads were
  started. A batch picked from an author page, a series or a voice
  preview used to run beside an ordinary download of the same site,
  and together they sent the site more requests than its limit allows.
  The status pane says when one download is waiting for another.
* Two messages pointed at menus that do not exist. "No library folder
  is configured (Settings → Library)" now names Library > Library...
  (Ctrl+L) and its Library folder box, and a failed Piper install
  points at the Status log in the main window, not at a "View → Status
  log" menu item.
* Command-line search results leave out what a site's listing does not
  give. Royal Road results read "by  | ... | Rated ?"; they now start
  with what is known, and chapters are written "5 chapters", not
  "5 ch".
* When LLM speaker detection is refused by the provider, the log line
  quotes the provider's message, not the raw error body.
* A log message that arrives after the window has closed no longer
  raises an error in the background thread that logged it.
* A watchlist poll started by hand while another poll is running says
  it is waiting for that one. It used to sit on "Polling..." for as
  long as the other took, which can be minutes when the background
  poll is downloading what it found.

## 2.20.10 — 2026-11-15

**The Docker image's web page can offer only BookNLP's small model**

* Setting `FICARY_WEB_BOOKNLP_SIZES=small` on the container takes
  BookNLP's large model off the web page's menu. The large model can
  need several gigabytes on a long chapter, more than a small server
  can spare. The desktop app is unchanged.

## 2.20.9 — 2026-11-15

**BookNLP and fastcoref speaker detection now actually help**

* BookNLP now sets who says each line. Its results were being read from
  the wrong columns, so until now an audiobook made with BookNLP sounded
  exactly like one made with the built-in detection. On test chapters it
  now gets noticeably more lines right than the built-in detection does.
  Character names come out as the story writes them ("Ashby-Lowe", not
  "Ashby - Lowe").
* fastcoref no longer names speakers after long phrases like "his
  grandfather and Red", and no longer reads lines of narration in a
  character's voice. 2.20.8 made fastcoref run again, but both problems
  made it worse than the built-in detection; it now does a little better.
* Characters a story never names, such as a shopkeeper, still get the
  built-in detection's guess under BookNLP.
* Speaker results saved by earlier versions are not reused, since they
  came from the broken code. The first time each book is turned into an
  audiobook again, its speaker detection runs again.

## 2.20.8 — 2026-11-15

**A Docker image of the web version, published with every release**

* Each release now also publishes `ghcr.io/matalvernaz/ficary`, a
  container image for 64-bit x86 and ARM servers. It serves a small web
  page that downloads a story as EPUB, HTML or TXT, or makes an
  audiobook of it in the background. See "On a server (Docker)" in the
  README.

**BookNLP and fastcoref speaker detection fixed**

* BookNLP loads on new installs. Since February 2026 a fresh install of
  it failed to load, because setuptools, a library it relies on,
  dropped the part BookNLP uses to find its own data files. Audiobooks
  then used the built-in speaker detection without saying so.
* fastcoref works. It fell back to the built-in speaker detection on
  every story: its results were read in the wrong form, and its last
  release can't load its model on current versions of the transformers
  library.

## 2.20.7 — 2026-11-11

**Search results show when each story was last updated**

* The Updated column in the search window is now filled in for
  FanFiction.net, Archive of Our Own, Royal Road and Wattpad, and in the
  erotica search for Literotica, Archive of Our Own and BDSM Library. Most
  other erotica sites already had it. The command line prints the same
  date after each result.
* The date is the day the story last changed, written year-month-day. A
  FanFiction.net story that was never updated shows its publication date.
  Royal Road shows the day of the newest chapter, and Wattpad the day the
  newest part was published.
* A series row shows the date of its newest part. With "Newest first" in
  the erotica search, a series now sorts by that date instead of dropping
  to the end of the list, and Literotica, Archive of Our Own and BDSM
  Library results sort by date along with the rest.
* Nifty results, and Wattpad results in the erotica search, stay blank:
  those listings give no dates.

## 2.20.6 — 2026-11-09

**FanFiction.net categories and communities can be browsed from search**

* The FFN search window now offers Stories, Communities, and Categories.
  Browse Books, Anime / Manga, and the other sections, then open any fandom
  from the complete directory. Fandoms sort by name or story count.
* Browse a fandom's communities by followers, story count, creation date,
  or staff count, or search community names and descriptions with relevance
  or creation-date sorting. General communities are included.
* Open a community to browse its stories by archive date, update date,
  publication date, reviews, favorites, or follows. Supported story filters
  remain available, and community URLs can be pasted directly into search.
* Load More preserves the selected scope and native ordering. Back restores
  the previous list, filters, selected row, and checked stories. Directory
  entries open with Enter or Open Selected; story entries download as usual.

## 2.20.5 — 2026-11-02

**The command line no longer stops on a title the Windows console cannot show**

*Command line*

* On a Windows console using an older code page such as cp1252,
  printing a story title or search result that held an arrow, CJK text
  or another character outside that code page stopped the program with
  an encoding error. A library update died at the first such title,
  often close to the end of the run, and search results failed the same
  way. Setting PYTHONUTF8 or PYTHONIOENCODING did not help the packaged
  build.
* Those characters now print as the nearest plain text instead: an
  arrow as "->", an accented letter the code page lacks as its base
  letter, and anything with no sensible stand-in as "?". Consoles that
  already use UTF-8 print every character exactly as before.

## 2.20.4 — 2026-09-23

**A library update now leaves a record of what failed**

*Update logging*

* An update reported its results only to the window showing them.
  Which stories were updated, which were already current, which failed
  and why: all of it lived in that pane and was gone once the window
  closed. Asking afterwards which stories had failed was unanswerable.
  The counts and every failure with its reason are now written to the
  log as well.
* A story whose chapter kept coming back "not found" logged a line per
  retry, and then nothing at all when it finally gave up. The last
  entry was an optimistic "attempt 4 of 5", which looked exactly like a
  story that recovered on the attempt after, because that was silent
  too. Both are now recorded: giving up says which chapter was not
  downloaded, and coming back says how many tries it took. A fetch that
  never had trouble adds nothing, as before.

These are the reason a run that reported several failures could not be
explained after the fact. Nothing about how updates work has changed;
what changed is that the outcome is now written down.

## 2.20.3 — 2026-09-23

**SubscribeStar stories can be checked for updates, and a failed check says why**

*Update checks*

* Stories from SubscribeStar were never checked for updates. The site
  had no way to report how many parts a serial has, so every check
  failed the moment it started. It now counts the creator's numbered
  posts for that story, which is the same list a download merges, while
  stopping short of fetching any of them.
* A failed check could report an empty reason: the line read "probe
  failed:" and stopped. That is the worst possible form for anyone
  reading the log, and it is what the SubscribeStar failure looked
  like, which is why the cause went unnoticed. A check that fails
  without an explanation now at least names the fault, and the
  unsupported-site case explains itself in full.
* Every site Ficary can download from is now checked against this. A
  site that can fetch stories but not report a chapter count means a
  library that quietly never updates, and nothing used to catch it.

*Browsing The Mousepad*

* The story sections added in 2.20.2 could only be reached by knowing
  the board's web address and pasting it in. Erotic Story Search now
  has a Browse The Mousepad button that opens the section list
  directly.

## 2.20.2 — 2026-09-23

**Stories from The Mousepad are tracked one by one again**

*Library tracking and update checks*

* Every story saved from The Mousepad shared a single slot in the
  library. The forum puts a story's identity in the topic number at the
  end of its web address, and that part was being discarded when the
  address was filed, so all of them reduced to the same entry. The first
  story downloaded held the slot and every one after it was recorded as
  a duplicate copy of that story rather than being tracked in its own
  right, which is why checking for updates never found anything: the one
  address left in the library named the forum, not a story.
* Topic numbers are now kept, so each story gets its own entry, its own
  chapter count, and a working update check. The three shapes a
  Mousepad link arrives in (the plain address, one followed out of a
  forum listing, and the readable permalink) all resolve to the same
  entry, so saving the same story from two different links no longer
  files it twice.
* **Existing libraries need one re-scan.** The collapsed entry cannot be
  repaired on its own because the topic numbers are not in it. Opening
  the library now removes that entry and says so in the log, naming
  every file it had absorbed. Run Scan (or "Import existing folder") once
  and each story is registered properly, with no downloading required.
* The same failure would have hit any future site that keeps a story's
  identity in the query part of its address. Every supported site is now
  checked against that, so a new one cannot be added with this fault.

*Downloading a whole Mousepad section*

* Pasting the address of a story section, such as the Stories forum,
  reported that it could not find a story there. A section is now
  recognised for what it is: it gets listed, and every thread in it is
  offered in the same tick-list picker an author page uses, so a whole
  section or any part of one can be fetched in a single go. Listing a
  large section takes about a minute and reports its progress as it
  goes; if the connection drops part way, what was listed is kept and
  says how far it got.
* Pasting the board's own address now shows the story sections it has,
  with a one-line description and a thread count for each, and asks
  which one to list. Four are offered: Stories, Story Requests, the
  Classic Story Library, and Experiences and Anecdotes. On the command
  line the same address prints that list and the address of each
  section.
* Searching The Mousepad from the Erotic Story Search window is
  unchanged, and still covers Stories and the Classic Story Library
  only. The other two sections hold requests and personal accounts
  rather than fiction, so they would crowd out real results; they stay
  reachable by choosing them directly.
* The story picker now has a Find box that narrows the list by title or
  author as you type. The largest section runs to over five thousand
  threads, which is not a list anyone can work through by arrow key.
  Stories already ticked stay ticked while the list is narrowed.

## 2.20.1 — 2026-09-16

**The desktop stays responsive under a screen reader, and a FanFiction.net hiccup no longer fails a story**

*Screen reader lag*

* Moving between controls with NVDA lagged badly while a library update
  ran. The Library window wrote every progress line into its status pane
  the moment it arrived: one per probed story, one per chapter, and a
  fast-path download reports several hundred chapters in the same
  instant. Each write was a separate hop onto the interface thread that
  the screen reader also had to observe, so every focus move waited
  behind the backlog. Progress lines are now queued and written ten
  times a second, the pane keeps its most recent five thousand lines,
  and the Optional Features installer log and the LLM dialog's action
  log work the same way.
* Every refresh of the main window's library list rebuilt the whole list
  and then moved the cursor to the first row. A refresh arrives whenever
  a download finishes, so a screen reader user reading the list was
  pulled to the top and re-announced each time. The list now keeps the
  row you are on, rewrites only the cells that changed when the same
  stories are still listed, and folds a burst of refresh requests into
  one. Typing in the search box applies the filter when you pause
  instead of rebuilding the list on every letter, and arrowing through
  the list no longer rewrites the details pane and the button labels
  twice per row.

*FanFiction.net*

* FanFiction.net sometimes answers a request for a chapter that exists
  with its "Chapter not found" notice, then serves the chapter a minute
  later. One such answer failed the whole story with "Could not find
  story text on page"; a single library update lost eleven stories to
  it in an hour. The notice is now retried with a growing wait, about
  two minutes in all, and only then reported, in words that say what
  happened and that the next update run will retry the story.
* When a FanFiction.net page has no story text, the log now quotes what
  the page says instead of the first four hundred characters of its
  stylesheet.

*Windows desktop*

* Version 2.20.0 started the desktop build as a console program and
  detached the console at launch, but left the standard output streams
  pointing at the console it had just left. Every message the shared
  command-line code printed afterwards raised "[WinError 6] The handle
  is invalid": the log filled with a failed auto-index after every
  download, and a download that failed for a real reason failed a
  second time inside its own error handler, hiding the reason. Those
  messages now go to the log instead, and a child process the app
  starts inherits working handles.
* A failed download in a library update now names its reason in the
  status pane, where before it said only "download failed (see log
  above)" with nothing above to see.

## 2.20.0 — 2026-09-15

**A stabilisation release: things that lost your work, quietly**

An outside audit went through the whole program and found fifty
confirmed defects. Every one of them is fixed here, along with several
more found while fixing them. The theme is silence: operations that
reported success while dropping a chapter, a setting, a backup or an
alert.

*Your files*

* Two different stories with the same title and author wrote to the same
  filename, and the second replaced the first. Ficary now checks which
  story a file holds before writing over it, and puts the newcomer
  beside it instead.
* Updating a story you had renamed exported under the templated name and
  then moved that file onto yours, destroying whatever unrelated book
  already sat at the templated name. An update now writes straight to
  the file it is updating. The same bug in the app's Update File left
  your renamed book untouched and quietly wrote a second copy.
* Updating a file while asking for a different format wrote the new
  format into the old file's extension, leaving a `.epub` that was
  really HTML. The requested format is now written beside the original.

*Your chapters*

* When an author inserted a chapter, every chapter after it shifted, and
  the cache served each one the text of the chapter that used to sit in
  that position. The result was a book with the new chapter missing and
  an old one duplicated. Fixed for Royal Road, FicWad, MediaMiner and
  ScribbleHub by keying the cache on the chapter's own address, and for
  FanFiction.net, MCStories, BDSM Library, TGStorytime, Giantess World,
  Adult FanFiction and StoriesOnline by checking the chapter's title
  before reusing it.
* ScribbleHub embeds only its most recent chapters in the series page.
  When the request for the full chapter list was blocked, those few were
  exported as a complete book, renumbered from one. Ficary now refuses
  the download and tells you to try again.
* A story from SubscribeStar's per-creator serials had no identity of
  its own: every serial by the same creator shared one, so the library
  collapsed them together and none could be updated. Each now has a
  stable identity and its own address.
* Text taken from a linked Google Doc was inserted into the book as
  markup, so any prose in angle brackets vanished.

*Your audiobooks*

* A chapter whose speech partly failed was written into the permanent
  cache as if complete, so the missing prose never came back. Incomplete
  chapters are no longer cached, the render says which chapters are
  short, and running it again retries them.
* Choosing an offline voice did not keep the text offline: when local
  synthesis failed, a segment fell through to a cloud voice. Synthesis
  now stays inside the providers you enabled.
* Cancel finished the book anyway. It now stops during preprocessing,
  speaker attribution, the introduction and the final assembly, and no
  longer hands back (or uploads) a book you asked it to stop making.
* Choosing LLM speaker attribution did nothing unless you had also
  enabled LLM note stripping. The two settings are independent now.
* Two audiobooks rendering at once shared one Cancel: whichever finished
  first disarmed the other. Each render has its own.
* Installing Piper failed on the package layout its own release uses,
  and afterwards a folder was accepted as the installed program.
* An unreadable voice map or accent list is set aside so you can fix
  the typo and rename it back. Two renders hitting the same broken file
  in the same second set it aside to the same name, and the second move
  erased the first rescued copy.

*Your reading*

* App-voice reading always restarted the chapter from the beginning.
  It now resumes where the voice stopped, and saves that position as
  you listen.
* Pressing Stop while the voice list was loading could start speech
  afterwards. Stopping, changing chapter, switching to your screen
  reader and closing the reader all cancel a pending start now.
* The reader picked the first voice in the catalogue regardless of the
  providers you had enabled or the language you read in. It now respects
  both and shows which service will receive the text.
* Finished chapters left their synthesised audio in the temporary folder
  for the life of the session.
* Choosing an ambient soundscape while another was still loading left
  silence.

*Your library*

* Restoring the oldest of your ten retained index backups deleted it
  before reading it, so the restore failed and the recovery point you
  chose was gone.
* Index backups taken in the same second were listed in an arbitrary
  order, so the list of recovery points was not really newest-first and
  the cleanup that keeps the ten most recent could discard the wrong
  one. Backups are now stamped to the microsecond.
* Two repairs run in the same second left "restore the last repair"
  picking between them at random, and the record of the newer one could
  be the one discarded when the list was trimmed.
* A rescan erased stories you had marked adult or abandoned.
* Repairing the library stamped a file's metadata as current without
  re-reading it, turning data that was known to be stale into data that
  was wrongly trusted.
* Cache cleanup deleted an entry outright when it could not move it to
  the recoverable folder, and two cleanups in the same second could
  delete the newer one. It now leaves anything it cannot quarantine in
  place and says so.
* Repairing a story whose file had been renamed dropped it from the
  library even though the renamed file was still tracked.
* Full-text search kept returning stories after they were moved or
  removed. Results now follow the library.
* Checking for silently edited chapters read them from the cache, so it
  compared stored text against itself and reported no edits.
* Long non-Latin titles produced filenames the filesystem rejected.
* A library sweep you cancelled reported "complete" with the counts it
  had reached, which read as a library that needed nothing.

*Your watches*

* Editing a watch while a poll was running was undone when the poll
  finished. Pausing one mid-poll re-enabled it.
* A failed automatic download was forgotten: the next poll saw nothing
  new and the error disappeared with it. Pending downloads are kept and
  retried.
* A notification that reached no channel started the quiet period
  anyway, so the alert was lost. Failed deliveries are held and retried,
  and the failure shows on the watch.
* Turning auto-polling off and straight back on during a poll left it
  switched on with nothing polling.
* Stories found by a watch were downloaded into whatever folder Ficary
  happened to be running in rather than your library, and without the
  Cloudflare solver or the newer site logins you had configured.

*Your settings*

* On Linux source and pip installs, no preference was ever saved.
  Everything appeared to work for the session and was gone at the next
  launch. Settings now live in `settings.ini` in Ficary's data folder,
  and a save that fails says so.
* Running Ficary from the command line read no settings at all, so a
  terminal download ignored your library folder, format and logins. It
  now reads the same settings the app writes.
* The AO3, ScribbleHub and SubscribeStar login fields had no height at
  all in the Preferences window at its normal size. Preference pages
  scroll now.
* Search windows opened narrower than their own filter rows, so filters
  on the right were drawn off the edge.
* Fetching your Audiobookshelf libraries froze the window for as long as
  the server took to answer, and saved the server address and token
  before you pressed OK, so Cancel did not undo them.
* Closing a search window while the search was running left the whole
  app blocked until restart.

*Privacy*

* Sending to Kindle did not check the mail server's certificate, so
  anything able to intercept the connection could impersonate your
  relay and collect the password along with the book.
* Debug logging wrote session cookies into the log file in full.

*Installing and running*

* The macOS build is for Apple Silicon but bundled Intel versions of
  ffmpeg and ffprobe, so building an audiobook failed on a Mac without
  Rosetta 2 installed.
* Running `ficary` with no arguments exited with a usage error instead
  of opening the window, which is what the manual describes.
* The minimum Python version is now 3.10, which is what the code and its
  dependencies have required for some time. The declared 3.9 could not
  import Ficary at all.
* Tagging a release no longer builds without running the tests first.
* New: `ficary --version`.

**Upgrading**

* The first update after upgrading re-fetches every chapter of stories
  from Royal Road, FicWad, MediaMiner and ScribbleHub. The chapter cache
  is now keyed on each chapter's address rather than its position, so
  existing entries no longer match.
* SubscribeStar serials downloaded before this release have a different
  identity now. Re-downloading one produces a new file rather than
  updating the old one, and its saved voice assignments do not carry
  over.
* ScribbleHub downloads now fail outright when the chapter list cannot
  be retrieved, where they used to produce a short book. This is
  deliberate: a failure you can retry is better than a book missing
  most of its chapters.
* Linux source and pip installs: preferences move to `settings.ini` in
  Ficary's data folder. Nothing was ever persisting at the old
  location, so expect to set your library folder, format and logins
  once more after upgrading. If the old location did somehow hold
  settings, they are copied across on first launch.

## 2.19.0 — 2026-08-09

**Downloads always go to the library**

* Preferences no longer has a "Default output folder". It was a second,
  separate copy of the library folder, and the two could drift apart.
  When the saved value ended up pointing somewhere outside the library,
  downloads stopped being sorted into fandom subfolders at all and piled
  up flat in whatever folder it named — a debug or staging folder, in
  the case that prompted this. The library folder set in the Library
  window is now the one and only place downloads are saved.
* If you had a default output folder set and no library folder,
  the upgrade turns that folder into your library folder. If you had
  both, the library folder is kept and the stale value is discarded.
* The Save-to box on the download form still works for sending a single
  download somewhere else, and it no longer persists. It starts at the
  library folder every time the app opens, so a one-off can't quietly
  become the permanent destination.

## 2.18.4 — 2026-08-07

**Updating a story only runs the LLM over the new chapters**

* Updating a file re-ran the LLM author's-note pass over every chapter
  already in it, not just the ones the update fetched. On a story with
  forty chapters that was forty classifications to add one, each of them
  re-confirming notes an earlier run had already removed. There is a
  cache meant to prevent this, but it could never hit: it is keyed on a
  chapter's text before notes are stripped, and a chapter read back out
  of an existing file is the version after. Chapters that come from the
  file on disk now skip the LLM entirely.
* The quick pattern-based pass still runs on those chapters, so a file
  imported from FanFicFare or FicHub still gets its obvious "A/N:"
  blocks cleaned up the first time ficary updates it.
* Tightened what counts as a chapter banner when deciding where a
  chapter's front matter ends. A paragraph opening "Chapter four had
  been the worst of them, she thought." was being read as a banner and
  dropped along with everything above it. It now has to look like a
  title — short, and leading with the chapter marker — rather than
  merely mention one.

## 2.18.3 — 2026-08-07

**Preferences no longer resets the save folder**

* Changing any setting in Preferences could silently move the Save-to
  folder back to whatever it was when the app last closed. Picking a new
  save folder on the main window and then visiting Preferences for an
  unrelated reason — the log folder, the log level — was enough to undo
  it, and downloads went to the old folder from then on. Preferences now
  reads the folder currently in the form.
* The knock-on effect was worse than the wrong folder: fandom auto-sort
  only runs when the save folder is inside the library, so a reverted
  folder outside it meant downloads stopped being filed into the library
  at all.

## 2.18.2 — 2026-08-03

**The update download says what it's doing**

* Installing an update used to go quiet at the end. The progress window
  reached "Downloaded 47 / 47 MB" and stayed there for the whole verify,
  extract and swap, which looks identical to being finished. It now says
  "Download finished. Installing the update." when the download ends, and
  a screen reader announces it.
* The download percentage is no longer read out. A screen reader already
  reports a progress bar in whatever way it has been set to — a beep per
  percent, spoken steps, or nothing at all — so the percentage was being
  announced twice, at a coarser interval than the reader's own, and to
  people who had turned progress reporting off on purpose. The bar still
  reports itself; the byte counts stay on screen.
* Cancel now says that it has been pressed and that it takes effect at the
  next download step, instead of only greying itself out.

## 2.18.1 — 2026-08-02

**MCStories searches are quick again**

* The full-text index added in 2.18.0 is gone, along with Search →
  Build MCStories Full-Text Index and `--mcstories-index`. Keyword
  search is back to matching titles, authors, tag codes and synopses.
  It finds less, and it finds it immediately. If a build was ever
  started, the index file it left behind can be deleted — it is
  `mcstories-fulltext.sqlite3` in ficary's cache folder, and it may be
  several hundred megabytes.
* A letter page that failed to load was retried a minute later, and
  every minute after that. When the site is throttling, all 26 pages
  fail together, so each search re-crawled the whole alphabet — and
  each failed page sat through a 30-second and then a 60-second retry
  before giving up, which is where the minutes went. Retries now widen
  after each consecutive failure, from a minute out to the normal
  six-hour refresh, and a page that comes back resets it.
* The letter pages also no longer wait through those retries at all,
  and no longer slow the other sites in a search when MCStories is
  throttling them. One attempt each; anything that fails is picked up
  by the retry above.
* The list of stories is kept between runs. It was held in memory
  only, so the first MCStories search after every start spent about 25
  seconds reading the site's 26 index pages, then threw the result
  away on exit — even though it stays usable for six hours. A restart
  now reads it back in a fraction of a second, and a page that was
  failing keeps its widened retry window rather than starting over at
  a minute.

**Updating a file no longer changes your download settings**

* Choosing a file to update pointed the Save-to box at that file's
  folder, and Save-to is remembered between runs — so updating one
  file in a scratch folder quietly sent every later download there.
* The same thing happened to the format dropdown: updating a .txt file
  set the format to txt for everything afterwards.
* Updates still rewrite the file where it lives, in the format it
  already is. They just don't change either setting any more.

## 2.18.0 — 2026-07-26

**MCStories keyword search can read the stories**

* MCStories publishes no search box, so ficary has always searched
  what its index pages list: a title, an author, tag codes and a
  one-line synopsis per story. That's well under 1% of each story's
  text, which is why a perfectly reasonable keyword could return two
  dozen hits from a 17,000-story archive and miss stories the word
  runs right through.
* Search → Build MCStories Full-Text Index (or `--mcstories-index`)
  indexes the story text itself, after which keyword searches match
  the prose. A full build fetches around 17,600 pages and uses about
  750 MB of disk. It saves as it goes, so interrupting it costs
  nothing — run it again and it picks up where it stopped.
* Body matches are added to the results, not swapped in: stories whose
  own synopsis uses the word still come first, and the rest follow
  ordered by how often the word actually appears. That ordering
  matters, because a common word can occur once in passing in
  thousands of stories, and those belong at the bottom.
* `--mcstories-index-status` reports what the index covers. Keyword
  searches now say which of the two they used, so a small result
  count is legible instead of looking like the archive came up empty.

**MCStories searches say when their index is short**

* That index is assembled from the site's 26 A–Z letter pages. If one
  of them failed to load, it was skipped and the incomplete result
  cached for six hours — every keyword and tag search silently lost
  roughly a thousand stories while still reporting a clean count, so a
  story that was plainly on the site appeared not to exist.
* Letter pages are now tracked individually. A page that fails is
  retried on the next search instead of poisoning the whole index, the
  25 that worked aren't re-fetched, and the search reports the gap
  next to its result count rather than passing a short answer off as a
  complete one. A page that returns something other than a story list
  (a challenge page, say) counts as failed too — previously it was
  trusted, because it arrived with a success code.

**Downloads say when they aren't added to the library**

* A finished download logged "Added to library index" when it was
  indexed and nothing whatsoever when it wasn't, so saving to a folder
  outside the library looked exactly like saving into it. Downloads
  now say why they were skipped — the folder is outside the library,
  no library is configured, that file type isn't indexed — and how to
  fix it.

## 2.17.0 — 2026-07-22

**Mac: one-click updates, just like Windows**

* The Mac build now updates itself. When a new version is available,
  choose Update Now and ficary downloads it, swaps itself out, and
  reopens — no more trips to the release page. Because ficary fetches
  the update itself, macOS shows no "downloaded from the internet"
  warning on the relaunch.
* Your settings and caches move out of the app itself into
  Library/Application Support the first time this version runs, so
  future updates can never touch them. Nothing to do on your end —
  the move is automatic and keeps everything you had.

**Interrupted updates now repair themselves**

* After every update, ficary checks on the next launch that every
  installed file matches what the update shipped. If an update was
  cut short — power loss, a crash mid-install — ficary says so and
  offers a one-click repair instead of limping along half-updated.
  The repair reuses the copy it already downloaded when possible and
  downloads fresh when not.

**Under the hood**

* The Windows update helper (ZipExtractor.exe) is now a pinned,
  hash-verified binary that includes upstream's fix for the app
  relaunching with administrator rights after an elevated update.

## 2.16.9 — 2026-07-22

**Royal Road title searches always start at relevance**

* Reopening the Royal Road search dialog restored the sort you last
  used (say, "Last update"), and a fresh title search under a
  non-relevance sort could push the exact match hundreds of fuzzy rows
  down. The dialog no longer restores a stale sort — every fresh
  Royal Road search starts at relevance, and you can still switch the
  sort within the open dialog. Companion to 2.16.7's discovery-list
  fix.

**Library scans see past cover-page boilerplate headings**

* The title fallback for third-party HTML files read only the file's
  first big heading and gave up when that was boilerplate like
  "Copyright Information", leaving the story misindexed. It now skips
  generic cover-page headings and takes the first real title heading.

## 2.16.8 — 2026-07-22

**Prologues no longer shift chapter numbering**

* A fic that opens with a Prologue (or any structural section —
  Interlude, Author's Note, …) used to have its first real chapter
  labelled "Chapter 2": headings were numbered by list position, and
  the Prologue consumed slot 1. Structural chapters are now unnumbered,
  so the chapter after a Prologue is labelled "Chapter 1", a chapter
  after a mid-book Interlude keeps the author's sequence, and exports,
  EPUBs, audiobook narration, and the reader all agree. Partial-range
  downloads (`--chapters 5-10`) still label chapters by their real
  numbers.
* Exports written before this fix carry the old numbering; their
  headings heal to the new scheme the next time an update merges new
  chapters into the file.

## 2.16.7 — 2026-07-21

**Royal Road title searches no longer disappear into Browse mode**

* Entering a title now always performs a title search, even when a
  discovery list such as Best Rated or Rising Stars was left selected from
  an earlier browse. Ficary previously sent the discovery-list request and
  silently discarded the typed title, so it returned plausible but unrelated
  rows and could omit the exact match. The GUI now resets Browse to Search
  when a title is entered; empty-query discovery browsing is unchanged.

## 2.16.6 — 2026-07-20

**Bulk update no longer provokes — or grinds against — Cloudflare challenges**

* Library-update probes now run behind the same per-site pacing the
  chapter downloads already honour. The probe sweep used to fire its
  requests back-to-back (the pacing gate only lived in the download
  and listing paths), and on FFN a few dozen unpaced probes were
  enough to flip Cloudflare into interactive-challenge mode for the
  rest of the run. FFN probes now pace at the proven-safe ~6 s
  cadence; sites without a rate-limit floor (AO3, Royal Road) sleep
  0 s and are unaffected.
* Per-site circuit breaker for interactive challenges. Once a site
  serves three consecutive challenged probes, the update stops
  contacting it: remaining probes and queued downloads for that site
  are skipped and reported as one aggregate line instead of hundreds
  of repeats of the same five-line guidance paragraph (previously
  printed up to three times per story — probe line, phase-3 line,
  and summary). Each doomed probe also burned 10–15 s of retries, so
  a 340-story FFN group could waste an hour after going shields-up.
  Skipped stories keep no ``last_probed`` stamp and retry on the next
  update.

## 2.16.5 — 2026-07-18

**Typed keywords are no longer lost on sites without a matching tag**

* Typing a single word that is also in the tag vocabulary (``bondage``,
  ``hypnosis``, ...) promotes the search to a tag search — unchanged,
  and still what gives tag-capable sites their much richer native tag
  listings. But promotion used to *clear the typed word*, so any site
  without that tag was silently dropped from the fan-out, and scoping
  the search to one such site degraded it to a recent-additions browse
  that ignored the word completely. Promotion is now non-lossy: sites
  with no native surface for the tag run the word as the keyword
  search it always was, so every site answers one way or the other.
* **MCStories tag searches return full listings.** Tag results now
  come from the whole-archive title index instead of the site's bare
  tag pages, so every row carries author, synopsis, and added-date
  (tag pages list only a title and code string). A tag and a typed
  keyword can also narrow each other now — the old path could only
  re-filter tag-page rows by title. The first search builds the index
  (~10 s); it's cached for six hours after that.

## 2.16.4 — 2026-07-17

**Letter fences (`ooo`) finally read as scene breaks — safely**

* Some authors bracket embedded letters and notes with a bare ``ooo``
  paragraph on each side. Those were deliberately excluded from scene-
  break detection — in isolation ``ooo``/``xxx`` can be a rating label
  or a line of prose — so they read (and were narrated) literally while
  everything around them was normalized. Now there's a second signal:
  when the **identical token appears as its own paragraph 3+ times
  across the story**, it's clearly the author's divider convention, and
  the "Mark scene breaks" pass converts it — ``* * *`` in text output, a
  silence pause in audiobooks. A one-off ``xxx`` rating label or a
  stray exclamation still stays untouched, and nothing changes at all
  with "Mark scene breaks" off.

## 2.16.3 — 2026-07-17

* The new chapter-notes preference is labelled **"AO3 chapter notes"** —
  AO3 is the only site with structured per-chapter note fields, so the
  setting's name now says which downloads it affects. (Every other
  site's exports were never touched by it; the label just makes that
  visible.)

## 2.16.2 — 2026-07-17

**Chapter notes are now your call**

* **New "Chapter notes" preference (and `--chapter-notes` CLI flag).**
  AO3 attaches structured note blocks to chapters — Chapter Summary,
  Notes, End Notes — and some authors use them on nearly every chapter.
  They're often worth keeping (warnings, glossaries, translation
  footnotes), so the default stays **Keep them in the chapter**. But now
  you can choose **Collapse them** — HTML output tucks each block behind
  a collapsed disclosure you can expand in place (EPUB/TXT/audio keep
  them inline; e-reader support for collapsible sections is too spotty) —
  or **Leave them out entirely**, which removes them from every format
  including audiobook narration. One caveat on leaving them out: if the
  author used numbered in-text footnotes, the little reference markers
  remain but point at nothing.
  Preferences → Downloads → "Chapter notes", next to the HTML layout
  choice.

## 2.16.1 — 2026-07-17

**Cleaner chapters from AO3 (and everywhere else)**

* **Scene-break dividers dressed up as headings are now demoted to real
  dividers.** Some authors mark their scene breaks up as h3/h4 headings
  for the centred styling (`oooP1ooo`-style part counters, `* * *`
  lines). As headings they flood a screen reader's heading list — one
  affected AO3 work had 373 of them against 48 real chapter headings.
  Every export format now rewrites them to a horizontal rule
  (`--hr-as-stars` then renders them as `* * *` as usual), so heading
  navigation is chapters-only. Real headings are untouched.

* **Ornament-wrapped part counters count as scene breaks everywhere.**
  `oooP1ooo`, `~*~ Part 2 ~*~`, `--- 3 ---` and friends are now
  recognised by the divider detector, including in audiobook narration —
  the TTS pauses instead of reading "ooo P one ooo" aloud. Bare `ooo` /
  `xxx` rating labels stay excluded, as before.

* **Google-Docs span clutter is unwrapped.** AO3 works pasted from
  Google Docs wrap every paragraph in bare `<span>` tags; exports now
  strip the wrappers so the output matches what every other site
  produces (and shrinks a little).

* **`--cf-solve` no longer opens a browser window when it doesn't need
  one.** With a saved browser profile, a quiet headless pass runs first —
  a still-valid clearance clears the challenge with no window at all (and
  no focus steal mid-task). The visible window only opens when the
  "verify you are human" step genuinely needs you.

## 2.16.0 — 2026-07-17

**Cloudflare "shields up" downloads that actually work (`--cf-solve` rebuilt)**

* **AO3 and other Cloudflare interactive-challenge sites now download by
  fetching the page in the browser you clear the challenge in.** The old
  approach — solve in a browser, then hand the cookie to ficary's
  downloader — could never work: Cloudflare ties the clearance to the
  exact browser (its TLS fingerprint), so a copied cookie is always
  re-challenged. Now, when `--cf-solve` is on and a site throws its
  "verify you are human" wall, ficary opens a real browser window; you
  clear it once; and *that same browser* hands the page straight to
  ficary to import. Nothing is copied or replayed. A persistent browser
  profile means a still-valid clearance is reused, so you're not
  re-challenged on every download.

* **Fixes the "[WinError 6] The handle is invalid" crash** that stopped
  the solver's browser from opening at all in the packaged Windows build:
  the browser now runs as a separate helper process (the optional-feature
  Python), which spawns cleanly, instead of inside the GUI app.

* On a challenge, ficary hands off to the browser **immediately** rather
  than grinding through ~75 seconds of retries that can't pass it first.
  The wait for you to click the checkbox is now up to 3 minutes.

## 2.15.4 — 2026-07-16

**Bug fix**

* **A solved Cloudflare challenge is no longer thrown away.** When the
  solver cleared a challenge, it tried to copy the resulting cookies
  into the download session with an `expires` field — but the HTTP
  library's cookie call doesn't accept one, so it raised and *every*
  clearance cookie was silently dropped ("rejected by jar"). The
  challenge was being solved and then discarded, so downloads stayed
  blocked even after you clicked through. The cookies are now applied
  correctly, so a cleared challenge actually takes effect (and cached
  clearance from a previous solve is reused without relaunching the
  browser). Regression tests now run against the real cookie jar instead
  of a mock that hid the mismatch.

## 2.15.3 — 2026-07-16

**Bug fix**

* **The Cloudflare solver now waits for you to finish the "verify you
  are human" step.** Cloudflare shows an automated browser the
  interactive checkbox, but the solver only gave it 30 seconds before
  grabbing cookies and giving up — nowhere near enough to find and click
  it with a screen reader, so it captured a cookie jar with no clearance
  token and the download stayed blocked even after you'd clicked
  through. It now waits up to 3 minutes and watches for the actual
  `cf_clearance` cookie (instead of a network-idle guess), so a
  challenge you solve by hand is picked up. Close the browser window to
  abort early; `FICARY_CF_SOLVE_TIMEOUT_S` overrides the wait length.

* **Logs open with a version banner** — "ficary X.Y.Z starting
  (Python …, frozen)" — so a shared log always says which build and
  Python produced it.

## 2.15.2 — 2026-07-16

**Bug fix**

* **The Cloudflare solver (`--cf-solve`) can load again.** The app builds
  had drifted to Python 3.13 while the optional-feature installer still
  sets up a Python 3.12 environment, so the solver's compiled dependency
  (greenlet, pulled in by Playwright) couldn't load — cf-solve reported
  "Playwright unavailable" no matter how you installed it, because the
  3.12 `.pyd` can't be imported by a 3.13 app. The builds are back on
  3.12 to match the installer, so a solver you've already installed works
  after this update — no need to reinstall it. (The three build workflows
  now carry a note to keep the two Python versions in lock-step.)

## 2.15.1 — 2026-07-16

**Logging + cf-solve diagnostics**

* **New "Log folder" setting (Preferences → Logging).** Point the log
  file at any folder — a synced or shared folder, say — instead of the
  default next to the app, so logs are easy to hand off. Leave it blank
  for the default; a bad or unwritable path falls back to it. Takes
  effect when you click OK.

* **"Optional Features…" button in Preferences.** The Downloads tab now
  has a button that opens the same installer as the Edit menu, right next
  to the Cloudflare-solver checkbox that depends on it — so you can
  install add-ons from where the setting actually lives instead of
  hunting through the menus.

* **Clearer Cloudflare-solver failures.** When `--cf-solve` can't start,
  the log now names the actual reason (e.g. a missing module) instead of
  a generic "install the extra" line, and points at the right place to
  install it — the **Edit menu → Optional Features** — noting that a
  frozen build needs a full restart after installing before the solver
  can load. (The old messages pointed at "Preferences", which was
  wrong.)

## 2.15.0 — 2026-07-16

**AO3 Cloudflare "shields up" handling**

* **When AO3 turns on Cloudflare's interactive challenge, downloads now
  fail fast with a plain explanation instead of grinding through retries
  and ending on a cryptic "Failed after N retries".** AO3 raises this
  "shields up" challenge under heavy load; it can only be cleared by
  running a real browser, so retrying with a different disguise never
  gets past it. Ficary now recognises the challenge (the
  `cf-mitigated: challenge` response), skips the slow 30-second retry
  rounds that can't help, and explains what's happening — usually it's
  temporary and simply trying again later works.

* **New "AO3 User-Agent" option, next to the existing AO3 cookie.** To
  download while shields are up, open the work in your browser (which
  passes the challenge), then copy both its `cf_clearance` cookie and
  its User-Agent into ficary. Cloudflare ties the cookie to the exact
  browser that solved the challenge, so the cookie only works when the
  matching User-Agent travels with it — that's why both are needed. Set
  them under Preferences ("AO3 cookie" and "AO3 User-Agent"), or on the
  command line with `--ao3-cookie` and `--ao3-user-agent` (or the
  `$FICARY_AO3_COOKIE` / `$FICARY_AO3_USER_AGENT` environment
  variables).

* **`--cf-solve` now opens a *visible* browser instead of a hidden
  one.** The Cloudflare solver used a headless Chromium, which
  Cloudflare's "under attack" mode (AO3 shields-up) fingerprints and
  blocks — so the solver often couldn't get through the very challenge
  it exists for. It now launches a real, on-screen Chromium with the
  automation give-aways stripped, which clears the challenge far more
  reliably; the window closes itself once it's done. There's now a
  Preferences checkbox — "Use the Cloudflare solver when a download is
  blocked" — so it can be turned on from the GUI, not just the
  `--cf-solve` command-line flag. Install the solver itself the same way
  as before (Preferences → optional features → "Cloudflare challenge
  solver", or `pip install 'ficary[cf-solve]'`). Set
  `FICARY_CF_SOLVE_HEADLESS=1` to keep it hidden on a machine with no
  screen.

* **Updating no longer makes you click "OK" after the download.** Once
  you chose "Update Now", the app still popped an "Update Complete" box
  and waited for a click before closing — even though the first prompt
  already said it would close and reopen on its own. That second click
  is gone: the update downloads, the app closes, and it relaunches
  without another prompt. (One prompt still appears if a download or
  audiobook render started *while* the update was downloading, since
  quitting would interrupt it.)

## 2.14.5 — 2026-07-11

**Bug fix**

* **Downloading an author page no longer makes the Add Story window
  vanish before the story list appears.** The window closed itself the
  moment Download was clicked; with the story picker about to open,
  keyboard focus could be left stranded on the library list behind the
  dialog, so a screen-reader user heard the window disappear and never
  found the list of stories to choose from. For author pages, AO3
  bookmarks, and Marked-for-Later links the Add Story window now stays
  open until the picker is answered: choosing stories starts the batch
  (and then closes the window), while cancelling returns to the window
  with the address still in place. Plain story and series links close
  it immediately, as before.

## 2.14.4 — 2026-07-11

**Bug fix**

* **The main window's library list now refreshes after a scan or update
  run from the Library window.** Previously that list kept showing the
  snapshot it loaded at startup, so stories you'd just scanned in —
  including their "Updated" dates — didn't appear until you restarted
  the app. Because the dates were missing from the on-screen rows,
  sorting by "Story updated" appeared to do nothing. The list now
  reloads when a scan/update finishes and when the Library window
  closes. (If you're on an older build: click Rescan in the main list,
  or reopen the app, to load the dates.)

## 2.14.3 — 2026-07-11

**Bug fixes (from a full code audit)**

* **"Update with Fresh Copy" now actually refetches every chapter.** It
  was still reading chapters from the on-disk cache, so a chapter the
  author had quietly edited came back as the old text. Fresh-copy pulls
  now bypass the cache entirely.
* **Downloads no longer fail outright when the cache folder can't be
  written.** On a locked-down or read-only home directory the chapter
  cache couldn't be created and that aborted the whole download; it now
  falls back to running without a cache and carries on.
* **Rescan drops stories whose files you've deleted.** The library's
  Rescan button merged instead of pruning, so a story deleted from disk
  lingered in the list forever; it now removes orphans (while keeping
  any file that merely failed to parse this pass).
* **Add Story window returns you to the library on Escape/close.**
  Dismissing it now moves focus back to the story list instead of
  leaving a screen reader stranded on a hidden control, and it no longer
  interferes with an OS log-out/shutdown.
* **Updated-date reads from more EPUBs.** The story's updated date and
  status are now recognised in EPUBs whose title page is named with a
  different capitalisation or folder path (some third-party EPUBs), so
  the new "Story updated" column fills in for them.
* **Cloudflare-challenge handling stops wasting its retries.** When a
  cached challenge cookie had gone stale, it was re-applied on every
  retry instead of rotating or solving; it's now tried once, then the
  normal rotation/solver path runs.
* Faster metadata reads on very large single-file HTML stories; sturdier
  library-index handling under concurrent writes and against a
  hand-corrupted index file; and multi-chapter downloads on the
  parallel-fetch sites reuse their connection instead of reconnecting
  per chapter.

## 2.14.2 — 2026-07-11

**New**

* **Sort the library by when the story itself was last updated.** The
  library list gains an "Updated" column and two sort options — "Story
  updated (newest first / oldest first)" — based on the last-updated
  date the source site reports for the story, not the file on disk.
  The date is read from the metadata block ficary writes into every
  export, is refreshed whenever an update merges new chapters, and
  shows in the details pane too. Clicking the Updated column header
  sorts newest-first.
* Existing libraries: run a **Rescan** once to populate the column for
  stories you downloaded before this release. Files whose source site
  doesn't report an updated date (or foreign files without one in
  their metadata) show a blank cell and sort to the end.

## 2.14.1 — 2026-07-11

**Add Story window (library-first, stage 2)**

* The download form — the URL box, format and export options, the
  Save-to folder, and the Download / Update / Watch Clipboard / Preview
  Voices buttons — moved out of the main window into its own **Add
  Story** window, opened from **File → Add Story** (Ctrl+D). The main
  window is now just your library list and a status strip, with nothing
  crowding the top.
* Start a download and the Add Story window steps aside, returning you
  to the library — where the status strip shows progress and the new
  story appears once it's saved. Press Escape or close the window to
  dismiss it any time; it keeps your entries, so reopening is instant.
* Update File is still on the File menu (Ctrl+Shift+F); clipboard
  watching now lives in the Add Story window.

## 2.14.0 — 2026-07-11

**Library-first main window (stage 1)**

* **Your library is now the centre of the main window.** The list of
  every downloaded story — with its search box, sort control, adult
  toggle, details pane, and per-story actions (open in reader, check
  for updates, re-export, mark adult/abandoned, delete) — is embedded
  directly in the main window instead of a separate browser window. The
  URL box and Download button sit above it as the "add a story" area,
  and the status log is now a compact strip along the bottom. Anything
  you download lands in the library and appears in the list right away.
* **Browse Library (Ctrl+B)** now jumps focus straight to that embedded
  list rather than opening a second window.
* Enter on a story opens it in the built-in reader, as before.

This is the first step of a larger shift to a library-centred design;
the download options above the list will be tidied in a later step.
Nothing about how downloads, updates, or the CLI work has changed.

## 2.13.11 — 2026-07-11

**Bug fixes**

* **Pasting a series or author link while the app is busy now says
  so instead of doing nothing.** If a search or batch download was
  running (series, author-page, and multi-pick downloads share one
  "busy" slot), clicking Download on another series link was silently
  ignored — no message, no log line — which read as "series links
  don't work." All of those spots now log a clear "busy with another
  search or batch" message, as does the Update button. Verified the
  Literotica `/series/se/<id>` paste path end to end (recognition,
  series listing, per-part download, merge into one book, export) and
  added a regression test covering the whole route.

## 2.13.10 — 2026-07-11

**Bug fixes**

* **Screen readers now announce the correct label on every Preferences
  field.** Labels were associated with the wrong control at the
  Windows accessibility layer: each field announced the *previous*
  row's label (or a nearby help paragraph), and the first field on
  each tab announced no label at all — so, for example, the
  SubscribeStar cookie box read as "ScribbleHub cookie" and the
  Audiobookshelf token box read as "Server URL". Every labelled row in
  Preferences is now built so the label genuinely belongs to its
  field, and a regression test walks all twenty fields the same way a
  screen reader does.
* **A failed chapter-cache write no longer kills the whole story.**
  During library updates on Windows, an intermittent "[WinError 6]
  The handle is invalid" from the chapter-cache folder (typically a
  sync client or antivirus briefly invalidating file handles) failed
  stories *after* all their chapters had already downloaded. Cache
  reads and writes are now best-effort: on failure the download
  carries on and at worst one chapter is re-fetched next run. If a
  download does still fail with a low-level OS error, the status line
  now names the exact file and line that raised it, so reports are
  diagnosable on sight.

## 2.13.9 — 2026-07-11

**Bug fixes**

* **Downloads respect your library instead of a folder inside the app.**
  On the portable Windows build, the Save-to box defaulted to a
  Downloads folder that resolved *inside* the app's own portable
  directory (a side effect of how the portable build relocates the
  home folder), so downloads ignored the library you'd chosen. There's
  no default location now: if you have a library set, downloads go
  there; if you don't, the first download prompts you to pick a library
  folder rather than silently saving somewhere useless. The Library
  window's folder pickers also no longer open inside the app folder.
* **Check for Updates now covers the separate adult library.** The
  update scan only probed the main library root, silently skipping
  every story in a configured separate adult-library folder. It now
  probes both, the same way Scan Library already scans both.
* **Update no longer skips stories on a transient handle error.** A
  low-level OS/socket error during a probe fetch — seen on Windows as
  "[WinError 6] The handle is invalid" — killed that one story's
  update outright. Those are now retried on a fresh connection like any
  other transport hiccup, so a passing glitch no longer leaves a story
  un-updated.
* **Preferences: cleaner screen-reader labels on the cookie fields.**
  The Webnovel / AO3 / ScribbleHub / SubscribeStar cookie boxes had
  their entire help paragraph set as the field's accessible name, so a
  screen reader read a wall of text instead of a short label. They now
  announce a concise name, with the explanation as help text.

## 2.13.8 — 2026-07-11

**New features**

* **Downloads are added to the library automatically.** A story saved
  into your library folder (or the separate adult folder) now enters
  the library index the moment the download finishes — it shows up in
  Browse Library and is tracked by Check for Updates immediately, with
  no manual Scan Library needed. Files saved anywhere else are left
  alone. Works from the app and the command line, including series
  merges and SubscribeStar story merges.
* **The library browser is sortable.** A new "Sort by" dropdown orders
  the list by title, author, fandom, format, library, or date added
  (newest or oldest first), and clicking a column header sorts by that
  column (click again to reverse). A new "Added" column shows when
  each story entered the library; the index now records that
  first-seen date, and it survives rescans. Stories indexed before
  this version show a blank Added date until re-downloaded — their
  original add date isn't known, and the browser doesn't invent one.

## 2.13.7 — 2026-07-10

**Bug fixes**

* **SubscribeStar downloads now sort into the Adult library folder.**
  The new SubscribeStar and ScribbleHub sites were missing from the
  library's site-identification table, so their downloads couldn't be
  attributed and fell through to fandom-based sorting (landing under a
  fandom folder instead of Adult). SubscribeStar is now routed to the
  Adult bucket, and ScribbleHub — an original-fiction site — to the
  Original Works bucket, alongside Royal Road. Webnovel, which had the
  same missing-identification gap, is now recognised too. A test pins
  every downloadable site to the identification table so a future new
  scraper can't reopen this.

## 2.13.6 — 2026-07-10

**New features**

* **SubscribeStar creator pages work in the GUI like author pages.**
  Paste a creator URL (or download one on the CLI) and ficary lists the
  creator's serials in the story picker — each entry a whole story, not
  a loose pile of posts. Pick one and its parts download merged into a
  single file, the same "pick a work, get the book" flow every other
  site's author page uses. (Previously a creator URL only worked via
  the `--subscribestar-story` CLI flag, which still works.) The
  SubscribeStar cookie set under **Preferences → Downloads** is applied
  throughout, so this needs no command line.

## 2.13.5 — 2026-07-10

**Bug fixes**

* **SubscribeStar: stories written straight into the post now download.**
  The first cut only handled creators who link a Google Doc per part;
  a creator who writes the prose directly in the post (the more common
  style) had every part silently skipped. Posts now use their inline
  text when there's no linked doc, and the post title is read from any
  heading (not only an `<h1>`). Locked posts you can't access are
  skipped cleanly instead of derailing the run, and a creator who
  doesn't number posts `Pt.N` / `Chapter N` now gets a clear message
  pointing at single-post downloads rather than an empty result.
* **ScribbleHub: long serials are no longer truncated.** The chapter
  list is fetched by walking the table-of-contents pages to the end
  rather than reading only the first, so a story whose contents span
  multiple pages downloads in full.

## 2.13.4 — 2026-07-10

**New features**

* **SubscribeStar is now supported.** A creator on subscribestar.adult
  posts serialized chapters as numbered "Pt.N" posts, each linking a
  Google Doc with the chapter text. `--subscribestar-story "TITLE"`
  with a creator URL walks the creator's whole feed, keeps the posts
  whose title matches, fetches each part's Google Doc, and merges them
  in part order into one work — for example:
  `ficary --subscribestar-story "From Soccer to Sucker" --subscribestar-cookie "$COOKIE" https://subscribestar.adult/<creator>`.
  A single `subscribestar.adult/posts/<id>` link downloads that one
  post on its own. The feed is subscriber-only, so a logged-in browser
  cookie is required (`--subscribestar-cookie`, a SubscribeStar box
  under Preferences, or `$FICARY_SUBSCRIBESTAR_COOKIE`); the linked
  Google Docs (native docs and uploaded Word files alike) export
  without Google sign-in. Because a story can be spread across sites,
  the parts a creator posts to SubscribeStar can be combined by hand
  with the same story's earlier chapters from a site like Literotica.

## 2.13.3 — 2026-07-10

**New features**

* **ScribbleHub is now supported.** Paste a ScribbleHub series link
  (or an id) and ficary downloads the whole story, pulling the full
  table of contents — not just the recent chapters the series page
  shows — from the site's chapter-list endpoint. Author profile links
  list that member's series. ScribbleHub sits behind Cloudflare, so
  fetching relies on either the optional Cloudflare solver or a
  browser cookie: a new `--scribblehub-cookie` flag (and a ScribbleHub
  cookie box under Preferences) accepts a logged-in `Cookie:` header,
  which clears the challenge and unlocks members-only and mature
  chapters. Reads `$FICARY_SCRIBBLEHUB_COOKIE` when the flag is
  omitted.

## 2.13.2 — 2026-07-10

**Bug fixes**

* **Literotica keyword and title search works.** Searching Literotica
  for anything but a single tag word came back empty, because the
  search converted the whole query into one tag slug and looked it up
  on the tag-browse pages — so a multi-word title like a specific
  series name matched no tag and returned nothing. A free-text query
  with no category now runs a real full-text search against
  Literotica's search service and finds stories by title, author, or
  wording; series parts still collapse into a single result. Tag and
  category browsing are unchanged. (Literotica's search service
  occasionally answers with an empty throttle page; ficary now detects
  that and retries, rather than reporting no results.)

## 2.13.1 — 2026-07-10

**New features**

* **Adult and abandoned stories can be managed per story from the
  library browser.** Every story's details now state whether it's
  filed as adult and whether it's marked abandoned. A Mark Adult /
  Mark Not Adult button sets an explicit per-story override that wins
  over the automatic site-and-folder guess — so a mainstream story
  that landed in the adult bucket (or an explicit one the rules
  missed) can be corrected in one click. A Mark Abandoned / Revive
  Story button retires a dead work-in-progress from update checks
  immediately — no waiting for the age-threshold sweep — or brings a
  revived story back into the probe queue. Both act on the library
  index only; no files are moved or deleted.
* **Abandoned-story review is a menu item.** Library → Manage
  Abandoned Stories... (Ctrl+Shift+A) opens the review/revive dialog
  directly; previously it was only reachable through a button inside
  the Library window.

**Improvements**

* **Help text across the desktop app.** The download form, library
  window, library browser, and abandoned-stories dialog now describe
  what each field, checkbox, and button does — shown as hover
  tooltips, and exposed as accessible help text so NVDA and JAWS can
  read the description on request. The Library menu items carry
  status-bar descriptions too.

## 2.13.0 — 2026-07-10

**Search results now show each story's summary and word count wherever
the site publishes one.** Most of the erotica archives were returning
bare title lists — 14 of 20 sites left the summary pane empty and 18
never filled the Words column, even where the listing pages carry the
data. Every site's listing markup was re-captured and re-parsed:

* **Real synopses in search results** on Adult-Fanfiction,
  StoriesOnline, Lushstories, SexStories, TGStorytime, Chyoa,
  GiantessWorld, MCStories (What's New), ReadOnlyMind, and the
  Literotica site browse. Sites whose listings genuinely carry no
  synopsis (Nifty's file archive, the XenForo forums' thread lists,
  GreatFeet) are unchanged — the data doesn't exist there.
* **Word counts in search results** where the site publishes one:
  exact counts on StoriesOnline and GiantessWorld, site-rounded
  counts on Lushstories, and fixed parsing on ReadOnlyMind (serial
  and in-progress stories previously lost their count). Royal Road
  author listings estimate from the site's page counts, marked
  with ``~``.
* **Richer rows across the board**: real titles on the XenForo story
  forums (previously reconstructed from URL slugs, losing
  punctuation), authors, chapter counts, completion status, native
  ratings, and last-update dates that feed date sorting.
* **The author/works picker now shows summaries** for
  Adult-Fanfiction, StoriesOnline, Literotica, Royal Road,
  MediaMiner, and FicWad — plus word counts where the author page
  lists them. Royal Road author scraping now reads the profile's
  Fictions tab, which also fixes multi-fiction authors listing only
  one work.
* **Keyword search fixed on ReadOnlyMind and Chyoa**: both sites
  filter server-side, but results were being re-filtered locally by
  the literal query string, silently dropping most relevance hits —
  ReadOnlyMind keyword searches usually returned nothing.
* **Downloaded-story metadata**: Chyoa re-downloads no longer lose
  the author and summary on cache hits; Fictionmania stories whose
  reader page is broken (the plain-text fallback path) now pull
  title, author, and synopsis from the site's Story Details page;
  MCStories and Royal Road downloads record the site's own word
  count in the export header instead of a local count.
* **BDSM Library listings report the outage honestly**: the site's
  listing backend went dark in July 2026 (search died first, browse
  followed). Browsing it now reports a site failure instead of a
  silent zero-result page, matching the clear error downloads have
  raised since 2.11.0 — the whole site is broken at the source.
* MCStories browse results no longer include the site's navigation
  links as bogus rows, and stories updated in consecutive weeks are
  no longer listed twice.

## 2.12.5 — 2026-07-10

**Bug fixes**

* **Mousepad downloads no longer export the comments instead of the
  story on mangled threads.** Some old threads lost their original
  first post to a moderator split, leaving a *reader's reply* as the
  thread's first post and registered starter — so the author filter
  kept the commenter's posts and dropped the whole story (a reported
  thread exported 13 thank-you comments, 347 words, instead of the
  real 54 chapters and 151k words). The story's author is now
  identified as whoever wrote the bulk of the thread's words, with
  conservative thresholds so a chatty commenter can never hijack a
  normal thread. Re-download an affected story to repair it.
* Plain-text "Chapter 12" / "Part 3" opener lines now become chapter
  titles too (previously only bold or ``#``-style headers were
  lifted), keeping the author's own numbering audible in the table
  of contents.

## 2.12.4 — 2026-07-10

**Bug fixes**

* **Browsing a single site can't be silently emptied by a leftover
  tag anymore.** The search window remembers your last session's
  filters, including the Tags box — so scoping to one site and
  hitting Search could return nothing if a stale tag the site
  doesn't carry was still in the box. With one site explicitly
  picked, tags the site doesn't cover now fall back to the site's
  normal listing instead of zero results.

## 2.12.3 — 2026-07-10

Changelog copyedits — release-note wording tightened across several
past versions; no code changes.

## 2.12.2 — 2026-07-10

**Bug fixes**

* **Downloads from six erotica sites now sort into the Adult library
  folder like the rest.** BDSM Library, The Mousepad, ReadOnlyMind,
  Giantess World, Chastity Mansion, and TicklingForum were missing
  from the library's site-identification and adult-routing tables, so
  their stories landed under Misc or category-named fandom folders — and
  the library index couldn't attribute their source site at all. Both
  tables now cover every erotica site, and a test pins the two lists
  to the scraper registry so the next new site can't repeat this.

## 2.12.1 — 2026-07-10

**Bug fixes**

* **URL canonicalisation is idempotent on garbage input.** Feeding a
  non-URL string like ``0 ?`` through the normaliser twice produced
  two different keys (a trailing space survived the first pass),
  which could make the clipboard watcher or a library index rebuild
  treat one entry as two. Found by the property-based fuzz suite;
  no real story URLs were affected.

## 2.12.0 — 2026-07-10

**New features**

* **Four new erotica sites.** All verified live end-to-end (search →
  download → chapters):
  - *ReadOnlyMind* — a story archive with precise hashtag coverage
    across the search vocabulary. Results carry real word counts and
    last-updated dates (so the "Newest first" sort works natively),
    and serials download with their real part titles.
  - *Giantess World* — a ~49k-story archive; newest-first browse
    with full pagination.
  - *Chastity Mansion* — the board's Member Fiction forum
    (~800 threads).
  - *TicklingForum (TMF)* — the board's main story forum.
  The three forum-backed sites share one XenForo engine with Dark
  Wanderer: a story is a thread, chapters are the thread starter's
  posts, other members' replies are dropped, quoted text is stripped.
* **Every site can now be browsed bare — pick a site, pick a sort,
  hit search.** No query, tag, or category needed: each site's
  natural listing is the default (Literotica's new-stories page,
  MCStories' What's New, Lush's recent index, AO3's top explicit
  works, Wattpad's adult tag, forum story sections, and so on).
  Works in the GUI (site dropdown alone) and the CLI
  (`--site erotica --erotica-site readonlymind --sort date`). The
  only exceptions are AFF, which genuinely has no site-wide listing
  (fill in the fandom), and BDSM Library while its backend is down.

**Bug fixes**

* **MCStories free-text search actually searches now.** A query
  without a tag used to fetch the A-Z index hub — 26 letter links,
  zero stories — and return nothing; it now searches the What's New
  listing.
* Story-identity URLs for the new sites normalise properly (chapter
  and page variants collapse to one story), so library dedupe and
  mirror detection treat them like every other site.

## 2.11.0 — 2026-07-10

**New features**

* **The erotica search now works from the command line.** `--site
  erotica` fans out across every archive, with `--tags bdsm,hypnosis`
  for tag browsing (no query needed), `--erotica-site mousepad` to
  scope to one site, and `--sort date` for newest-first. Result rows
  show each hit's site and last-updated date.

**Bug fixes**

* **Literotica stories no longer arrive chopped into fake "Page N"
  chapters.** Literotica splits a submission across ?page=N URLs at
  arbitrary length breaks — mid-scene, not at story beats — but the
  downloader treated every page as a chapter. A submission is now one
  merged chapter; real chapters (series parts) still come through the
  series flow, one chapter per part. Previously-cached page-chapters
  are ignored rather than mistaken for whole stories, and checking a
  Literotica story for updates no longer costs a network fetch.
* **Four erotica-site searches came back from the dead** (full live
  audit of all 16 sites):
  - *Fictionmania* rebuilt their site and killed both listing pages
    ficary used; search now reads their RSS feed — and gains author,
    synopsis, and date-sort support in the process. Downloads also
    picked up story titles and authors again (the new page layout
    broke both).
  - *Chyoa*'s browse page moved; tag browses now use their real
    category pages (mind-control, bdsm) and everything else lands on
    the trending listing.
  - *Dark Wanderer*'s guest search was disabled server-side and the
    old browse leaked community threads ("Personals", "Off Topic")
    into results; both paths now walk the Author's Den story forum.
  - *Nifty* switched its directory links to absolute paths, which the
    parser silently missed.
* **BDSM Library downloads fail with an honest error now.** The
  site's story database is currently serving blank pages for every
  story (verified site-wide); instead of exporting a 0-chapter file,
  ficary says the site is broken upstream.

## 2.10.1 — 2026-07-10

**Improvements**

* **Mousepad downloads now label the author's asides and drop their
  comment replies.** A post's leading header line (bold or ``#``
  style) becomes the chapter title, so interludes and author's notes
  are audible in the table of contents — "Chapter 30. Author's
  Confession" — instead of anonymous "Chapter 30". A post is skipped
  outright only when two signals agree it's a reply to a commenter:
  it opens by quoting someone other than the author *and* has under
  60 words of its own. Skipped posts are logged and listed in the
  story's metadata, so nothing disappears silently.
* **Quoted text in Mousepad posts renders as a proper quotation.**
  Tapatalk hands quotes back as raw ``[quote]`` BBCode; exports now
  show an attributed blockquote instead of the bracket tags.

## 2.10.0 — 2026-07-10

**New features**

* **The Mousepad is now a searchable, downloadable erotica site.** The
  story forum at tapatalk.com/groups/themousepad joins the
  unified Erotic Story Search (site slug `mousepad`). Tapatalk hides
  the website itself behind a Cloudflare challenge, so ficary talks to
  the same XML-RPC API the Tapatalk mobile app uses — no account
  needed. Because the source is a forum, a story is a thread: the
  downloader keeps only posts written by the thread's author, so the
  reader comments interleaved between chapters never end up in the
  export. Both fiction sections (Stories and the Classic Story
  Library) are covered, and Load More walks the full topic list —
  all five-thousand-plus threads are reachable, newest activity first.
* **Erotica results can now be sorted newest-first.** A new "Sort by"
  dropdown in the Erotic Story Search window switches from the usual
  site-grouped order to date order using each row's last-activity
  timestamp, and a new "Updated" column shows the date on every row.
  Forum listings carry dates on every row; the archive sites don't
  expose them, so their rows follow after the dated block. Load More
  re-sorts the whole accumulated list, keeping one global date order.
* **Query searches on listing-windowed sites no longer stop early on
  a quiet page.** A term that matched nothing in a site's newest
  window used to mark that site exhausted, hiding older matches from
  Load More. The fan-out now tells "nothing survived filtering on
  this page" apart from "walked past the end of the listing" and
  keeps the site eligible for deeper pages.

## 2.9.4 — 2026-07-09

**Bug fixes**

* **FanFiction.net downloads via the FicHub fast path are no longer one
  giant wall of text.** FicHub hands each chapter back with its
  paragraphs wrapped in a container element, unlike a direct scrape, and
  the difference broke everything that reads the chapter
  paragraph-by-paragraph: every chapter collapsed into a single run-on
  line, and author's-note stripping silently did nothing because it
  couldn't see the paragraph structure to work on. FicHub chapters are
  now flattened on the way in, so paragraphs, scene breaks, and note
  stripping all behave exactly as they do for a direct download (this
  also unblocks the LLM author's-note backstop on FicHub-sourced fics).
* **Chapters no longer open or close on a stray scene break.** When note
  stripping removed an author's note at the very top or bottom of a
  chapter, the `* * *` divider that had separated it from the story was
  left stranded there. Those orphaned edge dividers are now cleaned up;
  interior scene breaks are untouched.

## 2.9.3 — 2026-07-08

**Bug fixes**

* **Tag searches now return everything the sites have, not a sliver.**
  Search was quietly keeping only 8 stories per site from each page it
  fetched and throwing the rest away — and because Load More moved every
  site to its next page, the discarded stories were skipped for good, not
  shown later. A broad tag search that previously topped out at 56 results
  now returns over 400 on the first view, with Load More continuing from
  there (MCStories alone had 600+ unreachable stories on one such tag).
* **Load More now works properly on sites with a single listing.** Sites
  like MCStories, Nifty, and Wattpad publish one long list rather than
  pages. Load More used to re-fetch the same list and show nothing new;
  it now steps through that list in order and correctly reports when a
  site has nothing left.

## 2.9.2 — 2026-07-08

**Bug fixes**

* **Tag searches find far more stories again.** A broad tag search was
  coming back nearly empty because three sites were silently contributing
  nothing. Literotica redesigned its story listings and the old reader
  matched nothing on the new pages; Archive of Our Own started blocking the
  browser disguise the search used (it now falls back to a different one);
  and StoriesOnline lists stories under two different link styles but only
  one was being read, so most rows were dropped. All three now return full
  results — the same search went from 35 stories to 56.
* **A site that fails during search now says so.** Literotica and Archive
  of Our Own errors were swallowed and shown as "0 results" as if the
  search had worked; failures now show up in the per-site summary.
* **BDSM Library tag search is reported as broken rather than empty.** The
  site removed its public story search, so tag searches there can't work
  anymore. Instead of a quiet zero, the per-site summary now marks it as
  failed. (Stories already in your library still download fine.)

## 2.9.1 — 2026-07-07

**New features**

* **Choosable classic HTML layout.** HTML exports can now use a "classic"
  title page — the flat `Label: value` header and plain page title of the
  old browser-based downloaders — instead of the modern layout. Pick it per
  download with `--html-style classic`, or set a default under Preferences.
  Modern stays the default, and either way the file still re-imports cleanly
  in the library scanner.

**Bug fixes**

* **The update dialog's changelog is no longer blank.** When an update was
  available, the "changes since your version" box showed nothing. Those notes
  are pulled from each GitHub release's description, and the descriptions were
  never being filled in — so there was nothing to show. Releases now carry
  their changelog notes, and the update prompt shows what actually changed.
* **The leftover `ffn-dl.exe` is cleaned up after the rename.** When the app
  was renamed from ffn-dl to Ficary, a compatibility copy named `ffn-dl.exe`
  was kept beside the real program and re-created on every update. It's no
  longer part of the download, is removed automatically the next time Ficary
  starts, and installs still running under the old name are switched over to
  `ficary.exe` on their next update.

## 2.9.0 — 2026-07-06

**New features**

* **Library browser.** A new Browse Library window (Library menu, or Ctrl+B)
  lists every story your last scan indexed, with a live search box and a
  screen-reader-navigable list — arrow through it and the details pane below
  reads out title, author, fandom, format, file path, and source URL. Press
  Enter (or Open in Reader) to start reading the selected story; the other
  buttons check it for updates, re-export it to another format, copy its file
  path, or delete it from disk. The Library window has an Open Story Browser
  button too.
* **Separate adult library.** Adult-only downloads (Literotica, AFF, and the
  other adult sites) can now go to a completely separate folder — a different
  drive, an unsynced or encrypted location, wherever — instead of an Adult
  subfolder inside your main library. Set it as "Adult library folder" in the
  Library window. The browser tracks that folder as its own library and hides
  adult titles until you tick "Show adult", so the content stays off-screen by
  default. Scan Library scans both locations in one pass.

## 2.8.1 — 2026-07-06

**Bug fixes**

* **The Download button works again.** Since 2.7.0, clicking Download or
  Update in the desktop app did nothing at all — no error, no progress, no
  output — for every kind of link: single stories, Literotica and AO3
  series, and author pages. The "Preferences → Downloads" reshuffle in
  2.7.0 moved the FicHub, combine-series, and cookie settings into
  preferences, but the code that snapshots your settings at the start of a
  download reached for the preferences module without importing it. That
  crashed on the very first step of every download, and the window
  swallowed the error silently. Restored the import; single downloads,
  series merges, and author-page grabs all start again.

## 2.8.0 — 2026-07-05

Audit round 11: one workflow request plus a batch of verified fixes.

**New features**

* **The update prompt now shows everything since your version.** When an
  update is available, the dialog lists the release notes for every
  version between the one you have and the newest — not just the latest
  release — in a scrollable, screen-reader-navigable pane. If you skipped
  a few releases you can see the whole story before deciding. (This only
  takes effect for updates made *from* this version onward; older clients
  never fetched the intervening notes.)

**Bug fixes**

* **Unattended updates keep your AO3 / Webnovel login.** The watchlist
  auto-downloader and the library "Check for Updates" flow rebuilt their
  download settings from your preferences but dropped the saved AO3 and
  Webnovel session cookies — so a restricted or adult-only work that
  downloaded fine by hand would silently re-fetch the login/age-gate page
  on every automatic update. Those flows now carry the cookies (and your
  FicHub, attribution, and speech-rate settings) the same way a manual
  download does.
* **Audiobook auto-downloads no longer crash on the speech rate.** The
  saved speech-rate setting reached the audio pipeline as text instead of
  a number, so a watchlist auto-download in audio format failed with a
  `TypeError` the moment a line carried an emotion cue. The value is now
  a proper integer everywhere.
* **`--doctor-restore-last` can always undo the last heal.** The pre-heal
  snapshots lived in the rolling index-backup pool, which prunes to a
  fixed depth — so routine `--heal`/`--restore-index` runs could delete
  the exact snapshot a still-current manifest pointed at, leaving nothing
  to restore. Heal snapshots now live with the manifest that owns them,
  the recovery manifest is written *before* anything is dropped (a crash
  mid-heal still leaves a usable restore point), and the watchlist heal is
  skipped if its snapshot couldn't be taken. `--doctor-restore-last` also
  exits non-zero when every referenced snapshot is missing instead of
  reporting a silent success.
* **The full-library doctor's stat-cache refresh sticks.** In the
  combined `--doctor` pass the "refreshed N stat cache(s)" fix was written
  to a discarded copy of the index, so every later `--update-library`
  kept re-parsing the same files. It now updates the index that actually
  gets saved.
* **Failed watchlist auto-downloads are reported, not swallowed.** A
  blocked, rate-limited, or locked auto-download used to show up as a
  "new chapters" success with nothing saved; it now surfaces the failure
  on the watch and in the notification.
* **EPUBs keep ampersands in the text.** A chapter whose text ended in a
  bare `&` followed by letters (e.g. `AT&T`, `Q&A`) could have the `&`
  silently dropped during EPUB assembly. Bare ampersands are now escaped
  before parsing, so the text survives intact.
* **AFF & SexStories author pages: the member's real stories, or none.**
  v2.7.0's Adult-FanFiction and SexStories author-page scraping read the
  wrong part of the profile — AFF returned the member's *Story
  Recommendations* and *Current Reading*, SexStories returned their
  *Favorites* — i.e. other people's stories, listed as the member's own.
  AFF now pulls the member's actual *Stories Written* from the site's
  per-fandom endpoint (the profile loads them by script), so you get their
  real works across every fandom. SexStories exposes no per-author works
  list anywhere, so its author scraping is now honestly reported as
  unsupported (like BDSM Library) instead of returning favorites. An
  unsupported author page now prints a clear message rather than, on the
  CLI `--author`/`--bulk` paths, crashing.
* **Interrupted foreign-format downloads resume.** A non-ficary file
  (FanFicFare/FicHub/FLAG) with a recorded pending chapter count but a
  zero local count was skipped as "chapter count unknown" instead of
  finishing its owed download. The pending count is now honoured.
* **Abandoned stories with owed chapters finish.** A story marked
  abandoned that had genuinely-new upstream chapters was skipped; it now
  gets the same pending-download bypass a `Complete` story does.
* **A shortened autopoll interval takes effect promptly.** Changing the
  watchlist poll interval while autopoll was running didn't reach the
  sleeping worker until the old (possibly hour-long) interval elapsed. The
  worker now re-reads the interval within a minute.
* **Watchlist auto-downloads can't trip a rate-limit ban.** An automatic
  download now goes through the same per-site queue as manual and library
  downloads, so it can't hit a site (FFN especially) at the same time as
  another download and provoke a captcha ban.
* **A watchlist edit during a poll isn't lost.** Adding or editing a watch
  in the GUI while a background poll was running could silently drop the
  change (last-writer-wins on the file). Watchlist writes now
  reload-and-merge under a lock; a delete during a poll correctly wins
  over the poll's in-flight cooldown update.

**Smaller fixes**

* Narrator voice: an unspecified/"any" accent no longer picks the first
  voice in the alphabetical catalog (which read English in a South
  African accent); it stays in the default narrator's language.
* `--library-stats` now prints the "By rating" breakdown it already
  computed, and no longer aborts on a hand-edited index with a numeric
  timestamp field.
* A malformed library-path template (unbalanced brace, positional field)
  now reports an actionable error instead of a raw crash.
* Audiobookshelf tokens/URLs entered with trailing whitespace are trimmed.
* The FFN apex-host rewrite no longer matches look-alike hosts such as
  `fanfiction.network`.
* cf-solve availability honours Playwright's in-package browser location
  (`PLAYWRIGHT_BROWSERS_PATH=0`).

## 2.7.1 — 2026-07-03

**Bug fixes**

* **FFN author pages typed as `fanfiction.net/~name` work again.** The
  bare apex host (`fanfiction.net` without `www.`) stopped answering on
  both HTTP and HTTPS, so a typed or pasted apex URL hung until timeout
  and the picker never opened. The FFN scraper now rewrites the apex
  host to `www.fanfiction.net` before fetching, and scheme-less input
  (`fanfiction.net/...`) is normalised to `https://` everywhere instead
  of falling back to libcurl's `http://` guess.
* **Connection errors and timeouts retry again.** The retry loop caught
  `curl_cffi.requests.errors.ConnectionError`/`.Timeout` — names that
  module never exported — so any fetch-level network error crashed the
  download with an `AttributeError` instead of backing off and retrying.
  The classes are now imported from `curl_cffi.requests.exceptions`, at
  module scope, so a future rename breaks loudly at startup rather than
  silently mid-retry. (`curl_cffi` floor raised to 0.11 to match.)

## 2.7.0 — 2026-07-02

The feature half of audit round 10, plus two workflow requests.

**New features**

* **Author pages on the erotica sites.** Paste an AFF member profile, a
  StoriesOnline `/a/<name>` page, or a SexStories `/profile<N>/` page into
  the download box (or Add from URL list, or an author watch) and every
  story listed gets picked up — same flow FFN/AO3 authors already had.
  BDSM Library is the one omission: its author pages render empty
  server-side, so there's nothing to scrape until the site fixes them.
* **Watchlist auto-download.** A watch can now download what it detects:
  tick "Auto-download updates" when adding (or `--watchlist-auto-download`)
  and new chapters/works are fetched and exported automatically — tracked
  stories update in place in your library; the alert includes the saved
  path. Notify-only remains the default.
* **Send to Audiobookshelf.** A finished audiobook render can upload
  straight into your Audiobookshelf server (configure URL/token/library in
  Preferences → Audiobookshelf; `--send-to-abs` / `--abs-list-libraries` on
  the CLI). Verified against a live ABS 2.x instance.
* **Doctor safety rails.** `--heal` now applies only the safe fixes;
  everything that deletes data (missing/stale index entries, unrepairable
  watches, orphan caches) is opt-in (`--heal-drop-missing`,
  `--heal-prune-stale`, `--heal-drop-watches`, `--heal-all`), snapshots
  first (the watchlist gets backups for the first time), and records a
  heal manifest. New `--doctor-restore-last` undoes the most recent
  destructive heal in one command; cache prunes quarantine into
  `.trash/` for 14 days instead of deleting.

**Hotkeys and tidying (requested)**

* **Ctrl+U** checks your library for story updates from anywhere (opens
  the Library window and starts the run); **Ctrl+Shift+U** checks for a
  new ficary release. The single-file update moved to **Ctrl+Shift+F**
  (fresh-copy variant **Ctrl+Shift+R**).
* The Webnovel/AO3 cookie fields and the FicHub / Combine-series
  checkboxes moved off the main window into Preferences → Downloads —
  set-once options that were costing every download a tab stop.

**Hardening**

* Duplicate downloads of the same story now share one download
  (single-flight), and two jobs can no longer interleave writes to the
  same output file.
* Generated EPUBs pass epubcheck clean: scraped presentation markup
  (`align=`, `<center>`, `<font>`, …) is converted to styled equivalents
  at EPUB assembly; HTML/TXT exports are untouched.
* A property-based fuzz suite (hypothesis, dev-only) now guards the
  chapter-spec parser, URL handling, cache loaders, and TTS chunking. It
  immediately caught two real crashers, both fixed: a malformed URL
  (`http://[abc`) crashing URL canonicalisation, and deeply-nested JSON
  garbage in a cache file blowing the stack instead of refetching.

## 2.6.1 — 2026-07-01

Audit round 10 — the whole v2.5–2.6 surface (reader, audio engine,
soundscapes, Webnovel, FicHub fast path, new GUI/CLI flags) got the same
multi-AI deep-audit treatment as rounds 1–9, plus the round-9 deferred
backlog. ~60 verified fixes; the ones you'd notice:

**Reader / audio**

* Pause/resume no longer skips the rest of the current sentence — pausing
  used to permanently drop everything unspoken in the chunk.
* Stop actually stops: a slow voice synthesis could previously play one
  more full chunk *after* Stop (or after switching chapters, with the old
  chapter's audio and highlight landing on the new chapter's text).
* Arrowing through the chapter list no longer loads every chapter you pass
  and steal focus — browse with arrows, open with Enter. Restored reading
  positions and bookmark offsets survive (they were reset to the chapter
  top by a re-entrant event).
* Opening a third-party EPUB (Calibre, FanFicFare, publisher) or a `.htm`
  file shows a clear error / just works instead of failing silently.
* Soundscapes: per-sound volumes actually work (fades flattened the mix to
  one level), first assignment to a story takes effect immediately, the
  close fade-out is audible, swapping mid-narration keeps the bed ducked,
  and building the bed no longer freezes the window while ffmpeg decodes.
* App-voice respects your speech-rate setting, retries a failed sentence
  once, and tells you when sections couldn't be synthesized instead of
  silently skipping them. New: auto-advance to the next chapter on natural
  chapter end (Preferences default on).
* Audiobook renders are cancellable — new "Cancel render" button. Corrupt
  reader state files rebuild instead of locking the reader out. Fixed
  several per-chunk resource leaks (temp files, audio sources, file
  descriptors) that accumulated over long listening sessions.

**Downloads**

* Wattpad and Webnovel chapter caches are keyed on the site's stable
  chapter id: a chapter inserted or deleted mid-story no longer makes
  updates silently serve the *previous* chapter's text under the new
  numbering.
* Webnovel: an all-paywalled update prints a friendly message instead of a
  crash; locked-chapter placeholders are refetched on the next update with
  --webnovel-cookie once you've unlocked them (they used to be permanent).
* FicHub fast path verifies FicHub's copy still lines up with FFN
  (chapter count and titles) before topping up — a deleted or inserted
  chapter used to produce a silently wrong book.
* GUI updates dedupe re-published chapters exactly like the CLI (a
  republished chapter N used to appear twice in the merged file).
* AO3: the bookmarks picker, batch picker, series-merge, and voice preview
  all use your session cookie now — private bookmarks actually list.
  Marked-for-later URLs open the reading list instead of silently listing
  your *authored* works. Extraction respects Max results / Cancel while
  walking pages instead of afterwards.
* FFN search: `--fandom` now works on FFN (fandom browse mode), activating
  the seven `--ffn-*` filters that shipped dead in 2.6.0; new
  `--ffn-category` pins the category when a name exists in several.

**Self-update**

* The release zip ships an `ffn-dl.exe` compatibility copy so 2.4.x
  installs can update across the rename — every existing install's
  auto-updater refused the renamed zip and was stranded on 2.4.x.

**Hardening**

* LLM story-analysis prompt is injection-fenced like the attribution
  prompts, and the pronunciation map it seeds is capped and shape-checked
  — a hostile fic could previously persist a map that rewrote common words
  ("she"→"he") in every future render.
* Corrupt hand-edited accent/profile/pronunciation sidecars are
  quarantined (recoverable) instead of silently rebuilt from scratch;
  UTF-16 saves from Windows editors no longer crash the render.
* Verb-then-name dialogue attribution is gated on verbs that genuinely
  invert — `"...," shook Hermione's hand` no longer voices the line as
  Hermione.
* Dozens more: torn cf-solve installs detected, watchlist autopoll
  restart race, self-update Abort thread-safety, stats report contract,
  duplicate-copy promotion, sleep-timer restart race, chunker offset
  drift, mnemonic collisions.

## 2.6.0 — 2026-07-01

**In-app reader**

Ficary can now open a downloaded story and read it, not just fetch it. Open a
story from Reader → Open reader (Ctrl+R).

* **Screen-reader-native reading.** The chapter opens in an accessible
  read-only view your own screen reader reads with say-all. Chapter list,
  next/previous/jump, adjustable font, and light / dark / high-contrast themes.
* **Reading position and bookmarks** are saved per story and restored when you
  reopen it.
* **App-voice reading (optional).** Switch reading mode to App voice and Ficary
  reads aloud with edge/Piper voices, following along with a highlight.
* **Soundscapes (optional).** Assign an ambient audio bed to a story (build
  them in Reader → Soundscape editor). The bed fades in while reading, ducks
  under the narration, and fades out when you leave; positional placement and
  reverb included.
* **Sleep timer.** Stop reading after 5–120 minutes; a shortcut reports the
  time left.

The `playback` feature (app-voice + soundscapes) is optional: `pip install
'ficary[playback]'` or install it from the Optional Features dialog. Without
it, screen-reader reading and offline audiobook export are unaffected.

## 2.5.0 — 2026-07-01

**Renamed to Ficary**

ffn-dl is now Ficary. The "ffn" name undersold a tool that pulls from twenty
sites, not just FanFiction.net. Same app, friendlier name.

* **The command is now `ficary`** (was `ffn-dl`). Portable builds ship as
  `ficary-portable.zip`, `ficary-macos-arm64.tar.gz`, and
  `ficary-linux-x86_64.tar.gz`.
* **Your data comes with you.** On first launch Ficary moves an existing
  `~/.ffn-dl` config, library index, and cache to `~/.ficary`, copies your
  saved GUI preferences, and renames per-story voice/accent/pronunciation
  maps alongside your books. Nothing to do by hand.
* **Old `FFN_DL_*` environment variables still work** as a fallback for the
  new `FICARY_*` names.

## 2.4.51 — 2026-07-01

**Combine a series into one book from the download box**

Pasting an AO3 or Literotica series URL into the main download box gave you
one file per part (a 22-chapter Literotica series came out as 22 separate
EPUBs), while picking a series from the search results merged it into a
single book. Same series, opposite result depending on where you started.

* **New "Combine a series into one book" option** next to the FicHub
  checkbox. When on, a series URL you download produces one file in the
  selected format (txt, html, EPUB, or audio) with every part as a chapter,
  instead of one file per part. Off by default, so existing per-part
  behavior is unchanged until you tick it, and remembered between runs.
* **Merged books now name their real source.** A merged Literotica (or
  Royal Road) book previously labelled every part "Original on AO3" and its
  category "AO3 series"; it now uses the actual site.
* Merge reports how many parts failed and were left out of the book, so a
  partial series is obvious.

## 2.4.50 — 2026-06-22

**FFN character/pairing/world filters, AO3 login, deeper AO3 search**

Three search/auth gaps closed (all requested on the AudioGames.net
fanfiction-manager thread).

* **FFN fandom-browse filters.** Browsing a fandom (e.g. the Harry Potter
  archive) now supports the full filter set FFN exposes: up to four
  characters, a pairing toggle, world/verse, a time range, and exclusions
  (genre, characters, world). Characters and worlds are fandom-specific
  numeric ids, so you give names — `--ffn-characters "Harry P., Hermione G."`
  or the GUI's free-text fields — and they're resolved against the chosen
  fandom at search time (the same shape AO3's character field already uses).
  Fixes a latent bug while here: fandom word-length was sent as `w=` with
  the wrong value encoding, so it silently did nothing; it now uses FFN's
  `len` param correctly.
* **AO3 account login.** Pass a logged-in browser `Cookie:` header via
  `--ao3-cookie`, the `FFN_DL_AO3_COOKIE` env var, or the GUI's AO3 cookie
  field to download restricted / Archive-locked works and your own private
  bookmarks. Anonymous behaviour is unchanged; the login-required error now
  tells you how to authenticate. Shares a new `CookieAuthMixin` with the
  webnovel scraper.
* **Deeper AO3 search.** Added the Archive Warnings filter (`--ao3-warning`)
  and surfaced Title and Author/Creator search in the GUI and CLI
  (`--ao3-title`, `--ao3-creator`). (AO3's search endpoint has no
  tag-exclusion field — that's a tag-page feature — so it's not included.)
* New `CookieAuthMixin` in `scraper.py`; `fetch_ffn_fandom_filters` and the
  expanded fandom-URL builder in `search.py`; `FFN_TIME` / `AO3_WARNINGS`
  tables. Full suite at 1603 passing; FFN character filtering verified live.

## 2.4.49 — 2026-06-22

**New download source: webnovel.com, and scheme-optional URL detection**

Adds a native scraper for webnovel.com (Cloudary's English web-novel
platform). It reads the chapter list from the `/catalog` page and pulls
each chapter through webnovel's `getContent` JSON API, priming the
`_csrfToken` the API requires. Free chapters download logged-out; locked
(coins / fast-pass) chapters become a clearly-labelled placeholder rather
than a silent gap — `chapterInfo.isAuth` is the authoritative readable
flag, since a locked chapter still returns a teaser.

* Optional authentication for chapters you've personally unlocked: pass a
  logged-in browser `Cookie:` header via `--webnovel-cookie`, the
  `FFN_DL_WEBNOVEL_COOKIE` env var, or the new Webnovel.com cookie field
  in the GUI. Free + authenticated share one code path — the cookie only
  changes which chapters come back `isAuth=1`. Coins are never spent.
* URL detection no longer needs a scheme or `www.`: `fanfiction.net/s/123`
  is recognised the same as the full `https://www.` form, across all
  sites. A left-boundary guard keeps a host fragment inside a larger token
  (`notfanfiction.net`) from matching.
* New `ffn_dl/webnovel.py`; registered in `sites.py` with a canonical-URL
  rule. New tests for the webnovel scraper and the scheme-optional
  detection; full suite at 1583 passing.

## 2.4.48 — 2026-06-12

**FicHub fast-path now tops up the newest chapters from FFN**

Closes the one gap in the v2.4.47 fast-path: FicHub's cache can lag the
source, so it used to be "fast but maybe a few chapters behind". Now,
after pulling the bulk from FicHub, a fresh `--fichub` download makes a
single cheap FFN metadata request to learn the current chapter count
and fetches *only* the chapters FFN has published since — the
rate-limited crawl, but for the two-or-three new chapters instead of
all of them. A near-current 100-chapter fic still comes back in
seconds; you just also get the latest chapter.

* The freshness check is best-effort: if FFN is unreachable, blocked,
  or returns unparseable markup, the FicHub chapters are kept and the
  gap is logged — so the fast path still works when FFN is down or
  hostile (the pure-FicHub behaviour from 2.4.47 is the graceful
  fallback). A chapter spec is honoured when topping up.
* New `FFNScraper._complete_from_ffn`, run only on the FicHub fresh-
  download path. 4 new tests (real 66-chapter fixture); 1544 passing.

## 2.4.47 — 2026-06-12

**Fast fanfiction.net downloads via FicHub**

New opt-in fast path for FFN. fanfiction.net throttles direct scraping
to a steady ~6s/chapter to stay under Cloudflare's bot wall, so a
100-chapter fic costs ten-plus minutes no matter how the fetch loop is
tuned — the limit is behavioural (request rate + volume + fingerprint),
not a quota we can out-clever. FanFicFare, the canonical FFN
downloader, has actually raised its own per-chapter delay to 12s for
the same reason, so ffn-dl's 6s is already on the fast side of
proven-safe.

FicHub (https://fichub.net) is the community's answer: it fetches each
fic from the source once, globally, caches it, and serves a pre-built
export to everyone — the politeness cost is paid once, by FicHub, on
behalf of every reader. With the new `--fichub` flag (CLI) or the
"Fast fanfiction.net download via FicHub" checkbox (GUI), ffn-dl
queries FicHub's API, downloads the cached EPUB, and re-ingests it into
the normal Story/Chapter pipeline — so every export format,
`--strip-notes`, the metadata header, and the audiobook builder run
exactly as they do for a direct scrape. A 122-chapter fic that takes
~12 minutes to crawl comes back in one ~2-second request.

* **Default off, and never used where freshness matters.** FicHub's
  copy can lag the source, so the fast path is skipped for updates and
  for `--refetch-all` (both always read from FFN directly), and it
  falls back to a normal scrape on any cache miss, network error, or if
  the optional `ebooklib` extra isn't installed.
* New module `ffn_dl/fichub.py`. `FFNScraper(use_fichub=…)` consults it
  only on a full (skip=0) download; both the CLI and GUI download paths
  route through it. 25 new tests; 1540 passing.

Also corrected the `--delay-min` help text, which still claimed FFN
floors at 2s (it holds a steady 6s now).

## 2.4.46 — 2026-06-01

Round-9 multi-AI audit (Gemini Pro + GPT-5 + Claude Opus; five
parallel reader passes over the under-audited surface — cli.py heavy
flows, the erotica site adapters, the tts_providers split, and the
installer/doctor utilities — plus a fresh re-read of the core
scrapers). Every finding verified against current source before
applying; two AI findings were rejected as already-handled or
unreachable. 11 new tests; 1515 passing.

**High — data correctness**

* Update-merge in ``_download_one`` no longer leaves duplicate
  chapter rows. The production path concatenated existing + new
  chapters without deduping by number, while the chapter-number
  dedupe lived in ``_merge_with_existing`` — a helper that was only
  ever called from the test suite. An author re-publishing or
  renumbering chapter N produced two chapter-N rows in the output.
  Both paths now route through a single shared ``_merge_chapter_lists``
  (freshly-downloaded chapter wins on a collision), so the dedupe is
  applied identically and the tests exercise the code production runs.
* ``watchlist --doctor --heal`` no longer deletes a followed
  story/author watch whose URL still resolves just because its
  free-text ``site`` field is a legacy/display value. The resolvable
  URL is ground truth; the unsupported-site drop now fires only when
  the URL is *also* unresolvable.
* Audiobook renders no longer go silently empty when the configured
  narrator is an uninstalled Piper voice. A guaranteed edge-default
  last-resort synthesis attempt is appended so a missing Piper
  binary/model yields a wrong-voiced line rather than a dropped one.

**Medium**

* ``cache_doctor`` no longer flags every cache entry as an orphan
  when the library index has zero tracked stories (a moved,
  quarantined, or fresh index). That path let ``--doctor --heal``
  wipe the whole scraper cache, forcing a full re-scrape at FFN's
  2s/chapter floor. An empty index now flags nothing.
* ``check_format_deps`` (the fail-fast export-dependency gate) now
  runs once up front for the multi-URL batch / ``--author`` paths,
  not just the bulk-update handlers — a missing ebooklib/edge-tts
  fails in a second instead of after every story downloads.
* ``build_m4b`` checks for ffmpeg up front, matching
  ``generate_audiobook`` — direct callers got a deep RuntimeError
  instead of the friendly install message.
* Piper's WAV→MP3 ffmpeg call now passes ``stdin=DEVNULL``, closing
  the console-stdin freeze hazard the main TTS module already guards.
* ``neural_env`` repairs a torn embedded-Python install: a kill mid
  ``extractall`` previously left ``python.exe`` present atop an
  incomplete tree that the existence check trusted forever. A missing
  success sentinel now forces a clean re-extract. The ``pip --version``
  probe is also guarded so an unrunnable interpreter degrades to
  "needs bootstrap" instead of crashing the install path.
* Chyoa: the chapter-body fallback (used when the primary selector
  drifts) now strips the branch-choice container and sanity-checks
  length, so it fails loudly instead of emitting page chrome as prose;
  the node cache tolerates every corruption shape (truncated JSON,
  non-dict root, malformed children) without crashing the story.
* Dark Wanderer: the thread-starter (= chapter author) is now derived
  from the first ``<article>``'s ``data-author`` rather than the first
  page-wide username anchor, which on some XenForo skins matched a
  sidebar/breadcrumb link and dropped every real chapter.

**Low**

* ``--probe-workers 0`` now serialises to 1 (matching the help text)
  instead of silently becoming the default of 5.
* TTS segment splitting hard-slices a single >ceiling spaceless token
  (a URL, a run-on) so edge-tts never receives an over-limit payload,
  which it answers with silent empty audio.
* ``parse_chapter_spec`` rejects a bare ``-`` (e.g. a typo'd ``1-5,-``)
  instead of silently expanding it to "all chapters".
* Exporter ``Source`` row coerces a possibly-``None`` ``story.url`` so
  a Story reconstructed from a local file can't crash ``html.escape``.
* Per-site update workers deep-copy args (defence-in-depth on the
  parallel dispatch).

## 2.4.45 — 2026-05-25

Round-8 multi-AI audit landed 17 fixes across the library subsystem,
the round-7 deferred items in ``tts.py`` / ``gui.py``, and the CLI
backup-before-mutate gap. Gemini Pro + GPT-5 + Claude Opus
roundtable; verified against actual code before applying. No
behavioural regression on the 1489 pre-existing tests; 15 new tests
cover the data-loss and concurrency fixes.

**Critical — index data loss surfaces closed**

* ``LibraryIndex._save_blocker``: when ``load()`` reads an
  unreadable schema or unparseable JSON and the snapshot-before-
  replace attempt fails, the loaded index now carries a reason
  string. ``save()`` raises ``RuntimeError`` until the user
  acknowledges the risk via ``--discard-bad-index``. Previously a
  disk-full backup failure proceeded to ``return empty``, and the
  next save atomically destroyed the corrupt-but-recoverable
  original. The app still loads in unsafe-state — the user can
  navigate / diagnose — it just can't atomically overwrite the
  original until they've acted.
* ``_migrate_non_canonical_keys`` collision merge: the loser entry's
  ``last_probed`` / ``remote_chapter_count`` / ``chapter_hashes`` /
  ``duplicate_relpaths`` were silently discarded on canonical-URL
  re-keying. New ``_merge_secondary_into_primary`` takes the newer
  ``last_probed`` (and the count that travels with it), copies
  ``chapter_hashes`` when primary empty (warns at WARNING when both
  non-empty and differ — never silently drops), and unions
  duplicate-relpaths. Silent-edit detection no longer has its
  ground-truth hashes wiped on a one-time migration.
* CLI ``--reorganize --apply`` and GUI ``Apply Selected`` now take a
  snapshot before mutating files + index. The ``--backup-index`` help
  text used to claim this was happening; it wasn't. Now it is.
  ``snapshot_before(label, index_path)`` helper centralises the
  pattern so future destructive flows wire it the same way.

**High**

* ``backup.restore`` snapshots the current index before overwriting.
  A mis-picked restore was previously unrecoverable.
* ``backup()`` filenames now carry an 8-char UUID suffix in addition
  to the second-resolution timestamp; same-second collisions can no
  longer overwrite each other (the failure mode where a load-fail
  retry loop wiped its own emergency backup).
* ``LibraryIndex.save()`` mtime conflict check: a second process or
  thread that wrote the index between our ``load()`` and ``save()``
  now triggers ``IndexConflictError`` instead of silently
  overwriting their changes. Caller reloads + retries.
* ``reorganizer.plan_with_conflicts(...)`` surfaces target-path
  collisions at plan time. Two distinct indexed stories rendering to
  the same target previously showed up only as silent skip messages
  during apply; now the dry-run preview surfaces them so the user
  can resolve before clicking Apply. ``plan()`` is preserved as a
  back-compat shim returning only the non-colliding moves.
* ``scanner.scan(clear_existing=True)`` pre-captures the prior
  library state and re-injects entries for files whose
  ``extract_metadata`` fails mid-rescan. A poisoned-on-rescan-day
  HTML no longer silently drops a tracked story from the index.
* ``tts.py`` ``_run_silent(cmd, **kw)`` helper defaults
  ``stdin=subprocess.DEVNULL`` and wraps all 6 internal
  ``subprocess.run`` callsites. ffmpeg/ffprobe can no longer inherit
  a tty stdin and block the audiobook render indefinitely on
  Windows. New callsites should route through ``_run_silent``.

**Medium**

* ``library/doctor.py`` ``stale_untrackable`` is now content-keyed
  (list of relpaths) instead of positional list indices into
  ``lib_state["untrackable"]``. Heal stays correct when the GUI's
  Review Ambiguous flow mutates the untrackable list between
  ``check_integrity()`` and ``heal()``.
* ``library/mirrors.py`` ``_bucket_by_title_prefix`` strips leading
  articles ({the, a, an, of, and}) before bucketing. Cross-site
  mirror pairs with article drift ("The Dragon" vs "A Dragon") now
  land in the same bucket and are actually compared. Mid-title
  articles preserved (they're signal, not noise).
* ``library/__init__.py`` no longer re-exports the ``backup``
  submodule. Callers use the explicit submodule import path.
* ``LibraryIndex._library`` split into mutating and read-only
  paths. Read accessors (``stories_in``, ``untrackable_in``,
  ``lookup_by_url``) no longer leave phantom library entries for
  unindexed roots that subsequent saves persisted.
* ``revive_abandoned(urls=None)`` now requires explicit
  ``revive_all=True``. A CLI/GUI plumbing slip-up that left ``urls``
  unpopulated used to bulk-clear the entire scope without warning.
* ``library/gui_logic.py`` ``format_move_label`` drops the deprecated
  ``[x]/[ ]`` prefix workaround; NVDA reads CheckListBox state
  natively on current wxPython (matches ``gui_dialogs.py``
  convention). The ``checked`` kwarg is kept as a no-op for callers
  that still pass it.
* ``gui.py`` ``_on_close`` stops the clipboard-watch timer alongside
  the log timer. Previously left running past close, calling
  ``_on_clip_timer`` could touch destroyed widgets.
* New CI guardrail ``test_default_refresh_args_signature`` uses
  ``inspect.signature`` + AST scan to assert every
  ``args.<attr>`` the cli ``_download_one`` reads is present on the
  Namespace ``library.refresh.default_refresh_args`` builds. Catches
  the otherwise-opaque "Update failed" regression in CI rather than
  at GUI-update time.

**Deferred to v2.5.0** (acknowledged in the audit, not in this
release):

* ``DownloadJob`` dataclass refactor + ``_download_one`` API split —
  the right architecture but a 60-90min refactor that touches cli.py
  too. The new signature-coverage test mitigates the worst regression
  shape in the meantime.
* ``cli.py`` ↔ ``library/`` inversion (``library/gui.py`` imports cli
  at worker time) — couples to the DownloadJob refactor.
* Fan-out per-site parallelism in ``edits.scan_edits`` — real win for
  mixed-site libraries but needs careful per-host semaphore work.
* GUI ``_run_picked_batch`` ``params=None`` worker-thread widget read
  — raise RuntimeError instead of silent fallback (this round's
  audit reaffirmed it's real but kept the fix for a focused gui.py
  pass).

## 2.4.44 — 2026-05-22

Two more refining tags added to the erotica search vocabulary:

* ``pussy-eating`` — synonym for cunnilingus but a distinct
  first-class tag on Literotica (76 cards) and AO3 (20 works).
  Lush / SOL / Wattpad / BDSM Library don't carry it as a native
  slug; SexStories picks it up via the text-fold path. Not mapped
  to ``oral-sex`` on Lush/SOL because the refining tag's whole
  point is to be narrower than the umbrella ``cunnilingus``.

* ``squirting`` — Literotica (99 cards), AO3 (20 works), SOL
  (10 rows). Standalone tag everywhere it's carried.

Live counts: ``pussy-eating`` 24 results across 3 sites,
``squirting`` 26 across 4. SexStories contributes via tag-fold on
both.

## 2.4.43 — 2026-05-22

Erotica search depth pass — push the vocabulary's biggest umbrella
tags as wide and as precise as the underlying archives can support.

**Refining-tag vocabulary.** Previously the vocabulary forced
users to pick one umbrella tag per family. Added ten
narrower discovery axes verified live against every site that
carries them:

* Foot family: ``foot-worship``, ``footjob``, ``trampling``
* Femdom family: ``pegging``, ``tease-and-denial``, ``cfnm``,
  ``strap-on``, ``female-led``, ``body-worship``
* Cunnilingus family: ``queening``

Each tag has site-specific translations in the relevant slug
tables — e.g. ``pegging`` resolves to ``pegging`` on Literotica /
SOL / AO3 / Wattpad and ``strap-on-sex`` on Lush (closest
container); ``foot-worship`` resolves to the umbrella ``foot-fetish``
on SOL where the site has no narrower slug rather than the broader
``fetish`` (would over-include).

**Wattpad folded into the erotica fan-out.** New
``search_wattpad_erotica`` adapter scrapes ``/stories/<tag>/`` HTML
pages via the JSON-LD ``ListItem`` embed — more durable than
scraping Wattpad's rotating Tailwind class names. Wattpad's
catalogue skews romance / female-led; coverage is strong on the
femdom side (femdom=19, mistress=20, pegging=10, cfnm=4,
female-led=5, body-worship=1) but it has no cunnilingus tag (every
oral-adjacent slug 404s). Mapped to a 35-entry slug table
covering everywhere Wattpad has real story volume.

**BDSM Library download path verified end-to-end.** The 2.4.42
scraper compiled and parsed chapter listings but two latent bugs
broke actual reads:

* ``_parse_chapter_html`` used the lxml soup the caller built; lxml
  strips nested ``<html>/<body>`` tags during parse, so the inner
  body content was unreachable and the entire DOCTYPE / ``<title>``
  / ``<style>`` chrome leaked into the EPUB. Switched the parser to
  take the raw page HTML and re-parse with ``html.parser`` which
  preserves the nested document structure.
* BDSM Library sends ``Content-Type: text/html; charset=UTF-8`` but
  the actual bytes are Windows-1252 (the site's RTF-to-HTML
  converter preserves 8-bit smart quotes / dashes without
  re-encoding). Trusting the header decoded apostrophes and curly
  quotes as U+FFFD. New ``response_encoding`` class attribute on
  ``BaseScraper`` lets a subclass force a codec; BDSM Library pins
  ``cp1252``.

Net effect on the expanded tag families after both rounds (2.4.42
landed the foundation, 2.4.43 the depth):

* ``feet`` umbrella: 55 results across 8/8 fan-out sites.
* ``foot-worship`` (new refining tag): 39 across 6/7.
* ``footjob`` (new): 38 across 5/6.
* ``trampling`` (new): 28 across 4/5.
* ``femdom`` umbrella: 59 across 8/8.
* ``pegging`` (new): 42 across 6/6.
* ``tease-and-denial`` (new): 27 across 4/4.
* ``cfnm`` (new): 28 across 4/4.
* ``strap-on`` (new): 35 across 5/5.
* ``female-led`` (new): 22 across 4/4.
* ``body-worship`` (new): 17 across 3/4.
* ``cunnilingus`` umbrella: 37 across 5/5.
* ``face-sitting``: 32 across 4/4.
* ``queening`` (new): 37 across 5/5.

## 2.4.42 — 2026-05-22

Erotica search overhaul — five compounding bugs and a missing
discovery axis, all surfaced by live-probing every adapter against
real tag URLs.

**Literotica parser dead.** ``_parse_literotica_results`` selected
on ``<div property="itemListElement">`` — schema.org markup that
Literotica's Next.js migration removed. Every tag-browse search
returned zero rows even though the page rendered ~100 story cards.
Rewrote against stable attribute selectors: anchor tags with
``rel="external"`` and a ``literotica.com/s/<slug>`` href, walking
up to the enclosing ``<div role="article">`` for description /
author / category / rating. Class-name churn no longer breaks
parsing.

**MCStories tag codes mostly wrong.** Seven of eighteen mappings
in ``_MCS_TAG_CODES`` were semantically incorrect: ``cb`` is
comic-book NOT cheating, ``ft`` is clothing-fetish NOT feet, ``hu``
is humor NOT humiliation, ``gr`` is growth NOT group-sex, ``hm``
is humiliation NOT hypnosis, ``la`` is lactation NOT interracial,
``ma`` is masturbation NOT transgender/futanari. Re-verified the
table against ``mcstories.com/Tags/index.html`` (only 26 codes
exist) and dropped the misses; tags MCStories doesn't carry are
now simply absent from the table and the dispatcher skips MCS for
them.

**Per-site tag-vocabulary translation layer.** Each adapter used
to pass the unified vocab tag through as its URL slug, but most
sites use site-specific shapes — SOL needs ``foot-fetish`` /
``femaledom`` / ``oral-sex``, Lush needs ``fetish`` /
``oral-sex`` / ``facesitting``, AO3 needs Title-Case
freeform tags. The pass-through silently produced 200-OK stub /
all-tags-index pages that parsed as zero rows. New
``_translate_tag(site, vocab_tag)`` central lookup
(``_LITEROTICA_TAG_SLUGS`` / ``_LUSH_TAG_SLUGS`` /
``_SOL_TAG_SLUGS`` / ``_AO3_TAG_SLUGS`` / ``_MCS_TAG_CODES`` /
``_BDSMLIB_TAG_CODES``) returns the site-specific slug or
``None`` to skip the site for tags it doesn't carry. Each adapter
routes its first tag through this.

**``cunnilingus`` and ``face-sitting`` added to the vocabulary.**
Previously only the broader ``oral`` tag existed, conflating
cunnilingus with blowjobs and burying it on every site that
carries it as its own tag (Literotica, AO3, Lush). Face-sitting
straddles two of the vocabulary's tag families.

**AO3 folded into the erotica fan-out.** ``search_ao3_erotica``
pins ``rating='explicit'`` and routes vocab tags through AO3's
``freeform`` filter so e.g. ``cunnilingus`` lands on the canonical
``/tags/Cunnilingus`` AO3 tag page. AO3 has first-class tag pages
for every entry in the unified vocabulary — particularly valuable
for cunnilingus (sparse on the per-site tag URLs of other
archives) and face-sitting.

**BDSM Library added as a new site.** The earlier
``erotica/__init__.py`` docstring claimed it was unreachable; in
practice the site is alive on plain HTTP (HTTPS serves an expired
cert). New ``BDSMLibraryScraper`` handles multi-chapter stories
via ``story.php`` → chapter-list → ``chapter.php?storyid=N&chapterid=M``;
new ``search_bdsmlibrary`` submits the advanced search form's
``codeforstory[<id>]=yes`` filter with the site's stable numeric
code IDs (femdom = 13 / ``F/m``, feet = 41, BDSM = 71, etc.).
Registered in ``sites.py`` for download routing and in the
erotica fan-out for search.

Net effect on the tags this round targeted:

* ``feet``: was 24 results across 3 sites (literotica / sol / lush
  all silently broken) → 54 results across 7 sites including AO3
  + BDSM Library.
* ``femdom``: was 16 across 3 → 51 across 7.
* ``cunnilingus``: was 0 (not in vocab) → 37 across 5 sites.
* ``face-sitting``: was 0 (not in vocab) → 32 across 4 sites.

## 2.4.41 — 2026-05-22

FFN search used to die on the first transient Cloudflare 403. The
chapter scraper has the full retry/rotation/cf-solve machinery —
client-hint headers, browser-impersonation rotation, on-disk CF
cookie seeding, retry-with-backoff — but ``_fetch_search_page`` in
``ffn_dl/search.py`` bypassed all of it: a one-shot
``Session(impersonate="chrome")`` with no client hints and no
retries. Matt's "list every Harry Potter book sorted by updated"
fandom-browse hit that path and raised "FFN may be blocking
requests" on the first 403.

Hardened the search fetch to mirror the chapter scraper's 403
mitigation. New ``_new_search_session`` reuses
``scraper._CHROMIUM_CLIENT_HINTS`` and ``BROWSERS`` (kept in one
place so both paths pin the same Chromium version when curl_cffi
bumps its target). ``_fetch_search_page`` now retries up to
``_SEARCH_FETCH_MAX_RETRIES = 4`` times on 403/429/503 with browser
rotation between attempts and linear backoff, plus seeds on-disk
CF cookies (free re-use of any solve a prior chapter download
already produced). HTTP 404 still raises immediately so
``search_ffn``'s fandom auto-detect can fall through to the next
category slug.

## 2.4.31 — 2026-05-20

Erotica fan-out used to fetch a single page per click, capping a
broad tag search at ``PER_SITE_LIMIT * supported_sites``
rows (~40 ideal, ~20 after series collapse + dedup). Every other
site frame uses ``fetch_until_limit`` to walk pages until 25 results
are collected, but that helper flattens to a plain list and loses
the ``ErotiCAResults`` wrapper the erotica GUI binds its per-site
stats panel to — so the erotica path explicitly bypassed it. Net
effect, as reported: a broad tag searched on all sites returned
"only 20-something results" when it should return a bunch.

Added ``fetch_erotica_until_limit`` in ``ffn_dl/search.py``. Same
multi-page contract as ``fetch_until_limit`` but preserves the
``ErotiCAResults`` wrapper end-to-end, merges per-site stats across
iterations, and forwards exhausted sites back into ``skip_sites``
so finished archives don't get re-polled on later pages. Page
budget capped at ``_FETCH_EROTICA_MAX_PAGES = 6`` — lower than the
per-site 200-page ceiling because each iteration fires N parallel
HTTP requests (one per active site), and the polite-network budget
burns faster.

Wired into ``gui_search.py``'s worker thread so the erotica frame
uses it instead of the one-page bypass. A tag-only browse now
returns 25+ results on first load (or the full available set if
the supported-sites pool exhausts earlier), with Load More
continuing from where the auto-walk stopped.

Tests in
``tests/test_erotica_scrapers.py::test_fetch_erotica_until_limit_accumulates_across_pages``,
``tests/test_erotica_scrapers.py::test_fetch_erotica_until_limit_stops_when_all_sites_exhausted``,
``tests/test_erotica_scrapers.py::test_fetch_erotica_until_limit_forwards_exhausted_sites_as_skip``.

## 2.4.30 — 2026-05-20

Follow-up to the v2.4.29 erotica audit: series-collapse misses
that left chapter-level rows un-merged in the unified search
window, plus a dedup pass for the exact-duplicate rows
Literotica's tag listings occasionally emit.

### Prefix-style chapter titles weren't recognised

``_LIT_CHAPTER_TITLE_RE`` only matched the *suffix* form
(``"The Package Ch. 02"``). Authors who lead the title with the
marker (``"Chapter 2. The Package"``, ``"Ch 12 The Visit"``,
``"Part 4: Aftermath"``) slipped through entirely — the work
appeared as an isolated chapter row instead of folding into its
series. Added ``_LIT_CHAPTER_TITLE_PREFIX_RE``;
``_literotica_series_key`` consults it as a fallback when the
suffix form doesn't match, and uses the post-marker text as the
displayed series title so the row reads as ``"The Package"`` rather
than blank.

### Lush chapters with subtitled slugs weren't collapsed

Lushstories' canonical multi-part convention is ``<slug>-2``,
``<slug>-3``, …, and the URL-slug-based collapse handles those.
But many Lush works encode the chapter marker plus a subtitle
into the slug verbatim — ``schoolgirl-chapter-4-the-guidance-
counselor``, ``new-beginnings-...-ch-12-2`` — which the bare
``-N`` suffix regex doesn't recognise. Added
``_LUSH_CHAPTER_TITLE_RE`` and a title-fallback branch in
``_lushstories_series_key``: when the URL path fails, the visible
title is parsed for ``"Ch N"`` / ``"Chapter N"`` / ``"Pt N"`` /
``"Part N"`` markers and the base title is slugified into the
group key. Title-keyed groups carry a ``title:`` prefix so they
can't collide with URL-slug-keyed groups.

### Exact-duplicate rows leaked through the collapse

Literotica's category pages occasionally render the same work as
both a series card and a chapter card, both carrying
``itemListElement`` markup. The per-site ``seen`` set inside
``_parse_literotica_results`` deduplicates on URL, but the two
cards point at slightly different URLs (story page vs. series
page) so both survived — surfacing in the merged result set as
two identical title/author/site rows ("Angelica the Latex Mob
Wife" reported twice).

Added ``_dedup_erotica_results`` and chained it after the per-site
collapsers in ``collapse_erotica_series``. Drops rows whose URL
already appeared, or whose ``(title, author, site)`` identity
matches an earlier row. Series-row identity is exempted from the
identity-only check so two genuine series with similar titles
aren't accidentally folded.

Tests in
``tests/test_search_filters.py::TestCollapseLiteroticaSeries::test_prefix_chapter_title_collapses``,
``tests/test_search_filters.py::TestCollapseLiteroticaSeries::test_chapter_range_title_still_groups``,
``tests/test_search_filters.py::TestCollapseLushstoriesSeries::*``,
``tests/test_search_filters.py::TestDedupErotica::*``.

## 2.4.29 — 2026-05-20

Erotica search + library auto-sort audit (Claude + Gemini Pro +
GPT-5). Two user-reported complaints — "tag-only searches return
junk" and "erotica downloads land in Harry Potter or Misc instead
of an Adult folder" — traced to five compounding bugs across the
search dispatcher, the autosort routing, and the library scanner.
All five patched in one pass.

### Tag-only fan-out returned mostly noise

Seven of the thirteen erotica adapters silently dropped the
``tags`` kwarg via ``**_: object`` and fell back to a default
"recent / popular / homepage" browse. The dispatcher's empty-query
client-side filter (``_matches_query``) accepted every row, so a
tag-only ``bdsm`` search across "all sites" returned ~40 BDSM
rows mixed with ~50 random rows from sites that don't even index
that tag. Worst offenders: AFF (returned the HP subdomain's
``index.php`` page 1 by default), Fictionmania (``/recent.html``),
TGStorytime (homepage), Chyoa (``/browse/popular``), DarkWanderer
(``/forums/``), GreatFeet (single foot-fetish page).

``search_erotica`` now consults the existing ``TAG_SITE_COVERAGE``
dict — already maintained for the GUI tag-picker's ``[N sites]``
annotation — to drop sites that don't cover the requested tag(s)
from a tag-only / tag-plus-query fan-out. Sites explicitly picked
by the user via the site dropdown still fire regardless (an
explicit single-site search opts into whatever that site returns).
``search_nifty``, ``search_mcstories``, and ``search_greatfeet``
also got defensive ``return []`` for unsupported tag-only queries
— direct callers and the GUI bypass-path both honour the
contract now.

Tests in
``tests/test_erotica_scrapers.py::test_site_supports_all_tags_matches_coverage_table``,
``tests/test_erotica_scrapers.py::test_search_erotica_tag_only_drops_tag_ignoring_sites``,
``tests/test_erotica_scrapers.py::test_search_erotica_skips_filter_when_site_explicitly_picked``,
plus per-adapter ``test_search_{nifty,mcstories,greatfeet}_returns_empty_for_*``.

### Lushstories downloads leaked into per-kink folders

``cli._library_subdir_for`` only routed adult adapters to the
Adult bucket when ``story.metadata.get('category')`` was falsy.
Lushstories' scraper populates ``metadata['category']`` from its
URL slug (``"bdsm"`` / ``"celebrity"`` / ``"interracial"`` — a
kink, not a fandom), so the routing fell through to
``parse_category("bdsm")`` and rendered ``bdsm/Title.epub``
instead of ``Adult/Title.epub``.

Adult routing is now source-classified by adapter: any URL whose
``adapter_for_url`` lands in ``ADULT_FICTION_ADAPTERS`` goes to
the configured Adult bucket regardless of what the scraper wrote
into ``metadata['category']``. The original-fiction adapter's
manual-category escape hatch (a user attaching a fandom to a
Royal Road download) is preserved — there's a legitimate reason
to put The Wandering Inn under "Wandering Inn", but no
legitimate reason to file a Lush story under "bdsm".

Test in
``tests/test_library_refresh_autosort.py::test_library_subdir_adult_site_ignores_category_metadata``;
the previous ``test_library_subdir_adult_site_respects_explicit_category``
was renamed and inverted to match the new contract.

### GUI args_like dropped the configured adult/original bucket names

``gui._resolve_output_dir`` built a ``SimpleNamespace`` for
``cli._library_subdir_for`` that omitted ``_library_adult`` and
``_library_original``. The ``getattr(..., None) or "Adult"``
fallback in the CLI function meant GUI downloads always used the
hardcoded ``"Adult"`` / ``"Original Works"`` strings, even when
the user had renamed those buckets in preferences. Now plumbed
through from ``KEY_LIBRARY_ADULT_FOLDER`` / ``KEY_LIBRARY_ORIGINAL_FOLDER``.

### GUI save-target gate ignored library subfolders

The autosort gate fired only when "Save to" equalled the library
root verbatim. Any remembered subfolder (e.g. last-used
``Harry Potter/`` from a previous FFN download) silently bypassed
the adult routing and put adult-site downloads into whatever
folder happened to be selected. ``_resolve_output_dir`` now
treats any save target *inside* the library root as
autosort-applicable: adult-site URLs land in the configured Adult
bucket regardless of which subfolder was selected. No prompt — an
adult-site URL is unambiguous intent, and second-guessing it with
a dialog adds friction to a flow that should just do the right
thing. Save targets outside the library root remain untouched.

### Scanner cemented historical misplacements via parent-folder backfill

The real driver behind "erotica in ``Harry Potter/``". The
library scanner identifies each file via
``library/identifier.py``; ``_fandom_from_parent_folder`` was
backfilling the parent folder name (``"Harry Potter"``) onto
files whose metadata had no embedded fandom, including adult
downloads that had landed there pre-Adult-routing or via the
broken save-target gate above. Once a Literotica / AFF / Chyoa
file was tagged with ``fandoms=["Harry Potter"]``, every
subsequent ``--scan-library`` + ``--reorganise-library`` cycle
cemented that placement — the misfile was self-perpetuating.

``identify()`` now accepts optional ``adult_folder`` and
``original_folder`` kwargs. When the file's source URL maps to an
adult or original-fiction adapter, ``metadata.fandoms`` is forced
to ``[adult_folder]`` (or ``[original_folder]``) **before** the
parent-folder backfill runs and **regardless** of what
``metadata.fandoms`` already carried. The scanner reads bucket
names from prefs via ``_resolve_bucket_folders()`` and threads
them through. The catch-all
``_NON_FANDOM_FOLDER_NAMES`` set picked up ``"adult"``,
``"original"``, and ``"original works"`` so a no-source-URL
EPUB in those folders doesn't get its bucket name treated as a
fandom.

Net effect for users with a pre-existing library where adult
files leaked into fandom folders: the next scan + reorganise
cycle migrates everything to the dedicated bucket
automatically. One-shot heal of legacy placements.

Tests in
``tests/test_library_folder_fandom.py::test_identify_routes_adult_adapter_to_adult_folder``,
``tests/test_library_folder_fandom.py::test_identify_routes_original_adapter_to_original_folder``,
``tests/test_library_folder_fandom.py::test_identify_adult_override_supersedes_existing_fandom``,
``tests/test_library_folder_fandom.py::test_identify_adult_override_disabled_when_folder_arg_omitted``,
``tests/test_library_folder_fandom.py::test_identify_non_adult_adapter_unchanged_by_override_arg``,
``tests/test_library_folder_fandom.py::test_non_fandom_folder_set_includes_adult_and_original_buckets``.

### EPUB title-page leaked adult-site category as a fandom

The EPUB exporter wrote a ``Category: bdsm`` row to the title
page whenever ``metadata['category']`` was set; ``updater._fill_from_epub``
on the read side overwrites ``md.fandoms`` with the title-page
category value, treating it as the canonical fandom. End result:
even after Fix 2 above routed a Lush download to ``Adult/``
correctly, the next library scan read ``Category: bdsm`` from
the EPUB and re-tagged the story with ``fandoms=["bdsm"]``,
re-leaking it on the next reorganise.

The category row is now suppressed for adult adapters
(classified via ``library.identifier.adapter_for_url``). Other
adapters where ``category`` actually carries a fandom (FicWad,
FFN) keep the row. The kink value remains preserved in the
``dc:subject`` block via the existing genre/characters tags.

Tests in
``tests/test_exporter_output.py::test_is_adult_story_classifies_by_url``,
``tests/test_exporter_output.py::test_adult_lush_story_has_no_category_row_in_html_export``,
``tests/test_exporter_output.py::test_non_adult_story_still_has_category_row``,
``tests/test_exporter_output.py::test_adult_epub_export_has_no_category_in_title_page``.

## 2.4.28 — 2026-05-19

Round-6 multi-AI deep-audit pass (Claude + Gemini Pro + GPT-5.5).
Targeted the previously-unaudited surface (``gui_search.py``,
``gui_watchlist.py``) plus round-5 follow-ups that were verified
real but not yet patched, plus a fresh-eyes sweep of
``download_queue.py`` / ``notifications.py``. Eleven correctness
fixes; tests now exercise the new contracts so a regression would
trip an explicit failure.

### Watchlist autopoll-vs-manual-poll data-loss race (CRITICAL)

`run_once` took ``_RUN_ONCE_LOCK`` *after* both call sites (autopoll
thread + GUI "Run Now" worker) had already pre-loaded their own
copy of the store from disk. Interleave: A loads → B locks +
runs + saves → A locks + iterates over its stale in-memory list
+ saves → B's writes are silently overwritten. Last-checked
timestamps, dedup baselines, and cooldowns from one run would
vanish if the other ran concurrently. `run_once` now calls
`store.reload()` immediately after acquiring the lock so both
callers operate on the post-lock disk state.

Test in ``tests/test_watchlist.py::test_run_once_reloads_store_inside_lock``.

### `fetch_until_limit` no longer halts on filtered-empty pages

Wattpad's `mature=exclude` / `completed=complete` filters run
client-side over the upstream API page. A page that's entirely
mature stories returns `[]` from `search_wattpad` even when the
next upstream page has keepers. The old `if not page_results:
break` mistook the filtered-empty page for end-of-results and
silently dropped every later match.

`SearchPage(list)` adds an explicit `exhausted: bool` flag.
`search_wattpad` marks pages as exhausted=False when the upstream
returned a full WP_PAGE_SIZE batch but the client filter drained
it, and exhausted=True only when the upstream returned fewer rows
than a full page. `fetch_until_limit` walks through filtered-empty
non-exhausted pages, bounded by `_FETCH_UNTIL_LIMIT_MAX_PAGES` so
a misbehaving site can't pin the worker forever. Plain-list
returns from legacy `search_*` functions are still treated as
exhausted-on-empty for back-compat.

Tests in ``tests/test_bugfix_sweep.py``:
``test_fetch_until_limit_walks_through_filtered_empty_pages``,
``test_fetch_until_limit_legacy_empty_list_still_breaks``,
``test_search_wattpad_filtered_empty_is_not_exhausted``.

### gui.py: every worker thread now reads from `_DownloadParams`

`_export_story`, `_resolve_output_dir`, `_run_download`, and
`_run_preview_voices` all read `self.format_ctrl.GetValue()`,
`self.output_ctrl.GetValue()`, etc. directly from wx widgets on
worker threads. wxPython on Windows usually returns sensible data
but the access is officially unsupported and races against widget
destruction.

`_DownloadParams` is a frozen dataclass; `_snapshot_download_params()`
populates it on the main thread; every entry point (`_on_download`,
`_on_update`, `_on_preview_voices`, `_on_add_from_url_list`, the
clipboard watcher, search-frame Download Selected / picker / series
merge) takes one snapshot and threads it through to the worker. A
queued batch now uses the settings that were active when the user
ticked OK — flipping the format dropdown mid-batch no longer
retroactively changes which format old queued items export as.

### `_perform_update` blocks when background work is running

`_update_succeeded` calls `sys.exit(0)` to release the
ZipExtractor.exe waiting on the parent PID. Before this fix, a
per-site download queue worker still draining when the update
download finished would be killed silently. `_perform_update` now
refuses to launch the updater while `_has_active_background_work()`
returns true; the user gets the same protection the close-X dialog
gives them. The success path stays a fast exit (ZipExtractor.exe
would otherwise hang).

### gui_search.SearchFrame: snapshot + generation token + folded callback

The search worker used to read `self._exhausted_sites` from a
worker thread, then clear busy *before* dispatching the populate
callback — a fast second click could squeeze into the gap and
trigger a partial double-search. The worker now operates on an
immutable `_SearchJob` (frozen dataclass) that captures the
exhausted-sites set at the moment Search/Load-More was clicked.
A generation token drops a stale result if a newer search started
before this one finished. Busy and results are committed in a
single main-thread callback, so the user can no longer "fall
into" the gap between them.

Load More is now driven by the explicit `_upstream_exhausted`
flag (which combines `SearchPage.exhausted` for per-site frames
and the erotica fan-out's `exhausted_sites` set), instead of
`bool(new_results)`. The old check disabled Load More after the
first filtered-empty page even though upstream had more.

Dead code: `_refresh_title_prefix` and `_prefixed_title` removed.
The NVDA-targeted `[x]/[ ]` title mirror was deprecated in round 5
when wxPython's native MSAA check state proved reliable; the
helper was rewriting column 0 to its current value, which made
some screen readers double-announce on each tick.

### gui_watchlist UI race fixes

* `_polling` re-entrancy guard: a second poll started before the
  first finishes is rejected — accelerators / programmatic
  callers could previously slip past the disabled buttons.
* `_on_poll_done` now reloads first, then clears busy. The old
  order called `_set_poll_busy(False)` → `_on_selection_change()`
  → `_reload()`, deriving button enable state from soon-to-be-
  stale selection indexes.
* `_reload()` failure nulls `self._store`. `_require_store()`
  refuses add/remove/toggle when the store didn't load, so the
  in-memory list can't drift from disk.
* `_on_toggle_enabled` reverts the in-memory `Watch.enabled` flip
  when the disk write fails — otherwise subsequent operations on
  the same frame would read the wrong state.
* `_on_remove` uses `with wx.MessageDialog`; defensive `if not
  self:` guard on the CallAfter target.

### download_queue.py: snapshot no longer reports false-idle

`_drain` pulled an item off `self._q` (dropping `qsize()` to 0)
*before* acquiring `self._lock` to bump `self._active` from 0 to
1. During the gap, `DownloadQueues.snapshot()` returned an empty
dict — making `_has_active_background_work()` (and the update
guard / close-confirm built on it) briefly conclude the site was
idle even though a job was about to run. A `_pending` counter is
now bumped under the same lock as the queue put and the
`_active` decrement, so `(active + pending) >= 1` holds for the
entire job lifetime.

`_drain` also caught `BaseException`, which would have swallowed
a `SystemExit` / `KeyboardInterrupt` routed to the worker. Narrowed
to `Exception`.

Test in ``tests/test_bugfix_sweep.py::test_download_queue_snapshot_never_reports_false_idle``.

### notifications.py: rate-limit sleep is no longer under the lock

`_wait_for_channel_slot` held `_LAST_SEND_LOCK` during `time.sleep`,
which would briefly block an unrelated channel's caller from
computing its own send slot. Reservation pattern now: bump the
table under the lock, sleep outside it. Not a bug in production
(dispatch is serialised by `_RUN_ONCE_LOCK`) but a foot-gun for
the moment anything else calls `dispatch` in parallel.

## 2.4.27 — 2026-05-19

### StoryPickerDialog preserves ticks across filter changes

The dialog derived its "preserved ticks" set from the
currently-visible widget state. Toggling the section filter
(``All`` → ``Own only`` → ``All``) dropped every favorites tick
because favorites weren't visible during the intermediate refresh.
Now an authoritative ``_checked_urls`` set tracks every checked
URL whether visible or not; refresh, Select All, and OK all sync
the visible widget into the set rather than re-reading the visible
state as authoritative.

## 2.4.26 — 2026-05-19

### LlmSettingsDialog Save also bypassed _alive

Same shape as v2.4.25 but for LlmSettingsDialog: Save ended the
modal without flipping `_alive`, so a test / install / pull worker
that completed after Save would still touch the destroyed dialog.
Save now flips `_alive` first.

## 2.4.25 — 2026-05-19

### TtsProvidersDialog Save/Cancel bypass fix

The `EVT_CLOSE` handler was the only path that flipped `_alive` to
`False`. Save (`wx.ID_OK`) and Cancel (`wx.ID_CANCEL`) ended the
modal directly, leaving `_alive == True` while background Piper
install / voice-download workers were still running — letting
`_after_install_piper` / `_after_download_voices` touch destroyed
controls. Both button paths now flip `_alive` before ending the
modal.

## 2.4.24 — 2026-05-19

### LLM dialog: stale completions can't leak into wrong provider

`LlmSettingsDialog._on_test_done` and `_on_pull_done` used the
*current* selected provider when merging discovered model names into
the dropdown. If the user switched provider mid-flight — started an
Ollama probe, switched to OpenAI before it finished — Ollama model
names ended up in the OpenAI dropdown. Each callback now validates
the provider matches the one the worker was started for, and the
Ollama-only pull explicitly checks for `provider == "ollama"` before
merging.

## 2.4.23 — 2026-05-19

### Picker flow no longer clears busy while the modal is open

`_run_picker_download` (bookmarks / author-page batch dispatch)
scheduled the picker via `wx.CallAfter` and returned immediately,
which let `_run_download`'s outer `finally` clear `_global_busy`
while the modal picker was still on screen — clipboard watcher and
double-clicks could fire a second download into that gap. Worker
now blocks on a `threading.Event` until the picker resolves, with
the event also registered in `_pending_worker_dialogs` so app close
wakes it instantly.

## 2.4.22 — 2026-05-19

### Voice preview is now actually global-busy

`_on_preview_voices` used to route through `_enqueue_site_job(...,
kind="preview")`, but `_enqueue_site_job` ignores the `kind`
parameter — so close-confirmation never reached the
`"Voice preview in progress"` branch (existing dead code), main
buttons stayed enabled during preview, and concurrent previews on
different sites could pop overlapping dialogs. Voice preview now
spawns a daemon thread under `_set_busy(True, kind="preview")` /
`_set_busy(False)`, matching the semantics the close-confirmation
branch already assumed.

## 2.4.21 — 2026-05-19

### gui_dialogs.py audit follow-up — two more cancel/close races

- **`OptionalFeaturesDialog` Close button now flips `_alive` before
  ending the modal.** The previous one-liner closed the dialog
  without signalling the alive flag, so a background install (cf-solve
  pulls Playwright + chromium ~400 MB) could still drop log-line
  CallAfters on destroyed widgets.
- **`AddFromUrlListDialog` Cancel button signals the worker.** The
  default `wx.ID_CANCEL` handler ended the modal without flipping
  `_alive` or signalling `_cancel_event`, so a running URL-list
  extractor could call `_extract_done` / `_extract_failed` against a
  destroyed dialog.

## 2.4.20 — 2026-05-19

### gui_dialogs.py audit — four fixes

Last roundtable thread of the session (Gemini Pro + GPT-5 + me) on
`gui_dialogs.py`. Verified fixes:

- **`SeriesPartsDialog` no longer returns `wx.ID_OK` without a
  selection.** Docstring promised "Returns wx.ID_OK if a part was
  picked"; the code unconditionally ended the modal as OK regardless,
  so callers reading `picked_url() is None` would dispatch a no-op
  download. Now returns `wx.ID_CANCEL` when nothing is selected.
- **`VoicePreviewDialog` sample filenames sanitise the voice id.**
  Namespaced voice ids (`edge:en-US-AriaNeural`, `piper:lessac-medium`)
  contain `:` which is illegal in Windows filenames, and `/` would
  create unintended subdirectories. Now passed through the same
  `[^A-Za-z0-9_.-]` filter as the character name.
- **`VoicePreviewDialog` OK button runs the same shutdown as Close.**
  The previous wiring bound only `EVT_CLOSE`, so clicking OK / hitting
  Enter ended the modal without flipping `_alive`, stopping the
  player, or cleaning up the temp dir — leaving the synthesis worker
  free to land `wx.CallAfter` on a destroyed dialog and leaking a
  preview tempdir per dialog open. Extracted `_shutdown` and bound
  it to both paths.
- **`LlmSettingsDialog` no longer commits per-provider creds on every
  dropdown switch.** `_stash_provider_from_fields` used to write
  directly to prefs, so editing OpenAI creds → switching to Anthropic
  → hitting Cancel still persisted the OpenAI edits on disk. The
  stash now lives in an in-memory `_provider_archive` overlay; only
  the Save handler flushes the whole map to prefs.

Full suite: **1416 passed**, 8 GUI smoke pass under xvfb.

Known follow-ups in gui_dialogs.py still deferred (each verified real,
each non-trivial): StoryPickerDialog drops checked entries across
filter changes; `OptionalFeaturesDialog` / `TtsProvidersDialog` /
`AddFromUrlListDialog` button paths leave `_alive` true while workers
may still be running; `LlmSettingsDialog` test/pull completions can
populate the wrong provider's dropdown when the user switches
provider mid-flight; `AddFromUrlListDialog`'s `max_results` cap
applies after extraction completes instead of bounding the work
upstream.

## 2.4.19 — 2026-05-19

### Round 5 follow-up — three of the deferred attribution items

Three of the items flagged as "deferred" in 2.4.18 were tractable
enough to land in the same session:

- **LLM HTTP 429 / 5xx now retries with bounded backoff.** A single
  rate-limit response used to record an "llm" failure and disable
  attribution for every remaining chapter. The new
  `_llm_http_with_retry` honours `Retry-After` (capped at 30 s so a
  malicious header can't stall the render), falls back to exponential
  backoff + jitter otherwise, and gives up after 3 attempts. The
  recoverable status set is `{408, 425, 429, 500, 502, 503, 504}`.
- **LLM window slicing now expands by `overlap` on both sides.** Quotes
  whose midpoint lay near a chunk boundary could be passed to the
  prompt with their opening or closing words trimmed off, which
  reliably caused refusal or speaker hallucination on the affected
  quote. The slice is now `full_text[max(0, pos-overlap) :
  min(total, end+overlap)]`.
- **fastcoref pronoun resolution searches in both directions.** The
  previous tail-only lookup missed every leading-tag pattern
  (`He smiled and said, "Hi."`) — about half of natural dialogue
  attribution. Now finds the nearest pronoun within 80 chars on
  either side of the quote boundary and resolves the cluster from
  whichever side wins.

+2 regression tests for the retry helper (success-after-retry and
exhausted-retries-raises). Full suite: **1416 passed**.

## 2.4.18 — 2026-05-19

### Round 5 audit cont. — tts / attribution / gui (13 fixes)

Three more roundtable threads (Gemini Pro + GPT-5 + me) on the bigger
files: `tts.py`, `attribution.py`, `gui.py`. Each finding verified
against actual code before applying. Gemini's "cumulative timestamp
drift" claim was rejected after GPT-5 pushed back without a repro.

TTS (`ffn_dl/tts.py`):

- **`_probe_ms` now fails closed.** `subprocess.run` didn't check
  returncode and accepted ffprobe's `"N/A"` (float() raises ValueError
  on it) — both paths emitted `0`-ms chapter durations or crashed at
  the very end of the m4b build. A 0-ms chapter has START==END and
  later chapters all share the same offset; an M4B with broken
  chapter markers is actively hostile to NVDA's chapter navigation,
  so a clean RuntimeError is strictly better than poisoned ToC.
- **FFMETADATA1 escaping handles lone `\\r`.** Previously only
  `\\r\\n` was normalised; an orphan CR in a scraped title could
  prematurely terminate the value at the ffmpeg parser, silently
  dropping every subsequent chapter marker. Now CRs are normalised
  to `\\n` before the newline-escape pass.
- **`_html_to_audiobook_text` uses `separator="\\n"` on nested blocks.**
  Default empty-separator `get_text()` mashed `<div><p>A.</p><p>B.</p></div>`
  into `A.B.`, mangling dialogue boundaries and TTS prosody. Block
  children now keep their boundaries.
- **`VoiceMapper` quarantines a corrupt voice map.** An unreadable
  JSON used to be silently treated as empty, and the next `save()`
  overwrote the only copy. Now the corrupt file is renamed
  `.corrupt-<ts>.json` so users (or support) can recover whatever
  was salvageable. Voice consistency across a long fic is part of
  how a listener tracks who's speaking, so silently losing the map
  is a real regression.
- **`generate_audiobook` cleans up `build_tmp` on every exit path.**
  Cleanup was bolted to the final `build_m4b` `try/finally`, so any
  exception before that point (progress callback raise, cover-fetch
  error, intro-synth crash) leaked the per-run scratch dir holding
  assembled chapter MP3s — potentially hundreds of MB per failed
  run. Refactored into an inner function with one outer `try/finally`.

Attribution (`ffn_dl/attribution.py`):

- **LLM circuit-breaker key includes provider/model.** Was always
  `("llm", None)` because `normalize_size("llm", *)` returns None, so
  a failed OpenAI run permanently disabled every other LLM config
  (Ollama, Anthropic, etc.) for the rest of the process. Now uses
  `llm_cache_token(provider, model)` as the discriminator.
- **`_looks_quoted` no longer treats lone smart apostrophes as
  dialogue.** `’` (U+2019) is overwhelmingly the modern English
  apostrophe; the previous predicate flagged every contraction-laden
  narration segment as quoted, dragging non-dialogue into the LLM
  attribution batch and inflating cost/latency. Single curly quotes
  now require the `‘…’` pair.
- **Ollama speaker attribution pins `temperature=0`.** The A/N
  classifier had this fix; speaker attribution didn't. Ollama's stock
  0.8 default made the same chapter come back with different speakers
  on consecutive renders, scrambling voice consistency.
- **LLM `neutral` emotion now actually overrides regex tags.** The
  normaliser collapsed "neutral" and "no label" both to `None`, so an
  LLM correcting a wrongly-tagged `angry` to `neutral` was silently
  discarded. Introduced an explicit `_LLM_EMOTION_SENTINEL_CLEAR` so
  the caller can distinguish "clear existing" from "no signal". A
  test that enshrined the old buggy behaviour was updated to assert
  the corrected semantics.

GUI (`ffn_dl/gui.py`):

- **`_announce_label` no longer skips NotifyEvent on stock widgets.**
  `ctrl.GetAccessible()` returns `None` for every stock wx control
  with no custom accessible object — which is essentially all of
  them in this app. The old code bailed there, so NVDA's
  name-change wake-up only fired on widgets with a custom accessible
  (basically never). Now calls `wx.Accessible.NotifyEvent` directly
  on the ctrl regardless. Status updates ("(installing...)",
  download progress, install failure reasons) now actually wake the
  screen reader on the spot instead of waiting for next focus poll.
- **Clipboard auto-download no longer permanently drops busy URLs.**
  `_on_clip_timer` added the URL to `_watch_seen` *before* the
  `_global_busy` check, so a URL detected during an active download
  was logged as "Queued (busy)" (a lie — there is no queue) and then
  permanently blacklisted from re-detection. Now `_watch_seen.add`
  happens only after the URL is actually claimed for processing; the
  busy log message is reworded from "Queued" to "Skipped" so the
  user knows to re-copy.
- **Attribution backend install can't double-start.** Switching the
  dropdown re-enabled the Install button via
  `_refresh_attribution_status` even while a background pip-install
  thread was still running, letting the user spawn a second installer
  that raced the first over the same venv. Added
  `_installing_attribution: set[str]`; the install handler refuses
  to spawn a second worker for the same backend, and the status
  refresher shows "(installing...)" instead of re-enabling the
  button on backend change.
- **`DownloadQueues` listener is removed on close.** The class-level
  listener registry kept a reference to the destroyed `MainFrame`
  alive for the rest of the process, scheduling stale
  `wx.CallAfter` against a frame that was already gone. Now
  `_on_close` calls `DownloadQueues.remove_listener` before the
  frame tears down.

+6 regression tests (`_looks_quoted`, LLM failure key,
`_llm_normalise_emotion` clear sentinel, `_escape_ffmeta` lone CR).
Full suite 1414 passed (was 1408 in 2.4.17). GUI smoke tests pass
under xvfb.

Known open findings deferred to a future round (each verified real,
each non-trivial to fix safely):

- Worker threads in `gui.py` read several wx widgets directly
  (`_export_story`, `_resolve_output_dir`, `_run_preview_voices`) —
  needs a snapshot-on-main-thread refactor across multiple call sites.
- `_perform_update` calls `progress.WasCancelled()` from the worker
  thread; needs a wx.Timer polling pattern instead.
- Picker flows (`_run_picker_download`) clear busy state while the
  modal picker is still open, briefly allowing overlapping clipboard
  triggers. Needs `threading.Event` synchronisation.
- Voice preview enqueues with `kind="preview"` but the queue
  worker doesn't propagate `kind`, so close-confirmation never shows
  the preview-specific message.
- HTTP 429 from LLM providers has no retry / `Retry-After` handling —
  one rate-limit on chapter 3 disables LLM attribution for the rest
  of the render.
- LLM speaker-attribution window-slicing can pass a partial quote to
  the prompt when a quote spans a chunk boundary; expanding the slice
  by `overlap` on both sides fixes it but wants a regression test.
- fastcoref pronoun-resolution only searches forward of the quote, so
  "He smiled and said, 'Hi.'" patterns are missed under that backend.
- `_update_succeeded` calls `sys.exit(0)`, bypassing close-confirmation
  for active downloads / Ollama pulls / preview jobs.

## 2.4.17 — 2026-05-19

### Round 5 multi-AI audit (self_update + search)

First pass on the previously-unaudited surface. Gemini Pro + GPT-5 +
me on a shared roundtable thread; every finding verified against the
actual code or live site before applying. Three of Gemini's FFN
search-form claims were rejected after fetching the real form via
`curl_cffi` and reading the option IDs (FFN_WORDS, FFN_CROSSOVER, and
the "Rated: Fiction" prefix on result meta all matched the current
code).

Self-update (`ffn_dl/self_update.py`):

- **Drive-root install paths break the update helper.** The hand-rolled
  `_q(p)` quoter wrapped paths in literal `"..."`. At a drive root
  (`D:\`) the result is `"D:\"`, whose trailing `\"` parses as an
  escaped quote under `CommandLineToArgvW` — the next argument gets
  glued onto `--output` and the helper never sees `--current-exe`. Now
  goes through `subprocess.list2cmdline()`, which doubles trailing
  backslashes per the Microsoft argv spec.
- **Download truncation guard could miss a short body matching its
  own Content-Length.** The truncation check trusted `Content-Length`
  *or* the API-declared `expected_size`, never both. A server returning
  50 MB with a matching `Content-Length: 50 MB` header would pass the
  guard even when GitHub's release API said the asset was 100 MB. Now
  both sizes are checked independently, and the loop aborts as soon
  as `done` exceeds either declared size — closing the disk-fill /
  short-update window for the case where the SHA-256 digest is absent.
- **`_parse_version` accepts prerelease tags as stable.** `re.match`
  isn't anchored, so `v1.2.3-beta` / `v1.2.3rc1` / `v1.2.3.4` all
  parsed as stable `(1, 2, 3)`. GitHub's `/releases/latest` skips
  prereleases by default so it's not currently exploitable, but if
  one ever ships unmarked we'd happily install it as a stable update.
  Now anchored with `re.fullmatch`.
- **`can_self_replace` returns True for a directory named
  `ZipExtractor.exe`.** `.exists()` doesn't discriminate; the GUI
  would have offered an in-place update that then failed at
  `shutil.copy2`. Switched to `.is_file()`.
- **Repack heuristic only flattens when the extracted zip has exactly
  one top-level entry.** A release zip with stray files (README at
  root, `__MACOSX/`, etc.) would skip the flatten step and install
  the new app nested inside `ffn-dl-vX.Y.Z/`, leaving the old binary
  in place. Now walks the extracted tree to find a directory
  containing the running exe by name and refuses the update if
  nothing matches — half-installing was strictly worse than aborting.
- **`ShellExecuteW` lacks argtypes/restype.** Defensive correctness:
  ctypes' default `c_int` truncates the 64-bit `HINSTANCE` return
  value. The `<= 32` success-code semantics survived truncation in
  practice, but the signature is now declared properly.

Search (`ffn_dl/search.py`):

- **AO3 `language="any"` emits `language_id=any` instead of omitting
  the filter.** The label-lookup's success path conflated `matched =
  None` with "no match" and fell back to passing the literal `"any"`
  string as a language code. AO3 has no language whose code is `any`,
  so the search returned zero results instead of all-languages.
  Sentinel-based lookup now distinguishes "found, but value is None"
  from "not found".
- **Wattpad `completed=True`/`False` (bool from `WP_COMPLETED`) is
  silently dropped.** `_norm(True)` produced `"true"`, which never
  matches the `"complete"` / `"in-progress"` arms. Anyone passing the
  WP_COMPLETED table value through verbatim got an unfiltered result
  set. Booleans now normalize to their string equivalents.
- **Lushstories series collapse over-groups numeric-tail titles.**
  The bare-slug-as-part-1 adoption ran as long as a single `-N`
  suffixed sibling existed, so `route` + `route-66` would collapse
  into a fake 66-part series. Now requires at least two explicit
  suffixed siblings (`foo-2` AND `foo-3`) before adopting a bare slug.
- **AO3 `series_parts` isn't sorted by part number.** Literotica and
  Lushstories sort their members before producing `series_parts`; AO3
  was appending in raw search-result order so downstream consumers
  iterating the list could read chapters out of order. Now sorted by
  `series[0].part` with unknown parts trailing.
- **FFN chapter count truncates above 999.** `Chapters: 1,234` parsed
  as `1` because the regex didn't accept commas (it did for words).
  Now `[\d,]+` matches both.

Rejected after live-form verification (documenting so they don't
re-surface): `FFN_WORDS` IDs match FFN's current `words=` param
exactly (1→`<1K`, 2→`<5K`, 3→`5K+`, ...); `FFN_CROSSOVER`
matches `formatid=` (1=only, 2=exclude); result meta says "Rated: T"
not "Rated: Fiction T" — the "Fiction" prefix only appears on the
composite K-T filter option label, not in story listings.

Known issue surfaced but not patched (would require a search-fn
contract change): `fetch_until_limit` halts on the first empty page
returned by `search_wattpad`, but Wattpad applies its `mature` /
`completed` filters client-side after one 20-item API page — so a
filtered-empty page can stop pagination before genuine matches at
higher offsets are reached. Worth fixing as a follow-up by returning
a `(results, next_page, exhausted)` tuple from search functions.

## 2.4.16 — 2026-05-18

### Watchlist + merge-in-place audit (round 4 of multi-AI deep debug)

Final round of the multi-AI audit. Each finding was verified against
the actual code; one Gemini claim (`store.update()` doesn't persist)
was rejected after grepping the file — the existing `update()` calls
`self.save()` on every change.

- **EPUB merge-in-place doesn't drag `</body></html>` into chapter
  HTML.** `_read_epub_chapters` decoded the item's full XHTML document
  and then sliced from after the `<h2>` to end-of-string. That kept
  the trailing `</body></html>` as part of the recovered chapter
  body, which the next export wrote verbatim — over a few update
  cycles the merged EPUB accumulated nested broken markup. Now the
  reader extracts just the `<body>` inner HTML before chapter-
  splitting.
- **HTML chapter blocks survive `</div><hr>` inside chapter prose.**
  The block regex was anchored only on the non-greedy `</div><hr>`
  terminator. If author HTML happened to contain a literal
  `</div><hr>` sequence (rare but real on AO3 cross-posts and some
  FFN imports), the match stopped early and silently truncated the
  rest of the chapter body. Added a trailing lookahead so the
  terminator must be followed by the next chapter wrapper, the
  closing `<body>`, or end-of-file.
- **Recovered chapter titles unescape HTML entities.** The exporter
  HTML-escapes titles on write (`A &amp; B`); the reader used to
  preserve the escaped form so the *next* export's `escape()` ran a
  second time and produced `A &amp;amp; B`. Every merge-in-place
  cycle compounded the escape level. Recovered titles now go through
  `html.unescape()` so the next export's escape is the only one
  applied. (An existing test enshrined the old buggy behavior; it's
  been updated to assert the correct round-trip.)
- **Watchlist runner survives a misbehaving notifier.** The default
  `dispatch_notification` never raises, but custom notifiers passed
  in for tests or experimental channels might. An unhandled exception
  there would abort the whole `run_once` loop and leave every
  remaining watch's `last_checked_at` / cooldown stale. The dispatch
  call is now wrapped; failures are logged + surfaced on the watch's
  `last_error` and the loop continues.

+3 regression tests; full suite 1408 passed, 1 skipped.

The multi-AI audit thread (v2.4.13 → v2.4.16) shipped 30+ verified
correctness fixes across the most leveraged parts of the codebase
(scraper, exporters, every site adapter, watchlist runner, merge-in-
place reader). Both Gemini and OpenAI report no further bugs after
this round on the audited surface.

## 2.4.15 — 2026-05-18

### Convergence pass on v2.4.14 (audit round 3)

Final pass-through with Gemini and OpenAI on the v2.4.14 changes. Both
spotted the same regression I introduced in 2.4.14, and OpenAI caught
a real edge case in the new cover validation. Two fixes plus
regression tests; both AIs now report "no further bugs spotted."

- **scraper.py — 200-CF branch no longer discards seeded cookies.**
  v2.4.14 added `sess = self._rotate_browser()` to the
  200-with-Cloudflare-challenge branch in `_fetch`, but kept the
  preceding `self._maybe_seed_cf_cookies(sess, url)` call. The
  rotation built a fresh session and abandoned the cookies that had
  just been injected, defeating the seeding path's entire purpose.
  Mirror the 403 branch's correct shape: try seeding first and
  `continue` on success; rotate only on late retries when seeding
  wasn't applicable.
- **exporters.py — WebP magic check verifies the WEBP fourcc.**
  v2.4.14's `_COVER_MAGIC_PREFIXES["image/webp"] = (b"RIFF",)` only
  anchored on `RIFF`, but `RIFF` is a multi-format container — a WAV
  or AVI body mislabelled `Content-Type: image/webp` would have
  passed validation and ended up as the EPUB cover. `_looks_like_image`
  now special-cases WebP to check both the leading `RIFF` magic and
  the `WEBP` fourcc at offset 8.

+3 regression tests; full suite 1405 passed, 1 skipped.

## 2.4.14 — 2026-05-18

### Scraper core + EPUB exporter audit (round 2 of multi-AI deep debug)

Joint Gemini + OpenAI + Claude review of `scraper.py` (HTTP retry +
AIMD pacing + parallel-fetch + chapter cache) and `exporters.py` (EPUB
metadata + cover image handling). Findings were cross-checked against
the code; some AI claims were rejected after verification (e.g. the
"legacy `.html` cache file will JSON-fail and self-delete" hypothesis
— the legacy file already contained JSON, just with the wrong
extension, and v2.4.12 tests already proved it loads fine).

#### scraper.py

- **Browser rotation now actually reaches the in-flight retry.**
  `_fetch` captured a local `sess` once at entry. Calls to
  `_rotate_browser` swapped the *thread-local* session but the loop
  kept using the original — so the retry that triggered the rotation
  re-hit Cloudflare with the same flagged TLS fingerprint, defeating
  the evasion layer. `_rotate_browser` now returns the new session
  and `_fetch` rebinds `sess` on every rotation point (200-CF-
  challenge, 429/503, late 403).
- **`_new_session` snapshots `_browser` under the lock.** Reading
  `_browser` twice without a lock could produce a session that
  impersonates one browser but carries another browser's client
  hints if a concurrent rotation slipped between the reads —
  exactly the "obvious bot" fingerprint Cloudflare scores against.
- **AIMD bump no longer cascades 2× per parallel worker.** When N
  parallel workers hit a single 429 burst and all recover with 200,
  each one used to call `_bump_delay_up` and double the shared
  delay; concurrency=5 produced a 32× jump that pinned the scraper
  at `delay_ceiling` from one rate-limit window. Each call now
  passes a snapshot of `_current_delay` taken at throttle time, and
  the bump no-ops if a sibling already doubled the shared value.
- **`chunk_size` is measured in URLs in parallel mode.** Pre-2.4.14
  the inter-batch `_delay()` incremented `_fetch_count` once per
  batch, so `concurrency=5`/`chunk_size=10` only paused every 50
  chapters instead of every 10. `_delay()` now accepts a `fetches=N`
  kwarg that `_fetch_parallel` passes (with the previous batch size)
  so the chunk boundary is crossed cleanly.
- **Cache load tolerates corrupt-shape JSON without crashing.**
  `_load_chapter_cache` / `_load_meta_cache` now catch `TypeError`
  and assert `isinstance(data, dict)` — a cache file truncated to
  `null` / `[]` used to leak a `TypeError` past the corruption
  handler. The unlink that follows is also wrapped so a permission
  error on cleanup doesn't prevent the refetch.

#### exporters.py (EPUB + cover)

- **EPUB export survives present-but-`None` metadata.** Several
  fields are read with `dict.get(key, default)`, which returns the
  stored value when the key exists — including `None`. Pre-2.4.14
  `meta["language"]=None` (scraped from some FicWad pages) would
  `AttributeError: 'NoneType' has no attribute 'lower'` halfway
  through the export, leaving the user with no file. `language`,
  `genre`, `characters`, `status`, `date_updated`, `date_published`
  all now coerce defensively.
- **`<dc:modified>` no longer emitted.** That tag isn't a valid
  Dublin Core element, and ebooklib already emits the correct
  `<meta property="dcterms:modified">` automatically at write time
  — the old code produced an invalid EPUB with both the bogus tag
  and a duplicate of the valid one. (Updated date stays in the
  title-page metadata table.)
- **Cover content-type validated at fetch and on cache read.** A
  Cloudflare HTML challenge page served with
  `Content-Type: image/jpeg` used to sail straight into
  `book.set_cover` and end up as the EPUB cover. Fetch now checks
  the normalised content-type against an allowlist
  (`image/{jpeg,png,gif,webp}`) and the magic-byte prefix; bad
  responses return `None` rather than caching the lie. The cache
  read path also revalidates, so entries written by a pre-2.4.14
  build that got poisoned with HTML get evicted on next access
  instead of waiting out the 7-day TTL.
- **Cover filename no longer leaks content-type parameters.**
  `media_type.split("/")[-1]` on `"image/png; charset=utf-8"`
  used to produce `"images/cover.png; charset=utf-8"`, which broke
  ebooklib's manifest. The fetcher now strips parameters before
  the lookup.

+10 regression tests; full suite 1402 passed, 1 skipped.

## 2.4.13 — 2026-05-18

### Site-adapter audit (round 1 of multi-AI deep debug)

Joint Gemini + OpenAI + Claude review of `ao3.py`, `wattpad.py`,
`royalroad.py`, `ficwad.py`, `mediaminer.py`. Each finding was verified
against the actual code (some AI claims were rejected after
verification — e.g. the proposed `and → or` change to Wattpad's
bilingual paid-stub detection, which a real fixture confirms is
correct).

#### AO3

- **Summary preserves paragraph separation.** `get_text(strip=True)`
  with no separator collapsed `<p>First.</p><p>Second.</p>` into
  `"First.Second."` in the work metadata. Now uses `"\n"` as
  separator.
- **Co-authored works keep all bylines.** The byline parser used
  `find()` and silently dropped every author after the first. We now
  collect all `/users/<name>/pseuds/<pseud>` links and join with
  `" & "`.
- **Chapter summaries, notes, and end-of-chapter notes are no longer
  dropped.** AO3 stores chapter-level commentary in sibling
  `notes`/`end notes` modules outside `div.userstuff`; the old parser
  serialised only the body. Each kept block is rendered as a labelled
  `<aside>` alongside the chapter HTML.
- **Work-list pagination is fragment- and duplicate-`page=`-safe.**
  `_scrape_ao3_work_list` was doing `f"{base_url}{sep}page={page}"`
  with naive string concatenation. A pasted URL with a trailing
  `#fragment` pushed `page=N` into the fragment (so the server saw
  page 1 on every iteration) and a pre-existing `page=` query param
  was duplicated. Both degenerate URLs caused the de-dup guard to
  break the loop after one page. URLs are now rebuilt via `urlsplit`
  / `urlencode` so the `page` param is set authoritatively.
- **`_scrape_ao3_work_list` now logs when the 200-page safety cap
  fires**, matching the existing `scrape_series_works` /
  `scrape_author_stories` behaviour.
- **`ao3.org` mirror domain accepted for series URLs.**
  `parse_story_id` already accepted both `archiveofourown.org` and
  `ao3.org`; `scrape_series_works` only accepted the former, so the
  mirror domain raised `ValueError`.

#### FicWad

- **Author names beginning with `By` (Byron, Byakko, …) are no longer
  truncated.** The old code did
  ``if author.lower().startswith("by"): author = author[2:].strip()``,
  which ate the first two characters of any name starting with `by`.
  Now we strip only a real `"by\s+"` prefix word.
- **Absolute author URLs no longer get the FicWad host doubled.**
  `FICWAD_BASE + a_tag["href"]` produced
  `"https://ficwad.comhttps://ficwad.com/a/example"` when `href` was
  already absolute. Switched to `urllib.parse.urljoin`.
- **Summaries preserve inline word boundaries.** `get_text(strip=True)`
  collapsed `Hello <i>there</i> friend` into `"Hellotherefriend"`.
  Now uses `" "` as separator.
- **Completion status no longer flips on negated text.** A naive
  `"Complete" in meta_text` substring check matched `"Status: Not
  Complete"` and `"Complete: No"`, falsely marking incomplete stories
  as complete. Replaced with a labelled match.
- **`get_chapter_count` now follows the same chapter-discovery
  fallback as `download`.** When a story's chapter dropdown is only
  available on the first-chapter URL (rather than `/story/<id>/1`),
  `get_chapter_count` previously returned `0` or `1` while `download`
  happily walked the full table. The two now agree.

#### MediaMiner

- **Chapter links with query strings or fragments are recognised.**
  The chapter regex required `/` or end-of-string after the chapter
  id, so a link like `/fanfic/c/cat/slug/12345/2?from=index` was
  silently skipped. Loosened to `(?:[/?#]|$)`.
- **Named chapter titles like "Chapter 2: The Return" no longer
  collapse to "Chapter 2:".** The chapter-label regex used `.search`
  and returned just its slug, discarding the actual chapter name.
  Switched to `.fullmatch` so the regex is used only for bare
  "Chapter N" labels; named chapters keep their full text.
- **Absolute author/listing/read-link URLs no longer get the
  MediaMiner host doubled.** Three sites in the file built URLs by
  concatenation, mangling already-absolute hrefs. All now go through
  `urljoin`.
- **`scrape_author_works` keeps real story titles.** After resolving
  a `/user_info.php/<uid>` link, `scrape_author_stories` already
  followed the redirect to `/fanfic/src.php/u/<name>` for URL
  discovery — but `scrape_author_works` then refetched the *original*
  `user_info.php` URL for titles, which doesn't contain them. Every
  work showed up as `"Story <id>"`. Factored out a shared
  `_fetch_author_listing` helper so both methods see the resolved
  listing page.
- **`get_chapter_count` reaches read-link oneshots.** When
  `_parse_chapter_list` came up empty, only `download` knew to fall
  back to following the page's "Read" link. The two now share
  `_read_link_fallback`, so counts agree with downloads on oneshots.

#### Royal Road

- **Hidden-CSS-stripping no longer mass-deletes elements caught in
  descendant selectors.** The anti-piracy class collector treated
  `.outer .inner { display:none }` as if both classes were hidden,
  so any element with class `outer` or `inner` anywhere on the page
  was removed — potentially including the chapter body. The regex
  now only honours simple class selectors and comma-grouped simple
  selectors (`.foo, .bar { display:none }`), and uses a zero-width
  lookbehind so consecutive rules in the same `<style>` block each
  anchor cleanly.

#### Wattpad

- **Authors with more than 100 stories are no longer silently
  truncated.** `scrape_author_stories` and `scrape_author_works`
  requested `limit=100` and never paginated. A shared
  `_walk_paginated_stories` helper now follows the `nextUrl` cursor
  to walk the full list, with a 200-page safety cap and a
  cursor-self-loop guard.
- **Reading-list walks don't bail on intermediate empty pages.**
  `scrape_reading_list_works` was breaking the cursor walk if a page
  returned an empty `stories` array, even if it still advertised a
  `nextUrl`. The walk now follows the cursor authoritatively and
  only stops when `nextUrl` is gone or doesn't advance.

+18 regression tests; full suite 1388 passed, 1 skipped.

## 2.4.12 — 2026-05-14

### Multi-AI deep-debug audit fixes (Gemini + OpenAI + Explore agents)

- **Silent library wipe on schema downgrade is now impossible.**
  ``LibraryIndex.load`` previously returned an empty index for any
  schema-version mismatch — including the case where a user runs an
  older ffn-dl build on a newer index file. The next ``save()`` then
  atomically overwrote the original with ``{}`` and the user's entire
  library mapping was gone with no warning. The load path now
  snapshots the unreadable original via the existing
  ``library.backup`` module before returning empty, so a downgrade
  round-trips back to the newer build without data loss. A WARNING is
  logged with the snapshot path.

- **Atomic file writes preserve existing permission bits.**
  ``mkstemp`` defaults to mode 0600; the atomic replace then installed
  that mode in place of whatever the target had, silently turning a
  shared NAS file private (Plex / Calibre / a second uid lose read
  access). ``atomic_write_text``, ``atomic_write_bytes``, and
  ``atomic_path`` now ``shutil.copymode`` from the existing target to
  the temp before the rename. Brand-new files keep mkstemp's secure
  0600 default.

- **``atomic_path`` cleans up its temp on a failed replace.** If
  ``os.replace`` raised on the success branch (Windows file lock,
  antivirus interception, target-directory permission flip), the temp
  file was orphaned because cleanup only ran on the yield-exception
  path. Both paths now unlink the temp on failure.

- **Batch URL files saved by Windows Notepad are no longer broken by
  the UTF-8 BOM.** ``cli._read_batch_file`` opened with plain
  ``encoding="utf-8"``, so the U+FEFF BOM leaked onto the head of the
  first URL and the fetch failed with an opaque "invalid URL" error
  that hid the invisible character. Now uses ``utf-8-sig``.

- **Cloudflare cookie cache no longer collides on similar hostnames.**
  ``_host_cache_path`` previously collapsed every non-ASCII byte to
  ``_`` — two distinct IDN hosts could resolve to the same cache file
  and Cloudflare cookies bound to one host would be loaded for the
  other. The new scheme prefixes ``host-`` (sidestepping Windows
  reserved device names like ``con``, ``nul``, ``aux``) and embeds a
  SHA-256 of the hostname so two hosts can never share a file.

- **Cloudflare cookie expiry survives session reconstruction.** The
  Playwright launcher captured cookies but discarded their ``expires``
  field; curl_cffi then treated every injected cookie as
  session-scoped and the next scraper instance triggered another
  Playwright run. The launcher now preserves ``expires``, the cache
  round-trips it, and ``inject_into_session`` forwards finite positive
  values to the jar. Sentinel ``-1`` (Playwright's session-cookie
  marker) is dropped so it doesn't appear as instantly-expired.

- **NaN / Infinity in the Cloudflare cookie cache is rejected.**
  Python's ``json.loads`` accepts non-standard ``NaN`` and
  ``Infinity``; ``NaN <= 0`` is False, ``NaN > current`` is False, and
  ``current - NaN > TTL`` is False, so a corrupted ``fetched_at``
  pinned the entry as permanently fresh and the loop reused a
  long-revoked cookie forever. ``load_cached`` now explicitly rejects
  non-finite timestamps and filters non-mapping cookie entries.

- **GUI: dynamic status labels are now announced by NVDA.**
  ``wx.StaticText.SetLabel`` is silent on Windows — screen readers
  announce a control whose accessible *name* changed, not its visible
  label. The new ``_announce_label`` helper mirrors the new text into
  ``SetName`` and fires an MSAA ``OBJECT_NAMECHANGE`` so NVDA reads
  the transition (``(not installed)`` → ``(installing...)`` →
  ``(installed)``, LLM provider summary, TTS provider detail pane).

## 2.4.11 — 2026-05-13

- **Merge-in-place updates no longer mix raw and prefixed chapter
  titles.** The 2.4.10 heading change made the HTML/EPUB exporters
  write "Chapter N. Title" into the chapter ``<h2>``, which is what
  the updater reads back when merging freshly downloaded chapters
  into an existing export. Previously the recovered titles kept the
  "Chapter N. " prefix while the newly downloaded ones did not, so
  the merged story rendered with inconsistent formatting on re-export
  and the prefix could pile up over successive updates. The updater
  now strips the matching "Chapter N. " (or "Chapter N") prefix when
  reading exported HTML and EPUB chapters, restoring the raw
  ``ch.title`` round-trip. Author-written titles that legitimately
  start with "Chapter " are still preserved verbatim.
- **Version-consistency guard was tripping CI.** ``ffn_dl/__init__.py``
  still read ``__version__ = "2.4.9"`` after the 2.4.10 bump, which the
  ``test_init_version_matches_pyproject`` guard catches because the
  self-updater compares GitHub's latest release tag against
  ``__version__``. Both files now move together.

## 2.4.10 — 2026-05-13

- **Chapter headings now show the chapter number even when the author
  gave the chapter a name.** Previously, a chapter titled "The
  Beginning" rendered exactly as "The Beginning" in the TXT/HTML/EPUB
  output, with no indication of where it sat in the story. The
  exporters now share the TTS audiobook builder's heading formatter:
  named chapters become "Chapter N. The Beginning", titles that
  already start with "Chapter" or name a structural section
  (Prologue, Epilogue, Interlude, Foreword, Author's Note, …) are
  preserved verbatim, and empty/pure-number titles fall back to
  "Chapter N". The HTML TOC entries and EPUB navigation labels are
  updated to match, so a reader can see exactly which chapter they're
  jumping to.

## 2.4.6 — 2026-05-08

### Three correctness fixes (Gemini-assisted review)

- **LLM A/N cache key was too narrow.** ``_llm_an_cache_key`` only hashed
  the paragraph text and model name. Switching provider (e.g. ollama →
  openai) or endpoint while keeping the same model name silently reused
  stale cached classifications from the previous backend. The key now
  includes ``provider`` and ``endpoint`` so any change to the LLM
  configuration forces a re-classify.
- **``calibre:series_index`` was set incorrectly on every multi-chapter
  EPUB.** ``export_epub`` unconditionally wrote ``calibre:series_index=1``
  for any story with more than one chapter, falsely indicating it was the
  first entry in a named series. The field has been removed; Calibre users
  who want series ordering can set it manually or via Calibre's own tools.
- **CF solver could not retry after a transient solve failure.** When
  ``_invoke_cf_solver`` caught a generic exception (network hiccup, solver
  crash), it left the host permanently marked as "in-flight" in
  ``_cf_solve_host_state``, blocking any future solver invocation for that
  host in the same process run. The host is now removed from the state dict
  on transient failure so a later 403 burst can attempt the solver again.
  ``SolverUnavailable`` (Playwright not installed) still blocks retries
  permanently, since that failure is not transient.

## 2.4.5 — 2026-05-07

### Deep audit fixes — cache, routing, scraper sweep

A full read of every source module surfaced eleven bugs this release
patches. The destructive one (cache pruning) is first; the rest are
ordered roughly by user impact.

- **Cache-doctor key mismatch (DESTRUCTIVE).** ``check_cache``
  computed the orphan key as ``f"{site}_{parse_story_id(url)}"``, but
  for Chyoa, Lushstories, Literotica, MCStories, and Nifty
  ``parse_story_id`` returns a tuple, slug, or path — *not* the int
  hash the cache directory is actually named with. Every entry on
  those five sites was flagged as orphan on every run, and
  ``--cache-doctor --prune`` deleted them all. Fixed by adding
  ``BaseScraper.cache_key_for_url`` which mirrors the on-disk
  shape; the five affected sites override it. Also stops counting
  ``chyoa_node_<id>`` / ``llm_an`` / ``covers`` / ``cf-cookies`` /
  ``huggingface`` as story caches.
- **``detect_scraper`` was substring-matching the entire URL.** A URL
  like ``https://example.com/?ref=ao3.org`` got routed to the AO3
  scraper. Now matches against the parsed hostname (``host == name``
  or ``host.endswith("." + name)``) so a decoy substring can't
  hijack routing.
- **Chyoa canonical URL was case-sensitive.** ``/CHAPTER/Foo.99``
  fell through to the unknown-host fallback instead of canonicalising
  to ``/chapter/Foo.99``, so two URL variants for the same chapter
  could appear as separate library entries. Added ``re.I``.
- **``_fetch_parallel`` ignored ``_delay()``.** Both the sequential
  fast-path and the threaded path called ``_fetch`` directly, so
  FicWad / Royal Road / MediaMiner downloads ran without the
  configured inter-chapter pacing — and the AIMD floor never
  applied after a rate-limit response halved concurrency to 1.
  Sequential mode now sleeps between fetches; threaded mode sleeps
  between batches.
- **Literotica fetched every page even when most would be skipped.**
  ``--chapters 1`` on a 30-page story still hit the network 30
  times, and a warm cache wasn't consulted before fetching.
  Restructured to walk pages on demand, short-circuit on cache
  hits, and respect ``skip_chapters`` / ``chapter_in_spec``.
- **Cloudflare challenge as HTTP 200 killed the download.**
  ``_check_for_blocks`` raised ``CloudflareBlockError`` straight
  through the retry loop on the first 200-with-CF response, while
  the 403 form of the same failure already had retry + browser
  rotation. Now treated symmetrically.
- **AO3 ``download`` shadowed its ``chapters`` parameter mid-function.**
  A future maintainer reading ``chapters`` would have got the
  parsed list instead of the spec. Renamed the local.
- **AO3 cached-meta probe used ``[]`` lookups on the cached dict.**
  An older cached meta missing one of those keys (post-crash
  partial write, schema change) crashed the update path. Switched
  to ``.get(..., "")``.
- **FFN metadata parser had unguarded ``int()`` on optional values.**
  ``int(opt["value"])`` and ``int(time_spans[0]["data-xutime"])``
  blew up the whole metadata parse on malformed responses (FFN
  has served pages with a literal ``<option>back to top</option>``
  during outages). Both now skip individual bad entries rather
  than aborting.
- **CLI ``--update FILE`` produced raw tracebacks on bad input.**
  ``extract_source_url`` and ``count_chapters`` were called
  without try/except, so a missing file or non-ffn-dl export
  showed an opaque traceback. Now surfaces a one-line error and
  exits non-zero.
- **CLI help text was out of date.** The clipboard watcher told
  users to "paste a fanfiction.net or ficwad.com URL" even though
  the codebase supports 19 sites; the parser epilog's Supported
  sites list named seven. Both updated to the full set.

## 2.4.4 — 2026-05-06

### Audit sweep + Lushstories series grouping

Eight bugs surfaced in a focused review of the update flow, scrapers,
GUI, and library export — plus a long-standing gap in the erotica
search where Lushstories multi-part stories never grouped into series.

- **Update truncation guard.** ``self_update._download`` now raises
  when a connection drops mid-stream and the byte count doesn't match
  ``Content-Length``. Without this a partial zip could land on disk
  and either fail extraction or — worse — half-replace the install.
- **Faster update Abort.** Per-read timeout dropped from 60 s to 12 s
  so clicking Abort during a stalled HTTPS read is observed quickly
  instead of hanging up to a minute.
- **Chyoa walk no longer recurses.** The DFS over the chyoa CYOA tree
  is iterative; deep user-generated trees no longer raise
  ``RecursionError`` mid-download.
- **Watchlist quarantine collision.** Two corruption events in the
  same second on Windows used to lose the second file silently. The
  quarantine name now carries a uuid suffix and uses ``os.replace``.
- **Windows reserved filenames.** Stories titled ``CON``, ``NUL``,
  ``AUX``, ``PRN``, ``COM1``..``COM9``, ``LPT1``..``LPT9`` now save
  as ``_CON.epub`` etc. instead of failing with
  ``OSError: Invalid argument``.
- **AO3 page-walk caps.** ``scrape_series_works`` and
  ``scrape_author_stories`` cap at 200 pages, matching the existing
  cap on the tag/work-list sibling. A site-side pagination glitch
  can no longer freeze the GUI under the busy lock.
- **Bounded fandom-folder prompt wait.** Closing the main window
  during a metadata fetch no longer parks the worker thread forever
  on ``done.wait()``; a 120 s timeout treats the missing answer as
  "no" so Quit-during-download finishes cleanly.
- **Chapter cache extension.** Cache files are now ``ch_NNNN.json``
  (they always held JSON, never raw HTML); legacy ``.html`` caches
  are still read so existing on-disk caches aren't orphaned.

### New: Lushstories series grouping in erotica search

Erotica search now collapses Lushstories multi-part stories
(``foo-tale``, ``foo-tale-2``, ``foo-tale-3``, …) into a single series
row alongside the existing Literotica collapse. Adding more sites is a
one-line append in ``collapse_erotica_series``.

## 2.4.3 — 2026-05-06

### Fix: Windows update loop on 2.4.2

The v2.4.2 binary was built from a tree where ``pyproject.toml`` was
bumped to 2.4.2 but ``ffn_dl/__init__.py`` still declared
``__version__ = "2.4.1"``. The running app reported itself as 2.4.1,
saw the GitHub release tag ``v2.4.2``, declared an update available,
swapped itself for the same broken binary, and looped forever. 2.4.3
ships from a tree where both files agree, so the running version
finally matches the release tag and the update prompt stops firing.

## 2.4.0 — 2026-05-05

### New: Add from URL list (bulk import)

FanFicFare's most-cited workflow lands in ffn-dl: paste any list-page
URL — author profile, AO3 series, AO3 tag, AO3 search, AO3 user
bookmarks, FFN community, FFN search, Wattpad reading list, Royal
Road search — and ffn-dl extracts every fic on the page so you can
pick which ones to download.

- **CLI:** ``ffn-dl --extract URL`` prints a TSV of every fic the
  page lists (url ⇥ title ⇥ author ⇥ words). ``ffn-dl --bulk URL``
  downloads every fic the page lists. Both honour ``--max-results
  N`` to cap (0 = no cap, default).

- **GUI:** new menu item **File → Add from URL list…** (Ctrl+Shift+L).
  Paste a URL, hit Extract, see a NVDA-friendly checklist of works
  with title / author / word count, untick anything you don't
  want, OK enqueues the rest through the same per-site queue a
  one-off download uses. Reuses the ``wx.CheckListBox`` pattern
  already validated against NVDA in :class:`MultiPickerDialog`.

- **New URL classifier** (``ffn_dl.url_classifier``): given a URL,
  picks the right scraper *and* the right extractor method. Public
  ``classify(url) -> ListPageRef`` and ``extract(ref) -> (label,
  works)`` for callers that want the same dispatch.

- **New scraper methods** (default raises NotImplementedError on
  ``BaseScraper`` so unsupported shapes surface a clear error
  rather than crashing into AttributeError):

  - ``AO3Scraper.scrape_search_works`` / ``scrape_tag_works`` plus
    ``is_search_url`` / ``is_tag_url`` predicates. Both reuse
    :meth:`_scrape_ao3_work_list`, which now picks the right
    ``?page=N``/``&page=N`` separator based on whether the URL
    already has a query string.
  - ``FFNScraper.scrape_search_works`` walks ``ppage=N``;
    ``scrape_community_works`` walks ``p=N`` since C2 communities
    use a different param name. Both reuse
    :func:`ffn_dl.search._parse_results` since FFN reuses
    ``z-list`` row markup across all multi-story pages.
  - ``WattpadScraper.scrape_reading_list_works`` uses the public
    ``/v4/lists/<id>`` API (with ``nextUrl`` pagination cursor)
    rather than the HTML page, which is increasingly rendered
    client-side and may serve zero server-rendered story links to
    visitors without a session cookie. Accepts both the
    ``/user/X/lists/<id>`` and ``/list/<id>`` URL shapes.
  - ``RoyalRoadScraper.scrape_search_works`` walks
    ``/fictions/search?...&page=N``; pulls title, author, blurb,
    and the first eight tag chips per row.

### Internal

- New tests:
  - ``tests/test_url_classifier.py`` (21 cases): table-driven
    classification across every list-shape URL ffn-dl supports,
    plus precedence checks (bookmarks before author, single-story
    fallback, unknown handling).
  - ``tests/test_bulk_extractors.py`` (8 cases): per-site extractor
    behaviour against minimal fixture HTML / stubbed JSON API,
    plus a pagination-cap regression to mirror the
    ``fetch_until_limit`` guard from 2.3.3.
  - ``tests/test_gui_smoke.py`` extended with
    ``test_add_from_url_list_dialog_constructs`` to pin the new
    dialog's widget naming so a Bind() refactor that drops a
    handler reference shows up at test time, not in production.

- Test count: 1305 → 1335 (1328 main + 7 GUI smoke).

## 2.3.4 — 2026-05-05

### Tests

- **New ``tests/test_gui_smoke.py``** (6 cases) brings up MainFrame
  plus the Search / Watchlist / Library satellite frames under a
  shared session-scoped ``wx.App`` and tears them down — catching
  the class of regression that AST checks miss: a renamed event
  handler, a Bind() pointing at a stale name, an empty menu label
  that NVDA would read as blank, a satellite-frame constructor
  signature that drifted from its caller. Skips silently when wx
  isn't installed or ``DISPLAY`` is unset; on Linux CI the runner
  is ``xvfb-run pytest``. Validated locally by symlinking apt's
  ``python3-wxgtk4.0`` into the project venv. Full suite: 1305
  pass.

No production-code change in this release.

## 2.3.3 — 2026-05-05

### Exhaustive bug-sweep round 2

A second pass with ruff, mypy, bandit, pip-audit, vulture, and three
parallel deep-review agents on the LLM, library, and erotica
subsystems. Findings triaged against the actual source; false
positives discarded. The eight real bugs below are fixed and pinned
by 14 new regression tests in ``tests/test_bugfix_sweep.py``.

### Security

- **Piper archive extraction now validates every member.**
  ``ZipFile.extractall`` and ``TarFile.extractall`` follow ``../``
  segments and absolute paths in member names by default — Python's
  "trusted input" stance. A tampered Piper release archive (CDN
  compromise, MitM on a misconfigured TLS install) could have
  dropped ``../../etc/something`` or ``/etc/passwd`` outside the
  install dir. New ``_assert_safe_archive_members`` walks the
  member list before extraction, rejecting both relative-traversal
  and absolute-path payloads. Bandit B202 finding cleared.

- **`library/reorganizer` now bounds-checks resolved paths against
  the library root.** The relpath stored in the index is computed
  inside the root at scan time, but a hand-edited or corrupted
  index file could carry a ``"../../etc/passwd"`` payload that
  ``Path.resolve()`` would happily walk through. The planner now
  skips any entry whose source or target lands outside the library
  root and logs a warning instead.

- **lxml dependency floor raised to ``>=6.1.0``** to keep installs
  off CVE-2026-41066 (lxml 6.0.x). pip-audit now reports clean for
  declared dependencies.

### Correctness

- **LLM response parsing tolerates malformed bodies.**
  ``attribution._llm_call`` previously called ``json.loads`` with
  no try/except and assumed the parsed value was a dict, then
  walked into ``parsed.get("content")`` etc. without type checks.
  Three classes of crash are now caught: non-JSON bodies (truncated
  streams, proxy-injected HTML errors), JSON of the wrong shape
  (a string, a list, a number), and the right top-level shape
  with a wrong-typed nested field — Anthropic returning ``content``
  as a string on some error envelopes; OpenAI gateways returning
  ``choices[0]`` as ``null`` on rate-limit. Each path now returns
  ``""`` and logs a warning, so the chapter-by-chapter loop falls
  back to heuristics instead of dying mid-story. Refactored into
  a testable ``_extract_llm_text`` helper.

- **`fetch_until_limit` no longer infinite-loops.** A site that
  returns the same N rows on every page (CDN caching the wrong
  query, server-side pagination bug, ``?page=`` param the site
  ignores) would have looped forever as long as ``len(collected)
  < limit``. Now bounded by ``_FETCH_UNTIL_LIMIT_MAX_PAGES = 200``
  *and* a "two consecutive pages with identical row signatures
  bail out" check.

- **Fictionmania search no longer eats accented queries.** The
  earlier sanitiser was ``re.sub(r"[^A-Za-z0-9 ]", "", query)``
  which silently turned ``"café"`` into ``"caf"`` and ``"résumé"``
  into ``"rsum"``. Now folds via NFKD first so accented letters
  degrade to their ASCII base before the strip — ``"café résumé"``
  searches as ``"cafe resume"``.

- **Library `untrackable` no longer accumulates duplicates.** The
  list was append-only across rescans, so a corrupt EPUB that
  couldn't be identified would grow a fresh entry on every scan,
  bloating the index for users who scan their library hourly. Now
  matches by ``relpath`` and updates the existing entry in place.

### Internal

- ``deps_activated()`` in ``neural_env.py`` resolves ``DEPS_DIR``
  once outside the ``any(...)`` loop instead of re-resolving on
  every ``sys.path`` entry. Cosmetic but the GUI install path
  iterates ``sys.path`` hot enough to notice.

- 20 unused imports across ``cli.py``, ``gui.py``, ``gui_dialogs.py``,
  ``library/index.py``, ``library/scanner.py``, ``neural_env.py``,
  ``tts.py``, ``tts_providers/piper.py``, ``wattpad.py``, and
  ``watchlist_doctor.py`` removed via ``ruff --fix``.

- New ``tests/test_bugfix_sweep.py`` covers all eight fixes (14
  test cases). Test count: 1285 → 1299.

## 2.3.2 — 2026-05-05

### Auto-updater UX

- **Console window no longer hangs behind the GUI on Windows.**
  PyInstaller builds the exe with ``--console`` so CLI usage from
  cmd or PowerShell still gets stdout/stderr in the parent shell,
  but a double-click GUI launch was leaving a black console window
  attached for the whole session. ``__main__`` now calls
  ``kernel32.FreeConsole`` immediately before importing wx when
  the GUI path is taken on a frozen Windows build, so the console
  closes within milliseconds of launch. CLI invocations (any argv
  past argv[0]) skip the call and keep their attached terminal.

- **"Remind Me Later" actually waits.** Clicking it used to be a
  no-op — the prompt re-fired at the next launch, which trained
  users into reflex-clicking "Skip This Version" just to make the
  modal go away. Now stores a wake-up timestamp in prefs
  (``update_snoozed_until``) and gates the prompt on it for three
  days. A user who chose "later" this morning won't be asked again
  this week.

- **Update dialog has a fourth button: View Release Notes.**
  Replaces the three-button ``wx.MessageDialog`` with a custom
  four-button dialog so the user can read the changelog before
  deciding. Clicking it opens the GitHub release page and re-arms
  the snooze; the prompt comes back when the user is done reading
  rather than re-firing the same launch. ESC = "Remind Me Later",
  ENTER = the primary action (Update Now / Open Release Page),
  matching the existing screen-reader-friendly pattern used in the
  optional-features and TTS-providers dialogs.

- **Manual Help → Check for Updates clears any active snooze.**
  Otherwise hitting the menu inside the snooze window would still
  see a prompt, but the user has explicitly asked for one — so the
  click should win over a stale "later" deferral.

## 2.3.1 — 2026-05-05

### Bug fixes

- **Watchlist save now actually fsyncs.** `WatchlistStore.save`
  staged JSON to a `.tmp` file with `Path.write_text` and renamed
  it over the target. The rename is atomic but the bytes weren't
  fsync'd first, so a power loss between the rename committing and
  the data hitting the platter could leave the on-disk watchlist
  pointing at empty extents — the docstring already promised
  whole-or-nothing semantics. Now delegates to
  `atomic.atomic_write_text`, which fsyncs the temp file before the
  rename, matching every other persist path in the project
  (`LibraryIndex.save`, scraper meta/chapter caches, exporters).

- **Discord webhook URL no longer leaks into log files.** The
  `_post` helper embedded the full target URL in every
  `NotificationError` message — fine for Pushover (constant
  endpoint) but Discord webhook URLs end `/webhooks/<id>/<token>`
  and the token IS the publish credential. The dispatcher then
  logged the exception verbatim at line `logger.warning("Notification
  channel %s failed: %s", channel, exc)`, so a transient network
  blip would write the token into ffn-dl.log. Errors now use a
  `_safe_endpoint_label` helper that returns the host (and a
  "Discord webhook" tag) so the credential never appears in the
  log or the GUI's failure list.

- **Piper→ffmpeg conversion now has a timeout.** The
  `subprocess.run` that pipes Piper's WAV output through ffmpeg
  had no `timeout=` argument, while the surrounding piper call
  used `timeout=120`. A wedged or stuck ffmpeg would hang the
  audiobook render indefinitely; now bounded at 120s like its
  neighbour.

- **Embedded-Python bootstrap subprocesses are bounded.** The
  `pip --version` probe and `get-pip.py` execution in
  `neural_env.py` ran without timeouts. A stalled interpreter or
  hung dependency resolution would deadlock the GUI's "install
  neural backends" path; now capped at 60s and 600s respectively.

- **`cf_solve.load_cached` rejects non-numeric and future
  timestamps.** The TTL check used `float(data.get("fetched_at")
  or 0.0)`, which raised on a corrupted string value (no try/except
  around it) and accepted a future timestamp as ever-fresh. Now
  validates the type first and rejects entries whose `fetched_at`
  is in the future, so a hand-edited or clock-skewed cache no
  longer pins a stale `cf_clearance` cookie indefinitely.

- **`self_update._verify_digest` logs when verification is
  skipped.** Releases without a digest field on the asset (older
  GitHub uploads, or an asset that bypassed the post-upload hash
  step) silently skipped the SHA-256 check. The download is still
  authenticated by HTTPS to api.github.com, but the absence is
  now `logger.warning`'d so the lack of content verification is
  auditable rather than invisible.

### Internal

- New `tests/test_notifications.py` covers the redaction helper
  and the end-to-end "URLError → NotificationError without
  credential" path.

- New cf_solve regression tests for the non-numeric and future
  timestamp rejection paths.

## 2.3.0 — 2026-05-02

### Internal

- **`expand_an_block` boundary constants are named.** The function
  used six inline literals (`0.8`, `0.7`, `0.05`, `0.15`, `8`,
  `n // 2`) for its anchor/window thresholds; two of them duplicated
  the values of `_HEAD_BOUNDARY_FRAC` / `_TAIL_BOUNDARY_FRAC`
  defined two functions up. Hoisted to
  `_AN_EXPAND_HEAD_ANCHOR_FRAC`, `_AN_EXPAND_TAIL_ANCHOR_FRAC`,
  `_AN_EXPAND_MIN_PARAGRAPHS`, `_AN_EXPAND_MAX_FRAC`, and the
  window arithmetic now references the existing boundary fracs
  directly. No behaviour change — the new arithmetic produces the
  same int values as the old literals — but `constrain_an_to_boundaries`
  and `expand_an_block` can no longer drift apart silently.

- **Removed unused `keep_alive` kwarg from `_llm_call`.** Every
  production caller was using the default; the Ollama payload now
  references `_OLLAMA_KEEP_ALIVE_DEFAULT` directly. No
  user-visible change.

- **Dropped `cache_system=True` at the three current call sites.**
  Anthropic prompt caching only engages when the system prompt
  clears the per-block minimum (≥1024 tokens for Sonnet/Opus 4.x).
  None of ffn-dl's current system prompts approach that, so the
  marker was a no-op and the 2.2.30 commit message overstated
  what was happening on the wire. The `cache_system` kwarg
  remains in `_llm_call` so a call site can opt back in once its
  system prompt grows past the threshold.

- **Removed `seed_profiles_via_llm`, `seed_pronunciations_via_llm`,
  `suggest_narrator_via_llm`** and their parsers from
  `character_profile.py`. The 2.2.30 unified `analyze_story_via_llm`
  is the only LLM-seed entry point; the legacy three-call helpers
  had no remaining production callers. Their tests in
  `test_tts_providers.py` are removed alongside.

## 2.2.31 — 2026-04-27

### Fix

- **Boundary-only LLM A/N for Ollama — story content stops vanishing
  from the middle of chapters.** Small local models (qwen2.5:7b,
  llama3.1:8b) confidently mis-flag in-story narration as author
  commentary on a non-trivial fraction of chapters, even with
  temperature=0 and the constrained JSON schema. The old pipeline
  honoured those flags and dropped real prose from the middle of
  the audiobook / EPUB. The new ``constrain_an_to_boundaries`` pass
  runs whenever the provider is Ollama and discards any LLM flag
  outside the head (top 15%) and tail (bottom 30%) windows
  *before* the existing block-expansion sweep runs — so the sweep
  can't anchor on a hallucinated mid-chapter flag either.
  Tradeoff: rare mid-chapter A/Ns (Patreon plugs in the middle of a
  chapter, "edit:" insertions) won't be stripped on Ollama anymore;
  the regex pre-pass still catches the labelled ones. Cloud
  frontier models (Claude / GPT-4) classify mid-chapter prose
  accurately enough to skip the constraint, so they still strip
  mid-chapter A/Ns. Same proportions
  (``_HEAD_BOUNDARY_FRAC`` / ``_TAIL_BOUNDARY_FRAC``) drive both
  the new constraint and the existing ``expand_an_block`` so the
  two passes agree on what counts as the chapter's boundary.

- **Audiobook A/N strip now runs the same safety gate as the export
  path.** ``tts._llm_strip_an_paragraphs`` was passing the LLM's
  raw flag set straight to the paragraph dropper — no
  ``expand_an_block`` sweep, no boundary constraint. Listeners
  were strictly more exposed than EPUB readers to a
  mis-classifying model. Both gates now run on the audiobook path
  too.

### Internal

- New helpers in ``attribution``:
  ``should_constrain_an_to_boundaries(provider)`` and
  ``constrain_an_to_boundaries(flagged, n_paragraphs)``. Public so
  the export and audiobook paths share the same implementation.
- Added a ``_cloud_llm_config()`` test helper for the handful of
  pre-existing tests that pin orthogonal behaviour with
  mid-chapter flags — those tests now use a cloud provider config
  to bypass the new boundary constraint.

## 2.2.30 — 2026-04-27

### Improve

- **Per-story LLM analysis is one round-trip instead of three.**
  Profile seeding, pronunciation seeding, and narrator-voice
  suggestion previously made three separate LLM calls per audiobook
  render — each shipping the same 40 KB story excerpt and character
  list to the model. The new ``character_profile.analyze_story_via_llm``
  rolls all three into a single request returning
  ``{profiles, pronunciations, narrator}``. On Anthropic / OpenAI
  this cuts the per-story analysis bill ~70%; on local Ollama it
  removes two redundant round-trips and the cold-start cost that
  often comes with them. Per-section parsing/validation is unchanged
  — output format matches the legacy split helpers byte-for-byte.

- **Anthropic prompt caching on every long-running classifier.**
  ``_llm_call`` accepts a ``cache_system`` flag that wraps the
  ``system`` field as an Anthropic content list with
  ``cache_control: ephemeral``. Every per-chapter call (speaker
  attribution, A/N classification) and the unified per-story
  analysis now opts in. Cached input tokens are billed at 1/10 the
  standard rate after the first hit, and the system prompts here
  (1–2 KB each) are reused across every chapter batch — for a
  30-chapter render this reliably knocks 70–80% off the input cost
  on Anthropic with zero quality change. OpenAI's automatic prefix
  cache fires on identical ≥1024-token prefixes; the same flag is
  a documented no-op there. Ollama doesn't expose prompt caching as
  an API so the flag is also a no-op for local models.

- **Anthropic ``max_tokens`` is now per-model instead of hardcoded
  4096.** A new ``_MODEL_LIMITS`` table maps the common model names
  (Claude Opus / Sonnet / Haiku 4.x and 3.x, GPT-4o / o-series,
  llama / qwen / mistral / gemma / phi) to ``(context_tokens,
  max_output_tokens)`` straight from each provider's published
  model card. ``_max_output_tokens_for_model`` is what the
  Anthropic transport now uses for ``max_tokens``. The previous
  4096 cap was tight for big-batch A/N responses on cloud — a
  200-paragraph batch on Sonnet 4.6 (64K output) could previously
  truncate silently and corrupt the parsed flag set. Unknown
  models fall back to a conservative 4096 with no behaviour change
  vs prior versions.

- **Provider-aware chunk / batch sizes.** Speaker attribution
  windows the chapter at 6 KB on local Ollama (model
  instruction-following degrades past that on 7–14B models) and
  50 KB on cloud — turning a typical 4000-word chapter from 4–5
  round-trips into 1. Author's-note classifier batches at 40
  paragraphs locally (the qwen2.5 collapse threshold from 2.2.29)
  and 200 on cloud, where frontier models classify whole chapters
  in a single call.

- **Ollama ``keep_alive`` defaults to 30 minutes.** Stock Ollama
  unloads the model 5 minutes after the last call, paying the
  cold-start tax on every long-render gap. The new default keeps
  the model warm across a 40-chapter render without pinning VRAM
  forever after ffn-dl exits.

### Internal

- ``character_profile.analyze_story_via_llm`` is the new public
  entry point; ``seed_profiles_via_llm`` /
  ``seed_pronunciations_via_llm`` / ``suggest_narrator_via_llm``
  remain for direct callers and pass ``cache_system=True`` too.
- New helpers in ``attribution``: ``_is_cloud_provider``,
  ``_chunk_chars_for_provider``, ``_an_batch_size_for_provider``,
  ``_model_limits``, ``_max_output_tokens_for_model``.
- Test stubs of ``_llm_call`` widened to ``**_kw`` so future kwargs
  don't break existing tests.

## 2.2.29 — 2026-04-27

### Fix

- **LLM author's-note classifier no longer flags every paragraph
  on long chapters.** A user run on a 77-chapter FFN fic
  ("Harry Potter and the Founders' Vault", id 13772083) had
  qwen2.5:7b and qwen2.5:14b returning ``{"1": true, ..., "95":
  true}`` on chapter 1 — every single paragraph flagged as an
  author's note, including pure dialogue and narration. The
  verification round saw the same prompt and rubber-stamped the
  same answer, so the safety net didn't catch it. Diagnosis
  pointed at *prompt-length attention collapse*: the same
  paragraphs sent in a 20- or 40-paragraph window classified
  correctly. The classifier now splits each chapter into batches
  of 40 paragraphs (``_AN_BATCH_SIZE``) and unions the per-batch
  flag sets. The verification round routes through the same
  function so it inherits the chunking transparently.

- **Ollama A/N calls now decode at temperature 0.** The classifier
  was inheriting Ollama's default 0.8 sampling, which made the
  flag set non-deterministic — the verification round could
  "agree with itself" on a hallucination by chance and the same
  chapter could yield different strip outcomes across runs. A
  classification task wants deterministic decoding; pinning to 0
  is a strict improvement and removes one of the variables that
  made the founders'-vault bug intermittent.

- **Sanity ceiling on the verification round.** Even with
  per-batch chunking and deterministic decoding, a future model
  or fic could still trigger a runaway both passes agree on. New
  ``_LLM_AN_VERIFY_KEEP_CEILING`` (0.85): when verification
  keeps more than 85% of the chapter's paragraphs flagged, the
  LLM's verdict is rejected entirely and the chapter falls back
  to regex-only A/N stripping. Logged so users can see why their
  LLM run quietly de-graded.

### Internal

- ``attribution._llm_call`` accepts an ``options`` dict that the
  Ollama transport forwards as ``payload["options"]``. Currently
  used only by the A/N classifier (``_AN_LLM_OPTIONS``); other
  callers continue to use Ollama defaults.

## 2.2.26 — 2026-04-27

### Fix

- **LLM author's-note classifier no longer silently no-ops on
  qwen2.5:14b (and similar smaller models).** A user run on a
  76-chapter FFN fic produced "no A/N paragraphs found" on
  every chapter despite obvious tail A/Ns ("Post Chapter
  Note: …", "Karry Master OUT!"). Root cause: the model
  ignored the prompt entirely and returned a *scene-summary*
  JSON keyed by quoted dialogue snippets with
  ``{speaker, response, description}`` sub-objects, instead of
  the documented ``{"1": true, "2": false, ...}`` map. None of
  the parser's five fallback strategies could recover that
  shape, so zero flags came back. Ollama's ``format`` field
  now receives an explicit JSON Schema (one boolean per
  paragraph index, all keys required, no additional
  properties) instead of the literal ``"json"`` string —
  constrained-decode in Ollama 0.5+ guarantees the documented
  shape, and older Ollama builds fall through to free-form
  JSON which the parser fallbacks already cover. The
  ``_parse_an_response`` regression test pins the qwen
  scene-summary shape so the silent-no-op can't recur.

- **Regex pre-pass now catches eight more A/N label families.**
  Same fic also leaked because its tail-block label
  ``Post Chapter Note:`` wasn't in ``_AN_MARKER_RE``. Added:
  ``Post / Pre / End / Start / Opening / Closing / Final /
  Ending Chapter Note(s):``, ``Author's Commentary /
  Comments / Rambles / Ramblings:``, ``From the Author:``,
  ``Side Note(s) / Sidenote:``, ``Footnote / Foot Note:``,
  ``End Note / Endnote:``, ``P.S. / PS / P.P.S.:``,
  ``Edit / EDIT / Edited <date>:``, ``ETA:``, ``Update:``,
  ``Warning(s) / Trigger Warning(s):``, ``Summary:`` (AO3
  cross-post body dump), ``Recap:``. Each label still
  requires the ``:``/``-`` separator so a sentence merely
  containing the word ("She took a side note from the
  margin") survives untouched.

## 2.2.4 — 2026-04-25

### Add

- **LLM author's-note backstop on the export pipeline.** The
  audiobook path has had a ``classify_authors_notes_via_llm``
  backstop since the multi-provider rewrite; HTML / EPUB / TXT
  exports were still regex-only and missing the disguised cases.
  New ``--llm-strip-notes`` flag (CLI) and *Use LLM to catch
  missed A/N* checkbox (GUI) feed every regex-surviving paragraph
  through the configured LLM (Ollama / OpenAI / Anthropic /
  openai-compatible) for a second-pass decision. Off by default;
  reuses the same provider/model/api-key prefs the audiobook
  attribution backend reads. One round-trip per chapter; results
  cached to ``~/.cache/ffn-dl/llm_an/<site>_<story>.json`` keyed
  by chapter content hash + model so re-exports don't re-spend
  tokens.

- **Two-round verification on the LLM strip.** When the first pass
  flags more than 40% of a chapter the helper now sends just the
  flagged paragraphs back with a stricter "high confidence only"
  prompt — the chapter has to lose a paragraph in *both* rounds
  to drop it. Stops the classifier from declaring a chapter
  worthless on a single judgement when an unusually meta opening
  paragraph fooled it into reading the whole chapter as one giant
  author's note.

### Fix

- **Common FFN A/N shapes the regex used to leak.** Looking at a
  Naruto fic where 141 chapters had a bolded *Disclaimer:*
  paragraph followed by a scene-break, none of which were being
  stripped: the prefix pass now also matches *Disclaimer:*,
  *Quick Note(s):*, *Announcement:*, and *Beta'd by* — labels
  followed by a colon/dash, kept conservative so a story
  sentence containing the word doesn't get swept. The ownership
  / Patreon keyword list grew (*"i do not own"*, *"i don't own"*,
  *"all rights belong"*, beta credits) so the structural pass
  has more two-signal evidence to gate on.

- **Pre-divider all-bold disclaimer block now drops.** The top
  structural pass used to require a *Chapter N* banner after the
  divider, which is missing from the FFN shape
  ``<p><strong>Disclaimer: ...</strong></p><hr>story prose``.
  New Pass 2b: a ≤3-paragraph fully-bold pre-divider block that
  contains a hard note keyword (Patreon, ko-fi, *"I do not own"*,
  Disclaimer, beta credits, *"please review"*) drops without
  needing a banner. Three corroborating signals (length cap +
  fully bold + hard keyword) keep dramatic bold lines before
  flashback dividers safe.

## 2.2.3 — 2026-04-25

### Fix

- **`--update-library` no longer pays for two metadata fetches per
  legacy-format file.** Foreign-format files (FicLab, Calibre,
  older home-brew exports) used to slip past the merge-in-place
  shortcut: `_download_one` ran a `skip=existing` first pass,
  the merge fallback raised `ChaptersNotReadableError`, and the
  retry path then issued a fresh `skip=0` download — an extra
  metadata round-trip plus a confusing "Downloading … re-
  downloading …" double log entry per story. The new pre-check
  parses the existing file *before* the first download decides
  what to do; an unreadable file logs `[legacy-format]` once and
  takes a single full download.

- **Updated stories now write back to their original filename.**
  When a file's name didn't match the active `--name` template
  (common for hand-named legacy files where FFN's title later
  changed, e.g. *Muggle-Raised Champion.html* vs. *Dragon
  Chronicles 1: Muggle-Raised Champion - Stargon1.html*), the
  exporter wrote a templated twin and orphaned the original on
  disk. The next update cycle then hit the same legacy-format
  fallback against the unreplaced file forever. Updates now
  atomically rename the export back to `update_path`, so a
  legacy-format conversion sticks after one run.

### Change

- **`--update-library` skips Complete and Abandoned fics by
  default.** A 700-story library where ~40% are Complete used
  to spend an HTTP probe per finished story per refresh — pure
  waste once the author moved on. The skip is now driven by the
  index `status` field (a single dict lookup, no disk read), so
  adding it costs nothing. `--no-skip-complete` opts back in for
  one run; `--force-recheck` bypasses the gate alongside the
  TTL and stale-complete gates as the blunt "probe everything"
  escape hatch. The GUI's *Force recheck* checkbox now does the
  same thing.

- **Skip-complete recognises `Completed` and `Abandoned` status
  strings, not just `Complete`.** Older HTML-metadata files
  parsed by the library scanner store the literal *Status:
  Completed* line from FFN; the previous gate's exact-match
  `== "complete"` check let those slip through and re-probed
  every refresh. Now matches the `complete` prefix (case-
  insensitive) plus exact `abandoned` so the soft `Status:
  Abandoned` signal joins the hard `abandoned_at` timestamp in
  the skip set.

## 2.2.2 — 2026-04-25

### Docs

- **README audiobook section rewritten for 2.1 / 2.2.** The previous
  copy described a single edge-tts + BookNLP pipeline and didn't
  mention any of the LLM attribution backend, the multi-provider TTS
  stack (Piper alongside edge), the per-character accent map, or any
  of the five LLM enrichment passes (emotion, profile, accent,
  pronunciation, narrator) that ride on top of the LLM backend. New
  sections cover TTS providers, the four attribution backends with
  their CLI / GUI entry points, and the enrichment pipeline.

## 2.2.1 — 2026-04-25

### Fix

- **Voice assignment was silently capped at the top 15 speakers.**
  ``generate_audiobook`` iterated ``characters[:15]`` when calling
  ``mapper.assign``, so any character ranked 16th or beyond by
  dialogue count fell through ``mapper.get`` to the narrator voice
  during synthesis — multi-character ensemble fics ended up with
  every minor speaker reading in the narrator's voice. The slice was
  load-bearing only for log noise. Assignment now covers every
  speaker; status-pane logging stays capped at 15 with a "... and N
  more" tail.

- **Voice-preview "Change Voice..." dialog couldn't see the namespaced
  voice ids and didn't show Piper voices.** The change-voice handler
  in ``VoicePreviewDialog`` was still pulling candidates from the
  legacy bare ``MALE_VOICES`` / ``FEMALE_VOICES`` constants, so a
  user whose mapping was namespaced (post-2.2.0) saw no
  current-selection highlight and couldn't pick from any non-edge
  provider. The dialog now pulls candidates from the live provider
  catalog (``tts_providers.all_voices``) filtered by the speaker's
  detected gender, displays them as ``provider · locale · name`` for
  readability, and round-trips the namespaced id on save.

- **Removed a dead-code forward-type alias** in ``tts.py`` left over
  from a refactor of ``_build_voice_pool``.

## 2.2.0 — 2026-04-25

### Add

- **Pluggable TTS provider stack — Piper joins edge-tts.** Audiobook
  synthesis is no longer locked to Microsoft Edge Neural Voices. A new
  `ffn_dl.tts_providers` package introduces a TTSProvider abstraction;
  edge-tts is now one provider in the registry, and Rhasspy's local
  ONNX-based Piper TTS ships as the second. Voice ids are namespaced
  as `provider:short_name` (e.g. `edge:en-US-AvaNeural`,
  `piper:en_GB-alan-medium`), with backwards compatibility for every
  pre-2.2.0 voice map: bare short_names auto-prefix to `edge:` on read.
  The audiobook generator's voice pool is now the union of every
  enabled provider's catalog. Piper is bundled in the curated voice
  manifest covering English (US/UK/Scottish/Irish/Welsh/Australian/
  Indian via dedicated regional voices) and seven non-English locales;
  voice ONNX files lazy-download on first use. Pick which providers
  contribute via `--tts-providers <names>` on the CLI or the new "TTS
  providers..." button in the audio toolbar; install Piper itself with
  `--install-piper` or the dialog's "Install Piper binary" button.

- **Per-character accent map.** A new `.ffn-accents-<story_id>.json`
  file lives next to each audiobook output, mapping speaker → BCP-47
  locale code (`en-GB`, `en-IE`, `fr-FR`, ...). The VoiceMapper builds
  each character's voice pool by filtering the catalog with the
  three-tier preference exact-locale > language-only > any-locale, so
  Hagrid gets a UK voice instead of the round-robin US default.
  User-editable; edits survive re-renders.

- **LLM character profile pass.** When the LLM attribution backend is
  enabled, ffn-dl runs a single per-story analysis call asking the
  model to classify every cast member into `{gender, age, accent,
  tone}`. The result seeds the accent map and feeds VoiceMapper as a
  richer prior than the gender heuristic alone. Saved to
  `.ffn-profile-<story_id>.json`; the user's edits are never
  overwritten on re-render.

- **LLM emotion per quote.** The per-chapter LLM attribution call now
  asks for both speaker AND emotion in a single prompt, mapping
  free-form labels (`shouting`, `furious`, `sobbing`, `whispered`)
  back to the existing prosody table (`shout`, `angry`, `sad`,
  `whisper`). Older response shapes (bare speaker strings) keep
  parsing for backwards compatibility.

- **LLM author's-note backstop.** When `--strip-notes` is on AND the
  LLM attribution backend is configured, every paragraph that survived
  the regex pre-pass gets one more LLM check — catches disguised
  outros, mid-chapter beta thanks, and shout-outs the keyword gate
  misses.

- **LLM pronunciation seeder.** First-time renders with the LLM
  backend now arrive with a populated `.ffn-pronunciations-*.json` —
  the LLM identifies made-up names (Hermione, Daenerys), fandom terms
  (Quidditch, Avada Kedavra), foreign loanwords, and hard-to-pronounce
  place names, and provides phonetic respellings. Skips identity
  entries and ordinary English. Existing user-edited maps are never
  overwritten.

- **LLM narrator voice suggestion.** The story-tone analysis pass
  also recommends a narrator profile (gender + accent + tone). The
  audiobook generator translates that into a real voice id by
  filtering the live provider catalog, so a British-coded fandom
  picks an en-GB narrator out of the box. Caller-supplied
  `narrator_voice` overrides the suggestion.

### Changed

- **VoiceMapper voice ids are now namespaced.** Newly-written voice
  maps store `edge:en-US-AvaNeural`; legacy maps with bare
  short_names continue to load. Providers other than `edge` (i.e.
  `piper`) write provider-prefixed ids verbatim, so swapping the
  enabled provider list doesn't silently fall back to the wrong
  catalog.

- **Synthesis dispatch routes through the provider abstraction.**
  Every `edge_tts.Communicate` call site in `tts.py` now goes through
  `tts_providers.synthesize`, which dispatches by namespace prefix.

## 2.1.0 — 2026-04-25

### Add

- **LLM attribution backend (Ollama / OpenAI / Anthropic / OpenAI-compatible).**
  Audiobook generation gains a fourth speaker-attribution backend that
  sends each chapter to a Large Language Model and asks it to label
  every quoted line. Recent research (LLaMa-3 evaluations on the
  Project Dialogism Novel Corpus) puts well-prompted LLMs above
  BookNLP-big on quotation accuracy, and the new backend lets users
  pick whichever provider they have available — local Ollama (no API
  key, runs offline) or a remote provider (OpenAI / Anthropic / any
  OpenAI-compatible endpoint such as Groq, OpenRouter, vLLM, ...). The
  CLI exposes ``--attribution llm`` plus ``--llm-provider``,
  ``--llm-model``, ``--llm-api-key``, and ``--llm-endpoint`` (with
  fallbacks to ``OPENAI_API_KEY`` / ``ANTHROPIC_API_KEY`` /
  ``OPENROUTER_API_KEY`` env vars and the GUI prefs). The GUI shows
  an "LLM settings..." button next to the Attribution dropdown when
  the backend is selected; the modal asks for provider, model name,
  API key, and an optional endpoint override. The per-chapter
  attribution cache keys on (provider, model) so an Ollama-llama3
  result doesn't overwrite a GPT-4o result for the same chapter.

- **Character-list grounding for every attribution backend.** The
  metadata-derived cast list (FFN's bare-segment characters, AO3's
  character tags, FicWad's story-characters span) is now plumbed
  into the attribution pipeline as a closed-world prior. The LLM
  backend bakes the list into its prompt so model output stays
  inside the known cast wherever possible. The heuristic
  post-attribution passes treat cast members as confirmed speakers
  on their first occurrence (so "I'm Padma," in a story tagged
  with Padma Patil now binds correctly even before she speaks
  again) and skip the junk-speaker demotion for any cast name that
  happens to clash with a junk word ("Captain" in a Marvel fic
  tagged Captain America stays Captain instead of being demoted
  to narrator).

## 2.0.4 — 2026-04-24

### Fix

- **403-retry log noise: per-attempt warnings demoted to debug.** The
  scraper's retry path was logging every attempt of a transient 403 at
  WARNING. In real-world FFN traffic ~50% of requests hit a 403 that
  resolves on the very next try (the second request lands on the
  Cloudflare edge cache that the first one warmed up), and the
  per-attempt WARN spam was burying actually-stuck failures and
  dominating screen-reader output during library updates — one log
  sample showed 339 warnings in a single run, all self-resolved.
  Attempt 0 is now logged at DEBUG; escalations (attempt 1+, slow-retry
  tier, browser rotations) still WARN. A correlation-context-scoped
  counter tallies the resolved 403s and emits a single INFO summary at
  context exit (``"Resolved N transient 403 retries during this
  session"``) so the aggregate signal is preserved without the
  per-attempt noise.

## 2.0.3 — 2026-04-24

### Fix

- **BookNLP attribution no longer leaks its temp directory.**
  ``_refine_with_booknlp`` was creating a ``ffn-booknlp-*`` working
  dir under ``/tmp`` (holding the full book text plus BookNLP's
  ``.tokens`` / ``.entities`` / ``.quotes`` TSVs — tens of MB per
  long fic) and never deleting it. Every audiobook build with the
  BookNLP backend left one behind. Wrapped the body in
  ``try/finally`` and ``shutil.rmtree`` on exit so the dir is
  cleaned up even if BookNLP raises mid-process.

## 2.0.2 — 2026-04-24

### Fix

- **Screen-reader labels on Preferences fields and Optional
  Features buttons.** ``_make_labeled_row`` was creating its
  StaticText after the control in window Z-order, so MSAA walked
  backward from the control and found the wrong StaticText as
  the implicit label — which made the Notifications tab read
  the section headers ("Pushover", "Discord", "Email") as the
  first field's label and shifted every following field's label
  by one. Helper now calls ``ctrl.MoveAfterInTabOrder(static)``
  so the label sits in the right Z-order position, and
  notification labels carry their service name as a prefix
  ("Pushover API token", "Discord webhook URL", "Notification
  email address") so each field stands alone even without the
  section-header StaticText (which is now gone, since MSAA kept
  eating the first label anyway).
- **Optional Features install buttons now include the feature
  name.** Four identical "Reinstall..." buttons read
  indistinguishably under a screen reader; users couldn't tell
  which row focus was on. Buttons are now "Install EPUB
  export...", "Reinstall Audiobook synthesis (edge-tts)...",
  etc. — self-describing per-row labels, with the accelerator
  still on the action verb.

## 2.0.1 — 2026-04-24

### Docs

- README reorganised: opening paragraph now lists every supported
  site, split into fanfic / original-fiction and erotica buckets,
  so the twelve erotica sites (Literotica, AFF, StoriesOnline,
  Nifty, SexStories, MCStories, Lushstories, Fictionmania,
  TGStorytime, Chyoa, Dark Wanderer, GreatFeet) are visible
  alongside the obvious ones.
- GUI section corrected: the main window is a download form, not
  a tabbed Notebook. Search lives on its own menu with five
  windows (FFN, AO3, Royal Road, Wattpad, Erotic Story Search),
  each with its accelerator and filter surface called out.
- CLI examples expanded with Literotica / StoriesOnline URLs and
  a literotica-scoped search. The fan-out search note is now
  truthful — erotica fan-out is GUI-only; the CLI only exposes
  single-site erotica searches via ``--site literotica``.
- GUI launch instructions corrected — ``ffn-dl-gui`` was never a
  real entry point. ``ffn-dl`` with no arguments launches the
  GUI (what double-clicking the desktop binary does); from a
  pip install, ``python -m ffn_dl.gui`` is the explicit form.
- Migration note targets the 2.0.0 transition rather than the
  mid-session 1.23.34 number.

## 2.0.0 — 2026-04-24

A milestone release folding in a month of library-management,
anti-bot, and cross-platform work. Highlights:

### Features

- **Full-text library search.** ``--populate-search DIR`` builds a
  SQLite FTS5 index of every indexed story's chapter bodies;
  ``--library-search QUERY`` queries it with full FTS5 syntax
  (prefix wildcards, NEAR, boolean operators). BM25-ranked,
  cross-library by default, scopeable via ``--library-dir``.
  Metadata-only search (``--library-find``) still lives alongside
  for the "I remember the title" cases. Subsequent
  ``--update-library`` runs keep the index warm on touched
  stories; direct-URL downloads land in the index on the next
  ``--populate-search`` sweep.

- **Cross-site mirror detection.** ``--find-mirrors [DIR]`` reports
  suspected duplicate pairs — the same story posted to FFN and
  AO3, Literotica and StoriesOnline, etc. Three signals (normalised
  title match, normalised author match, first-chapter word
  overlap) and a ≥2-of-3 rule keep common titles from triggering
  false positives. Read-only; never deletes. Handles CJK /
  Cyrillic / accented titles as first-class rather than falling
  through the ASCII filter.

- **Playwright-backed Cloudflare-challenge fallback.** Opt in with
  ``--cf-solve``: on a stubborn 403 the scraper launches a headless
  Chromium via Playwright, waits for the challenge to clear, and
  injects the solved cookies into the curl_cffi session. Cookies
  are persisted for 24 h under ``~/.cache/ffn-dl/cf-cookies/``
  (chmod 0600) so later runs reuse them without re-launching the
  browser. Opt-in because Playwright ships a ~400 MB browser
  binary.

- **In-app installer for optional features.** **Edit → Optional
  Features...** lists every optional PyPI extra (``epub``,
  ``audio``, ``clipboard``, ``cf-solve``) with its current status
  and an Install / Reinstall button. Frozen builds pip-install
  into a portable ``deps/`` folder alongside ``ffn-dl`` so "delete
  the folder" really is a clean uninstall; ``cf-solve`` chains
  ``playwright install chromium`` automatically. Pip output
  streams into the dialog log pane.

- **macOS and Linux portable binaries.** CI now builds an Apple-
  Silicon tarball (``ffn-dl-macos-arm64.tar.gz``) on macos-latest
  and an x86_64 Linux tarball (``ffn-dl-linux-x86_64.tar.gz``) on
  ubuntu-latest, both with static ``ffmpeg`` / ``ffprobe``
  bundled. GUI stays accessible on each platform — wxPython wraps
  native Cocoa on macOS (VoiceOver reads the widget tree) and
  GTK3 on Linux (Orca reads via at-spi2).

- **Silent-edit detection.** Authors quietly revise chapters
  without bumping the chapter count; count-based update checks
  miss those drifts. ``--populate-hashes DIR`` seeds per-chapter
  SHA-256 baselines; ``--scan-edits DIR`` probes upstream and
  reports content drift separately from count changes.
  ``--update-library`` refreshes baselines on every successful
  download so silent-edit detection stays current.

- **Stale-complete probe gate.** ``--skip-stale-complete DAYS``
  skips stories that are both marked Complete and have a file
  mtime older than the threshold. Gentler than ``--skip-complete``
  — a fic completed yesterday is still probed (the author may
  add an epilogue), but one untouched for a year stops costing an
  HTTP probe each run. ``--force-recheck`` overrides; pending
  resumes (``remote_chapter_count > local``) bypass.

- **Abandoned-WIP detection.** WIPs that haven't seen a new
  chapter in ages were costing a probe per update run forever.
  ``--scan-library`` now auto-marks WIP stories (status !=
  Complete) whose file mtime is older than
  ``library_abandoned_after_days`` days; marked stories are
  skipped by every subsequent ``--update-library`` run until
  revived. The threshold is configurable from the Library
  dialog in the GUI; pref default is 0 (off) so upgraders don't
  wake up to a pile of silently-dead fics. Management commands:
  ``--list-abandoned`` to review, ``--revive-abandoned URL`` to
  clear one, ``--revive-abandoned`` with no argument to clear
  every abandoned entry in scope. The GUI's Library dialog gets
  a **Manage Abandoned...** button that opens a list + revive
  surface.

### Changes

- **Auto-sort cleans category strings before picking a folder.**
  FFN's ``Books > Harry Potter`` breadcrumb now lands in
  ``Harry Potter/``, not ``Books _ Harry Potter/``. AO3 crossovers
  joined with `` / `` split into distinct fandoms and route to
  the misc bucket instead of ``Harry Potter _ Naruto/``. Single-
  fandom strings with none of those separators pass through
  untouched.

- **Royal Road downloads go to ``Original Works/``, not Misc.**
  RR's catalogue is entirely original fiction, so "no fandom" on
  an RR story means the work is original, not unclassifiable.
  Configurable via the ``library_original_folder`` pref
  (default: ``Original Works``); an explicit category on an RR
  story still wins.

- **Portable Playwright browser path on frozen Windows.**
  ``PLAYWRIGHT_BROWSERS_PATH`` is pinned inside the portable
  folder so the Chromium binary lands next to the .exe. "Delete
  the ffn-dl folder" used to leave the browser stranded under
  ``%LOCALAPPDATA%\\ms-playwright``. Scoped to frozen builds so
  pip-installed users' existing ``playwright install`` layout is
  respected.

### Fixes

- **cf-solve cookie cache propagates across worker threads.**
  Under concurrent library updates, workers that hit their first
  403 before the solving worker persisted cookies used to be
  short-circuited and exhaust their retry budgets solo. The seed
  path now re-reads the disk cache on every 403, so a solve by
  worker A is immediately available to workers B..N on their next
  retry.

- **cf-solve cookie file is chmod 0600** on POSIX so a session
  token another local user could replay doesn't sit at the
  default umask. Windows ignores POSIX mode bits, no-op there.

- **Clearer error when SQLite lacks FTS5.** Stripped-down SQLite
  builds surface an opaque ``no such module: fts5``;
  ``--populate-search`` now raises a RuntimeError that names the
  cause and points at the fix.

### Migration

- Auto-sort layout for FFN and Royal Road downloads has changed
  (see the two entries under Changes). Upgrading users with an
  existing library can migrate with
  ``ffn-dl --reorganize ~/Fanfic --apply`` — the dry-run
  (omit ``--apply``) prints proposed moves first.

### Tests

- +129 tests across the session: FTS5 search primitives, mirror-
  detection signals and Unicode fallbacks, cf-solve round-trip +
  concurrency + permissions, optional-features installer, auto-
  sort category parsing, stale-complete gate, silent-edit
  detection, abandoned-WIP mark/revive/list + scan-time
  auto-sweep + refresh-queue skip. Full suite: 996 green.

## 1.23.25 — 2026-04-23

### Feature

- **Silent-edit detection.** Authors quietly revise chapters — fix
  typos, tweak dialogue, sometimes rewrite scenes — without changing
  the chapter count. The count-based ``--update-library`` check
  can't see those, so local copies drift from canon. Two new CLI
  flags cover this:

  - ``--populate-hashes DIR`` seeds a per-chapter SHA-256 for every
    story in DIR's library by re-parsing the local EPUB/HTML. Run
    once to bootstrap an existing library; subsequent ``--update-
    library`` runs refresh hashes on every successful download so
    the baseline stays current.
  - ``--scan-edits DIR`` probes every story's upstream, hashes the
    fresh chapters, and reports drift. Silent edits (content change
    under an unchanged count) and count changes (handled by the
    regular update path) are reported separately. Exits with code 2
    when drift was found so shell callers can branch.

  Hashing normalises whitespace and drops cosmetic inter-tag
  whitespace so a re-export through a different parser doesn't
  trigger a false-positive flag.

### Change

- **Literotica merged into the unified Erotic Story Search.**
  Literotica no longer has its own GUI search window — the standalone
  frame was a narrower version of the fan-out surface and maintaining
  both caused confusion about which to open. The unified search
  already covers Literotica and auto-collapses Literotica series
  across its results, so nothing functional is lost. The search
  menu's accelerator keys shift up by one: Wattpad is now Ctrl+4,
  Erotic Story Search is Ctrl+5.

### Tests

- 33 new tests. Content-hash primitives (normalisation under
  whitespace churn, ordering, diffing), bootstrap-hashes flow
  (populate, skip-existing, force-rehash, skip-missing,
  unreadable-TXT), scan-edits flow (unchanged / silent-edit / count-
  change detection, missing-baseline handling, StoryNotFound
  fallback). Full suite: 900 green.

## 1.23.24 — 2026-04-23

### Feature

- **Integrated ``--doctor`` command.** Runs every hygiene check in
  one pass: library integrity across every indexed root, watchlist
  integrity, and scraper cache (size + orphan entries). Read-only by
  default; add ``--heal`` to apply the full set of safe fixes. The
  library index is auto-backed-up before the heal so a misdiagnosed
  run can be rolled back with ``--restore-index``.

### Tests

- 12 new tests for the integrated doctor: empty-everything-clean,
  per-surface drift detection, cross-surface heal, auto-backup
  behaviour, and summary rendering. Full suite: 867 green.

## 1.23.23 — 2026-04-23

### Feature

- **Index backup and restore.** Three new CLI flags:
  ``--backup-index`` (write a timestamped copy of the current
  library index), ``--list-backups`` (show existing backups newest
  first), and ``--restore-index FILE`` (atomically swap in a backup).
  A rolling policy keeps the ten most recent backups. Destructive
  operations (``--library-doctor --heal``) auto-backup before
  mutating, so a misdiagnosed heal can be rolled back without the
  user having remembered to take a snapshot.
- **Watchlist doctor.** ``--watchlist-doctor`` reports malformed
  watchlist entries: invalid ``type``, empty target URL,
  unsupported site, URLs that no registered scraper recognises,
  and duplicates (``type`` + URL for story/author watches;
  ``site|query|filters`` for search watches). ``--heal`` drops
  unrepairable entries. Parallel to the library and cache doctors
  from the previous rounds.

### Tests

- 33 new tests. Backup/restore (rolling prune, atomic overwrite,
  timestamped listing, restore leaves backup intact), watchlist
  integrity checks across every category (invalid type, empty
  target, unsupported site, unresolvable URL, story vs. search
  dedupe keys), and summary-rendering invariants. Full suite: 855
  green.

## 1.23.22 — 2026-04-23

### Feature

- **Cover image cache.** Exporters re-downloaded the cover image on
  every run; now they cache under the portable cache dir keyed on a
  hash of the cover URL, with a 7-day TTL. Re-exporting a story,
  switching output formats, or exporting a long anthology where
  every part shares a cover URL all skip the network. Cache is
  best-effort — a disk full or permission issue doesn't fail the
  export, just disables caching for that run.
- **Scraper-cache doctor.** ``--cache-doctor`` reports on the scraper
  cache at ``~/.cache/ffn-dl``: total size, per-site distribution,
  top-ten largest entries, and (when a library index exists) orphan
  cache directories for stories no longer tracked in any library.
  Add ``--prune`` to delete the orphans. Complements the library
  doctor from 1.23.21 — both together cover the two disk-hygiene
  surfaces the program owns.
- **Library search.** ``--library-find QUERY`` does a case-insensitive
  substring search across every indexed story's title, author,
  fandom list, and URL — joined into a single haystack so multi-word
  queries like "harry potter au" can match across fields. Pass
  ``--library-dir DIR`` to scope to one root; otherwise all indexed
  libraries are searched. Each hit prints its title/author, fandom,
  status, chapter count, relative path, and canonical URL.

### Tests

- 38 new tests. Cover cache (TTL, failure paths, URL-keying,
  corrupt-entry fallthrough), scraper cache doctor (per-site
  distribution, orphan detection, prune semantics), library search
  (per-field matching, multi-root scoping, limit, convenience
  accessors). Full suite: 822 green.

## 1.23.21 — 2026-04-23

### Feature

- **Library doctor.** A new ``--library-doctor DIR`` CLI flag reports
  index/disk drift: entries pointing at files that no longer exist,
  orphan files on disk not in the index, mtime/size cache drift that
  would defeat the refresh-path "skip unchanged" optimisation, and
  stale records in the untrackable list. Read-only by default; add
  ``--heal`` to apply every recommended fix in one pass. Exits with
  status 2 when drift is detected in read-only mode so shell callers
  can detect it programmatically.
- **Library stats.** ``--library-stats DIR`` prints a summary of
  what's actually in a library: totals, per-site / per-status /
  per-format counts, top-ten fandoms, and freshness breakdown
  (never-probed, probe older than 30 days, pending updates where
  upstream has more chapters than local). Fully read-only.
- **Correlation IDs on download logs.** Every ``download()`` call now
  runs inside a fresh correlation context so log lines emitted
  anywhere in the stack — scraper, cache, exporter, library code —
  are tagged with the same ``[dl-<id>]`` prefix. Makes triage of
  library-wide update runs tractable: instead of eyeballing
  timestamps to figure out which warning belongs to which story,
  ``grep [dl-a83f4c21]`` produces the full story's trace.
- **Batch failure summary now shows the reason per entry.**
  ``--update-all``'s end-of-run Failed list used to be just relpaths;
  you had to scroll back to find the matching exception. The summary
  now carries a "→ <reason>" line under each failure, capturing the
  probe error or the exception class name + message directly.

### Fix

- **Atomic writes on every story output.** TXT, HTML, and EPUB
  exporters previously streamed directly to the destination path,
  so a crash (Ctrl-C, OS kill, power loss) mid-export left a
  truncated file in the library that the next scan treated as
  valid — masking the need to re-download. Every export now goes
  through a tmp-file + fsync + atomic rename, matching what
  ``LibraryIndex.save`` and the watchlist already did. Same change
  applied to the scraper's meta / chapter caches so a partial write
  there can't leave a valid-looking but half-populated cache entry.

### Change

- **BaseScraper.download auto-wraps with a correlation context.**
  Implemented via ``__init_subclass__`` so every site scraper picks
  up the tag without any callsite changes. The context is thread-
  local (via ``ContextVar``), so concurrent downloads in a library
  pass stay distinguishable.
- **``_fetch_part_text`` safety-cap constant extracted.** Wattpad's
  200-page upper bound is now ``_MAX_PART_PAGES``, with docstrings
  and a truncation notice surfaced to the reader when it fires.
  (Shipped in 1.23.20 — consolidated here for completeness.)

### Tests

- 75 new tests. Atomic-write invariants (content, no tmp residue,
  exception rollback), library integrity check + heal for every
  drift category, library stats distributions and freshness buckets,
  correlation-id scoping / thread-isolation / LogRecordFactory, end-
  to-end exporter output for TXT/HTML/EPUB including EPUB3 ZIP
  structure (mimetype first, container.xml valid, manifest
  consistent), and atomic-rollback on simulated ``write_epub``
  failure. Full suite: 784 green.

## 1.23.20 — 2026-04-23

### Change

- **Shared chapter-orchestration helper.** FicWad, Royal Road, and
  MediaMiner's download loops were the same ~30-line plan/fetch/cache
  block with per-site cosmetic differences. Extracted
  ``BaseScraper._materialise_chapters`` so future changes (retry-on-
  parse-error, progress reporting, cache layout) land in one place
  instead of three.
- **AFF author-link resolution hardened.** AFF rotates its author-
  link pattern every few years; the resolver now walks a chain of
  href shapes (modern ``profile.php?id=``, legacy
  ``authorlinks.php?no=``, members-subdomain variants) then falls
  back to any anchor inside a container whose class contains
  ``author``. A full redesign of the href template degrades to the
  structural fallback instead of losing the author field on every
  story.
- **MediaMiner breadcrumb title parser accepts multiple separator
  glyphs.** The current ❯ (U+276F) plus ›, →, », and ASCII ``>`` are
  all recognised, so a font / CSS refresh won't silently leave the
  fandom glued to the story title. Empty segments from stray
  leading/trailing separators are discarded rather than leaked into
  the EPUB title.
- **MediaMiner chapter label regex picks up ``Ch. 3`` variants**
  alongside ``Chapter 3``.
- **BaseScraper abstract contract is explicit.** The optional bulk-
  scrape methods (``scrape_author_stories``, ``scrape_author_works``,
  ``scrape_series_works``, ``scrape_bookmark_works``) now default to
  ``NotImplementedError`` with a message naming the ``is_*_url``
  check the caller should have gated on. Pasting a Wattpad series
  URL (Wattpad has no series concept) produces a clear error
  instead of a misleading ``AttributeError``.

### Fix

- **Wattpad 200-page safety-cap firings are now surfaced.** When the
  storytext endpoint paginates past the cap, the chapter HTML is
  prepended with a reader-visible ``wattpad-truncation-notice`` and
  the truncated body is not cached — if upstream starts serving the
  full body again, the next run picks it up instead of being locked
  into the stale partial.

### Tests

- 38 new tests. Highlights: 8 direct tests for
  ``BaseScraper._materialise_chapters`` (planning, cache-first,
  progress callback, total override), 4 for Wattpad truncation
  handling (flag set, notice text, no-cache, healthy chapter
  unaffected), 6 for AFF author-link fallback layers, 7 for the
  MediaMiner breadcrumb splitter across separator glyphs, and 8
  contract tests pinning the ``is_*_url → scrape_*`` invariant.

## 1.23.19 — 2026-04-23

### Fix

- **Royal Road: ``date_updated`` picked up the last table row rather
  than the newest chapter.** Authors who insert a bonus/omake chapter
  out-of-sequence (e.g. a 2024 "Chapter Ω1" slotted next to 2019's
  Chapter 4) leave the last row at an older timestamp than a middle
  row. The scraper now derives publish/update dates from
  ``min``/``max`` of the per-chapter timestamps instead of first/last,
  so the library shows the real last-update date and update-mode
  refetches at the right time.
- **AO3: series with more than 20 works silently dropped the tail.**
  ``scrape_series_works`` fetched a single page; AO3 paginates series
  at 20 works/page. The scraper now walks ``rel="next"`` like the
  author-scrape path, so 30-work and 50-work series collect cleanly.
- **Wattpad: bracket-matching story-object extractor is now string-
  and escape-aware.** The prior implementation counted raw braces and
  relied on Wattpad escaping braces inside strings as ``\\u007b`` —
  any change to that serialiser or a user title containing a raw
  brace would have split the enclosing JSON object mid-literal. The
  new implementation ignores braces inside JSON string literals and
  handles ``\\"`` / ``\\\\`` escapes correctly.
- **FicWad: Published/Updated timestamps now assigned by label, not
  table order.** The old code indexed the first ``data-ts`` span as
  ``date_published`` and the second as ``date_updated``; a layout
  flip would have silently swapped them. The parser now reads the
  label immediately preceding each span.

### Change

- **Literotica: three-layer selector chain for the story body.**
  Literotica's CSS-module class names rebuild per release
  (``_article__content_10cj1_81`` today, a different hash tomorrow).
  The scraper now prefers the ``itemprop="articleBody"`` microdata
  attribute — the stable contract screen readers and indexers rely
  on — then falls back to the CSS-module prefix, then to an enclosing
  ``<article itemtype="schema.org/Article">``. Pure CSS-bundle
  rebuilds that would have broken the scraper now degrade gracefully.

### Tests

- Added 48 tests covering the above: Wattpad bracket-matcher string
  awareness, Literotica fallback chain, FicWad label-driven dates
  with a multi-chapter dropdown fixture, Royal Road min/max timestamp
  derivation, AO3 series pagination and adult-gate behaviour,
  MediaMiner edge cases, and a cross-site empty-page invariant for
  every erotica scraper that guards against silent-empty Story
  returns on gate/error responses.

## 1.23.16 — 2026-04-20

### Fix

- **Fresh-copies updates no longer fetch every story twice.** The
  old code path first downloaded only the new chapters (skip =
  existing count), then threw them away and re-fetched every
  chapter from 1 when ``refetch_all`` was set. On FFN that wasted
  10–15 seconds per story to rate-limit for nothing — multiply by
  a 700-story library and a Fresh-Copies run was burning ~2h of
  extra upstream traffic. ``_download_one`` (CLI) and
  ``_run_download`` (GUI) now pass ``skip_chapters=0`` directly on
  the initial fetch when refetch_all is set and skip the merge
  helper entirely.

## 1.23.15 — 2026-04-20

### Feature

- **Search results are now tickable.** Every site's search frame now
  shows a native checkbox plus a ``[x]`` / ``[ ]`` prefix on the
  Title column so NVDA announces the selection state clearly. Space
  toggles the focused row, and "Download Selected" now downloads
  every ticked row as a batch instead of just the single
  arrow-highlighted one. Falls back to the focused row when nothing
  is ticked, so the old "arrow down and press Download" flow still
  works unchanged.

- **GUI downloads auto-sort into library fandom folders.** When the
  Save-to folder matches the configured library root, new downloads
  drop into ``<library>/<fandom>/`` using the same template the CLI
  already uses for ``--update-all``. First time a fandom is needed
  the GUI asks before creating the folder; later downloads of the
  same fandom skip the prompt. On first launch after scanning a
  library, the GUI offers once to promote the library root to the
  default save location so the auto-routing takes effect without
  any pref-digging.

### Change

- **Library manager is now modeless.** The window no longer blocks
  the rest of the app — you can kick off a library update and keep
  downloading new stories from the main window while it runs.
  Re-opening the menu item raises the existing window instead of
  stacking duplicates. Matches the Watchlist window's model.

- **Library update check is cancellable.** A new "Cancel Update"
  button next to "Check for Updates" stops the probe + download run
  cooperatively: in-flight probes short-circuit, Phase 3 breaks
  between stories. Closing the library window mid-run now prompts
  ("An update check is still running — cancel it and close?") so
  users aren't surprised when a background run keeps hammering
  upstream after the window is gone.

## 1.23.13 — 2026-04-20

### Change

- **Replace the "Force Full Recheck" and "Update (Fresh Copies)"
  buttons with two checkboxes next to the "Check for Updates"
  button.** The two options are orthogonal — force-recheck controls
  whether the probe TTL is honoured, fresh-copies controls whether
  chapters 1..existing are re-downloaded — and three separate
  buttons couldn't combine them. Now the user ticks any combination
  before pressing Update. Checkboxes reset on dialog close so a slow
  fresh-copies run never sticks around as a hidden default. The
  status log names the active modifiers so it's obvious from the
  output which combination ran.

## 1.23.12 — 2026-04-20

### Feature

- **Library manager: new "Update (Fresh Copies)" button.** Mirrors
  the single-file ``--refetch-all`` / Ctrl+Shift+U escape hatch at
  the library-wide level: re-download every chapter from upstream
  instead of merging newly-downloaded chapters with the ones already
  on disk. Slower, but catches silent author edits to old chapters
  across a whole library in one pass. The existing "Check for
  Updates" button still does the fast merge-in-place flow by default.

## 1.23.11 — 2026-04-20

### Fix

- **Bump ``ffn_dl/__init__.py``'s ``__version__`` to match
  ``pyproject.toml``.** 1.23.10 shipped with ``__init__.py`` still
  reading ``1.23.9``; the installed build reported the old version
  so the self-updater saw 1.23.9 vs GitHub's 1.23.10, re-updated,
  relaunched, still read 1.23.9, and looped. Both version locations
  have to move together — the build-windows workflow enforces a
  match going forward so this can't happen again.

## 1.23.10 — 2026-04-20

### Performance

- **Merge-in-place updates: reuse existing chapters from disk instead
  of re-downloading every chapter on every update.** The old flow
  downloaded each updated story twice — once for the new chapters
  (``skip_chapters=existing``), then again from scratch so the
  exporter had all chapters in memory. The second pass was supposed
  to hit the local chapter cache, but for any story originally
  downloaded by another tool, or whose cache had been cleared, it
  re-fetched every chapter from upstream. A 175-chapter fic with 20
  new chapters paid a ~20 minute FFN re-download tax for nothing.
  Now the update path reads chapters 1..existing back out of the
  on-disk export and concatenates them with the fresh new ones,
  cutting updates to a single short download. New ``--refetch-all``
  CLI flag + Update File with Fresh Copy (Ctrl+Shift+U) GUI entry
  bypass the shortcut for the (rare) case where an author silently
  revised old chapters. Only ffn-dl's own HTML and EPUB exports are
  read back — TXT is lossy (HTML already stripped) so TXT updates
  automatically fall back to the full re-download. Non-ffn-dl or
  hand-edited files also fall back gracefully with a user-visible
  log line explaining why.

### Fix

- **Resume interrupted library updates without re-probing every
  story.** A ``--update-library`` run that crashed or was killed
  after probing but before downloading used to lose every probe
  answer — the next run re-probed the entire library before
  discovering the same pending work. Now each successful probe
  stamps both ``last_probed`` *and* ``remote_chapter_count`` onto
  the library index. On the next refresh, entries where
  ``remote_chapter_count > chapter_count`` are queued for download
  with ``remote`` pre-filled, so the probe phase skips the network
  call entirely and goes straight to the download. Pending entries
  also bypass the probe-recency TTL — no point waiting an hour to
  finish a download we already know is needed. ``on_probe_complete``
  now takes ``(url, remote_count)`` (``remote_count`` is ``None``
  for story-gone answers so the pending flag is cleared cleanly).

### Diagnostics

- **Per-chapter progress lines now surface in the library GUI's
  update log.** ``_download_one`` used to hardcode ``print()`` for
  chapter progress, which dropped into ``sys.stdout`` and never
  reached the library window. It now takes an optional
  ``status_callback`` that the library GUI wires to its own log
  surface, so a long library update shows ``[155/175] Chapter Title``
  live instead of sitting silent for minutes per story and feeling
  like a hang.

## 1.23.9 — 2026-04-20

### Fix

- **Detect deleted FFN stories on the new error-page shape, and
  stamp them so the TTL absorbs them instead of re-probing every
  run.** FFN used to render missing stories with ``<title>Story
  Not Found</title>``; sometime before 2026 they switched to the
  generic ``<title>FanFiction</title>`` with the message buried in
  a ``<div class=panel_warning>`` → ``<span class='gui_warning'>``
  block. ``_check_for_blocks`` only matched the title shape, so
  probes on deleted stories fell through to ``_parse_metadata``,
  raised ``ValueError("Could not find story profile")``, got caught
  by ``probe_entry`` as a transient failure, and were never stamped
  — the same ~20 dead stories drained back into every library
  update's probe queue forever. Now the panel_warning shape also
  raises ``StoryNotFoundError``, and ``probe_entry`` fires
  ``on_probe_complete`` on that error too (with an
  ``upstream_missing: true`` flag on the queue entry) so TTL can
  suppress the next probe. Transient failures (rate-limit,
  Cloudflare block, timeout) still stay unstamped and retry next
  run. Fixture ``tests/fixtures/ffn_story_not_found.html`` captures
  the current live shape so future FFN redesigns won't silently
  regress this again.

### Diagnostics

- **``LibraryIndex.mark_probed`` now logs stamped/missed URL
  counts.** Previously silent — if a path-normalisation mismatch
  between the probe's root and the stored library key sent every
  URL to a phantom empty library, ``touched`` returned 0 and no one
  noticed. The new INFO line (`mark_probed: stamped N/M under
  <key>`) makes those leaks visible in the debug log, and a WARNING
  line surfaces the first 5 URLs that didn't match any entry so the
  root cause is pinpointable.
- **Flush-failure handler in the GUI/CLI stamp loop now calls
  ``logger.exception`` instead of only posting a UI warning.** The
  previous ``except Exception`` swallowed tracebacks, so we had no
  way to diagnose a flush that ran but failed silently. The full
  stack now lands in the debug log alongside the user-facing
  status line.

## 1.23.8 — 2026-04-20

### Perf

- **Send the high-entropy Sec-CH-UA-* client hints Cloudflare demands,
  and halve the 403 retry backoff.** Root-caused the ubiquitous 403s
  on FFN: the challenge response carries a ``Critical-CH`` header
  listing nine client hints (``Sec-CH-UA-Bitness``, ``-Arch``,
  ``-Full-Version``, ``-Full-Version-List``, ``-Model``,
  ``-Platform-Version``, plus the three low-entropy ones curl_cffi
  already sends). Real Chrome re-requests with those hints set;
  curl_cffi never does. Without them, Cloudflare challenges every
  first contact — the retry only succeeded because CF's edge cached
  the real chapter HTML at the moment of the challenge (observed
  ``cf-cache-status: HIT, age: 8`` in the 200 diagnostic). We now
  pre-populate the six missing hints on every Chromium session with
  values matching curl_cffi 0.15's ``chrome`` target (Chrome 146 on
  macOS 10.15.7 Intel), so the first request should pass. Also
  dropped ``FORBIDDEN_QUICK_RETRY_S`` from 5 to 2 seconds: even when
  a retry does fire, the cache is populated immediately so a 2–4 s
  wait (with jitter) is plenty. Net effect: fewer 403s, and each
  remaining retry costs ~3 s instead of ~7 s. Across a 100-chapter
  library update this recovers on the order of minutes.

## 1.23.7 — 2026-04-20

### Fix

- **403 diagnostic was reporting an empty cookie jar even when one
  existed.** curl_cffi's ``Session.cookies`` iterates as cookie
  *names* (strings), not Cookie objects — so ``c.name`` raised
  AttributeError inside the diagnostic, the ``except Exception``
  swallowed it, and every line printed ``jar=[]``. Now reads from
  ``sess.cookies.jar`` (the underlying ``http.cookiejar.CookieJar``)
  and formats each entry as ``name@domain`` so you can see at a
  glance whether ``__cf_bm`` is persisting across the 403→200 pair.

## 1.23.6 — 2026-04-20

### Diagnostics

- **Tag FFN log lines with the story ID and title.** Batch runs
  (``--update-all``, multi-story CLI calls) previously emitted a
  bare ``Fetching story metadata...`` followed by ``Fetching chapter
  N/M`` with no hint of which story was in flight — so if chapter 50
  was the one 403-looping, you couldn't tell what to retry by hand.
  Metadata line now prints the story ID up front, and once the meta
  parse lands we log a single ``Downloading FFN <id>: <title> by
  <author> (<N> chapters)`` header before the chapter loop starts.
  AO3 already did this; other scrapers (FicWad, etc.) still don't.

## 1.23.5 — 2026-04-20

### Diagnostics

- **Log headers and body prefix on HTTP 403, and again on the 200
  that recovers from one.** Nearly every chapter fetch was eating a
  403 first and succeeding on the quick retry, adding ~5 s per
  chapter to library updates. Before tuning the backoff we need to
  know *why* — a cookie that isn't persisting, a fingerprint the
  impersonation profile isn't fooling, or a genuine Cloudflare gate
  all look the same at warning level. The new ``_log_fetch_diagnostic``
  emits a single DEBUG line on every 403 and on the success that
  follows, with the current browser profile, cookie-jar names,
  response headers, and the first 300 bytes of body. Diff the pair
  to see what actually changed between the forbidden request and
  the allowed one.

## 1.23.4 — 2026-04-20

### Fix

- **Redact Lush's client-side Google Maps key from the test
  fixture.** When I captured ``lush_story.html`` for parse tests,
  it included Lushstories' own public Google Maps API key (sat in
  their inline config blob on every page). GitHub's secret
  scanner flagged it on the 1.23.1 push. Replaced the key with
  ``REDACTED_GOOGLE_MAPS_KEY_FOR_TESTS_...`` so future commits
  don't ship the same string. The key was never ours — any visit
  to lushstories.com sees it in page source — but there's no
  reason to keep it in our repo.

  The key was in git history from commit d610bab (v1.23.1); that
  history isn't rewritten since force-pushing would break every
  clone and the key is already on the public site anyway. This
  release stops bleeding it forward.

## 1.23.3 — 2026-04-20

### Fix

- **Incremental ``last_probed`` stamping.** ``last_probed`` was
  getting stamped in one shot at the very end of a library update.
  A user who closed the app mid-probe — easy to do during an
  800-story FFN scan (6 s/probe × 800 = ~80 minutes) — lost every
  stamp, so the *next* Check for Updates re-probed every story
  they'd already checked. This matched the reported symptom: a log
  showing TTL 6h / 0 skipped / 804 to probe even though the user
  had Check-for-Updates'd earlier.

  ``_run_update_queue`` now fires a per-URL ``on_probe_complete``
  callback after each successful probe (failures intentionally skip
  the callback so the TTL retries them next run). The GUI and CLI
  update paths buffer those URLs in memory and flush to the index
  in batches of 25, plus a final flush at the end. Worst-case
  crash loses the last ~25 stamps instead of all N. Existing TTL
  and Force Full Recheck behaviours unchanged.

  Three new regression tests in
  ``tests/test_library_incremental_probe_stamping.py`` guard the
  contract: callback fires only on success, 25 stamps land on disk
  before the buffer flushes at threshold, and the final flush
  picks up the trailing under-threshold batch.

## 1.23.2 — 2026-04-20

### Change

- **Library update TTL raised from 1 hour to 6 hours.** One hour was
  short enough that users who clicked Check for Updates, closed the
  dialog, and came back a couple hours later hit a full re-probe
  and assumed the TTL was broken. Six hours catches the "same
  session" and "came back later today" cases without gatekeeping
  next-morning probes. Force Full Recheck still bypasses, and the
  CLI flag still takes any value.

- **Check for Updates prints the TTL decision up front.** The
  status pane now starts an update scan with a line like
  ``TTL 6.0h: 183 recently-probed story(ies) skipped, 12 to probe.
  (Click Force Full Recheck to ignore the TTL.)`` so it's obvious
  whether the skip is firing or everything's getting queued because
  no entries have a ``last_probed`` stamp yet (common on the first
  probe after a fresh scan or an upgrade from a pre-TTL version).

## 1.23.1 — 2026-04-20

### Fix

- **AFF author parsing.** The story-header link pattern changed to
  ``profile.php?id=<N>`` on the members subdomain; the scraper
  still only matched the legacy ``authorlinks.php?no=<N>`` form, so
  every AFF download came back as "Unknown Author". Now matches
  both shapes and falls back to ``<div class="story-header-author">``
  for a third line of defence.

- **GreatFeet title strip.** Raw ``<title>`` carries embedded
  newlines + whitespace that broke the "strip the ``at
  greatfeet.com`` suffix" regex, leaving the full boilerplate in
  the story title. Collapse whitespace first, then strip — titles
  now come through as "Our Feet Need To Be Worshiped" instead of
  the two-line raw form.

- **SexStories search actually searches now.** Was scraping the
  homepage and filtering client-side by title substring; empty for
  anything but the most common queries. Uses
  ``/search/?search_story=<q>&page=<n>`` with tags appended to the
  query, the real full-text endpoint.

- **Chyoa search dedup.** Story and chapter URLs share the numeric
  id namespace, so keying on the number alone incorrectly dropped
  the second hit of a ``(story 14, chapter 14)`` pair. Key is now
  ``(kind, numeric)``.

### Change

- **Search fan-out routes through BaseScraper._fetch.** The
  simplified per-request curl_cffi session is gone; search now uses
  the same retry + 429/503 back-off + Cloudflare-block detection
  that downloads already benefit from. One module-scope scraper
  instance holds the AIMD delay state across the session so
  rate-limit bumps from one search leak through to the next rather
  than resetting every window open.

- **Dropped ``min_words`` from the Erotic Story Search form.** Most
  sites don't surface word counts in their listings, so rows came
  back as ``?`` and the filter silently passed them through. Kept
  the parser/filter internals for scripted callers who want to
  apply a threshold from the CLI.

- **GreatFeet title parser no longer relies on magic-string
  regex.** Inline marker ``<img>`` tags ("new!" / "hot!") are
  decomposed before reading link text, so alt-attribute strings
  like "Foot Fetish Offering" stop leaking into titles.

### Test

- **15 new end-to-end download tests.** Every erotica scraper now
  runs ``download()`` against a captured real HTML fixture, not
  just URL parsing. This is how the AFF and GreatFeet parse bugs
  above were discovered before shipping — previous tests only
  covered URL → id extraction and would have happily passed while
  every AFF download lost its author.

  Story + chapter fixtures live at ``tests/fixtures/erotica/``.
  Individual tests assert real titles/authors/tags and verify the
  chapter body comes through non-empty, plus a shared parametrised
  test for the ``skip_chapters = num_chapters`` case that
  ``--update`` passes.

## 1.23.0 — 2026-04-20

### Add

- **Pick Multiple button in erotica search.** Replaces Load More
  with the same tick-multiple-and-bulk-download flow an author-URL
  paste gets — the checklist dialog with sort/filter/select-all,
  opened pre-populated with every row from the current search.
  Tick ten stories, hit Download, they queue sequentially through
  the main frame's batch runner (same path bookmarks and author
  batches already use).

  Load More is hidden on the erotica frame because the fan-out
  already pulls from all 12 sites at once — paginating one site
  rarely buys more than ticking what you want from the first batch.
  Per-site search frames (FFN, AO3, Royal Road, Literotica,
  Wattpad) keep Load More and the single-row Download Selected
  unchanged.

  Series rows expand into their part list when fed to the picker so
  users can tick individual Literotica chapters even after the
  series collapse hides them behind a single parent row.

### Fix

- **Series collapse now applies to erotica results.** The fan-out
  was skipping ``collapse_literotica_series`` because the site key
  was ``"erotica"`` rather than ``"literotica"``, so numbered
  chapters of the same Literotica work were showing as separate
  rows ("Ch. 02", "Pt. 03", "- 4"). Literotica's collapse
  function already matches on URL shape and leaves non-Literotica
  rows untouched, so running it over the merged batch is the
  right fix — other sites' rows pass through unchanged.

## 1.22.1 — 2026-04-20

### Fix

- **Erotica search with tags but no keyword now works.** The
  SearchFrame's empty-query guard accepted Royal Road / Literotica
  filter-only browses but blocked the erotica fan-out when only a
  tag or site choice was set, responding with "Please enter a
  search query." even though every back-end erotica function handles
  empty queries fine (they treat them as "browse the tag"). Added an
  ``erotica_filter_only`` branch alongside the RR/Lit ones.

- **GreatFeet search results now show real story titles.** The
  first pass just labeled every row ``GreatFeet story <N>`` because
  the listing-page regex didn't reach the title text — GreatFeet's
  1997-era HTML has unclosed ``<a>`` tags that browsers tolerate but
  a naive regex skips over. BeautifulSoup handles the bad markup,
  the link text pulls through as the title, and the marker-image
  "Foot Fetish Offering" alt-text gets stripped so titles read
  cleanly.

## 1.22.0 — 2026-04-20

### Add

- **Four more erotica-site scrapers.** TGStorytime (TG parity with
  Fictionmania — same "two large archives" footing gay erotica gets
  from Nifty + Literotica), Chyoa (interactive CYOA fetish fiction,
  single-chapter mode), Dark Wanderer (dedicated cuckold XenForo
  community — thread starter's posts become chapters), and
  GreatFeet (dedicated foot-fetish archive running since 1997).
  Twelve erotica sites total now cover every common kink with at
  least one, and most (feet, femdom, cuckold, TG) with 4+ cross-
  referenceable archives.

- **Tag-picker coverage annotation.** Each tag in the Erotic Story
  Search multi-picker now shows how many sites carry it —
  e.g. ``femdom [5 sites]``, ``chastity [3 sites]``, ``cuckold
  [5 sites]`` — so users can tell well-covered kinks from niche
  ones before running a search. The ``[N sites]`` suffix is
  stripped before the tag hits the scrapers, so behaviour is
  unchanged; it's purely a UX hint in the picker.

### Change

- **Site column added to search results.** Every row now shows
  which archive it came from, in a "Site" column second from the
  left. Per-site search windows (FFN, AO3, Royal Road, Literotica,
  Wattpad) populate it with their own site key; the unified Erotic
  Story Search fills it with the originating archive (literotica,
  mcstories, darkwanderer, …). The "Site" column sits second so it
  stays visible even in narrow windows.

- **Per-site stats in search log.** Every erotica search now logs
  one line per archive with the count it contributed:
  ``sites — literotica: 8, mcstories: 3·exhausted, darkwanderer:
  0·exhausted, …``. Failed archives land in a separate line:
  ``failures — sofurry: FAIL (timeout)``. Previously a silently
  failed or empty-returning site was indistinguishable from "no
  matches at that site"; now it's explicit.

- **Load More respects per-site exhaustion.** When a site returns
  fewer than a full batch (or fails outright), it's marked exhausted
  and skipped on subsequent Load More clicks. Previously every Load
  More re-polled every archive, returning the same rows from sites
  that had already given their full tail.

- **Tag coverage table** (``TAG_SITE_COVERAGE``) maps every tag in
  the unified vocabulary to its supporting sites. Covered by tests
  so a future registration that references a dropped site trips
  CI instead of silently breaking the tag picker.

### Dropped candidates (this round)

- SoFurry, DailyDiapers — Laravel/Apache SPA responses require a
  JavaScript runtime we don't have. Deferred.
- BigCloset TopShelf — Cloudflare Challenge (not Managed Challenge)
  blocks anonymous scrapes; same root cause as Kristen Archives.

## 1.21.0 — 2026-04-20

### Add

- **Erotica subpackage with seven new site scrapers.** Added
  ``ffn_dl/erotica/`` grouping every erotica-focused scraper under
  one visible bucket, and populated it with scrapers for
  Adult-FanFiction.org (AFF), StoriesOnline (SOL), Nifty, SexStories,
  MCStories, Lushstories, and Fictionmania. Literotica moved into the
  same subpackage so the erotica surface is one file tree — the rest
  of the codebase now imports ``from .erotica import LiteroticaScraper``
  instead of ``from .literotica``. Existing general-purpose scrapers
  (AO3, FFN, FicWad, Royal Road, MediaMiner, Wattpad) are unchanged.
  All eight erotica sites are wired into URL auto-detection,
  ``canonical_url`` (with AFF/Fictionmania query-string id handling
  so library dedup picks up every variant), clipboard URL extraction,
  and the CLI download path.

- **Unified "Erotic Story Search" window (Ctrl+6).** A single
  SearchFrame that fans out across all eight erotica sites in
  parallel, merges results, and tags each row with its origin site.
  The site dropdown narrows to one archive when the user wants
  site-specific browsing. **Tags are the primary input** (multi-
  picker dialog, first focus position after the query box) — a
  direct answer to the long-standing gripe that the Literotica-only
  search buried tag entry. The unified tag vocabulary covers feet,
  femdom, spanking, cuckold, MC, humiliation, transgender, and the
  other cross-site common kinks; site-specific vocabularies
  (MCStories two-letter codes, Lush category slugs, SOL colon-joined
  tag URLs) are translated automatically.

### Change

- **BaseScraper now defines default ``is_author_url`` /
  ``is_series_url`` static methods** returning False, so the seven
  new scrapers (most of which have no author/series concept) don't
  need to carry stub implementations. AO3, FFN, Literotica, SOL
  still override with real checks.

### Dropped candidates

- ASSTR (domain offline — replaced with AFF as the "general tagged
  adult fanfic" slot).
- Kristen Archives (JS fingerprint gate requires a browser runtime).
- BDSM Library (connection timed out on every probe).
- BigCloset TopShelf, Dark Wanderer (structurally different — Drupal
  and XenForo — and left for a follow-up release).

## 1.20.18 — 2026-04-19

### Add

- **Per-probe progress during library update scans.** Phase 2 of
  ``_run_update_queue`` ran silently — after "Probing N stories for
  new chapters..." the user saw nothing until every probe finished
  and Phase 3 began. For a library with hundreds of FFN stories
  (FFN probes are serial at a 6 s floor, so 700 stories ≈ 70
  minutes) that silence was indistinguishable from a hang. Probes
  now emit one status line per completed probe —
  ``  [probe 42/804] <filename>: 23 chapter(s) upstream`` on
  success, ``probe failed: <reason>`` on error — and each site
  group announces itself with a header that calls out the
  per-site concurrency so the FFN serial cost is explicit.
  Behaviour and timing of the probes themselves is unchanged; the
  new output is visibility-only.

## 1.20.17 — 2026-04-19

### Change

- **HTML chapter counting is ~40× faster.** After 1.20.16 shipped,
  profiling Matt's real 806-file library revealed that the cache
  helped on warm runs but the cold first run still paid ~350 ms per
  file for BeautifulSoup to parse each HTML export. Since ffn-dl
  generates that markup itself, BS4 is overkill — a straightforward
  regex over the file's text with a class-list tokenisation check
  (so ``chapter-title`` doesn't match) returns the identical count
  in 8 ms on a 1.5 MB fic. For a 800-story FFN library that's the
  difference between a ~5-minute Phase 1 walk and ~8 seconds. The
  EPUB branch still goes through ``ebooklib`` (zip traversal is what
  that library is for); only the HTML path changed.

## 1.20.16 — 2026-04-19

### Change

- **Skip the ebooklib re-parse for unchanged library files.** Phase 1
  of an update-library run used to call `count_chapters()` on every
  indexed file, which for EPUBs meant a full `ebooklib.read_epub()`
  zip parse per file — tens of seconds over a few-thousand-book
  library even when nothing had changed on disk. The library index
  now records each file's `file_mtime` and `file_size` at scan time,
  and `build_refresh_queue` trusts the cached `chapter_count` when
  both match the live file. Any edit bumps mtime or size and forces
  a fresh read, so staleness is impossible. Older indexes written
  before this change naturally fall through to the slow path until
  their next scan populates the cache fields.

## 1.20.15 — 2026-04-19

### Add

- **TTL skip for `--update-library` and GUI Check for Updates.** Big
  libraries were slow to re-check because nothing was tracking which
  stories had already been probed recently. Each index entry now
  carries a `last_probed` timestamp, stamped after every successful
  probe pass (both CLI and GUI paths), and `build_refresh_queue`
  skips stories whose stamp is inside a caller-specified window.
  - CLI: new `--recheck-interval SECONDS` flag on `--update-library`
    (default `0` — probe everything, preserving prior behaviour), plus
    `--force-recheck` as an explicit "ignore the TTL this run" switch.
  - GUI: Check for Updates now defaults to a 1-hour TTL so a second
    click five minutes later is near-instant. A new "Force Full
    Recheck" button sits next to it for users who want every story
    reprobed regardless of when it was last checked.
- **`LibraryIndex.record` now preserves `last_probed` across rescan.**
  Without this, the post-update rescan after `--update-library`
  would wipe the stamp we'd just written and defeat the TTL on the
  very next run. `duplicate_relpaths` is preserved by the same merge
  logic.

## 1.20.14 — 2026-04-19

### Add

- **Watchlist tab in Preferences.** The autopoll toggle and poll
  interval — which 1.20.12 wired up for background polling — now
  have a proper home in the Preferences dialog (Edit → Preferences →
  Watchlist). The interval dropdown offers eight presets from 15
  minutes to 24 hours; apply_preferences reconfigures the running
  poll thread in place, so changing the interval or flipping
  autopoll takes effect immediately without an app restart. The
  runtime 5-minute safety floor enforced by `WatchlistPoller`
  stays untouched — every preset here is already above it, but
  the floor remains for anyone who hand-edits `settings.ini`.

## 1.20.13 — 2026-04-19

### Add

- **Watchlist manager window (Watchlist → Manage watchlist, Ctrl+W).**
  The watchlist has been CLI-only since 1.20.0 — add/list/remove/run
  all lived behind `--watchlist-*` flags. It now has a proper
  wxPython manager (`ffn_dl/gui_watchlist.py`) with a list view
  showing every watch's type, site, target, last-checked timestamp,
  and current status, plus buttons for Add Story URL, Add Author
  URL, Add Search, Remove, Pause/Resume, Run Now (all enabled
  watches), and Run Selected (polls just the highlighted row).
  Keyboard shortcuts: Delete removes the highlighted watch, F5
  refreshes the view, Ctrl+R runs all. Accessibility: every control
  has a descriptive `SetName` so NVDA announces a useful label, and
  the display-only list lets the screen reader read each column
  verbatim without the `[x] ` prefix trick the checkable dialogs
  need.
- **`watchlist.run_once` gained a `watch_ids` keyword argument.**
  When supplied as a set of watch ids, the runner restricts polling
  to those watches; when omitted it behaves exactly as before.
  "Run Selected" uses this to poll a single watch without bypassing
  the cooldown and notification machinery the rest of the system
  relies on.

## 1.20.12 — 2026-04-19

### Add

- **Background watchlist polling while the GUI is running.** The
  `KEY_WATCH_AUTOPOLL` and `KEY_WATCH_POLL_INTERVAL_S` prefs have
  existed since 1.20.0 but nothing in the GUI read them — autopoll
  required running `--watchlist-run` from cron or Task Scheduler.
  A new `WatchlistPoller` (`ffn_dl/watchlist_poller.py`) now spins
  up a daemon thread on launch when autopoll is enabled, reusing
  the same `watchlist.run_once` entry point the CLI flag uses. The
  interval is clamped at startup to `watchlist.MIN_POLL_INTERVAL_S`
  (5 minutes) so a corrupt config can't hammer sites, and results
  route through the root logger so they land in both the GUI status
  pane and the rotating file log. The thread is a daemon and
  `stop()` is non-blocking, so closing the app never hangs waiting
  for a sleep to wake up.
- **Preferences mutation is now live for the poll thread.** The
  Preferences dialog's OK handler (via `apply_preferences`) calls
  `WatchlistPoller.reconfigure()`, which reads the current autopoll
  and interval values and starts/stops/retargets the thread without
  requiring a restart. The next Preferences release (1.20.13) will
  expose the toggle itself in a new Watchlist tab — this release
  just plumbs the thread so that tab has something to talk to.

## 1.20.11 — 2026-04-19

### Change

- **Split gui.py into three modules.** gui.py had grown to 3189 lines
  covering the main window, the per-site search windows, four
  stand-alone dialogs, and their helpers. The search surface
  (`SearchFrame` plus the five site search-spec factories and the
  shared `_SEARCH_COLUMNS` constant) moved to
  `ffn_dl/gui_search.py`, and the four leaf dialogs
  (`VoicePreviewDialog`, `StoryPickerDialog`, `MultiPickerDialog`,
  `SeriesPartsDialog`) moved to `ffn_dl/gui_dialogs.py`. gui.py is
  now 1818 lines, holding just `MainFrame`, the log-bridge handler,
  and the `main()` entry point. Pure mechanical move — no behaviour
  changes, test suite unchanged.

## 1.20.10 — 2026-04-19

### Add

- **Unified Preferences dialog (Edit → Preferences, Ctrl+,).** Settings
  were scattered across the main form (format, filename template,
  output dir, HR-as-stars, strip notes, speech rate, attribution
  backend/size), the View menu (log level, save log to file), and
  the File menu (warn-before-closing). Several keys
  (`check_updates`, Pushover/Discord/email notification credentials)
  had no GUI at all and required editing `settings.ini` by hand.
  All of those are now in one tabbed dialog with five sections:
  General, Downloads, Audiobook, Notifications, Logging. Changes
  apply immediately — the main form's controls get re-synced on OK
  rather than waiting for a restart, and logging reconfigures in
  place. The Notifications tab unlocks the watchlist alerting
  credentials that were previously CLI-only.

## 1.20.9 — 2026-04-19

### Add

- **Close-during-download confirmation.** Closing the main window
  while a job was still running silently cancelled it — more than
  one user lost a half-built audiobook that way after walking away
  from the machine. ffn-dl now prompts before closing while a
  download, audiobook build, voice preview, or search is active,
  with wording tailored to which one is running (audiobooks call out
  that synthesised audio so far will be discarded; downloads note
  that cached chapters are kept). The prompt defaults to "Keep
  running" so muscle-memory Enter/Escape favours the safe path, and
  a "Don't ask again" checkbox turns the confirmation off for users
  who don't want it. The preference is also toggleable from File →
  "Warn before closing during downloads" so it can be re-enabled
  without hunting through settings.

## 1.20.8 — 2026-04-19

### Fix

- **Debug logs are readable again.** Before today, picking DEBUG in the
  log-level menu produced a file that was 90%+ third-party noise —
  HuggingFace `filelock` poll-spam while BookNLP waited on a model
  cache lock (one line every 50 ms, thousands per run), `httpcore`
  request traces from the same fetch, `asyncio` proactor chatter, and
  `h5py._conv` init lines. Our own `ffn_dl.*` debug output was
  drowning. `gui._apply_logging_config` now caps the known-noisy
  third-party loggers at INFO even when the root is at DEBUG, so a
  DEBUG log contains just ffn-dl's own diagnostics plus genuine
  third-party warnings/errors.
- **ffmpeg concat failures log the real error, not `b'...'`.** On
  some frozen Windows builds `subprocess.run(..., text=True)` hands
  back `bytes` instead of `str`, and `"%s" % bytes` renders as
  `b'...'` — which in one observed audiobook run truncated the
  stderr tail to 264 chars of the ffmpeg banner and hid the actual
  "please specify the format manually" message behind it. Both the
  per-chapter concat warning and `_run_ffmpeg`'s RuntimeError now
  route stderr through `_decode_stderr` so the real message survives.
  When a chapter concat fails and the logger is at DEBUG, the concat
  list is dumped too — a silent 29-chapter concat failure in the
  user's last audiobook run was untraceable because there was no way
  to see which input file the demuxer choked on.
- **TTS "No audio was received" no longer burns all three retries
  with identical parameters.** Edge-tts reproducibly rejects some
  text+voice+emotion combos, so plain retries of the same payload
  just waste budget. `_generate_with_semaphore` now uses progressive
  fallback: attempt 1 is full kwargs (assigned voice + emotion
  prosody), attempt 2 strips emotion prosody (rate/pitch/volume are
  the usual culprits), attempt 3 swaps to the narrator voice. A
  listener hears the line in the wrong voice rather than a silent
  gap — which is the tradeoff users prefer when edge-tts goes
  sideways.

## 1.20.7 — 2026-04-19

### Performance

- **`--update-all` / `--update-library` probes are dramatically faster.**
  The probe loop used to build a fresh scraper (and a fresh curl_cffi
  session) per story, paying a TLS handshake on every request and
  ignoring each site's own safe-concurrency cap. The loop now
  partitions the queue by site, builds one scraper per site that's
  shared across all of its probes, and runs each site group in its
  own pool sized to the site's `concurrency` — so FFN stays at 1
  worker (it captcha-bans on parallel bulk fetching regardless of
  `--probe-workers`) while RoyalRoad / FicWad / MediaMiner run their
  safe 3-wide pool. Connection reuse on HTTPS requests after the
  first on a given site drops roughly 300–600 ms per probe. On a
  mixed 100-story library the wall-clock improvement is in the
  minutes.
- **FFN chapter-count probes skip the full HTML parse.** FFN's
  `get_chapter_count` fetches chapter 1 and used to build a full lxml
  tree just to count `<option>` tags in the `chap_select` dropdown.
  A compiled regex over the response text gets the identical number
  in microseconds, and falls through to the bs4 path unchanged when
  the dropdown is absent (single-chapter works) or FFN changes the
  markup.

### Internal

- `BaseScraper` now carries a thread-local curl_cffi session so a
  single scraper instance can be reused safely across a worker pool.
  `_rotate_browser` rotates only the calling thread's session;
  `_bump_delay_up` / `_delay` hold a lock around the shared AIMD
  counter so concurrent workers see consistent delay state.

## 1.20.6 — 2026-04-19

### Fix

- **Self-update failures now land in `ffn-dl.log`.** The background
  update check and the manual *Check for Updates* menu both caught
  exceptions from `self_update.check_for_update()` and wrote the
  message only to the GUI output panel — so once the window closed,
  the curl/TLS/rate-limit error was gone. Both handlers now also
  call `logger.warning(..., exc_info=True)` so the traceback survives
  in the rotating file log and the failure is diagnosable after the
  fact.

## 1.20.5 — 2026-04-19

### Fix

- **Library dialog's Close button and window X now actually close
  the dialog.** LibraryDialog is opened modally via ShowModal() but
  its EVT_CLOSE handler only called event.Skip(), which lets wx
  destroy the widgets without ending the modal loop — ShowModal()
  stayed blocked and the dialog appeared stuck on screen. The
  handler now calls EndModal(wx.ID_CLOSE) when the dialog is modal,
  matching the already-correct pattern in ReviewDialog right below
  it. Covers Close button, the window X, and the Escape key.

## 1.20.4 — 2026-04-19

### Fix

- **GUI Check for Updates no longer crashes with "Update failed:
  'Namespace' object has no attribute 'name'".** The shared
  ``_download_one`` code path reads ``args.name`` (filename template),
  ``args.hr_as_stars``, ``args.strip_notes`` and ``args.clean_cache``
  unconditionally. ``library.refresh.default_refresh_args`` — used by
  the GUI's library update button — didn't set any of them, so the
  first story with new chapters raised AttributeError which the GUI
  caught and surfaced as an opaque "Update failed" message. All four
  are now populated, with ``name`` / ``hr_as_stars`` / ``strip_notes``
  pulled from Prefs so the GUI update honours the user's configured
  filename template and export flags the same way the CLI does.
  Audio-branch and kindle-send attributes are set too for defence in
  depth. A regression test asserts every attribute ``_download_one``
  reads is present on the Namespace.

## 1.20.3 — 2026-04-19

### Add

- **Duplicate detection.** When the library scanner sees two files
  with the same canonical source URL, it keeps one primary entry and
  records the other path(s) in a new ``duplicate_relpaths`` list on
  the entry — rather than silently overwriting the first relpath as
  1.20.x did. ``--scan-library`` prints the duplicate count and up to
  20 primary↔duplicate pairs so the user can review and delete the
  copy they didn't mean to keep. Validated against a real 817-file
  library: surfaced 10 duplicate pairs that had been invisible.

### Fix

- **URL canonicalisation.** Before a story URL is used as an index
  key, ``sites.canonical_url`` collapses the per-site variants that
  different downloaders emit:
  - FFN: ``/s/N`` / ``/s/N/`` / ``/s/N/1/`` / ``/s/N/1/Title-Slug``
    → ``https://www.fanfiction.net/s/N``
  - AO3: ``http://`` / ``https://`` / ``ao3.org`` / ``archiveofourown.org``
    → ``https://archiveofourown.org/works/N``
  - Royal Road, FicWad, MediaMiner, Literotica, Wattpad all get a
    matching per-site canonical form.
  - Unsupported hosts are still scheme + trailing-slash normalised so
    hand-typed URL variants can't silently duplicate.
  Without this, a library with ``/s/9215532`` and ``/s/9215532/1/``
  embedded in two different exports of the same story ended up with
  two distinct index entries. Now they collapse to one, and the
  second copy is correctly flagged as a duplicate.
- **Existing indexes migrate on load.** ``LibraryIndex.load`` rewrites
  any non-canonical keys from an older index and merges colliding
  entries into ``primary + duplicate_relpaths``, preferring whichever
  entry has more populated metadata as the primary. No re-scan is
  required to benefit from the URL collapse on an existing library.

## 1.20.2 — 2026-04-19

### Fix

- **`--update-library` no longer silently skips third-party HTML
  exports as "chapter count unknown".** 1.20.1 recovered the chapter
  count from FicLab's structured ``<th>chapters</th>`` row but the
  other formats embed it in prose: bold-br dumps say
  ``Content: Chapter X to Y of N chapters``, AO3's native HTML export
  uses ``Chapters: 43/?`` inside a ``Stats:`` block, and FLAG expresses
  it through its ``<a href="#chapter_N">`` TOC anchors. None of those
  landed in ``FileMetadata.chapter_count``, so the index stored 0,
  ``count_chapters`` (which only understands ffn-dl's own markup)
  also returned 0, and ``library/refresh.py`` skipped every such
  story. Three new body-level regex fallbacks in ``_fill_from_html``
  cover all three patterns; full-library accuracy on a real 817-file
  library goes from 94.0% to 100.0%.
  - **Action required for existing libraries:** re-run
    ``--scan-library DIR`` once on 1.20.2 so the index picks up the
    newly-derived chapter counts. ``--update-library DIR`` will then
    stop skipping those stories.

## 1.20.1 — 2026-04-19

### Fix

- **Library metadata extraction is now effectively complete for
  third-party HTML formats.** Smoke-tested against a real 817-file
  library: title 100%, author 100%, fandoms 99.8%, source_url 99.8%
  — up from 99.3% / 99.3% / 85.6% / 99.7% in 1.20.0.
  - New format parsers: FLAG / flagfic.com
    (``<span id="crAuthor">`` + ``<h1>Title by Author</h1>``), the
    ``<span class="title">`` / ``<span class="author">`` variant, and
    AO3's native HTML download (title recovered from the
    ``<title>Title - Author - Fandom</title>`` convention when no
    kv-table is present).
  - Universal fallbacks: when none of the format-specific parsers
    produced a title, try ``<meta property="og:title">``, the first
    ``<h1>``, and finally the ``<title>`` tag — with site-branding
    suffixes (``"Story | FanFiction"``) stripped and a generic-heading
    blocklist (``Copyright``, ``Summary``, …) applied so cover-page
    boilerplate isn't mistaken for a title.
  - ``<meta name="author">`` is used as a last-resort author source.
  - ``_split_title_by_author`` handles the ``"Story by Author"``
    pattern that shows up in ``<title>`` tags (HPFFA and others) —
    splits on the final ``" by "`` and assigns both fields, with a
    length/punctuation guard so titles like ``"Life by the Seaside"``
    don't lose their tail.
- **Crossover fandoms are now recovered from FicLab tag rows.** FFN's
  crossover convention emits a single tag of the form
  ``"{FandomA} + {FandomB} Crossover"``. For fics in a crossover
  bucket (e.g. ``misc/`` in a library organised by fandom), this is
  the only fandom signal available — the folder name isn't a fandom,
  the tags row is the whole story. Scan accuracy on the crossover
  subset went from 0% to 26/28.
- **Library scanner now back-fills fandom from the parent folder.**
  `library.identifier.identify(path, metadata, root=...)` uses the
  file's immediate subfolder under the scan root as a fandom when the
  HTML metadata didn't include one — the right fallback for libraries
  already organised by fandom folder. Catch-all folder names (``misc``,
  ``unsorted``, ``downloads``, …) are excluded so they can't pollute
  the index.

## 1.20.0 — 2026-04-19

### Add

- **Watchlist with notifications.** Subscribe to stories, authors, or
  saved searches and receive Pushover, Discord, or email alerts when
  they change. Three watch types share one polling loop:
  - **Story watches** — new chapter alerts via each scraper's cheap
    `get_chapter_count()` probe.
  - **Author watches** — new-work alerts via `scrape_author_works()`
    on any of the 7 supported sites.
  - **Search watches** — new-match alerts on a saved query for FFN,
    AO3, Royal Road, Literotica, or Wattpad.
  - New CLI flags: `--watchlist-add URL`, `--watchlist-add-search
    SITE QUERY`, `--watchlist-list`, `--watchlist-remove ID`,
    `--watchlist-run`, `--watchlist-test CHANNEL`. `--watchlist-run`
    is cron / Windows-Task-Scheduler friendly — one poll pass, exits.
  - Storage is a JSON file at `<portable_root>/watchlist.json` so
    entries survive auto-updates. Atomic writes + corrupt-file
    quarantine keep the file from wedging the app.
  - Per-watch cooldown prevents a transient scraper flake from
    spamming duplicate alerts.
  - GUI tab will land in a follow-up 1.20.x release; the CLI is the
    first cut so scheduled polling works on headless setups today.

### Fix

- **Library scan now reads metadata from every common HTML format.**
  The previous scanner only understood ffn-dl's own `<th>Title</th>
  <td>…</td>` kv-table, so ~99% of a library populated by FanFicFare
  / FicLab / raw browser downloads / AO3's native HTML export ended
  up indexed with null title, author, rating, status, fandom, and
  chapter_count — the adapter and source URL were detected but every
  other field was empty, which made `--reorganize` and the library
  GUI nearly useless. Smoke-tested against a real 817-file library:
  the title/author hit-rate went from 3/817 to 809/817 (99.0%),
  fandom from 0/817 to 699/817 (86%), chapter_count from 0/817 to
  768/817 (94%).
  - `_parse_kv_table` now returns lowercase-normalised keys, so
    FicLab's `<th>title</th>` resolves the same as ffn-dl's
    `<th>Title</th>`.
  - `_parse_kv_table` also understands `<dt>Label:</dt><dd>Value</dd>`
    (AO3's native HTML export) and `<tr><td>…</td><td>…</td></tr>`
    (EPUB title-page variant).
  - New `_parse_paragraph_labels` reads `<p>Label: value</p>` and
    `<b>Label:</b> value<br/>` paragraph dumps. Restricted to a
    known label set so chapter-body dialogue tags (`<p>Harry: …</p>`)
    aren't mistaken for metadata.
  - Chapter count is now pulled from the structured metadata when
    available, so `count_chapters()` (which only understands ffn-dl's
    own `<div class="chapter">` markup) no longer overwrites a
    correct number with 0 on third-party files.

## 1.19.2 — 2026-04-19

### Fix

- **Bulk-update commands now pre-flight format dependencies.**
  `--update-all` and `--update-library` previously skipped the
  `check_format_deps` guard that every other download entry point
  calls, so a user missing `ebooklib` or `edge_tts` would have every
  story in a library downloaded and then fail at export time. Both
  handlers now abort up front with a clear "Missing dependency"
  message, matching `_download_one`, `_handle_merge_series`, and
  `_handle_merge_parts`.
- **Surfaced silent failures in the package bootstrap.** The
  `portable.setup_env()` and `neural_env.activate()` calls in
  `ffn_dl/__init__.py` were wrapped in bare `except Exception: pass`,
  so if the portable-root redirect failed, user data would quietly
  land in `~/.ffn-dl` instead of the exe folder with no indication
  anything had gone wrong. Both catches now call `logger.exception`
  so the traceback reaches the log file when either bootstrap step
  fails, without blocking the import.

## 1.19.1 — 2026-04-19

### Change

- **Code-quality sweep.** Internal-only refactor following a codebase
  audit. No user-visible behaviour changes beyond the menu item below.
  - Centralised site / URL detection in a new `ffn_dl.sites` module so
    the CLI, clipboard watcher, GUI, and updater all share one
    registry of supported URL patterns.
  - Split `cli.main()` (previously 800+ lines) into `_build_parser`
    plus focused dispatch helpers (`_handle_update_file`,
    `_collect_urls`, `_expand_author_and_series_urls`, `_run_batch`,
    `_handle_install_attribution`).
  - Split `_handle_search` into `_build_search_spec`, `_collapse_results`,
    `_print_search_results`, `_prompt_search_choice`, and
    `_download_picked_result`.
  - Named all scraper retry / backoff magic numbers
    (`INITIAL_BACKOFF_S`, `MAX_BACKOFF_S`, `AIMD_DECAY_FACTOR`, etc.)
    and added real docstrings to `_fetch` and `_fetch_parallel`.
  - Replaced the worst bare `except Exception` swallows with narrower
    types plus `logger.debug` so failures are debuggable from the log.
  - Added type hints to CLI and scraper public APIs.

### Add

- **Help → Read the Manual.** New GUI menu item (F1) that opens the
  project README in the default browser.

## 1.19.0 — 2026-04-19

### Add

- **Library manager.** Scan a directory full of fanfiction files from
  any downloader (ffn-dl's own exports, FanFicFare, FicHub, bare HTML
  or text with an embedded URL) and index what's there, keep it sorted
  by fandom via a configurable path template, check every tracked
  story for new chapters upstream, and route new downloads into the
  right category folder automatically.
  - `--scan-library DIR` — walk, identify, and record every story
    file. Uses structured metadata when the originating tool left it
    behind; falls back to a URL-in-content regex. Symlinks are
    skipped so self-referential ones can't loop forever.
  - `--reorganize DIR [--apply]` — plan the moves that would bring
    a library into alignment with the path template (default
    `{fandom}/{title} - {author}.{ext}`). Dry-run by default; empty
    source directories get cleaned up after an apply.
  - `--update-library DIR` — index-driven refresh. For each tracked
    story, probe the source for new chapters and download any
    updates in place, preserving the original file's format and
    location. Works across ffn-dl, FanFicFare, and FicHub files.
  - `--review-library DIR` — interactive CLI for promoting
    untrackable files (title + author but no embedded URL). Paste a
    source URL per file and the entry moves into the tracked list.
  - **Auto-sort on download.** When a library path is configured in
    prefs and the user hasn't passed `--output`, new downloads land
    at `<library>/<fandom>/<filename>`. Multi-fandom crossovers and
    files with no fandom tag route to a Misc folder. Explicit
    `--output` always wins.
  - **GUI.** A new `&Library` menu (`Ctrl+L`) opens a hub dialog
    with a dir picker, path template, misc folder, and buttons for
    Scan, Reorganize, Check for Updates, and Review Ambiguous. The
    reorganize preview uses per-row checkboxes; the review dialog
    walks untrackable files one at a time for URL entry. All
    screen-reader-friendly (`[x]`/`[ ] ` label prefixes on
    `wx.CheckListBox` since MSAA state reporting is unreliable).

### Fix

- **Path-template hardening.** `..`/`.` segments are dropped so a
  hostile template or malformed metadata value can't escape the
  library root. Every segment is capped at 200 chars, preserving
  extensions. Windows reserved device names (CON, PRN, AUX, NUL,
  COM1-9, LPT1-9) get an underscore prefix when they appear as a
  segment's base name.
- **FanFicFare metadata reading.** Relationship tags like
  `Harry/Hermione` no longer leak into the fandom list and misroute
  fics to Misc — the `/` discriminator separates them from real
  fandom names.
- **Malformed EPUB visibility.** A file `ebooklib` can't read now
  emits a logger warning instead of being silently indexed with no
  metadata.
- **Prefs without wxPython.** CLI-only installs no longer error at
  `Prefs()` construction; the wx-backed config object is optional
  and the class falls back to returning defaults when unavailable.

## 1.18.1 — 2026-04-18

### Add

- **StoryPickerDialog remembers your sort choice.** The "Sort by"
  dropdown in the author/bookmarks picker now persists across
  launches via a new `story_picker_sort` pref, so picking
  *Last updated (newest first)* once keeps it that way for every
  future picker. (Search-tab "Sort by" dropdowns were already
  persisted as part of per-site search state.)

## 1.18.0 — 2026-04-18

### Add

- **Backend-agnostic post-attribution refinement pass.** Runs after
  every attribution backend (builtin, BookNLP, fastcoref) and after
  cache loads, so rebuilding audio from an existing attribution
  cache picks up the new rules too. Two patterns are handled:
  - **Self-introductions.** `"I'm Ron, by the way, Ron Weasley."`,
    `"I am Hermione Granger."`, `"My name is Alastor Moody."`,
    `"Call me Tom."`, `"…, by the way, Bond, James Bond."` —
    when the current speaker is None, the first attributed speaker
    in the chapter, or carryforward from the previous attributed
    line, and the name inside the quote is a confirmed speaker
    elsewhere in the book (or a full First-Last pair), the segment
    is re-attributed to that name. BookNLP coref can't identify a
    character the first time they name themselves because it only
    links to entities it has already seen; this pass covers that
    gap without touching distinct explicit attributions.
  - **Junk-speaker demotion.** Single-capitalised-word speakers
    that only occur once in the entire book AND match a narrow
    fanfic common-noun blocklist (*Wizard*, *Dwarf*, *Veela*,
    *Cruciatus*, *Expulso*, *Disillusionment*, *Barrier*,
    *Scroll*, *Password*, *Ministry*, *Beauxbatons*, *Unknown*,
    …) are demoted back to narrator. On a real 44-chapter HP fic
    this takes BookNLP big's distinct-speaker count from 237 to
    211 — all drops are spells, species, places, or BookNLP PROP
    sentinels, none are real characters.

## 1.17.0 — 2026-04-18

### Fix

- **Builtin attribution: capitalised common words no longer become
  fake speakers.** Pre-action attribution treated the first proper-
  noun-shaped token in the action beat as the speaker, so words like
  *Halloween*, *Reluctantly*, *Behind*, *With*, *Magicals*, *Blimey*,
  *Merlin*, *Earth*, *Box*, *Trevor!*, *Thank*, *Breathe* — anything
  capitalised at sentence start — could win the speaker assignment.
  parse_segments now pre-scans the chapter for names confirmed via
  explicit speech-verb attribution and filters pre-action candidates
  against that set.
- **Builtin attribution: orphan-tail name no longer hijacks the next
  speaker.** When a previous post-attribution clause was consumed
  (`"…," Sirius breathed`) the leftover tail (`out while gently
  cradling Harry.`) became the only pre-text for the next dialogue,
  and pre-action picked *Harry* — the object being held, not the
  speaker. Pre-action is now skipped when the orphan tail starts with
  a lowercase word (= continuation of the previous sentence). The
  consecutive-quote carryforward also bails out on long orphan tails
  that mention another character (even in possessive form), so
  `"…," yelled loudly as he beat on the door of his cousin
  Andromeda's home. …` no longer keeps Sirius as the speaker for
  Andromeda's reply.
- **Builtin attribution: action verbs after dialogue now attribute
  when the name is confirmed elsewhere.** Lines like `"…," Sirius
  ran his hands over his face.` and `"…," Hermione motioned to the
  timid-looking boy.` were dropped because `ran`/`motioned` aren't
  speech verbs. A soft post-attribution path now accepts any verb in
  `Name verbed` form when *Name* is a confirmed speaker elsewhere
  in the chapter.
- **Builtin attribution: stray unbalanced quote no longer desyncs
  the rest of the chapter.** A single typo like `…to leave."` with
  no matching opener caused every subsequent dialogue/narration pair
  to invert for the rest of the chapter. parse_segments now runs a
  quote-balancing pre-pass that classifies each quote as opener or
  closer from its neighbors and drops orphans before pairing.
- **BookNLP / fastcoref fallback no longer poisons the attribution
  cache.** When the neural backend was uninstalled or raised mid-run
  the dispatcher silently returned the unrefined builtin segments,
  and the audiobook pipeline saved those under the requested
  backend's cache key — so the next render saw a "cache hit" and
  skipped the real refinement entirely. The pipeline now consults
  `attribution.has_failed(backend, size)` after each refine call and
  only persists when the backend actually ran. Existing polluted
  cache entries can be cleared by deleting
  `cache/attribution/v1/<backend>/<size>/`.

### Lists expanded

- `_SENTENCE_STARTERS` now includes common holiday names, sentence-
  start prepositions / connectives (*Behind*, *Beside*, *Without*,
  *Despite*, *Throughout*, …), fanfic-narration interjections
  (*Blimey*, *Merlin*, *Magic*, *Box*, …), and the contracted
  pronouns (*I'll*, *You're*, *We've*, …) that the proper-noun
  regex would otherwise pick up at line start.
- `_SPEECH_VERBS` adds `advised`, `counseled`, `encouraged`,
  `lectured`, `admonished`, `motioned` so the strict post-
  attribution path catches more standard tags before falling back
  to the soft confirmed-speaker check.

## 1.16.3 — 2026-04-18

### Fix

- **Chapter-audio cache write no longer crashes ffmpeg with "Invalid
  argument".** The 1.16.0 atomic-write scheme named the in-flight
  file `<hash>.mp3.tmp`, and ffmpeg picked its muxer from the final
  extension — `.tmp` is unknown, so every chapter audio render
  failed at the muxer-init step. The temp file is now
  `<hash>.tmp.mp3`, which still gives an atomic `os.replace` swap
  but keeps `.mp3` as the last extension so ffmpeg infers the
  format correctly.

## 1.16.2 — 2026-04-18

### Fix

- **Audiobook chapter assembly no longer fails on Windows temp paths.**
  The ffmpeg concat demuxer interprets escape sequences inside
  single-quoted path values, so a Windows temp path like
  `C:\Users\...\Temp\ffn-tts-xxxx\seg_000001.mp3` had its `\t` /
  `\n` / etc. silently reinterpreted and the segment files couldn't
  be found. Concat list entries now normalise to forward slashes
  and escape embedded quotes. The related warning now logs the
  tail of ffmpeg's stderr instead of the banner, so future concat
  regressions are self-diagnosing.

## 1.16.1 — 2026-04-18

### Fix

- **Windows release build no longer fails on a flaky ffmpeg mirror.**
  GitHub's "releases/download/latest" redirect occasionally serves a
  ~92-byte stub instead of the real archive, and the build step
  trusted whatever arrived. The v1.16.0 tag fell into exactly that
  hole and never produced an installer. The build now size-checks
  the download and retries up to five times before giving up, so
  transient hiccups don't swallow a release.

## 1.16.0 — 2026-04-18

### Add

- **Persistent chapter-audio cache.** Per-chapter TTS output now lives
  under `<portable_root>/cache/chapter_audio/`, content-addressed on
  (segments + voice assignments + narrator + rate). A failed M4B mux,
  a cover-download retry, or a re-render with a different cover no
  longer re-synthesises thousands of segments — only new or edited
  chapters are spoken again. Cache hit/miss counts are logged.
- **Spoken chapter headings now survive failed runs.** Headings are
  synthesised separately from the body and excluded from the cache
  key, so a one-off heading-TTS failure on an earlier run can no
  longer poison subsequent runs with a "Chapter N. Title"-less body.
  (This also addresses the user-visible "chapter names aren't being
  announced" regression after the mux fixes in 1.15.1 / 1.15.2.)

### Improve

- **Dialogue attribution handles adverb interposition.** Patterns like
  `"…," Harry finally said`, `"…," said Harry quietly`, and
  `Harry quietly said, "…"` now resolve to the named speaker instead
  of falling through to narrator voice. Adverbs are matched
  lowercase-only so proper nouns ending in `-ly` (Sally, Riley, Holly)
  aren't swallowed.
- **Pre-action attribution handles multi-name action beats.** When
  the narration before a quote mentions more than one character (e.g.
  `Harry grinned at Ron. "Let's go."`), the subject of the *last*
  sentence is used as the speaker instead of bailing to unattributed.

## 1.15.2 — 2026-04-18

### Fix

- **M4B mux no longer fails on odd-dimension cover art.** The ipod
  muxer was defaulting to libx264 for the cover stream, which rejects
  any image whose width or height is not divisible by 2 (common for
  small webp thumbnails like 75x100). Force `-c:v mjpeg` so the cover
  is stored as JPEG attached-picture instead of being re-encoded to
  h264.

## 1.15.1 — 2026-04-18

### Fix

- **M4B mux no longer fails when a cover image is present.** The
  `-map_metadata` flag was emitted before the cover `-i`, which ffmpeg
  rejects as an input option applied to an output file, aborting the
  whole audiobook build right after synthesis. All `-i` inputs now
  precede any output options.

## 1.15.0 — 2026-04-18

### Fix

- **Spoken chapter headings no longer mislabel structural chapters.**
  A chapter titled "Prologue", "Epilogue", "Interlude", "A/N", etc.
  (optionally with a subtitle, e.g. "Prologue: Before the Fall") is
  now read verbatim instead of being prefixed with "Chapter N." —
  "Chapter 1. Prologue" was wrong for every book that has a prologue.

## 1.14.0 — 2026-04-18

### Add

- **Spoken chapter titles.** Each chapter in the generated M4B now
  opens with a narrator-voiced "Chapter N. Title" heading followed by
  a short beat, so listeners hear where they are instead of only
  seeing the chapter marker. Titles that already start with "Chapter"
  are read verbatim; pure-number titles collapse to "Chapter N".
- **Audiobook attribution intro.** A one-line "Title, by Author.
  Downloaded from <site>." preamble is synthesised in the narrator
  voice and prepended to the M4B with its own "Introduction"
  chapter marker. Site names are mapped to TTS-friendly forms
  (Archive of Our Own, Royal Road, fanfiction dot net, etc.).

## 1.13.1 — 2026-04-18

### Fix

- **BookNLP attribution now logs progress markers around model
  construction and ``process()``.** The constructor's tail (loading
  ~1.2 GB of ``.model`` weights into PyTorch) and the inference pass
  itself were previously invisible in the file log, since BookNLP
  uses ``print()`` + ``tqdm`` and the GUI Windows build has no
  attached console. A run that took 5–15 min on Windows CPU looked
  identical to a real hang. We now emit ``BookNLP: constructing
  model``, ``model construction complete``, ``processing N chars``,
  and ``process() returned`` so the log shows where time is being
  spent and a true hang can be distinguished from slow inference.

## 1.13.0 — 2026-04-18

### Change

- **GUI uses a menu bar instead of tabs.** The main window is now just
  the Download surface (URL, format, save-to folder, audio options,
  status log). Each site's search lives in its own non-modal window,
  summoned from the **Search** menu or via Ctrl+1 (FFN), Ctrl+2 (AO3),
  Ctrl+3 (Royal Road), Ctrl+4 (Literotica), Ctrl+5 (Wattpad). Keep
  several search windows open at once — arrow through results in one
  while a download runs from another.
- **New menus:** File (Exit), Search (per-site), View (Log Level
  submenu, Save log to file toggle, Open log folder), Help
  (Check for Updates..., About ffn-dl). The log-level dropdown,
  save-to-file checkbox, and open-log-folder button moved out of the
  status row into the View menu.
- **Help → Check for Updates...** lets you trigger the update check
  on demand; unlike the silent launch check, it tells you when
  there's nothing new.

## 1.12.12 — 2026-04-18

### Fix

- **BookNLP model downloads no longer hang on a truncated file.**
  Upstream BookNLP fetches its model weights via
  ``urllib.request.urlretrieve`` with no timeout, no resume, no size
  verification, and no atomic rename — so a mid-download
  interruption leaves a short file at the target path that its
  ``is_file()`` guard then accepts as "complete", causing torch.load
  to fail (or, on a stalled socket, the process hangs indefinitely
  with no progress). We now pre-populate
  ``~/booknlp_models/`` ourselves with a size-verified, resumable
  downloader (HTTP ``Range`` requests into ``<file>.part``, atomic
  rename on a Content-Length match, 60s socket timeout, 3 retries).
  BookNLP's guard then sees complete files and skips its broken
  downloader entirely. Logs show per-file progress every ~50 MB.

## 1.12.11 — 2026-04-18

### Change

- **FFN downloads now use a steady 6s/chapter delay instead of
  bursting 20 chapters then pausing ~60s.** The old chunk-pause
  pattern matched what Cloudflare's bot-detection actually flags —
  fast bursts followed by long silences. FanFicFare's proven default
  (`slow_down_sleep_time: 6` in its defaults.ini for
  www.fanfiction.net, applied to every request) is what we now match:
  a uniform per-chapter pace. Downloads take roughly the same wall
  time but run continuously, and AIMD still doubles the delay up to
  60s if a 429/503 slips through. `--chunk-size N` still works for
  users who want the old behavior.

## 1.12.10 — 2026-04-18

### Fix

- **BookNLP install no longer logs a false "model could not be
  downloaded" warning.** On a first-ever neural backend install, the
  spaCy `en_core_web_sm` download into `DEPS_DIR` succeeded but
  `_ensure_spacy_model`'s post-download `find_spec` check returned
  `None`, so the install flow warned "BookNLP will fall back to
  builtin at run time" despite the model being present on disk. Root
  cause: `neural_env.activate()` runs once at package import and
  no-ops when `DEPS_DIR` doesn't exist yet. The first install creates
  `DEPS_DIR` *after* that no-op, so the main process's `sys.path`
  never picked it up. `install()` now re-activates after
  `pip_install` succeeds, and `_ensure_spacy_model` re-activates
  after a frozen-path download for good measure.

## 1.12.9 — 2026-04-18

### Fix

- **Auto-updater no longer loops on every launch.** The v1.12.3–v1.12.8
  releases shipped with ``ffn_dl/__init__.py`` still pinned to
  ``1.12.7``, so the installed build reported itself as 1.12.7 even
  after a successful update. The updater then saw the newer tag on
  GitHub, re-downloaded, re-extracted, relaunched, and immediately
  offered the same update again. Bumping ``__version__`` in lockstep
  with ``pyproject.toml`` fixes the compare.

## 1.12.8 — 2026-04-18

### Fix

- **BookNLP attribution no longer dies on smart-quoted fanfic.** Several
  BookNLP modules — most visibly ``english_booknlp.process()`` — open
  text files with bare ``open(filename)``. On Windows that defaults to
  cp1252 and chokes on UTF-8 right-double-quotes (``E2 80 9D``) with
  ``'charmap' codec can't decode byte 0x9d``.
  ``_patch_booknlp_text_encoding()`` shims ``open`` in every affected
  module to default to ``encoding="utf-8"`` for text reads.
- **Windows-path shim now runs on every platform** instead of only when
  ``sys.platform == "win32"``. ``os.path.basename`` on POSIX Python
  doesn't recognise ``\\`` as a separator, so the previous guard made
  the shim a silent no-op on any non-Windows host that received a
  Windows-style model path. Replaced ``_osp.basename`` with an
  OS-agnostic ``rsplit`` on both separators.

## 1.12.7 — 2026-04-18

### Change

- **HuggingFace downloads now live under the visible ``cache/`` folder**
  instead of the hidden ``.cache/huggingface/`` sibling that the
  ``HOME`` redirect used to create. ``portable.setup_env()`` sets
  ``HF_HOME=<root>/cache/huggingface`` and moves any pre-existing
  download on first run, so the ~300 MB BERT weights aren't
  re-fetched. Nothing changes for the user except that the portable
  folder is less confusing to browse.

## 1.12.6 — 2026-04-18

### Fix

- **BookNLP attribution now actually loads instead of silently falling
  back to the builtin.** BookNLP's three taggers (entity, coref,
  quote) were saved against an older ``transformers`` where
  ``BertEmbeddings`` registered ``position_ids`` as a buffer.
  Transformers 4.31+ removed that buffer, so
  ``model.load_state_dict(torch.load(...))`` hit
  ``Unexpected key(s) in state_dict: "bert.embeddings.position_ids"``
  and our dispatcher logged a backend failure then reverted to the
  builtin parser — exactly the bad-voicing case BookNLP is supposed
  to fix. We now install a per-module ``torch`` shim that strips any
  ``*.embeddings.position_ids`` keys from the dict returned by
  ``torch.load`` before ``load_state_dict`` sees it; the global
  ``torch.load`` is untouched, so nothing else is affected.

## 1.12.5 — 2026-04-18

### Fix

- **BookNLP now actually loads on Windows.** Three of BookNLP's tagger
  classes (entity, coref, quote) derive the HuggingFace base-model
  name from the on-disk model file via
  ``model_file.split("/")[-1]`` — on POSIX that strips the directory,
  on Windows paths use ``\`` so it returns the whole absolute path
  unchanged. ``transformers.from_pretrained`` then feeds e.g.
  ``C:\\ffdl\\booknlp_models\\entities_google/bert_uncased_...``
  straight into HuggingFace Hub's repo-id validator, which rejects it
  because repo ids can't contain ``:`` or ``\``. We install a small
  shim on each module's ``re`` binding that calls ``os.path.basename``
  before the ``google_bert``-replacing ``re.sub`` runs. Upstream
  BookNLP bug; the workaround is localized to the three taggers and
  leaves all other regex calls untouched.

## 1.12.4 — 2026-04-18

### Fix

- **Embedded Python subprocesses can now actually import the packages
  we pip-installed into `neural/deps/`.** The `--target` pip flag puts
  files in the right place, and `neural_env.run_python` set
  `PYTHONPATH=<DEPS_DIR>` to make them importable — but the embeddable
  Python ships with a `._pth` file, and per the documented embed
  contract, `._pth` disables `PYTHONPATH` entirely. So every call to
  `python -m spacy …` through the embedded Python died with
  `No module named spacy`, which the v1.12.3 logger-routing change
  finally surfaced. The fix writes the absolute `DEPS_DIR` path into
  the `._pth` file next to the interpreter (inserted before
  `import site` so additions are visible when site.py runs). The edit
  is idempotent and re-applied on every `ensure_embed_python` call, so
  installs bootstrapped against older versions self-heal on the next
  render. Together with the `--target` fix from v1.12.3, BookNLP's
  one-shot spaCy model download now actually lands somewhere the main
  .exe can import from.

## 1.12.3 — 2026-04-18

### Fix

- **BookNLP attribution no longer silently falls back to builtin on
  every render.** When the frozen app auto-downloaded the missing
  `en_core_web_sm` spaCy model, spaCy's `download` subcommand shells
  out to `pip install <wheel>` with no `--target`, so the model landed
  in the embeddable Python's own `Lib/site-packages` — which isn't on
  the main .exe's `sys.path`. Every runtime check kept failing the
  availability test and BookNLP degraded to the builtin parser. The
  download now forwards `--target <neural/deps>` so the model installs
  where `site.addsitedir` actually picks it up. Subprocess output from
  the download also routes through the logger when no UI callback is
  supplied, so a future failure is visible in `logs/ffn-dl.log`
  instead of vanishing. Reinstalling BookNLP from the GUI isn't
  required — the next audiobook render self-heals.

## 1.12.2 — 2026-04-18

### Fix

- **Auto-update no longer leaves a ghost `%LOCALAPPDATA%\ffn-dl\`
  folder next to the real portable install.** Portable-root resolution
  used a probe file (`tempfile.NamedTemporaryFile` inside the exe dir)
  to decide whether to fall back to AppData. Right after an update,
  the freshly-extracted `ffn-dl.exe` can be briefly non-writable
  (Defender scan, OneDrive indexing, residual handles from
  ZipExtractor), the probe failed, and the fallback path silently
  created empty `cache/` + `neural/` subdirs under `%LOCALAPPDATA%`
  while the real install kept working out of the exe dir. Root
  resolution now checks the exe path against the known
  system-protected roots (`%ProgramFiles%`, `%ProgramFiles(x86)%`,
  `%ProgramW6432%`, `%SystemRoot%`, WindowsApps) and only falls back
  when the install actually lives inside one of them. Ordinary
  locations (Downloads, Desktop, Tools folders) always use the exe
  dir. Users who already have the ghost folder can delete it safely —
  nothing writes to it anymore.

## 1.12.1 — 2026-04-18

### Fix

- **BookNLP attribution now works out of the box.** `pip install
  booknlp` doesn't pull spaCy's `en_core_web_sm`, so first use failed
  with `[E050] Can't find model 'en_core_web_sm'` and the dispatcher
  quietly fell back to the builtin parser — logging the same warning
  once per chapter (44× for a 44-chapter book). The install flow now
  runs `spacy download en_core_web_sm` after installing BookNLP, and
  the runtime path self-heals by attempting the download on first use
  for installs that predate this change.
- **BookNLP model loaded once per render, not once per chapter.** The
  ~150 MB (small) / ~1 GB (big) weights used to reload on every
  chapter; they're now cached on the module for the lifetime of the
  process.
- **Attribution-backend failures no longer spam warnings.** After the
  first fall-back warning for a given backend/size, subsequent
  chapters in the same render stay silent instead of re-emitting the
  same line.

## 1.12.0 — 2026-04-18

### Change

- **Auto-updater rewritten around a bundled `ZipExtractor.exe` helper
  (the same pattern Libation uses, from ravibpatel/AutoUpdater.NET,
  MIT).** Replaces the detached batch-script + `tasklist` poll +
  `robocopy` approach that silently failed in several ways across
  1.10.x and 1.11.x. The new flow copies the helper to `%TEMP%` to
  decouple it from the install, spawns it via Win32 `ShellExecuteW`
  with the `runas` verb only when the install dir isn't
  user-writable (so no UAC prompt in the common case), and lets the
  helper block on our PID via `Process.WaitForExit` before it
  touches any file. The helper uses the Windows Restart Manager API
  to diagnose locked files and writes a `ZipExtractor.log` next to
  itself, so future update failures are actually diagnosable.
- The portable release zip now ships `ZipExtractor.exe` next to
  `ffn-dl.exe`. The Windows workflow builds it from AutoUpdater.NET
  v1.9.2 on each release.

### Add

- **GUI: log-level selector and "Save log to file" checkbox** in the
  Status row. Levels are DEBUG / INFO / WARNING / ERROR; file logs
  go to `logs/ffn-dl.log` inside the portable root (rotating at
  1 MB × 3 backups). An "Open log folder" button opens the folder
  in the platform file browser. Python's root logger is now bridged
  into the in-app status pane so scraper, updater, and TTS log
  records appear alongside the hand-written status messages.
- `cleanup_old_exe()` also sweeps `%TEMP%/ffn-dl-update-*` workdirs
  older than 24h that the old batch updater left behind.

## 1.11.3 — 2026-04-17

### Fix

- **BookNLP attribution now actually runs in the frozen Windows build.**
  PyInstaller's static analysis only bundles stdlib modules it can
  detect as imported from ffn-dl's own code, so modules like `timeit`
  that BookNLP's transitive deps (torch/transformers) import at
  runtime were silently missing from the frozen `ffn-dl.exe`. BookNLP
  would blow up on first use with `No module named 'timeit'`,
  `refine_speakers` would swallow the exception and fall back to the
  builtin regex attribution, and users would see their audiobook
  render fine but `booknlp_models/` stay empty forever because
  BookNLP never actually instantiated. `neural_env.activate()` now
  appends the embeddable Python's `python<MM>.zip` (full stdlib) to
  `sys.path` so any such gap falls back to the embedded stdlib. Fix
  is self-contained — no rebuild of the neural backend install is
  needed; the embedded Python is already sitting in `neural/py/`.

## 1.11.2 — 2026-04-17

### Improve

- **`XXX` / `XXXX` / `X X X` now count as scene-break dividers.**
  Pure-uppercase `X` runs of 3+ characters are overwhelmingly used
  as scene breaks in fanfic but were previously excluded from the
  detector along with `OOO` and lowercase `ooo` / `xxx` — the
  collective exclusion was too broad. `OOO` and the lowercase
  variants stay excluded (ambiguous with rating labels and prose
  affection/laugh markers); uppercase `X` runs get through. Applies
  to both the HTML/EPUB `--hr-as-stars` path and the TTS scene-break
  detector, so `<p>XXX</p>` now renders as `* * *` (or a silence
  beat in audio).

## 1.11.1 — 2026-04-17

### Improve

- **`--strip-notes` now catches divider-bracketed author notes on FFN.**
  The previous heuristic only matched paragraphs that started with an
  explicit ``A/N`` / ``Author's Note`` label, which missed the common
  FFN pattern where notes are wholly bolded paragraphs the author
  fences off with their own text dividers (``-x-x-x-x-...``) and a
  redundant chapter-title banner (``Chapter 1 - Title``). Added two
  structural passes, each gated by multiple signals to keep the
  false-positive rate low:

  - **Top pass**: drops the pre-divider block only when a text /
    ``<hr>`` divider is immediately followed by a chapter-title
    banner AND the pre-divider content is either fully bold or
    contains a narrow note keyword (``patreon``, ``thanks for
    reading``, ``leave a review``, etc.). A fic that opens with a
    flashback and a scene break (no banner after it) is left alone.
  - **Bottom pass**: drops the final divider plus everything after
    it only when that trailing block contains a note keyword. An
    ``-End Chapter-`` style banner immediately before the divider is
    pulled into the drop so the visible chapter doesn't end on it.

- **`--hr-as-stars` now also visualises text-based dividers**
  (``-x-x-x-x-...``, ``***``, ``===``, ``~~~``, etc.), not just
  ``<hr>`` tags. Long symbol-only lines (authors often stretch them
  to 60-80 chars) are recognised regardless of length; ornamental-
  letter lines (``oOo`` / ``xXx``) stay capped at 40 chars and need
  a mixed-case or zero-digit pattern to avoid tripping on short
  words. The TTS scene-break detector got the same length-cap
  relaxation, so audiobooks render the same dividers as silence.

## 1.11.0 — 2026-04-17

### Add

- **Wattpad support.** New site scraper, CLI dispatcher registration,
  clipboard-watch URL pattern, and a Search Wattpad tab in the GUI
  alongside the existing FFN/AO3/RR/Literotica tabs. Metadata is
  lifted from the server-rendered story page by bracket-matching the
  embedded JSON blob (Wattpad's Next.js class names rotate between
  builds), and chapter bodies come from `apiv2/?m=storytext`, the
  same endpoint the mobile app uses. Accepts story URLs
  (`/story/<id>`), part URLs (`/<part_id>`), and bare numeric IDs;
  part URLs are auto-resolved to their owning story via
  `api/v3/story_parts/<id>`.

  Handles Wattpad's Paid Stories program cleanly: paywalled chapters
  return a bilingual "This story is part of the Paid Stories
  program" stub, which the scraper detects, preserves the chapter
  slot in the output with a short placeholder, and skips caching so
  a later unlock (or an author-opened preview) refetches the real
  text. If every requested chapter is paywalled, raises a
  `WattpadPaidStoryError` with guidance to use `--chapters` for the
  free preview parts.

  Author pages (`/user/<name>`) enumerate published stories via the
  mobile API. Search uses `api.wattpad.com/v4/stories` with
  client-side filters for mature/completed (the v4 search endpoint
  has no server-side filter params).

## 1.10.5 — 2026-04-17

### Fix

- **Auto-updater still left users on the old version after 1.10.2.**
  The batch helper waited on the parent PID with `tasklist` (the
  1.10.2 fix) but used `timeout /t 1 /nobreak` between polls. The
  batch is spawned DETACHED, so its cmd.exe has no console, and
  `timeout` needs a console input handle even with /nobreak — it
  fails immediately with "ERROR: Input redirection is not supported,
  exiting the process immediately." The wait loop spun through all
  120 iterations in a few seconds while ffn-dl.exe was still alive,
  hit the `:giveup` branch, and exited without copying the new files
  or relaunching. Swapped `timeout` for `ping -n 2 127.0.0.1 >nul`,
  which doesn't depend on a console and is the canonical detached-
  batch sleep.

## 1.10.4 — 2026-04-17

### Change

- **Audiobook text cleanup is now opt-in, gated on the same flags that
  control the visual output.** 1.10.3 unconditionally stripped A/Ns
  and converted every scene divider to silence in audiobook mode on
  the theory that "nobody wants to hear 'asterisk asterisk asterisk'"
  — but a listener *could* legitimately want the A/N in the narration
  or the literal "star star star" reading. The behaviour now follows
  `--strip-notes` / `--hr-as-stars` (and the matching GUI checkboxes)
  for every output format. With both flags off, the audiobook falls
  back to the pre-1.10.3 behaviour (A/Ns read aloud, `<hr/>` → "* * *"
  via edge-tts). The GUI checkbox label and CLI help text are updated
  to spell out what each flag does in audio mode, and the
  "Mark scene breaks clearly" checkbox now means "asterisks in text
  output, a 1.5-second silence pause in audiobook output".

## 1.10.3 — 2026-04-17

### Fix

- **Audiobook mode was reading author's notes and scene dividers
  aloud.** The `generate_audiobook` path called `html_to_text` on
  chapter HTML with no preprocessing — so any `<p>A/N: ...</p>` note
  was synthesised as narration, and every `<hr/>` turned into the
  literal string `* * *` which edge-tts reads as "asterisk asterisk
  asterisk". The `--strip-notes` and `--hr-as-stars` CLI flags were
  never threaded through to the audio exporter; they only affected
  EPUB/HTML/TXT output. The audiobook pipeline now always runs
  `strip_note_paragraphs` on each chapter (A/Ns are universally wrong
  for a listening experience) and replaces every divider — real
  `<hr/>` tags *and* text-based dividers like `---`, `===`, `* * *`,
  `~~~`, `###`, `oOo`, `xXx`, `o0o`, em-dash runs, and similar — with
  a 1.5-second silence clip inserted at the right spot in the ffmpeg
  concat stream. Detection is permissive enough to catch the endless
  variations fanfic authors invent ("ooOoo", "OoOoO", "•·•·•",
  "*~*~*", "— — —") while still rejecting real short prose
  ("Chapter 1", "Oh.", "OK", ellipses).

## 1.10.2 — 2026-04-17

### Fix

- **Auto-updater silently failed to replace `ffn-dl.exe` and `_internal`
  DLLs.** The updater batch tried to detect whether the parent process
  had released its file locks by renaming `ffn-dl.exe` to a scratch
  name and back — but a running Windows PE can be renamed freely
  (rename touches the directory entry, not the mapped image section),
  so the wait loop exited immediately while the exe was still locked.
  robocopy then hit ERROR 32 on `ffn-dl.exe` and `libcrypto-3.dll`,
  exhausted its 4-second retry budget (`/R:2 /W:1`), and gave up —
  leaving the user on the old version with no error surfaced in the
  GUI. The batch now polls `tasklist` for the parent PID (passed in
  from the spawning process) and waits up to 120 seconds for it to
  exit, with robocopy's per-file retry bumped to `/R:30` as a second
  line of defence against handle-cleanup races.

## 1.10.1 — 2026-04-17

### Fix

- **Literotica downloads were producing empty EPUBs.** Literotica's
  current layout wraps the main story body in a div whose class name
  starts with `_introduction__text_` — historically the class of a
  short author blurb above the body. The chrome-stripping pass in
  `extract_body` was decomposing every element whose class contained
  `_introduction`, which gutted the chapter text and left the reader
  with a "Report" button and nothing else. `_introduction` is now
  absent from the strip list, and the summary is pulled from
  `<meta name="description">` (where the real blurb lives now) instead
  of the repurposed intro div.
- **Audiobook (`-f audio`) failed when the output directory was
  relative.** `build_m4b` wrote bare chapter filenames into its concat
  list file, then invoked ffmpeg with the list sitting in its own
  tempdir. ffmpeg resolves concat `file` entries relative to the list
  file's directory, not process CWD, so `ch_0001.mp3` was looked up
  inside `/tmp/ffn-m4b-xxxx/` and missed every time. This hit every
  default invocation: `ffn-dl -f audio <url>` with no `-o` gave an
  output dir of `Path(".")` and failed unconditionally. Chapter paths
  are now resolved to absolute before going into the concat list.
- **Corrupt cache files no longer crash the downloader.** A partial
  write to `meta.json` or a chapter cache entry used to surface as a
  `ValueError` from `json.loads` mid-download and leave the user to
  manually clear `~/.cache/ffn-dl/`. Both cache loaders now tolerate
  `ValueError` / `UnicodeDecodeError` / `OSError`, log a warning,
  unlink the bad file, and return `None` so the scraper refetches it
  cleanly.
- **Missing EPUB/audio extras no longer waste a full download.** A
  user without `ebooklib` installed running `ffn-dl -f epub` (the
  default) used to fetch every chapter before surfacing the install
  hint. The same held for `-f audio` without `edge-tts`. Both formats
  now pre-flight their optional dependency at the top of the download
  handler, so the error arrives in under a second.
- **Royal Road and other sites without native word counts now show a
  real number in the console summary.** Exporters already fell back to
  counting words from the rendered chapter text when the source site
  didn't expose one, but the CLI's summary line was displaying `Words:
  ?`. The summary now uses the same fallback path so what prints
  matches what lands in the exported file.

## 1.10.0 — 2026-04-18

### Breaking

- **Windows release is now a portable zip, not a single .exe**. Unzip
  `ffn-dl-portable.zip` anywhere and double-click `ffn-dl.exe` inside.
  Everything the app writes — GUI preferences, chapter cache, embedded
  Python for neural backends, installed torch / fastcoref / BookNLP,
  BookNLP model weights — now lives inside that folder. Uninstall is
  "delete the folder"; backup is "zip the folder"; move to another
  machine is "copy the folder." Nothing goes to the registry, AppData,
  or the user's home directory anymore (unless the user unzipped into
  a read-only location like `C:\Program Files`, in which case data
  falls back to `%LOCALAPPDATA%\ffn-dl\`).

### Changed

- **GUI preferences moved from the Windows registry to `settings.ini`**
  alongside `ffn-dl.exe`. Pip-installed ffn-dl is unchanged (still
  uses `wx.Config`'s platform default, including registry on Windows).
  Existing .exe users' registry prefs are NOT migrated — re-set your
  filename template, output directory, and audiobook preferences on
  first launch.
- **Chapter cache moved** from `~/.cache/ffn-dl` to `<exe>/cache/` for
  frozen builds. Pip installs still use the home-dir location.
- **Neural backend install dir moved** from `%LOCALAPPDATA%\ffn-dl\neural`
  (1.9.2) to `<exe>/neural/`. Users who installed fastcoref or BookNLP
  on 1.9.2 will need to reinstall on 1.10.0 via the GUI Install button.
- **BookNLP models** now land in `<exe>/booknlp_models/` instead of
  `~/booknlp_models/`. Achieved by redirecting `HOME`/`USERPROFILE` to
  the portable root at app startup so BookNLP's hardcoded `~/booknlp_models`
  resolves inside the folder.
- **Auto-updater rewritten for the zip format**. Downloads
  `ffn-dl-portable.zip`, extracts to a temp folder, writes a batch
  script that waits for ffn-dl.exe to release its locks, robocopies
  the new files into place (preserving `settings.ini`, `cache/`,
  `neural/`, and `booknlp_models/`), and relaunches. 1.9.2 clients
  will see "new version available" but their old self-updater can't
  apply a zip — download 1.10.0 manually once.

## 1.9.2 — 2026-04-18

### Feature

- **Neural attribution backends install from the standalone .exe**.
  The previous release disabled the Install button when running as
  the frozen Windows build because `sys.executable -m pip` points
  at the .exe bootloader and fails. This release adopts the pattern
  ComfyUI / A1111 / InvokeAI use: on first Install, ffn-dl downloads
  a Python 3.12 embeddable distribution (~10 MB) to
  `%LOCALAPPDATA%\ffn-dl\neural\py\`, bootstraps pip into it, and
  then runs `pip install --target=<neural\deps>` with that
  interpreter. On app startup `ffn_dl/__init__.py` calls
  `site.addsitedir()` on that deps directory so torch's `.pth`
  registration works and `import fastcoref` / `import booknlp`
  succeed from the frozen exe. Torch is pulled from PyPI's
  `whl/cpu` index so users don't accidentally download the 2.5 GB
  CUDA build. After a successful install a message dialog asks the
  user to restart ffn-dl so the new modules are loaded before the
  first audiobook render.

## 1.9.1 — 2026-04-18

### Fix

- **Install button no longer crashes the standalone .exe build**. In
  a PyInstaller-frozen exe `sys.executable` points at ffn-dl.exe
  itself (not at a Python interpreter), so `sys.executable -m pip
  install booknlp` would route the pip flags into ffn-dl's own
  argparse and fail with "unrecognized arguments: -m --upgrade
  booknlp". The .exe's bundled Python is also isolated and read-only,
  so neural backends can't be imported from it even if the install
  somehow succeeded. The GUI now detects the frozen state,
  disables the Install button, and displays "(not available in .exe
  build)" next to the backend choice. Selecting a neural backend
  logs a clear explanation pointing at the pip install path
  (`pip install ffn-dl[gui,audio]` + `pip install fastcoref` /
  `booknlp`). CLI `--install-attribution` similarly surfaces the
  explanation instead of attempting the doomed subprocess.
  Built-in attribution, speech rate, inter-speaker pauses, and the
  pronunciation override map all still work in the .exe as before.

## 1.9.0 — 2026-04-17

### Audiobook — major overhaul

- **Character names are no longer stripped from audiobook narration**.
  Previously the TTS pipeline consumed "Harry said" after a quote so
  only Harry's voice would read the line. That meant each character
  had a unique voice but no way for a listener to tell who was
  speaking. The narrator now reads attribution text aloud
  ("Harry said") while the character voice handles the quoted line —
  exactly how a regular audiobook sounds.
- **Much better speaker attribution**, driven by a stress-test pass
  that found 11 distinct categories of bugs:
  - Titled camelcase surnames ("Professor McGonagall") are detected
    as a single speaker instead of being split or lost entirely.
  - Question words ("Where", "Why", "Who", "Which", "Whom") no
    longer leak into the speaker list.
  - Pronoun resolution is gender-aware — "he muttered" after
    "Hermione called" now resolves to the nearest male character
    rather than picking the most recent name regardless of gender.
  - Pre-dialogue action attribution ("Ron looked up. 'Trouble?'")
    is now recognized as Ron speaking.
  - "paused", "hesitated", "stopped" are treated as dialogue-
    adjacent verbs so interrupted speech stays attributed.
  - Back-and-forth unattributed dialogue alternates between the
    two most recent speakers instead of sticking to one voice.
  - Unattributed dialogue is read with quote marks preserved so
    the narrator voice renders it with dialogue intonation rather
    than sounding like exposition.
  - "Mr. Dumbledore" and "Mr Dumbledore" merge into a single
    speaker instead of getting two different voices.
  - Carry-forward extended to longer narration gaps when no other
    named character breaks in.
- **Speech rate control**. New spinbox in the GUI (shown only for
  audio format) and `--speech-rate PCT` flag for the CLI. Integer
  percent delta applied to every synthesis call; combines additively
  with emotion-driven rate shifts so a shout stays a shout at +30%.
- **Inter-speaker pauses**. A 400 ms silence clip is inserted at
  every voice change so multi-character scenes stop sounding like
  a relay handoff.
- **Per-story pronunciation overrides**. An editable JSON file
  `.ffn-pronunciations-<id>.json` in the audiobook output folder
  lets you respell names and invented words that edge-tts mangles.
  First run writes a skeleton file with instructions.
- **Optional neural attribution backends**. A new module ships
  with registry-driven support for alternative attribution models:
  - **fastcoref** (~90 MB, via `pip install fastcoref`) remaps
    pronoun-attributed lines to the correct named character using
    neural coreference.
  - **BookNLP** (~150 MB small / ~1 GB big, via `pip install
    booknlp`) replaces attribution with Bamman et al.'s full
    quote + coref pipeline — most accurate on long works.
  - Selected in the GUI (dropdown + background pip install) or
    via `--attribution {builtin,fastcoref,booknlp}`. Install with
    `ffn-dl --install-attribution BACKEND`.
  - Missing or failing backends silently fall back to the built-in
    parser — audiobook renders never crash on a missing dep.
- **Model size selector** for backends that offer size variants.
  BookNLP exposes Small and Big; the GUI shows a secondary
  dropdown next to the backend choice when relevant, hidden
  otherwise.

## 1.8.5 — 2026-04-17

### Fix

- **Royal Road "Words" column now shows an estimated word count
  instead of raw pages**. RR search cards don't expose a word count
  at all — only a page count — so the previous code showed
  "2,534p" in the Words column, which was read as if it were a
  tiny 4-digit word count. Converted at RR's house ratio of 275
  words per page and displayed with a leading "~" to mark it as
  an estimate (e.g. "~696,850"). The fiction page itself has the
  authoritative number and is picked up at download time.

## 1.8.4 — 2026-04-17

### Diagnostics

- **Version shown in window title**. Previously the running version
  was only visible from the "Update available" dialog — if you wanted
  to know whether an auto-update had actually taken, you had no way
  to tell at a glance. Title bar now reads "ffn-dl 1.8.4 - Fanfiction
  Downloader".
- **Search errors now pop up as a message box**, not just a line in
  the status log at the bottom of the window. The log is easy to miss
  when the expected outcome is "results appear in the list above" —
  and with NVDA the scrolled-off log line won't be announced at all.
  Error popups force attention and read out the full message.

## 1.8.3 — 2026-04-17

### Fix

- **Filter-only searches no longer rejected as "missing query"**. After
  1.8.0 added the Genres / Tags / Warnings multi-pickers, clicking
  Search with just a tag ticked (and no free-text query typed) bounced
  off the "Please enter a search query" guard and did nothing — even
  though Royal Road's `/fictions/search?tagsAdd=progression` works
  fine on its own. The GUI gate now recognizes RR tag-only, genre-only,
  warning-only, and numeric-bound-only searches, plus Literotica
  category-only, as valid standalone browses. The CLI gate was widened
  in the same way: `--rr-genres Fantasy` (no `--search`) now runs.

## 1.8.2 — 2026-04-17

### CI fix

- **Lazy-import `edge_tts`**. `ffn_dl/tts.py` did a top-level
  `import edge_tts`, so importing anything from the module (e.g.
  the FFMETADATA escape helper exercised by `test_exporters.py`)
  required the `audio` optional extra. CI installs only `[dev,epub]`,
  so the Tests workflow had been silently red since 1.7.2 when those
  tests were added. The import is now deferred to the two call
  sites that actually synthesize audio, with a clear error message
  if someone tries to build an audiobook without the extra installed.

## 1.8.1 — 2026-04-17

### Fixes

- **Search query no longer persists across sessions.** Whatever was
  typed into the search box used to come back on next launch — more
  annoying than useful. Filters, tag picks, and checkboxes still
  persist (those are painful to re-set), but the query field starts
  empty every launch.
- **Auto-update restart no longer races the new process.** On Windows
  the old `restart()` did `subprocess.Popen + sys.exit(0)` with no
  detach flags, so the child inherited the parent's console + process
  group and its PyInstaller `_MEIPASS` extraction could race the
  parent's cleanup of the same temp dir. Symptom: app reopened but
  search (and any other curl_cffi network call) silently did nothing
  on the first post-update launch. The child is now spawned DETACHED
  with a new process group, breaking away from any Job object the
  installer might have placed us in. On POSIX we use `os.execv`
  instead (same PID, no second process, no race). wx.Config is also
  flushed explicitly before the spawn so the child can't read stale
  registry values that the parent hadn't yet written out.
- **Prefs re-saved immediately before update restart.** The previous
  code saved prefs at the start of the download, so any filter tweaks
  the user made while the progress dialog was open were lost.

## 1.8.0 — 2026-04-17

### Search filters

- **Royal Road gets genres, tags, warnings, and numeric bounds as
  first-class filters**. Previously the only RR discovery surface was
  the free-text "Tags" box, which required knowing RR's tag slugs
  (`progression`, `litrpg`, `xianxia`, …). Three new multi-pick
  dialogs (Genres / Tags / Warnings) expose RR's full canonical list
  behind the Search Royal Road tab's `Pick…` buttons, with a type-to-
  filter field so you can jump straight to "LitRPG" or "Portal
  Fantasy / Isekai" without scrolling. Also added min/max word-count,
  min/max page-count, and minimum rating text filters.
- **AO3 category and language dropdowns**. Previously category
  (Gen / F/M / M/M / F/F / Multi / Other) wasn't exposed at all, and
  language was a free-text ISO-code field. Both are now proper choice
  dropdowns — language accepts either a pretty label ("French") or a
  raw code ("fr") for languages not in the canonical list.
- **FFN second-genre filter**. FFN's search form has two genre
  dropdowns that AND together; only the first was wired up.
  Genre 2 now lets you narrow to e.g. "Romance" AND "Angst".
- **Literotica category browsing**. A Category dropdown now lists
  all 29 of Literotica's top-level categories (Loving Wives, Sci-Fi
  & Fantasy, Romance, …) and browses that category without needing
  to know its tag slug. Unknown labels still fall back to slug-
  normalization so anything typable works.

New multi-pick dialog (`MultiPickerDialog`) follows the same NVDA
compatibility pattern as the story picker: literal `[x] ` / `[ ] `
prefixes on every row so check state is readable, and a filter field
on top for keyboard-only narrowing.

### CLI

New flags: `--genre2`, `--ao3-category`, `--ao3-freeform`,
`--rr-genres`, `--rr-warnings`, `--rr-min-words`, `--rr-max-words`,
`--rr-min-pages`, `--rr-max-pages`, `--rr-min-rating`,
`--lit-category`. `--lit-category` can stand in for `--search` the
same way `--rr-list` already does — you can browse "Loving Wives"
with no query.

## 1.7.2 — 2026-04-17

### Audiobook

- **FFMETADATA1 special-character escaping**: story and chapter titles
  containing `=`, `;`, `#`, `\`, or a newline were passed straight into
  the chapter metadata file, silently breaking ffmpeg's parser and
  aborting the m4b mux. Every value written to `chapters_meta.txt` now
  goes through a spec-compliant escape helper.
- **ffmpeg errors now surface stderr**: `subprocess.run(check=True)`
  was hiding the actual ffmpeg message behind a bare
  `CalledProcessError`, so when a mux failed the user just saw "error"
  with no way to tell whether it was metadata, codec, or concat.
  Failures now raise `RuntimeError` with the last twenty lines of
  ffmpeg's stderr and the pipeline step that blew up.

## 1.7.1 — 2026-04-17

### Downloads

- **Parallel chapter fetches on Royal Road, FicWad, and MediaMiner**:
  these scrapers used to fetch every chapter serially — on a 500-chapter
  RR epic that meant paying the HTTP round-trip 500 times in sequence.
  Downloads now run with a small worker pool (default 3) so idle wire
  time turns into actual throughput. Each worker uses its own session
  so concurrent libcurl handles don't race.
- **AIMD on concurrency too**: the same feedback loop that halves the
  delay on 429/503 now also halves the active concurrency for the next
  batch, all the way down to sequential if the site keeps pushing
  back. FFN stays at concurrency=1 — it captcha-bans on bulk fetching
  regardless of parallelism.
- **AO3 and Literotica are unchanged**: AO3 grabs the whole work in a
  single `view_full_work=true` request (no chapter loop to parallelise),
  and Literotica stories are typically one or two pages where the
  pooling overhead isn't worth it.

## 1.7.0 — 2026-04-17

### Metadata

- **Word count in the header, everywhere**: RR, MediaMiner, and
  Literotica downloads used to skip the Words / Reading Time rows
  because none of those sites expose a total word count in their
  metadata. The exporter now falls back to counting the downloaded
  chapter text when no site-provided count is present, so every
  export has a Words line. When the site does expose a count (FFN,
  AO3, FicWad), it's still preferred because it includes anything
  the downloader doesn't fetch (omakes, appendices).
- **Royal Road: Published and Last Updated dates**: the RR scraper
  now lifts the first and last chapter's timestamps out of the
  chapters table and emits them as `date_published` / `date_updated`
  so the exporter renders `Published: YYYY-MM-DD` and
  `Updated: YYYY-MM-DD` in the header block. These were missing
  from RR downloads entirely.

## 1.6.4 — 2026-04-17

### Accessibility

- **Author / bookmark picker now announces checked state to NVDA**:
  `wx.CheckListBox`'s native MSAA check-state reporting was unreliable
  on Windows, so screen-reader users couldn't tell which stories they
  had ticked. Every row now carries a literal `[x] ` or `[ ] ` prefix
  that rewrites on toggle and on *Select All* / *Select None*.
- **Summary pane in the picker**: a read-only multi-line field below
  the list shows the currently focused story's summary and updates as
  you arrow through. Keyboard-only users no longer have to abandon
  the dialog to see what a story is about.
- **FFN author rows now carry a summary**: `scrape_author_works` used
  to return the title / meta / stats but drop the blurb. The summary
  was missing from every FFN author picker session until now.

## 1.6.3 — 2026-04-17

### Royal Road

- **STUB status is no longer misleading**: Royal Road's `STUB` label
  means the author trimmed chapters after publishing elsewhere — it's
  a state, not a size descriptor. The 1.6.0 display of "Stub" in the
  status column read like "this is a short piece" for fictions with
  hundreds of remaining chapters. STUB is now separated from the
  completion state: the status becomes `Stubbed` on its own, or
  combined as `Complete (Stubbed)` / `In-Progress (Stubbed)` / etc.
  when the card or fiction page exposes a completion label.
- **Enrichment fetch for stubbed results**: when the search card
  carries only STUB with no completion label, one follow-up GET to
  the fiction page pulls the real status (Complete / In-Progress /
  Hiatus / Dropped / Inactive) and combines them. Some stubbed
  fictions don't expose completion anywhere public on RR; those
  still display as plain `Stubbed`.
- **List browse for RR**: a new `Browse` dropdown on the Royal Road
  tab lets you pull one of RR's curated lists — Best Rated, Trending,
  Active Popular, Weekly/Monthly Popular, Latest Updates, New
  Releases, Complete, Rising Stars — instead of a free-text search.
  Tags still filter the list. CLI equivalent: `--rr-list "rising
  stars"` (no `--search` argument needed).

## 1.6.2 — 2026-04-17

### Fixes

- **Series parts split across search pages now merge**: the collapse
  ran per-page, so `Miss Abby` on page 1 and `Miss Abby Pt. 02` on
  page 2 stayed as separate rows. Load-more now re-collapses the
  full accumulated list (GUI rebinds focus to the first new row so
  keyboard users aren't lost; CLI reprints the whole list so the
  numbers still line up).
- **Annual/year URL slugs no longer falsely group**: `/s/foo-2023`
  and `/s/foo-2024` used to collapse as a "series" because of the
  bare trailing number. The URL pattern is now accepted only when
  the title also carries a recognisable chapter marker (`Ch. NN`,
  `Pt. NN`, `- N`, or `P<N>`).
- **Slug-collision guard for bare-titled adoption**: if a standalone
  `/s/foo` coexists with an unrelated later serial `/s/foo-ch-01,
  /s/foo-ch-02` by the same author, the standalone is no longer
  folded into the serial. Adoption only happens when the existing
  group doesn't already have an explicit Part 1.

## 1.6.1 — 2026-04-17

### Fixes

- **Literotica series grouping misses bare-titled Part 1s**: Literotica's
  convention is to post the first part of a serial with no suffix on
  the title or URL, then append `Pt. 02` / `Ch. 02` / `- 2` on later
  parts. The 1.6.0 collapse only matched suffixed titles, so the bare
  part 1 stayed as a separate row alongside its own collapsed series.
  A second pass now adopts any bare-titled work whose URL slug equals
  the base stem of an existing suffixed group (same author).
- **"- N" and "P<N>" suffixes** (e.g. `Housewife Comes Out - 6`,
  `Under the Heels of Eleonora Vane P4`) are now recognised as chapter
  markers alongside the existing `Ch. NN` / `Pt. NN` patterns.
- **Enter on a series row opens "Show Parts"** instead of kicking off
  the full merge download. Keyboard-only users (NVDA) couldn't easily
  expand a series to see what's inside it; the merge download is still
  one button-press away via *Download Selected*.

## 1.6.0 — 2026-04-17

### Search

- **Literotica series grouping**: results whose titles and URL slugs
  match the `Ch. NN` / `Pt. NN` pattern now collapse into a single
  series row per base title. Downloading the row resolves the anchor
  part's canonical `/series/se/<id>` so chapters that didn't appear
  in the search are still pulled, then merges everything into one
  file. Falls back to the visible parts if no series link is found
  on the page.
- **AO3 series collapse fix**: a lone work that happened to be part of
  a series was being promoted into a "Series" row with one part, hiding
  the work's real title behind the series title. Collapse now requires
  at least two parts of the same series to appear in the results.

## 1.5.0 — 2026-04-17

### Downloads

- **Adaptive (AIMD) inter-chapter delay**: the scraper no longer sleeps a
  fixed 1–3s (or 2–5s for FFN) between every chapter. Sites that aren't
  rate-limiting get full-speed downloads — the delay starts at 0 and only
  grows (doubling, capped at 60s) if a fetch comes back 429/503. After
  the site stops pushing back it decays ~10% per successful fetch toward
  the site's floor. FFN keeps a 2s floor since it's known to bulk-captcha;
  AO3, Royal Road, FicWad, Literotica, and MediaMiner start at 0.
  `--delay-min` / `--delay-max` still override AIMD with a fixed range
  for anyone who wants the old behavior.

## 1.4.0 — 2026-04-17

### Fixes

- **Royal Road download crash** (`'NoneType' object has no attribute 'get'`):
  the anti-piracy stripper called `tag.decompose()` while iterating the
  same tree, which left orphaned descendants whose `attrs` became `None`
  and crashed the next `tag.get("class")`. Hidden tags are now collected
  before any are removed.

## 1.3.1 — 2026-04-17

### Fixes

- **Auto-updater freeze**: the download-progress callback was calling
  `wx.ProgressDialog.Update()` from the worker thread, which deadlocks
  the main event loop — the app downloaded the new build and then
  froze. Progress is now marshalled through `wx.CallAfter` (throttled
  to ~10 Hz) and cancel state goes through a `threading.Event` instead
  of a cross-thread widget read.

## 1.3.0 — 2026-04-17

### Search

- **Load more / pagination**: every `search_*` function now takes a
  `page` argument and the hard 25-result cap is gone. The CLI gains
  `--limit` and `--start-page`; the GUI has a **Load More** button per
  search tab and an `m` prompt in interactive CLI search.
- **FFN sort**: `--sort updated/published/reviews/favorites/follows`
  for CLI and a matching dropdown in the GUI FFN tab.
- **AO3 series collapse**: results that belong to a single AO3 series
  now show up as a series row tagged `[Series · N part(s)]`, hiding
  the individual work. Downloading the row merges the full series
  into one file. A **Show Parts...** dialog in the GUI lets you pull
  up the parts and grab just one.

### Author & bookmark picker

- **Multi-select GUI picker**: pasting an author URL (FFN, FicWad,
  AO3, Royal Road, MediaMiner, Literotica) or an AO3 bookmarks URL
  (`/users/NAME/bookmarks`) now opens a dialog with one checkbox per
  story. Pick any subset instead of auto-downloading everything.
- **Sort in the picker**: title, word count, chapter count, last
  updated, and section (own vs. favorites).
- **FFN favorites**: the picker includes the author's favorite
  stories alongside their own, tagged `[Favorite]`. Filter to "Own
  only", "Favorites only", or "All".

### GUI performance

- Status log now batches writes through a 100ms timer and drops the
  `TE_RICH2` style. Long downloads that used to visibly hang while
  logging progress line-by-line now stream smoothly.
- Status log is capped at 5000 lines (oldest trimmed), so long
  sessions don't accumulate unbounded text.
- Search results ListCtrl populates inside `Freeze`/`Thaw` to
  eliminate row-by-row redraw flicker.

## 1.2.0 — 2026-04-17

### New sites

- **Archive of Our Own** (`archiveofourown.org`) — full scraper with
  single-page (`view_full_work=true`) fetches, adult-content gate bypass,
  paginated author pages, and `/series/<id>` expansion.
- **Royal Road** (`royalroad.com`) — fictions, author pages, status
  labels, and cover URLs. Strips the site's anti-piracy paragraphs by
  parsing the page's `<style>` blocks for `display:none` rules and
  dropping any element carrying a matching class.
- **MediaMiner** (`mediaminer.org`) — niche anime/manga archive; stories
  at `/fanfic/view_st.php/<sid>` or `/fanfic/s/<cat>/<slug>/<sid>`,
  chapter bodies in `#fanfic-text`, author pages at
  `/fanfic/src.php/u/<name>`.
- **Literotica** (`literotica.com`) — stories paginated as `?page=N` are
  mapped to chapters; series expand via `/series/se/<id>`. Selectors
  match on stable CSS-module prefixes so the scraper survives build churn.

### Search

- Built-in search tabs in the GUI for **FFN**, **AO3**, and **Royal Road**,
  each with site-specific filters.
- FFN filters: rating, language, status, genre, word count, crossover,
  match-field (title / summary).
- AO3 filters: rating, completion, crossover, sort column, plus free-text
  fandom / character / relationship / word-count range.
- Royal Road filters: status, type (original / fanfiction), sort, tag list.
- Search tab selections persist across launches.

### Update mode

- `--update-all DIR` scans a folder of previously-downloaded exports and
  refreshes any that gained chapters. Cheap chapter-count probe per
  story, so unchanged fics cost one HTTP request.
- `-r/--recursive`, `--dry-run`, `--skip-complete` for `--update-all`.
- `--probe-workers N` runs the probe phase concurrently (default 5).
- AO3 update path uses a bare `/works/<id>` probe before doing the
  expensive `view_full_work` fetch.

### Export

- `--hr-as-stars` replaces `<hr/>` scene breaks with a centred `* * *`
  divider in HTML and EPUB output.
- `--strip-notes` drops paragraphs that start with A/N, Author's Note,
  etc. AO3 structured notes are already excluded at scrape time.
- `--merge-series` combines every work in an AO3 series into a single
  EPUB, each work rendered as an intro chapter followed by its own
  chapters. Also honoured for Literotica series.
- `--chapters SPEC` limits downloads to specific chapter numbers or
  ranges (e.g. `1-5`, `20-`, `1,3,5-10`).
- EPUB/HTML CSS picks up book-style paragraph indent (suppressed after
  headings and scene breaks), italicised blockquotes, and letter-spaced
  scene-break markers.
- EPUB Dublin Core `source` / `identifier` / `publisher` now reflect the
  actual origin site instead of always saying "fanfiction.net".

### Audiobook

- **Voice preview** dialog in the GUI — click "Preview Voices...", fetch
  chapter 1, listen to each detected character's assigned voice before
  committing to a full audiobook generation. "Change Voice..." swaps
  voices and writes straight back to the story's voice-map JSON.

### Delivery

- `--use-wayback` falls back to an archive.org snapshot when the live
  site 404s or keeps failing. Useful for deleted fics.
- `--send-to-kindle EMAIL` emails each exported file to the supplied
  address via SMTP (configured through `SMTP_HOST` / `SMTP_USER` /
  `SMTP_PASSWORD` env vars).

### FFN-specific

- Short-form author URLs (`fanfiction.net/~name`) resolve correctly
  instead of falling through to the story parser.
- Chunked chapter fetches with a ~60-second pause every 20 chapters
  (default, tunable via `--chunk-size`) to avoid tripping FFN's
  captcha wall on long fics.
- Author-page scraping no longer includes the author's favourites.

### Preferences & updates

- Filename template, format, output folder, `--hr-as-stars`,
  `--strip-notes`, and per-site search filter selections persist via
  `wx.Config` (registry on Windows, dotfile elsewhere).
- Startup update checker queries GitHub's latest-release endpoint. On
  Windows frozen builds it can download the new exe and swap it in
  place; on other platforms it opens the release page.

### Tests

- 100 passing unit tests with saved HTML fixtures for FFN, AO3,
  FicWad, Royal Road, MediaMiner, Literotica; URL parsing, metadata
  parsing, chapter extraction, search URL builders, updater round-trips,
  exporter helpers. GitHub Actions runs them on every push.

---

## 1.1.1 — 2026-04-16

- Improved dialogue attribution (consecutive-quote fallback, possessive
  stripping, fanfic-style attribution verbs, name consolidation).

## 1.1.0

- Expanded character-voice name detection for speaker identification.

## 1.0.x

- Initial releases: FFN + FicWad download, EPUB / HTML / TXT / M4B
  export, character-voiced audiobook generation, update mode, batch
  downloads, clipboard watch, author-page scraping.
