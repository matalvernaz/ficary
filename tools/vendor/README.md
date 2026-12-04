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

## ffmpeg and ffprobe

The two programs Ficary runs to make an audiobook, to turn speech from
a voice server into the format it keeps, and to decode the reader's
sounds. Every download carries a pair beside the program's own files,
in `_internal` on Windows and Linux and in `Contents/Frameworks` in
the Mac app (see `ficary/tts.py`, `_find_tool`): the Windows one is
`ffmpeg.exe` and `ffprobe.exe` here, the Linux one is in
`linux-x86_64/` and the Mac one in `macos-arm64/`. All three are FFmpeg built from its own source
by one recipe, with only the parts Ficary uses: every audio decoder
FFmpeg has of its own, every file format it can get sound out of by
itself, the four cover image types Ficary accepts, and the few
encoders, writers and filters Ficary's own commands name. A pair is
17 MB on the Mac and 22 MB on Windows and Linux. The stock builds the
downloads carried before were 346 MB on Windows (up to 2.21.1) and
360 MB on Linux (up to 2.21.2), nearly all of it video.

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
  build machine but its compiler and, on Linux and the Mac, the
  system's own C library, which they call and do not carry.
- Licence: GPL version 2 or later. `ffmpeg-LICENSE.txt` is its text
  with a note on top saying what the programs were built from; the
  recipe writes the same one for every pair, and each download's build
  packs it beside its pair. The GPL also asks that the source can be
  had from the same place as the programs, so each release carries
  `ficary-ffmpeg-source.tar` beside the downloads: the three archives
  above and the recipe, packed by `build.sh source` in each release
  workflow's `ffmpeg-source` job, the same file every time. Each build
  waits for that job and puts the file in its own artifact beside the
  download. A release puts it up first, leaves alone a copy that is
  already there (an earlier run of the same tag, or one of the other
  two builds, put it up), and asks GitHub
  (`tools/check_release_asset.py`) whether the release holds this
  build's copy, whole, before the download goes up. `build-ffmpeg.yml`
  puts the same file in each pair's artifact.
- Recipe: `tools/ffmpeg/build.sh` and the four lists beside it
  (`left-out-demuxers.txt` says which file formats are out, and why).
  `ffmpeg-parts.txt` is what the build says went in, part by part.

### Windows: `ffmpeg.exe` and `ffprobe.exe`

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
files, byte for byte (the run above was built twice to see it, and
runs 47271113496, 47278623676 and 47286462040, built from the recipe
with its Linux and Mac targets added, gave them again). That is how to check the pair here against
the recipe: run it and compare the hashes it prints.

### Linux: `linux-x86_64/ffmpeg` and `linux-x86_64/ffprobe`

- Built by: `.github/workflows/build-ffmpeg.yml` (run 47278623676) on
  ubuntu-24.04, the machine the Linux download is built on, with
  `gcc` 13.3.0 (package `gcc` 4:13.2.0-7ubuntu1), `binutils`
  2.42-4ubuntu2.11, `libc6-dev` 2.39-0ubuntu8.12 and `nasm`
  2.16.01-1build1.
  They ask for nothing but glibc's C library and maths library
  (`libc.so.6` and `libm.so.6`), which PyInstaller never packs, and
  for no glibc newer than 2.38, the newest anything else in the Linux
  download asks for. The same run put the pair through every job
  Ficary gives it, there.
- SHA-256 of `ffmpeg`:
  `da9736daee97c19935eb1eba0c36ccfc91f17debbfc453bc935c299602c8255d`
  (10,844,440 bytes)
- SHA-256 of `ffprobe`:
  `1b7e2ab51da073bcd9b439c8ffa4dbe44783aed687e6bdd94c0129a653c4314e`
  (10,631,376 bytes)

`build-linux.yml` verifies both hashes before bundling, holds the
copies in the bundle to these files, and runs every job again with
them. Run 47286462040 built the same two files, byte for byte.

They do not ask for libmvec, glibc's vector maths, although it is part
of glibc too. The Linux download runs with the library search path set
to its own folder, and PyInstaller packs into that folder every
library a packed program asks for, from the build machine, unless it
is on PyInstaller's list of system libraries, as libc and libm are and
libmvec is not. The stock ffmpeg up to 2.21.2 asked for it, so that
download carried the build machine's copy, built for glibc 2.39, and
ffmpeg loaded it instead of the computer's own: on glibc 2.38 it could
not start. LAME's own build turns on `-ffast-math`, which is what makes
the compiler call libmvec, so on Linux the recipe builds LAME without
it (`LAME_CFLAGS` in `build.sh`).

Run 47288184302, a throwaway workflow, showed both. It froze a small
program twice with PyInstaller 6.22.3, once with 2.21.2's ffmpeg and
once with this pair, bundled as `build-linux.yml` bundles them, and
each ran its ffmpeg from `sys._MEIPASS` as Ficary does. Both programs
gave ffmpeg their own `_internal` as `LD_LIBRARY_PATH`, and only the
first packed libmvec. On Fedora 39 and Ubuntu 23.10, both glibc 2.38,
2.21.2's ffmpeg stopped with ``version `GLIBC_2.39' not found
(required by .../_internal/libmvec.so.1)``, and this pair printed its
version and made an MP3. On Ubuntu 24.04 (glibc 2.39) and Debian 13
(glibc 2.41) both did.

### Mac: `macos-arm64/ffmpeg` and `macos-arm64/ffprobe`

- Built by: `.github/workflows/build-ffmpeg.yml` (run 47271113496) on
  macos-26, the machine the Mac download is built on (macOS 26.7.2),
  with Xcode 26.6 (17F113), Apple clang 21.0.0 (clang-2100.1.1.101)
  and the macOS 26.5 SDK, for Apple Silicon and macOS 11 and later.
  They ask for nothing but the system's own library
  (`/usr/lib/libSystem.B.dylib`). The recipe signs them with no
  identity, as Apple's linker does, since a Mac with Apple Silicon
  starts no program without a signature. The same run put the pair
  through every job Ficary gives it, there.
- SHA-256 of `ffmpeg`:
  `eaa3162efe6000a6e85d6ac32b3add68bc55e24b501628803dfb94e466005113`
  (8,461,248 bytes)
- SHA-256 of `ffprobe`:
  `bc13f36b3c994a9306bade184000888c8b3038fa5fc8e61ab5a9310c6fb5cb8e`
  (8,253,136 bytes)

Runs 47278623676 and 47286462040 built the same two files, byte for
byte.

`build-macos.yml` verifies both hashes and that they are Apple Silicon
programs before bundling. PyInstaller signs every program it bundles
again, so the build holds the copies in the bundle to these files with
the signatures taken off both, then runs every job again with them.

### A newer FFmpeg

To move to a newer FFmpeg or change what is built in: edit
`tools/ffmpeg/build.sh` or its lists, push the commit to the
`build-ffmpeg` branch (or dispatch `build-ffmpeg.yml`), and once every
job is green download its three artifacts, `ffmpeg-windows-x86_64`,
`ffmpeg-linux-x86_64` and `ffmpeg-macos-arm64`. Replace the four files
of each pair (`ffmpeg.exe` and `ffprobe.exe` here, or `ffmpeg` and
`ffprobe` in the pair's folder, with `ffmpeg-parts.txt` and
`ffmpeg-LICENSE.txt`; the artifacts' `ficary-ffmpeg-source.tar` stays
out, as each release carries its own). An artifact may not keep a
program's permission to run, so commit the Linux and Mac programs with
`git add --chmod=+x`. Then update the entries above and the pinned
hashes in `build-windows.yml`, `build-linux.yml` and
`build-macos.yml`, all in one commit. `tests/test_windows_build_contents.py`
and `tests/test_linux_and_mac_ffmpeg.py` fail until the recipe, the
files, the pins and this page agree, and until the three pairs were
built with the same parts and the same licence.
