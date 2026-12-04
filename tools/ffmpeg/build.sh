#!/bin/bash
# build.sh: builds the small ffmpeg and ffprobe that Ficary's downloads carry, from the source of ffmpeg, LAME and zlib as each project publishes it.
#
# Why: the stock Windows builds of the two programs are 346 MB together, and were 140 MB of Ficary's 200 MB download. Nearly all of that is video. Ficary only joins, converts and measures audio and puts a cover on an audiobook. Built with just those parts, the pair is 22 MB, and about 10 MB of the download.
#
# What is in: every audio decoder ffmpeg has of its own and every file format it can get sound out of with its own code (audio-decoders.txt, audio-demuxers.txt and audio-parsers.txt beside this script; left-out-demuxers.txt holds the formats that are out, each with its reason), the four cover image types Ficary accepts, and the few encoders, writers and filters its own commands use (listed below, each with what needs it). What is out: video, subtitles, network access of any kind, capture devices, and every other library but LAME (ffmpeg has no MP3 encoder of its own) and zlib (PNG needs it). Two kinds of sound file went with those libraries, which the stock build read through them: game console music (libgme) and tracker modules (libopenmpt). Ficary takes neither anywhere.
#
# Usage: build.sh <target> <output folder> [<work folder>]
#   target is one of:
#     "windows-x86_64": the Windows download's pair, cross-compiled on Linux with mingw-w64.
#     "linux-x86_64": the Linux download's pair, built on an x86_64 Linux machine for itself.
#     "macos-arm64": the Mac download's pair, built on a Mac with Apple Silicon, for macOS 11 and later.
#     "native": the same configuration for whatever machine this runs on, to try it there.
#     "source": builds nothing. Packs the source the pairs are made from, the three archives and this recipe, into ficary-ffmpeg-source.tar, which each release carries beside its downloads. Needs GNU tar and GNU date, so it runs on Linux.
#   FFMPEG_BUILD_JOBS sets how many compilers run at once (default: one per processor).
#
# Needs: bash, curl, tar with xz and gzip, make, nasm (for an x86 target), sha256sum or shasum, and a C compiler: gcc-mingw-w64-x86-64 for Windows, gcc on Linux, Apple's command line tools on a Mac. The source target needs only bash, curl, GNU tar, GNU date and sha256sum. LAME and zlib are built here from their own source, not taken from the machine. .github/workflows/build-ffmpeg.yml says what each of its machines has.
#
# Each pair is committed to tools/vendor/ (the Linux and Mac ones in a folder named for the target) and its SHA-256 pinned in the workflow that builds that download. tools/vendor/README.md says how to move to a newer ffmpeg.
set -euo pipefail

# The sources, pinned by SHA-256 so that a changed or tampered download stops the build. ffmpeg's archive was checked against its release signature (key FCF986EA15E6E293A5644F10B4322F04D67658D8) on 2026-12-03 and matches the hash Homebrew builds from; LAME's matches Debian's and Homebrew's. zlib's was checked against its release signature (Mark Adler's key, 5ED46A6721D365587791E2AA783FCD8E58BCAFBA, fetched from madler.net and from keys.openpgp.org) on 2026-12-03.
FFMPEG_VERSION="8.1.4"
FFMPEG_ADDRESS="https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz"
FFMPEG_SHA256="8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac"
# The day that ffmpeg came out. It is written into the two programs where a Windows program carries the time it was built (SOURCE_DATE_EPOCH, further down), so move it with the version.
FFMPEG_RELEASED="2026-11-30"
LAME_VERSION="4.0"
LAME_ADDRESS="https://downloads.sourceforge.net/project/lame/lame/${LAME_VERSION}/lame-${LAME_VERSION}.tar.gz"
LAME_SHA256="3df5124d5ad3a98312ffd7ba6a9b36230e4f8a3e66d3ce0f425e336c32d216eb"
# zlib unpacks PNG covers, which come from websites, so it is the newest release with its fixes to unpacking, not whatever the build machine has.
ZLIB_VERSION="1.4"
ZLIB_ADDRESS="https://github.com/madler/zlib/releases/download/v${ZLIB_VERSION}/zlib-${ZLIB_VERSION}.tar.xz"
ZLIB_SHA256="4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c"

# The cover image types Ficary accepts (exporters._COVER_ACCEPTED_TYPES): JPEG, PNG, GIF and WebP. WebP brings ffmpeg's VP8 decoder in with it.
COVER_DECODERS="mjpeg png gif webp"
# ffmpeg picks a reader for a cover from its first bytes and its name. PNG and WebP are known from their first bytes and go to their "pipe" readers, and gif is a reader of its own. A JPEG is only known for certain when the whole picture is in ffmpeg's first 2 KB look, so one named .jpg, which is what Ficary names it, goes to image2 on the strength of the name, here as in a stock ffmpeg. image_jpeg_pipe takes a JPEG under any other name. Built without image2 every cover still works, by a longer road: ffmpeg has to keep looking at the JPEG until it is sure, with every audio format's guess in the running. tests/test_ffmpeg_does_every_job.py holds each cover to the reader a stock ffmpeg gives it.
COVER_DEMUXERS="image2 image_jpeg_pipe image_png_pipe image_webp_pipe gif"
# A stock ffmpeg cuts the data of a cover into pictures with these. Only GIF cannot do without its parser. Built without one of the other three, ffmpeg hands the decoder the whole file instead and every test still passes (tried, one at a time). They stay in so that a cover goes through the same steps here as in a stock ffmpeg, however odd the file.
COVER_PARSERS="mjpeg png gif webp"
# concat joins the pieces of a chapter and the chapters of a book (-f concat). ffmetadata carries the title and the chapter marks into the audiobook.
JOB_DEMUXERS="concat ffmetadata"
# aac is the audiobook itself. libmp3lame makes the pauses between speakers and the speech from Piper and from voice servers. pcm_s16le is WAV, for the reader's sounds and for voice samples. mjpeg is the cover (-c:v mjpeg).
ENCODERS="aac libmp3lame pcm_s16le mjpeg"
# ipod is the writer ffmpeg picks for a file named .m4b.
MUXERS="mp3 wav ipod"
# anullsrc makes the pauses, aresample changes sample rate and channel count, and scale turns a cover into the pixel layout JPEG wants. The trim, format and null filters the ffmpeg program cannot run without come in by themselves.
FILTERS="anullsrc aresample scale"
# Files and nothing else.
PROTOCOLS="file"
# lavfi is how a command names a filter as its input (-f lavfi -i anullsrc=...).
INPUT_DEVICES="lavfi"

# The only libraries a Windows build may ask Windows for: the four it does ask for, each a part of Windows itself.
WINDOWS_LIBRARIES_ALLOWED="bcrypt.dll kernel32.dll msvcrt.dll shell32.dll"
# The only libraries the Linux pair may ask for: glibc's C library and its maths library, which every Linux the download runs on has. Not libmvec, glibc's vector maths, although it is part of glibc too. The Linux download runs with the library search path (LD_LIBRARY_PATH) set to its own folder, _internal, and every program it starts inherits that, ffmpeg included. PyInstaller packs into that folder every library a packed program asks for, taken from the build machine, unless it is on PyInstaller's own list of system libraries to leave out: libc and libm are on that list and libmvec is not. A pair that asked for libmvec would run with the build machine's copy, which needs that machine's glibc or a newer one and reads a private part of the computer's own glibc, which glibc is free to change from one release to the next. The stock ffmpeg up to 2.21.2 did ask for it, and from that download it could not start on glibc 2.38 (tools/vendor/README.md says how that was shown). A build machine cannot show it: its glibc is the one the copy came from.
LINUX_LIBRARIES_ALLOWED="libc.so.6 libm.so.6"
# The only library the Mac pair may ask for: the one every Mac program is linked with.
MACOS_LIBRARIES_ALLOWED="/usr/lib/libSystem.B.dylib"
# The oldest macOS the Mac pair starts on: the first one for Apple Silicon. Without it the compiler would take the version of the macOS the build machine runs, and the programs would refuse to start on any older one.
MACOS_OLDEST="11.0"

say() {
    echo "build.sh: $*"
}

stop() {
    echo "build.sh: $*" >&2
    exit 1
}

# The names in one of the list files beside this script, without its comment lines.
read_list() {
    local list_file="$SCRIPT_FOLDER/$1"
    local names
    if [ ! -f "$list_file" ]
    then
        stop "$1 should be beside this script and is not. It is part of the recipe, so nothing was built."
    fi
    names="$(grep -v -E '^[[:space:]]*(#|$)' "$list_file" || true)"
    if [ -z "$names" ]
    then
        stop "$1 has no names in it. It is part of the recipe, so nothing was built."
    fi
    echo "$names"
}

# Words joined by commas, the way configure wants a list.
comma_list() {
    local IFS=','
    echo "$*"
}

# The SHA-256 of a file. Linux has sha256sum, and a Mac has shasum.
sha256_of() {
    local output
    if command -v sha256sum > /dev/null 2>&1
    then
        output="$(sha256sum "$1")"
    else
        output="$(shasum -a 256 "$1")"
    fi
    echo "${output%% *}"
}

hash_matches() {
    local archive="$1"
    local expected_sha256="$2"
    [ "$(sha256_of "$archive")" = "$expected_sha256" ]
}

# Puts one source archive in the sources folder, unless a copy with the right hash is already there, and stops if what arrived is not what was pinned.
fetch_source() {
    local address="$1"
    local expected_sha256="$2"
    local archive="$3"
    if [ ! -f "$archive" ] || ! hash_matches "$archive" "$expected_sha256"
    then
        say "downloading $address"
        curl --fail --silent --show-error --location --retry 3 --retry-delay 5 --max-time 900 --output "$archive" "$address"
    fi
    if ! hash_matches "$archive" "$expected_sha256"
    then
        stop "$archive is not the file that was pinned (its SHA-256 should be $expected_sha256). Nothing was built. If the project has re-issued the release, check the new file against its signature before changing the hash in this script."
    fi
}

# Runs one long step with its output kept in a log file, and shows the end of that log if the step fails. An ffmpeg build prints thousands of lines nobody needs when it works.
run_logged() {
    local log_file="$WORK_FOLDER/$1.log"
    shift
    if ! "$@" > "$log_file" 2>&1
    then
        tail -n 60 "$log_file" >&2
        stop "this step failed: $* (all of its output is in $log_file)"
    fi
}

# LAME as a static library holding the encoder only: no lame program, and no MP3 decoding, which ffmpeg does itself.
build_lame() {
    say "building LAME $LAME_VERSION"
    mkdir -p "$WORK_FOLDER/lame"
    tar -xzf "$SOURCES_FOLDER/lame-${LAME_VERSION}.tar.gz" -C "$WORK_FOLDER/lame" --strip-components=1
    cd "$WORK_FOLDER/lame"
    local options=(
        "--prefix=$DEPENDENCIES_FOLDER"
        --disable-shared
        --enable-static
        --disable-frontend
        --disable-decoder
        --disable-analyzer-hooks
        --disable-gtktest
    )
    if [ -n "$HOST_TRIPLET" ]
    then
        options+=("--host=$HOST_TRIPLET")
    fi
    if [ -n "$LAME_CFLAGS" ]
    then
        options+=("CFLAGS=$LAME_CFLAGS")
    fi
    run_logged lame-configure ./configure "${options[@]}"
    run_logged lame-make make -j"$JOBS"
    run_logged lame-install make install
}

# zlib as a static library, for the PNG decoder. Its own configure script cross-compiles when CHOST names the target.
build_zlib() {
    say "building zlib $ZLIB_VERSION"
    mkdir -p "$WORK_FOLDER/zlib"
    tar -xJf "$SOURCES_FOLDER/zlib-${ZLIB_VERSION}.tar.xz" -C "$WORK_FOLDER/zlib" --strip-components=1
    cd "$WORK_FOLDER/zlib"
    run_logged zlib-configure env CHOST="$HOST_TRIPLET" ./configure --static "--prefix=$DEPENDENCIES_FOLDER"
    run_logged zlib-make make -j"$JOBS" libz.a
    run_logged zlib-install make install
}

configure_ffmpeg() {
    say "configuring ffmpeg $FFMPEG_VERSION"
    mkdir -p "$WORK_FOLDER/ffmpeg"
    tar -xJf "$SOURCES_FOLDER/ffmpeg-${FFMPEG_VERSION}.tar.xz" -C "$WORK_FOLDER/ffmpeg" --strip-components=1
    cd "$WORK_FOLDER/ffmpeg"
    check_every_format_is_sorted
    local options=(
        # Start from nothing, and do not let configure add whatever libraries it happens to find on the build machine.
        --disable-everything
        --disable-autodetect
        --disable-network
        --disable-doc
        --disable-debug
        --disable-ffplay
        --enable-zlib
        --enable-libmp3lame
        # Nine of the audio decoders (eight game ADPCM variants and CRI AHX) are only built with this switch, at their authors' wish. It makes the two programs GPL, which the stock build Ficary carried before was as well.
        --enable-gpl
        # Shows in "ffmpeg -version", so a log says which build it was.
        --extra-version=ficary
        "--extra-cflags=-I$DEPENDENCIES_FOLDER/include"
        "--extra-ldflags=-L$DEPENDENCIES_FOLDER/lib $LINK_FLAGS"
        "--enable-decoder=$(comma_list $AUDIO_DECODERS $COVER_DECODERS)"
        "--enable-demuxer=$(comma_list $AUDIO_DEMUXERS $COVER_DEMUXERS $JOB_DEMUXERS)"
        "--enable-parser=$(comma_list $AUDIO_PARSERS $COVER_PARSERS)"
        "--enable-encoder=$(comma_list $ENCODERS)"
        "--enable-muxer=$(comma_list $MUXERS)"
        "--enable-filter=$(comma_list $FILTERS)"
        "--enable-protocol=$(comma_list $PROTOCOLS)"
        "--enable-indev=$(comma_list $INPUT_DEVICES)"
    )
    if [ "$TARGET" = "windows-x86_64" ]
    then
        options+=(
            --arch=x86_64
            --target-os=mingw32
            "--cross-prefix=$CROSS_PREFIX"
            --enable-cross-compile
            # Windows' own threads. With pthreads the programs would need libwinpthread-1.dll beside them.
            --enable-w32threads
            --disable-pthreads
        )
    fi
    run_logged ffmpeg-configure ./configure "${options[@]}"
}

# ffmpeg cannot be asked for "every format with sound in it", so the formats are named one by one: the ones to build in audio-demuxers.txt, with the cover and job formats above, and the ones to leave out in left-out-demuxers.txt. A newer ffmpeg brings formats neither file has heard of. Stop then, so that each new one is sorted into a file by somebody, and a new sound format is not left out by nobody having looked.
check_every_format_is_sorted() {
    local sorted_formats=" $(echo $AUDIO_DEMUXERS $COVER_DEMUXERS $JOB_DEMUXERS $LEFT_OUT_DEMUXERS) "
    local unsorted=""
    local name
    for name in $(./configure --list-demuxers)
    do
        case "$sorted_formats" in
            *" $name "*)
                ;;
            *)
                unsorted="$unsorted $name"
                ;;
        esac
    done
    if [ -n "$unsorted" ]
    then
        stop "ffmpeg $FFMPEG_VERSION reads file formats this recipe has not sorted:${unsorted}. Nothing was built. Put each one in audio-demuxers.txt if ffmpeg can get sound out of it, or in left-out-demuxers.txt under its reason."
    fi
}

# configure leaves out a part whose needs are not met with no more than a warning (PNG without zlib, for one), and passes over a name it does not know without a word. So read back what it decided, and stop unless every part asked for is in.
check_parts_are_in() {
    local kind="$1"
    shift
    local missing=""
    local name
    local define
    for name in "$@"
    do
        define="CONFIG_$(echo "${name}_${kind}" | tr '[:lower:]' '[:upper:]')"
        if ! grep -q -E "^#define ${define} 1\$" "$WORK_FOLDER/ffmpeg/config_components.h"
        then
            missing="$missing $name"
        fi
    done
    if [ -n "$missing" ]
    then
        stop "ffmpeg's configure left out, of kind ${kind}:${missing}. Nothing was built. Its reasons are in $WORK_FOLDER/ffmpeg-configure.log and $WORK_FOLDER/ffmpeg/ffbuild/config.log."
    fi
}

check_every_part_is_in() {
    check_parts_are_in decoder $AUDIO_DECODERS $COVER_DECODERS
    check_parts_are_in demuxer $AUDIO_DEMUXERS $COVER_DEMUXERS $JOB_DEMUXERS
    check_parts_are_in parser $AUDIO_PARSERS $COVER_PARSERS
    check_parts_are_in encoder $ENCODERS
    check_parts_are_in muxer $MUXERS
    check_parts_are_in filter $FILTERS
    check_parts_are_in protocol $PROTOCOLS
    check_parts_are_in indev $INPUT_DEVICES
    # The licence text that goes out with the programs is the GPL's, version 2. A part that changed the licence (to version 3, or to "nonfree", which may not be passed on at all) would make that the wrong text.
    if ! grep -q -F '#define FFMPEG_LICENSE "GPL version 2 or later"' "$WORK_FOLDER/ffmpeg/config.h"
    then
        stop "this configuration is no longer GPL version 2 or later: $(grep -F 'define FFMPEG_LICENSE' "$WORK_FOLDER/ffmpeg/config.h")"
    fi
}

# Everything configure switched on, one "kind name" a line: the parts asked for and the ones they brought with them. Kept with the programs so the next ffmpeg version can be compared with this one line by line, and one target's pair with another's. Sorted the same way on every machine.
write_parts_list() {
    sed -n -E 's/^#define CONFIG_([A-Z0-9_]+)_(DECODER|DEMUXER|PARSER|ENCODER|MUXER|FILTER|PROTOCOL|INDEV|OUTDEV|BSF|HWACCEL) 1$/\2 \1/p' "$WORK_FOLDER/ffmpeg/config_components.h" | tr '[:upper:]' '[:lower:]' | LC_ALL=C sort > "$OUTPUT_FOLDER/ffmpeg-parts.txt"
}

# The two programs have to start on a Windows with nothing extra installed. If one asked for a compiler runtime DLL (libwinpthread, libgcc) it would run on the build machine and nowhere else.
check_windows_libraries() {
    local program="$1"
    local library
    local libraries
    libraries="$("${CROSS_PREFIX}objdump" -p "$program" | sed -n -E 's/^[[:space:]]*DLL Name: (.*)$/\1/p' | tr '[:upper:]' '[:lower:]' | sort -u)"
    if [ -z "$libraries" ]
    then
        stop "could not read which libraries $program asks Windows for"
    fi
    for library in $libraries
    do
        case " $WINDOWS_LIBRARIES_ALLOWED " in
            *" $library "*)
                ;;
            *)
                stop "$program asks for $library, which is not on the list of libraries Windows itself has (WINDOWS_LIBRARIES_ALLOWED in this script). If Windows does have it, add it there."
                ;;
        esac
    done
    say "$(basename "$program") asks Windows for: $(echo $libraries)"
}

# Stops unless every library in the list given is one of those allowed, naming every one that is not.
check_libraries_allowed() {
    local program="$1"
    local libraries="$2"
    local allowed="$3"
    local allowed_name="$4"
    local library
    local not_allowed=""
    if [ -z "$libraries" ]
    then
        stop "could not read which libraries $program asks for"
    fi
    for library in $libraries
    do
        case " $allowed " in
            *" $library "*)
                ;;
            *)
                not_allowed="$not_allowed $library"
                ;;
        esac
    done
    if [ -n "$not_allowed" ]
    then
        stop "$program asks for$not_allowed, which is not on the list of libraries every such system has ($allowed_name in this script). It asks for: $(echo $libraries). If every such system does have it, add it there."
    fi
    say "$(basename "$program") asks for: $(echo $libraries)"
}

# The two programs have to start on any Linux. Anything but glibc's own libraries would have to be installed first.
check_linux_libraries() {
    local program="$1"
    local libraries
    local glibc
    libraries="$(readelf --dynamic "$program" | sed -n -E 's/^.*\(NEEDED\).*\[(.*)\]$/\1/p' | LC_ALL=C sort -u)"
    check_libraries_allowed "$program" "$libraries" "$LINUX_LIBRARIES_ALLOWED" LINUX_LIBRARIES_ALLOWED
    # The newest glibc the program asks for is the oldest Linux it starts on. For tools/vendor/README.md.
    glibc="$(objdump -T "$program" | sed -n -E 's/.*GLIBC_([0-9]+\.[0-9]+(\.[0-9]+)?).*/\1/p' | sort -u -V | tail -n 1)"
    say "$(basename "$program") needs glibc $glibc or newer"
}

# The two programs have to start on any Mac with Apple Silicon from macOS 11 on: no library but the system's own, and no newer macOS asked for.
check_macos_program() {
    local program="$1"
    local libraries
    local oldest
    libraries="$(otool -L "$program" | sed -n -E 's/^[[:space:]]+([^[:space:]]+) \(compatibility version.*$/\1/p' | LC_ALL=C sort -u)"
    check_libraries_allowed "$program" "$libraries" "$MACOS_LIBRARIES_ALLOWED" MACOS_LIBRARIES_ALLOWED
    oldest="$(otool -l "$program" | sed -n -E 's/^[[:space:]]*minos[[:space:]]+([0-9.]+)$/\1/p' | LC_ALL=C sort -u)"
    if [ "$oldest" != "$MACOS_OLDEST" ]
    then
        stop "$(basename "$program") says the oldest macOS it starts on is ${oldest:-not given}, and it should be $MACOS_OLDEST"
    fi
    if [ "$(lipo -archs "$program")" != "arm64" ]
    then
        stop "$(basename "$program") is built for $(lipo -archs "$program"), not for Apple Silicon alone"
    fi
    say "$(basename "$program") starts on macOS $oldest and later, on Apple Silicon"
}

# zlib leaves its version in every program that unpacks with it. configure takes the first zlib it finds, and the build machine may have one of its own, so make sure that the one in the programs is the one built above.
check_zlib_is_ours() {
    local program="$1"
    if ! grep -q -a -F " inflate ${ZLIB_VERSION} Copyright" "$program"
    then
        stop "$(basename "$program") does not carry zlib ${ZLIB_VERSION}, the one this script builds, so configure found another zlib somewhere on the build machine. The programs were not kept."
    fi
}

# The licence that has to travel with the programs, with a note on top saying what they were built from.
write_licence() {
    {
        echo "ffmpeg and ffprobe in this folder are FFmpeg ${FFMPEG_VERSION}, built for Ficary from the FFmpeg project's unmodified source with only the parts Ficary uses."
        echo "They include the LAME ${LAME_VERSION} MP3 encoder and zlib ${ZLIB_VERSION}."
        echo
        echo "Source: ${FFMPEG_ADDRESS}"
        echo "        ${LAME_ADDRESS}"
        echo "        ${ZLIB_ADDRESS}"
        echo "How they were built: tools/ffmpeg/build.sh in https://github.com/matalvernaz/ficary"
        echo "The three archives and the recipe are also in ficary-ffmpeg-source.tar, on the release page this download came from."
        echo
        echo "FFmpeg as built here is free software under the GNU General Public License, version 2 or later, which follows. LAME is under the GNU Library General Public License, and zlib under the zlib licence."
        echo
        cat "$WORK_FOLDER/ffmpeg/COPYING.GPLv2"
    } > "$OUTPUT_FOLDER/ffmpeg-LICENSE.txt"
}

# The source of the programs in one file: the three archives as their projects publish them, and this recipe with the workflow that runs it. The GPL asks that whoever hands out a program hands out its source from the same place, so build-windows.yml packs this and puts it beside every Windows download it publishes.
pack_source() {
    local folder_name="ficary-ffmpeg-source"
    local packing_folder="$WORK_FOLDER/$folder_name"
    rm -rf "$packing_folder"
    mkdir -p "$packing_folder/recipe"
    cp "$SOURCES_FOLDER/ffmpeg-${FFMPEG_VERSION}.tar.xz" "$SOURCES_FOLDER/lame-${LAME_VERSION}.tar.gz" "$SOURCES_FOLDER/zlib-${ZLIB_VERSION}.tar.xz" "$packing_folder/"
    cp "$SCRIPT_FOLDER/build.sh" "$SCRIPT_FOLDER/audio-decoders.txt" "$SCRIPT_FOLDER/audio-demuxers.txt" "$SCRIPT_FOLDER/audio-parsers.txt" "$SCRIPT_FOLDER/left-out-demuxers.txt" "$packing_folder/recipe/"
    cp "$SCRIPT_FOLDER/../../.github/workflows/build-ffmpeg.yml" "$packing_folder/recipe/"
    # Names in order, no owner, and the day of the FFmpeg release as every date, so that packing the same recipe twice gives the same file.
    tar --create --file "$OUTPUT_FOLDER/$folder_name.tar" --directory "$WORK_FOLDER" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$(date -u -d "$FFMPEG_RELEASED" +%s)" "$folder_name"
    say "done. In $OUTPUT_FOLDER:"
    echo "$(sha256_of "$OUTPUT_FOLDER/$folder_name.tar")  $OUTPUT_FOLDER/$folder_name.tar"
    tar --list --verbose --file "$OUTPUT_FOLDER/$folder_name.tar"
}

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]
then
    stop "usage: build.sh <windows-x86_64|linux-x86_64|macos-arm64|native|source> <output folder> [<work folder>]"
fi
TARGET="$1"
SCRIPT_FOLDER="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$2"
OUTPUT_FOLDER="$(cd "$2" && pwd)"
WORK_FOLDER_GIVEN="${3:-$OUTPUT_FOLDER/work}"
mkdir -p "$WORK_FOLDER_GIVEN"
WORK_FOLDER="$(cd "$WORK_FOLDER_GIVEN" && pwd)"
SOURCES_FOLDER="$WORK_FOLDER/sources"
DEPENDENCIES_FOLDER="$WORK_FOLDER/dependencies"
# getconf, because a Mac has no nproc.
JOBS="${FFMPEG_BUILD_JOBS:-$(getconf _NPROCESSORS_ONLN)}"

case "$TARGET" in
    windows-x86_64)
        HOST_TRIPLET="x86_64-w64-mingw32"
        CROSS_PREFIX="${HOST_TRIPLET}-"
        PROGRAM_SUFFIX=".exe"
        # Everything the programs need from the compiler goes inside them.
        LINK_FLAGS="-static"
        LAME_CFLAGS=""
        # A Windows program carries the day and hour it was built: the linker writes it in, and strip, which ffmpeg's build runs on each program afterwards, writes it again. Both write this instead when it is set. Fixed, it makes two runs of build-ffmpeg.yml give the same two files, byte for byte, so the pair in tools/vendor can be checked against a fresh run. (The linker's own switch for leaving the time out, --no-insert-timestamp, does not do it: strip puts the time back.) A build made in other folders still differs in a few bytes, because the configure line the programs print for -buildconf names the folders it ran in.
        export SOURCE_DATE_EPOCH="$(date -u -d "$FFMPEG_RELEASED" +%s)"
        ;;
    linux-x86_64)
        if [ "$(uname -s)" != "Linux" ] || [ "$(uname -m)" != "x86_64" ]
        then
            stop "the linux-x86_64 pair is built on an x86_64 Linux machine, and this is $(uname -s) on $(uname -m)"
        fi
        HOST_TRIPLET=""
        CROSS_PREFIX=""
        PROGRAM_SUFFIX=""
        LINK_FLAGS=""
        # LAME's own configure builds it with -O3 -fomit-frame-pointer -ffast-math for this gcc, and with -ffast-math glibc's maths header lets gcc turn LAME's loops of sin, cos, exp and log into calls to libmvec, which the programs may not ask for (LINUX_LIBRARIES_ALLOWED says why). These are LAME's own flags without -ffast-math; given flags of its own, its configure adds none. The Mac's LAME already gets plain -O3, which is what its configure gives Apple's compiler, and Windows has no libmvec, so both keep LAME's own flags.
        LAME_CFLAGS="-O3 -fomit-frame-pointer"
        ;;
    macos-arm64)
        if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]
        then
            stop "the macos-arm64 pair is built on a Mac with Apple Silicon, and this is $(uname -s) on $(uname -m)"
        fi
        HOST_TRIPLET=""
        CROSS_PREFIX=""
        PROGRAM_SUFFIX=""
        # ffmpeg's configure links its utility library with Core Foundation, Core Media and Core Video on every Mac, whatever else is turned off, and there is no switch to stop it. This tells Apple's linker to leave out every library the programs take nothing from, which in this build is those three.
        LINK_FLAGS="-Wl,-dead_strip_dylibs"
        LAME_CFLAGS=""
        # The compiler reads this for LAME and zlib as well as for ffmpeg.
        export MACOSX_DEPLOYMENT_TARGET="$MACOS_OLDEST"
        ;;
    native)
        HOST_TRIPLET=""
        CROSS_PREFIX=""
        PROGRAM_SUFFIX=""
        LINK_FLAGS=""
        LAME_CFLAGS=""
        ;;
    source)
        # Nothing is compiled. The archives are fetched and checked as for a build, then packed with the recipe (pack_source).
        ;;
    *)
        stop "unknown target \"$TARGET\": it is windows-x86_64, linux-x86_64, macos-arm64, native or source"
        ;;
esac

AUDIO_DECODERS="$(read_list audio-decoders.txt)"
AUDIO_DEMUXERS="$(read_list audio-demuxers.txt)"
AUDIO_PARSERS="$(read_list audio-parsers.txt)"
LEFT_OUT_DEMUXERS="$(read_list left-out-demuxers.txt)"

mkdir -p "$SOURCES_FOLDER" "$DEPENDENCIES_FOLDER"
fetch_source "$FFMPEG_ADDRESS" "$FFMPEG_SHA256" "$SOURCES_FOLDER/ffmpeg-${FFMPEG_VERSION}.tar.xz"
fetch_source "$LAME_ADDRESS" "$LAME_SHA256" "$SOURCES_FOLDER/lame-${LAME_VERSION}.tar.gz"
fetch_source "$ZLIB_ADDRESS" "$ZLIB_SHA256" "$SOURCES_FOLDER/zlib-${ZLIB_VERSION}.tar.xz"

if [ "$TARGET" = "source" ]
then
    pack_source
    exit 0
fi

build_lame
build_zlib
configure_ffmpeg
check_every_part_is_in

say "building ffmpeg and ffprobe with $JOBS compilers at once"
cd "$WORK_FOLDER/ffmpeg"
run_logged ffmpeg-make make -j"$JOBS"

FFMPEG_PROGRAM="$WORK_FOLDER/ffmpeg/ffmpeg${PROGRAM_SUFFIX}"
FFPROBE_PROGRAM="$WORK_FOLDER/ffmpeg/ffprobe${PROGRAM_SUFFIX}"
if [ "$TARGET" = "windows-x86_64" ]
then
    check_windows_libraries "$FFMPEG_PROGRAM"
    check_windows_libraries "$FFPROBE_PROGRAM"
else
    if [ "$TARGET" = "linux-x86_64" ]
    then
        check_linux_libraries "$FFMPEG_PROGRAM"
        check_linux_libraries "$FFPROBE_PROGRAM"
    fi
    if [ "$TARGET" = "macos-arm64" ]
    then
        # ffmpeg's build strips each program after linking it, which leaves the signature Apple's linker gave it broken, and a Mac with Apple Silicon will not start a program whose signature is broken. This signs them again, with no identity, as the linker did.
        codesign --force --sign - "$FFMPEG_PROGRAM" "$FFPROBE_PROGRAM"
        check_macos_program "$FFMPEG_PROGRAM"
        check_macos_program "$FFPROBE_PROGRAM"
    fi
    # A native build can simply be run. Its output goes to a file first: head would leave after one line, the program would be stopped for writing the next one, and with pipefail that stops this script.
    "$FFMPEG_PROGRAM" -hide_banner -version > "$WORK_FOLDER/ffmpeg-version.txt"
    "$FFPROBE_PROGRAM" -hide_banner -version > "$WORK_FOLDER/ffprobe-version.txt"
    head -n 1 "$WORK_FOLDER/ffmpeg-version.txt"
    head -n 1 "$WORK_FOLDER/ffprobe-version.txt"
fi

check_zlib_is_ours "$FFMPEG_PROGRAM"
check_zlib_is_ours "$FFPROBE_PROGRAM"

cp "$FFMPEG_PROGRAM" "$FFPROBE_PROGRAM" "$OUTPUT_FOLDER/"
write_parts_list
write_licence

say "done. In $OUTPUT_FOLDER:"
cd "$OUTPUT_FOLDER"
for file in "ffmpeg${PROGRAM_SUFFIX}" "ffprobe${PROGRAM_SUFFIX}" ffmpeg-parts.txt ffmpeg-LICENSE.txt
do
    echo "$(sha256_of "$file")  $file"
done
ls -l "ffmpeg${PROGRAM_SUFFIX}" "ffprobe${PROGRAM_SUFFIX}"
