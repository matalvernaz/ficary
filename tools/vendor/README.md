# Vendored binaries

## ZipExtractor.exe

The self-update helper bundled next to `ficary.exe` in the Windows
portable zip (see `ficary/self_update.py`). Waits on the running app's
PID, extracts the update zip over the install dir with Restart
Manager-based locked-file diagnosis, and relaunches the app.

- Source: https://github.com/ravibpatel/AutoUpdater.NET (MIT)
- Commit: `d687b8fb3f604b65238cfd608311638b9603b05c` (dev branch,
  2026-07-07) — includes the de-elevation fix for upstream issue #754
  (an elevated ZipExtractor no longer relaunches the app with the
  admin token) and the high-DPI window fix. CLI arguments
  (`--input/--output/--current-exe/--updated-exe`) are unchanged from
  the v1.9.2 this replaced.
- Built by: `.github/workflows/build-zipextractor.yml`
  (run 29969345562), MSBuild Release, `SignAssembly=false` (upstream
  ships only an encrypted `.snk`).
- SHA-256: `98bcc7082fd7552e2bc7532d77b09d990bcfb5441a747beed10ffbc0f758fb28`
  (105,472 bytes)

`build-windows.yml` verifies this hash before bundling, so the binary
here can't be swapped without also changing the pin in the workflow.
To move to a newer upstream commit: dispatch `build-zipextractor.yml`
with the new ref, replace this file's Commit/SHA-256 entries and the
binary, and update the pinned hash in `build-windows.yml` — all in one
commit.

## ffmpeg.exe and ffprobe.exe

The two programs Ficary runs to make an audiobook, to turn speech from
a voice server into the format it keeps, and to decode the reader's
sounds. They sit in the Windows portable zip's `_internal` folder
(see `ficary/tts.py`, `_find_tool`). They are FFmpeg built from its
own source with only the parts Ficary uses: every audio decoder FFmpeg
has of its own, every file format it can get sound out of by itself,
the four cover image types Ficary accepts, and the few encoders,
writers and filters Ficary's own commands name. Together they are
22 MB. The stock build the download carried up to 2.21.1 was 346 MB,
nearly all of it video.

- Source: FFmpeg 8.1.4, unmodified,
  https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz
  (SHA-256 `8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac`,
  checked against the release signature, key
  `FCF986EA15E6E293A5644F10B4322F04D67658D8`), with LAME 4.0 for MP3
  (https://downloads.sourceforge.net/project/lame/lame/4.0/lame-4.0.tar.gz,
  SHA-256 `3df5124d5ad3a98312ffd7ba6a9b36230e4f8a3e66d3ce0f425e336c32d216eb`)
  and zlib 1.4 for PNG covers
  (https://github.com/madler/zlib/releases/download/v1.4/zlib-1.4.tar.xz,
  SHA-256 `4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c`,
  checked against Mark Adler's release signature, key
  `5ED46A6721D365587791E2AA783FCD8E58BCAFBA`). The recipe builds all
  three from these archives: nothing goes into the programs from the
  build machine but its compiler.
- Licence: GPL version 2 or later. `ffmpeg-LICENSE.txt` is its text
  with a note on top saying what the programs were built from, and
  `build-windows.yml` packs it beside them. The GPL also asks that the
  source can be had from the same place as the programs, so each
  release carries `ficary-ffmpeg-source.tar` beside the download: the
  three archives above and the recipe, packed by `build.sh source` in
  `build-windows.yml`'s `ffmpeg-source` job. The build waits for that
  job and puts the file in its own artifact beside the zip. A release
  puts it up first, leaves alone a copy an earlier run of the same tag
  put up, and asks GitHub (`tools/check_release_asset.py`) whether the
  release holds this build's copy, whole, before the zip goes up.
  `build-ffmpeg.yml` puts the same file in its artifact beside the pair.
- Recipe: `tools/ffmpeg/build.sh` and the four lists beside it
  (`left-out-demuxers.txt` says which file formats are out, and why).
  `ffmpeg-parts.txt` is what the build says went in, part by part.
- Built by: `.github/workflows/build-ffmpeg.yml`
  (run 47204371664) on ubuntu-24.04, cross-compiled with
  `gcc-mingw-w64-x86-64` 13.2.0-6ubuntu1+26.1,
  `binutils-mingw-w64-x86-64` 2.41.90.20240122-1ubuntu1+11.4,
  `mingw-w64-x86-64-dev` 11.0.1-3build1 and `nasm` 2.16.01-1build1.
  The same run then put the pair through every job Ficary gives it,
  on Windows (`tests/test_ffmpeg_does_every_job.py`).
- SHA-256 of `ffmpeg.exe`:
  `3436aa938116c2ad22e4142b4334fb24b40d16b74c351208ce42e32199a4f4c5`
  (10,877,952 bytes)
- SHA-256 of `ffprobe.exe`:
  `48dff00646ea87e7edca9eb6f457e734c775006fcda5889e397dbc2c7e47348c`
  (10,678,272 bytes)

`build-windows.yml` verifies both hashes before bundling, and after
bundling runs the same jobs again with the pair as it sits in the
bundle. The build writes the day of the FFmpeg release into the
programs where its own date and time would go, so two runs of
`build-ffmpeg.yml` with the same compiler packages give the same two
files, byte for byte (the run above was built twice to see it). That
is how to check the pair here against the recipe: run it and compare
the hashes it prints.

To move to a newer FFmpeg or change what is built in: edit
`tools/ffmpeg/build.sh` or its lists, push the commit to the
`build-ffmpeg` branch (or dispatch `build-ffmpeg.yml`), download the
`ffmpeg-windows-x86_64` artifact once both of its jobs are green,
replace the four files here (`ffmpeg.exe`, `ffprobe.exe`,
`ffmpeg-parts.txt`, `ffmpeg-LICENSE.txt`; the artifact's
`ficary-ffmpeg-source.tar` stays out, as each release carries its
own), and update the entries
above and the two pinned hashes in `build-windows.yml`, all in one
commit. `tests/test_windows_build_contents.py` fails until the
recipe, the files, the pins and this page agree.
