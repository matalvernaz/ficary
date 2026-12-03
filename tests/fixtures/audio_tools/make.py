"""Makes the sound and cover files in this folder: one short tone in each audio format, three "chapters" shaped like the speech Ficary's voices send back, and a cover in each image type Ficary accepts.

They exist for tests/test_ffmpeg_does_every_job.py, which runs Ficary's audio jobs against the cut-down ffmpeg that the Windows download carries. That ffmpeg cannot write most of these formats, which is why the files are kept here and not made while the test runs.

Run it with a full ffmpeg on PATH (one with libvorbis, libopus, libmp3lame, libgsm, libspeex and libwebp; Debian's and Ubuntu's are):

    python tests/fixtures/audio_tools/make.py

It writes over what is here. The files come out a little different from one ffmpeg version to the next, so only run it to add a format, and then check the test still passes against a full ffmpeg before trusting it against the cut-down one.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# A tone, not silence, so a test can tell real sound came back out. volume=4 lifts ffmpeg's quiet sine to half of full scale.
TONE = "sine=frequency={pitch}:sample_rate={rate}:duration={seconds},volume=4"

# Formats found by a pattern that repeats in the stream, with no header to go by, need a second of sound to be recognised from their content alone. The rest have a header and get half a second.
LONG = 1.0
SHORT = 0.5

# (file name, sample rate, seconds, ffmpeg's output options). Every one is mono.
SOUNDS = [
    ("tone.pcm_s16le.wav", 8000, SHORT, ["-c:a", "pcm_s16le"]),
    ("tone.pcm_u8.wav", 8000, SHORT, ["-c:a", "pcm_u8"]),
    ("tone.pcm_s24le.wav", 8000, SHORT, ["-c:a", "pcm_s24le"]),
    ("tone.pcm_f32le.wav", 8000, SHORT, ["-c:a", "pcm_f32le"]),
    ("tone.pcm_alaw.wav", 8000, SHORT, ["-c:a", "pcm_alaw"]),
    ("tone.pcm_mulaw.wav", 8000, SHORT, ["-c:a", "pcm_mulaw"]),
    ("tone.adpcm_ms.wav", 8000, SHORT, ["-c:a", "adpcm_ms"]),
    ("tone.adpcm_ima.wav", 8000, SHORT, ["-c:a", "adpcm_ima_wav"]),
    ("tone.gsm.wav", 8000, SHORT, ["-c:a", "libgsm_ms"]),
    ("tone.w64", 8000, SHORT, ["-c:a", "pcm_s16le"]),
    ("tone.aiff", 8000, SHORT, ["-c:a", "pcm_s16be"]),
    ("tone.au", 8000, SHORT, ["-c:a", "pcm_mulaw"]),
    ("tone.voc", 8000, SHORT, ["-c:a", "pcm_u8"]),
    ("tone.mp3", 8000, LONG, ["-c:a", "libmp3lame", "-b:a", "16k"]),
    ("tone.mp2", 16000, LONG, ["-c:a", "mp2", "-b:a", "32k"]),
    ("tone.aac", 8000, LONG, ["-c:a", "aac", "-b:a", "16k", "-f", "adts"]),
    ("tone.ac3", 32000, LONG, ["-c:a", "ac3", "-b:a", "32k"]),
    ("tone.eac3", 32000, LONG, ["-c:a", "eac3", "-b:a", "32k"]),
    ("tone.vorbis.ogg", 8000, SHORT, ["-c:a", "libvorbis", "-q:a", "0"]),
    ("tone.opus.ogg", 8000, SHORT, ["-c:a", "libopus", "-b:a", "12k"]),
    ("tone.flac.ogg", 8000, SHORT, ["-c:a", "flac", "-sample_fmt", "s16", "-f", "ogg"]),
    ("tone.speex.ogg", 8000, SHORT, ["-c:a", "libspeex"]),
    ("tone.flac", 8000, SHORT, ["-c:a", "flac", "-sample_fmt", "s16", "-metadata_header_padding", "0"]),
    ("tone.aac.m4a", 8000, SHORT, ["-c:a", "aac", "-b:a", "16k"]),
    ("tone.alac.m4a", 8000, SHORT, ["-c:a", "alac", "-sample_fmt", "s16p"]),
    ("tone.alac.caf", 8000, SHORT, ["-c:a", "alac", "-sample_fmt", "s16p"]),
    ("tone.opus.webm", 8000, SHORT, ["-c:a", "libopus", "-b:a", "12k"]),
    ("tone.vorbis.mka", 8000, SHORT, ["-c:a", "libvorbis", "-q:a", "0"]),
    ("tone.wma", 8000, SHORT, ["-c:a", "wmav2", "-b:a", "24k"]),
    ("tone.wv", 8000, SHORT, ["-c:a", "wavpack"]),
    ("tone.tta", 8000, SHORT, ["-c:a", "tta", "-sample_fmt", "s16"]),
    ("tone.ra", 8000, SHORT, ["-c:a", "real_144", "-f", "rm"]),
    ("tone.adx", 8000, SHORT, ["-c:a", "adpcm_adx"]),
    # Sound alone in the kinds of file that usually hold pictures as well. A voice server may answer in one of them, and Ficary hands ffmpeg whatever was sent. The first build of the cut-down ffmpeg read none of these.
    ("tone.aac.ts", 8000, LONG, ["-c:a", "aac", "-b:a", "16k", "-f", "mpegts"]),
    ("tone.mp2.mpg", 16000, LONG, ["-c:a", "mp2", "-b:a", "32k", "-f", "mpeg"]),
    ("tone.mp3.avi", 8000, LONG, ["-c:a", "libmp3lame", "-b:a", "16k"]),
    ("tone.mp3.flv", 11025, LONG, ["-c:a", "libmp3lame", "-b:a", "16k"]),
    ("tone.mp3.swf", 11025, LONG, ["-c:a", "libmp3lame", "-b:a", "16k"]),
    ("tone.vorbis.nut", 8000, SHORT, ["-c:a", "libvorbis", "-q:a", "0"]),
]

# Sound with a picture inside the file, the way a music file carries its cover: (file name, sample rate, seconds, the sound's options, the picture's). A voice has no use for a picture, but Ficary takes whatever a server sends. The BMP is a kind of picture the cut-down ffmpeg cannot read at all.
SOUNDS_WITH_A_PICTURE = [
    ("tone.with_jpeg.mp3", 8000, LONG, ["-c:a", "libmp3lame", "-b:a", "16k"], ["-c:v", "mjpeg", "-q:v", "8"]),
    ("tone.with_bmp.mp3", 8000, LONG, ["-c:a", "libmp3lame", "-b:a", "16k"], ["-c:v", "bmp"]),
    ("tone.with_png.flac", 8000, SHORT, ["-c:a", "flac", "-sample_fmt", "s16"], ["-c:v", "png"]),
]
# The picture itself: small, since only its being there matters.
PICTURE = "testsrc2=size=32x32:rate=1"

# Shaped like what Microsoft's voices send back and every other voice is converted to: 24 kHz mono MP3 at a constant 48 kbit/s. (file name, pitch, seconds)
CHAPTERS = [
    ("intro.mp3", 440, 0.8),
    ("one.mp3", 330, 1.5),
    ("two.mp3", 550, 1.2),
]

# (file name, ffmpeg's video source, output options). All but the thumbnail are bigger than the 2 KB ffmpeg first looks at, as real covers are. Past that size ffmpeg cannot be sure of a JPEG from its content and goes by its name, and a GIF reaches its decoder in 1 KB pieces that ffmpeg's gif parser has to put back together, a part that can be left out of a build by mistake.
COVERS = [
    ("cover.jpg", "testsrc2=size=240x360:rate=1", ["-frames:v", "1", "-q:v", "4"]),
    ("cover.png", "testsrc2=size=240x360:rate=1,format=rgb24", ["-frames:v", "1"]),
    ("cover_see_through.png", "testsrc2=size=240x360:rate=1,format=rgba,colorchannelmixer=aa=0.5", ["-frames:v", "1"]),
    ("cover.gif", "testsrc2=size=160x240:rate=1", ["-frames:v", "1"]),
    ("cover_moving.gif", "testsrc2=size=120x180:rate=2", ["-frames:v", "3"]),
    ("cover.webp", "testsrc2=size=240x360:rate=1", ["-frames:v", "1", "-c:v", "libwebp", "-quality", "70"]),
    ("cover_lossless.webp", "testsrc2=size=120x180:rate=1", ["-frames:v", "1", "-c:v", "libwebp", "-lossless", "1"]),
    ("cover_see_through.webp", "testsrc2=size=160x240:rate=1,format=rgba,colorchannelmixer=aa=0.5", ["-frames:v", "1", "-c:v", "libwebp", "-quality", "70"]),
    # The size of a site's thumbnail. Its odd width once stopped every audiobook that had one (1.15.2). Handed to the encoder as BGRA because from the usual YUV layout it rounds the width down to 74.
    ("cover_thumbnail.webp", "testsrc2=size=75x100:rate=1,format=bgra", ["-frames:v", "1", "-c:v", "libwebp", "-quality", "70"]),
]

# Leave out the encoder's name and version, so a file only changes when its sound or picture does.
PLAIN = ["-map_metadata", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact", "-flags:v", "+bitexact"]


def run_ffmpeg(arguments, target):
    """Runs ffmpeg and stops with its own words if it fails."""
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *arguments, str(target)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"ffmpeg could not make {target.name}:\n{result.stderr.strip()}")
    print(f"{target.relative_to(HERE)}: {target.stat().st_size} bytes")


def main():
    sounds = HERE / "sounds"
    chapters = HERE / "chapters"
    covers = HERE / "covers"
    for folder in (sounds, chapters, covers):
        folder.mkdir(exist_ok=True)

    for name, rate, seconds, options in SOUNDS:
        tone = TONE.format(pitch=440, rate=rate, seconds=seconds)
        run_ffmpeg(["-f", "lavfi", "-i", tone, "-ac", "1", *options, *PLAIN], sounds / name)

    for name, rate, seconds, sound_options, picture_options in SOUNDS_WITH_A_PICTURE:
        tone = TONE.format(pitch=440, rate=rate, seconds=seconds)
        inputs = ["-f", "lavfi", "-i", tone, "-f", "lavfi", "-i", PICTURE, "-map", "0:a", "-map", "1:v"]
        picture = ["-frames:v", "1", *picture_options, "-disposition:v", "attached_pic"]
        run_ffmpeg([*inputs, "-ac", "1", *sound_options, *picture, *PLAIN], sounds / name)

    for name, pitch, seconds in CHAPTERS:
        tone = TONE.format(pitch=pitch, rate=24000, seconds=seconds)
        options = ["-ac", "1", "-c:a", "libmp3lame", "-b:a", "48k"]
        run_ffmpeg(["-f", "lavfi", "-i", tone, *options, *PLAIN], chapters / name)

    for name, source, options in COVERS:
        run_ffmpeg(["-f", "lavfi", "-i", source, *options, *PLAIN], covers / name)


if __name__ == "__main__":
    main()
