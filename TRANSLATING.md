# Translating Ficary

Ficary can show its windows in another language. A language is one
file, a standard gettext `.po` file, and Ficary reads it as it is: no
build step and no tools needed beyond a text editor.

So far the main window's menus, its title and tab names, the Add Story
window and Preferences are ready to translate. Everything else,
the messages in the status pane included, is still English and gets
ready a part at a time. The stories themselves and what the sites call
things (genres, ratings, their own filters) always stay as the site
has them.

## Starting a translation

From a command prompt or terminal:

```
ficary --make-translation fr
```

On Windows, run `ficary.exe --make-translation fr` in the folder
`ficary.exe` is in. Use your language's code: `fr`, `de`, `es`, or
with a region when it matters, `pt_BR`.

That makes `fr.po` in the `languages` folder of Ficary's settings
folder, which is:

- Windows: beside `ficary.exe` (or `%LOCALAPPDATA%\ficary` when Ficary
  is in a folder Windows protects, such as Program Files)
- Mac: `~/Library/Application Support/ficary`
- Linux, and Ficary installed with pip: `~/.ficary`

Preferences → General shows the exact folder under the Language box.
An update of Ficary never touches it.

## Translating

Open the file in any text editor that saves UTF-8, or in
[Poedit](https://poedit.net). Each string looks like this:

```
#. Translators: the main window's title. {version} is Ficary's version number.
#: ficary/gui.py:604
#, python-brace-format
msgid "Ficary {version} - Fanfiction Downloader & Reader"
msgstr ""
```

`msgid` is the English and `msgstr` is yours. A string left empty
shows in English. The `#.` lines are notes about where the words
appear; the `#:` line is where they are in the code.

A few things matter:

- **Keep every `{field}`.** `{version}`, `{count}` and the like are
  filled in by Ficary. Move them wherever your sentence needs them,
  but keep their names as they are. A field the English doesn't have
  would break the string, so Ficary shows the English instead and
  says so in the status pane.
- **Alt letters.** An `&` marks the letter that Alt presses: `&File`
  is Alt+F. Where the English has one, give yours one too, on any
  letter of your words. Write `&&` for an ampersand that should show.
  Two labels on one screen with the same letter don't work as anyone
  expects, so the check below looks for them.
- **Keyboard shortcuts** such as Ctrl+D aren't part of the strings and
  stay as they are.
- **Plurals.** A string with a number has a form for each case your
  language has, `msgstr[0]`, `msgstr[1]` and so on, chosen by the
  `Plural-Forms` line at the top of the file. Ficary fills that line
  in for most languages; if it says to check it, Poedit knows the
  right one for every language.
- **Fuzzy strings.** A string marked `#, fuzzy` isn't used until the
  mark is taken off, as with any gettext program.

## Checking it

```
ficary --check-translation fr
```

It reads the file as Ficary does and says, a line each and with the
line of the file:

- what needs fixing: strings that would show in English because their
  translation would break, Alt letters lost or doubled, and two labels
  on one screen that your translation gave the same Alt letter;
- what is worth a look: a `{field}` left out, an Alt letter where the
  English has none, and clashes English has too;
- which strings aren't used until reviewed;
- how much is translated, and whether this version of Ficary has
  strings your file doesn't.

For the Alt letters it opens the windows, hidden, in English and then
in your language, so it needs a screen; on a server with none it says
it skipped them. It ends with status 0 when nothing needs fixing, 1
when something does, and 2 when there's no file to check. It also
takes a file's path: `ficary --check-translation C:\work\fr.po`.

## Seeing it

In Preferences → General, choose your language in the Language box and
press OK. Ficary offers to restart, and opens in your language. "The
computer's language", the first choice, follows the language the
computer is set to, falling back from `fr_CA` to `fr` and then to
English.

If Ficary shows English where you expect your words, the status pane
says how many strings were left out and why, and the check command
names them.

## A new version of Ficary

New versions add strings. Run the same command again:

```
ficary --make-translation fr
```

It keeps every translation you made, adds the new strings, and marks
the ones Ficary no longer uses with `#~` at the end of the file. Your
file as it was is kept beside it as `fr.po.bak`.

## Sending it in

Open an issue or a pull request at
<https://github.com/matalvernaz/ficary> with your file. Languages that
come with Ficary live in `ficary/locale/`. A file in your own
`languages` folder is used before one that came with Ficary, so you
can keep working on yours after it ships.
