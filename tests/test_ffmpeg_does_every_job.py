"""Every job Ficary gives ffmpeg and ffprobe, run for real through Ficary's own functions.

Why this file exists: the Windows download carries a cut-down ffmpeg that Ficary builds itself (tools/ffmpeg/build.sh), holding only the parts these jobs use. A part left out by mistake shows nowhere until somebody's audiobook fails at its last step. So the workflow that builds that ffmpeg and the workflow that builds the download both run this file against the very programs they are about to ship, by naming their folder in FICARY_FFMPEG_FOLDER. There a missing program is a failure, never a skip. Anywhere else the file runs against the ffmpeg on PATH, and is skipped when there is none.

The sounds, chapters and covers are in tests/fixtures/audio_tools; make.py there says how each was made.

Not reached from here: Piper's conversion (tts_providers/piper.py) runs Piper first, and Piper is not on a build machine. It hands ffmpeg the same arguments as the voice-server conversion below, with a WAV as its input.
"""
import array
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from ficary import tts
from ficary.audio import engine
from ficary.models import Story
from ficary.tts_providers import server

FOLDER_VARIABLE = "FICARY_FFMPEG_FOLDER"
FIXTURES = Path(__file__).parent / "fixtures" / "audio_tools"
PROGRAM_SUFFIX = ".exe" if os.name == "nt" else ""

_folder = os.environ.get(FOLDER_VARIABLE)
if _folder:
    FFMPEG = Path(_folder) / f"ffmpeg{PROGRAM_SUFFIX}"
    FFPROBE = Path(_folder) / f"ffprobe{PROGRAM_SUFFIX}"
else:
    _ffmpeg_on_path = shutil.which("ffmpeg")
    _ffprobe_on_path = shutil.which("ffprobe")
    FFMPEG = Path(_ffmpeg_on_path) if _ffmpeg_on_path else None
    FFPROBE = Path(_ffprobe_on_path) if _ffprobe_on_path else None
    pytestmark = pytest.mark.skipif(
        FFMPEG is None or FFPROBE is None,
        reason=f"needs ffmpeg and ffprobe on PATH, or {FOLDER_VARIABLE} naming the folder they are in",
    )

# The pitch of every test sound, and how far off a decoded one may be. A tone that comes back at its own pitch was really decoded; noise or silence would not be.
TONE_PITCH = 440
PITCH_LEEWAY = 0.10
# Half of full scale going in. Anything under a tenth coming out is not the tone.
QUIETEST_REAL_TONE = 0.1
# Encoders pad what they are given, some by a tenth of a second and more, and WMA comes back a twentieth of a second short.
SECONDS_SHORT_ALLOWED = 0.1
SECONDS_LONG_ALLOWED = 0.25

# (file in fixtures/audio_tools/sounds, seconds of tone it holds). One for each format worth naming: what a voice server might answer with, what people keep sound files in, and a few rare ones to show the rare ones are still there.
SOUNDS = [
    ("tone.pcm_s16le.wav", 0.5),
    ("tone.pcm_u8.wav", 0.5),
    ("tone.pcm_s24le.wav", 0.5),
    ("tone.pcm_f32le.wav", 0.5),
    ("tone.pcm_alaw.wav", 0.5),
    ("tone.pcm_mulaw.wav", 0.5),
    ("tone.adpcm_ms.wav", 0.5),
    ("tone.adpcm_ima.wav", 0.5),
    ("tone.gsm.wav", 0.5),
    ("tone.w64", 0.5),
    ("tone.aiff", 0.5),
    ("tone.au", 0.5),
    ("tone.voc", 0.5),
    ("tone.mp3", 1.0),
    ("tone.mp2", 1.0),
    ("tone.aac", 1.0),
    ("tone.ac3", 1.0),
    ("tone.eac3", 1.0),
    ("tone.vorbis.ogg", 0.5),
    ("tone.opus.ogg", 0.5),
    ("tone.flac.ogg", 0.5),
    ("tone.speex.ogg", 0.5),
    ("tone.flac", 0.5),
    ("tone.aac.m4a", 0.5),
    ("tone.alac.m4a", 0.5),
    ("tone.alac.caf", 0.5),
    ("tone.opus.webm", 0.5),
    ("tone.vorbis.mka", 0.5),
    ("tone.wma", 0.5),
    ("tone.wv", 0.5),
    ("tone.tta", 0.5),
    ("tone.ra", 0.5),
    ("tone.adx", 0.5),
    # Sound alone in kinds of file that usually hold pictures too. The first build of the cut-down ffmpeg read none of these.
    ("tone.aac.ts", 1.0),
    ("tone.mp2.mpg", 1.0),
    ("tone.mp3.avi", 1.0),
    ("tone.mp3.flv", 1.0),
    ("tone.mp3.swf", 1.0),
    ("tone.vorbis.nut", 0.5),
]

# Sound with a picture in the file, the way music files carry their covers. The BMP is a kind of picture the cut-down ffmpeg cannot read at all.
SOUNDS_WITH_A_PICTURE = [
    ("tone.with_jpeg.mp3", 1.0),
    ("tone.with_bmp.mp3", 1.0),
    ("tone.with_png.flac", 0.5),
]

# The kinds of file the reader's background sounds may be (soundscape.library._AUDIO_EXTS), other than WAV, which is played as it is.
READER_SOUNDS = [
    ("tone.vorbis.ogg", 0.5),
    ("tone.opus.ogg", 0.5),
    ("tone.mp3", 1.0),
    ("tone.flac", 0.5),
    ("tone.aac.m4a", 0.5),
    ("tone.alac.m4a", 0.5),
]

# (file in fixtures/audio_tools/covers, width, height). Every image type Ficary accepts as a cover (exporters._COVER_ACCEPTED_TYPES), in each of its common shapes.
COVERS = [
    ("cover.jpg", 240, 360),
    ("cover.png", 240, 360),
    ("cover_see_through.png", 240, 360),
    ("cover.gif", 160, 240),
    ("cover_moving.gif", 120, 180),
    ("cover.webp", 240, 360),
    ("cover_lossless.webp", 120, 180),
    ("cover_see_through.webp", 160, 240),
    # A site's thumbnail. Its odd width once stopped every audiobook that had one (1.15.2).
    ("cover_thumbnail.webp", 75, 100),
]

# The part of ffmpeg that reads each kind of cover in a stock build, as ffprobe names it (format_name). Seen in stock builds of ffmpeg 6.1, 7.1 and 8.1; if a later ffmpeg renames one, this is the place to follow it.
STOCK_COVER_READERS = {
    ".jpg": "image2",
    ".png": "png_pipe",
    ".gif": "gif",
    ".webp": "webp_pipe",
}

# The chapters are 24 kHz mono MP3, like the speech every voice ends up as: (file in fixtures/audio_tools/chapters, seconds).
INTRO = ("intro.mp3", 0.8)
CHAPTER_ONE = ("one.mp3", 1.5)
CHAPTER_TWO = ("two.mp3", 1.2)


@pytest.fixture(autouse=True)
def ficary_uses_the_programs_under_test(monkeypatch):
    """Points every place Ficary looks for ffmpeg at the programs under test: the names tts worked out when it was first imported, and PATH for the code that looks again each time it runs (the voice server's)."""
    if FFMPEG is None or FFPROBE is None:
        return
    monkeypatch.setattr(tts, "FFMPEG", str(FFMPEG))
    monkeypatch.setattr(tts, "FFPROBE", str(FFPROBE))
    monkeypatch.setenv("PATH", str(FFMPEG.parent) + os.pathsep + os.environ.get("PATH", ""))


def probe(path):
    """What ffprobe says about a file: its streams, chapters and format."""
    result = subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_streams", "-show_chapters", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
    )
    assert result.returncode == 0, f"ffprobe could not read {path.name}: {result.stderr.strip()}"
    return json.loads(result.stdout)


def seconds_of(path):
    return float(probe(path)["format"]["duration"])


def streams_of(report, kind):
    return [stream for stream in report["streams"] if stream["codec_type"] == kind]


def read_wav(path):
    """A 16-bit WAV as (sample rate, channels, seconds, loudest sample as a share of full scale, pitch in Hz).

    The pitch is worked out from how often the middle of the sound crosses zero, a tone crossing twice in each cycle. The two ends are left out because encoders pad them with silence.
    """
    with wave.open(str(path), "rb") as sound:
        assert sound.getsampwidth() == 2, f"{path.name} is not 16-bit"
        rate = sound.getframerate()
        channels = sound.getnchannels()
        frame_count = sound.getnframes()
        frames = sound.readframes(frame_count)
    samples = array.array("h")
    samples.frombytes(frames)
    if sys.byteorder == "big":
        samples.byteswap()
    # One channel is enough to judge by.
    samples = samples[::channels]
    if not samples:
        return rate, channels, 0.0, 0.0, 0.0
    loudest = max(abs(sample) for sample in samples) / 32768
    middle = samples[len(samples) // 4:len(samples) * 3 // 4]
    crossings = 0
    for before, after in zip(middle, middle[1:]):
        if (before < 0) != (after < 0):
            crossings += 1
    pitch = crossings / 2 / (len(middle) / rate)
    return rate, channels, frame_count / rate, loudest, pitch


def assert_it_is_the_tone(path, seconds, what):
    """The WAV at ``path`` is the test tone, whole: the right length, loud enough and at its own pitch."""
    rate, channels, length, loudest, pitch = read_wav(path)
    assert seconds - SECONDS_SHORT_ALLOWED <= length <= seconds + SECONDS_LONG_ALLOWED, f"{what} came out {length:.3f} s long, not about {seconds} s"
    assert loudest >= QUIETEST_REAL_TONE, f"{what} came out silent, or nearly (loudest sample {loudest:.3f} of full scale)"
    assert abs(pitch - TONE_PITCH) <= TONE_PITCH * PITCH_LEEWAY, f"{what} came out at {pitch:.0f} Hz, not {TONE_PITCH} Hz"
    return rate, channels


def a_story():
    return Story(id=1, title="The Lighthouse", author="A. Keeper", summary="", url="https://example.com/s/1")


def chapter(fixture):
    name, _seconds = fixture
    return FIXTURES / "chapters" / name


class TestTheProgramsAreThere:
    def test_both_programs_run_and_ficary_finds_them(self):
        assert FFMPEG.is_file(), f"there is no ffmpeg at {FFMPEG}"
        assert FFPROBE.is_file(), f"there is no ffprobe at {FFPROBE}"
        # The check Ficary makes before it starts an audiobook.
        tts._check_ffmpeg()
        # The voice-server and Piper code look ffmpeg up afresh each time.
        found = tts._find_tool("ffmpeg")
        assert os.path.samefile(found, FFMPEG), f"Ficary would run {found}, not the ffmpeg under test"


class TestMakingAnAudiobook:
    def test_a_pause_is_an_mp3_at_the_rate_of_the_speech(self, tmp_path):
        pause = tts._make_silence_clip(tmp_path, 0.4)
        assert pause is not None, "ffmpeg did not make the pause"
        report = probe(pause)
        (sound,) = streams_of(report, "audio")
        # It is joined to the speech without being encoded again, so it has to match it.
        assert sound["codec_name"] == "mp3"
        assert int(sound["sample_rate"]) == tts.AUDIO_SAMPLE_RATE
        assert sound["channels"] == 1
        assert 0.35 <= float(report["format"]["duration"]) <= 0.55

    def test_pieces_are_joined_end_to_end(self, tmp_path):
        pause = tts._make_silence_clip(tmp_path, 0.4)
        joined = tmp_path / "joined.mp3"
        assert tts._concat_mp3s([chapter(CHAPTER_ONE), pause, chapter(CHAPTER_TWO)], joined) is True
        expected = seconds_of(chapter(CHAPTER_ONE)) + seconds_of(pause) + seconds_of(chapter(CHAPTER_TWO))
        assert abs(seconds_of(joined) - expected) <= 0.15
        (sound,) = streams_of(probe(joined), "audio")
        assert sound["codec_name"] == "mp3"

    def test_the_book_has_its_sound_its_chapters_and_its_title(self, tmp_path):
        book = tmp_path / "book.m4b"
        chapters = [(chapter(CHAPTER_ONE), "The First Night"), (chapter(CHAPTER_TWO), "The Second Night")]
        tts.build_m4b(chapters, a_story(), book, intro_file=chapter(INTRO))

        report = probe(book)
        (sound,) = streams_of(report, "audio")
        assert sound["codec_name"] == "aac"
        assert int(sound["sample_rate"]) == tts.AUDIO_SAMPLE_RATE
        assert streams_of(report, "video") == [], "a book made without a cover has a picture in it"

        whole = INTRO[1] + CHAPTER_ONE[1] + CHAPTER_TWO[1]
        assert whole - 0.1 <= float(report["format"]["duration"]) <= whole + 0.4

        titles = [mark["tags"]["title"] for mark in report["chapters"]]
        assert titles == ["Introduction", "The First Night", "The Second Night"]
        starts = [float(mark["start_time"]) for mark in report["chapters"]]
        assert starts[0] == 0.0
        assert abs(starts[1] - seconds_of(chapter(INTRO))) <= 0.05
        assert abs(starts[2] - seconds_of(chapter(INTRO)) - seconds_of(chapter(CHAPTER_ONE))) <= 0.05

        tags = {name.lower(): value for name, value in report["format"]["tags"].items()}
        assert tags["title"] == "The Lighthouse"
        assert tags["artist"] == "A. Keeper"
        assert tags["genre"] == "Audiobook"

    @pytest.mark.parametrize("name, width, height", COVERS, ids=[cover[0] for cover in COVERS])
    def test_the_book_takes_a_cover_of_every_kind_ficary_accepts(self, tmp_path, name, width, height):
        book = tmp_path / "book.m4b"
        chapters = [(chapter(CHAPTER_ONE), "The First Night"), (chapter(CHAPTER_TWO), "The Second Night")]
        tts.build_m4b(chapters, a_story(), book, cover_path=FIXTURES / "covers" / name)

        report = probe(book)
        (picture,) = streams_of(report, "video")
        assert picture["disposition"]["attached_pic"] == 1, "the picture is not marked as the cover"
        assert picture["codec_name"] == "mjpeg"
        assert (picture["width"], picture["height"]) == (width, height)
        # The cover must not cost the book anything else.
        (sound,) = streams_of(report, "audio")
        assert sound["codec_name"] == "aac"
        assert [mark["tags"]["title"] for mark in report["chapters"]] == ["The First Night", "The Second Night"]
        whole = CHAPTER_ONE[1] + CHAPTER_TWO[1]
        assert whole - 0.1 <= float(report["format"]["duration"]) <= whole + 0.4

    @pytest.mark.parametrize("name", [cover[0] for cover in COVERS])
    def test_a_cover_goes_to_the_reader_a_stock_ffmpeg_gives_it(self, tmp_path, name):
        # A build without the usual reader for a kind of cover can still get these pictures into a book, by guessing from their content with every sound format in the running. That is not the road the covers people really have were proven on, so the cut-down ffmpeg is held to the stock one's choice.
        # Under the name Ficary saves a cover as when it makes an audiobook: cover.jpg, cover.png, cover.gif or cover.webp. The name matters, it is what sends a JPEG to image2.
        kind = Path(name).suffix
        cover = tmp_path / f"cover{kind}"
        shutil.copyfile(FIXTURES / "covers" / name, cover)
        result = subprocess.run(
            [str(FFPROBE), "-v", "error", "-show_entries", "format=format_name", "-of", "csv=p=0", str(cover)],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
        )
        assert result.returncode == 0, f"ffprobe could not read {name}: {result.stderr.strip()}"
        reader = result.stdout.strip()
        expected = STOCK_COVER_READERS[kind]
        assert reader == expected, f"{name} was read by ffmpeg's {reader} reader, and a stock ffmpeg reads it with {expected}. The recipe in tools/ffmpeg/build.sh has probably lost a cover reader."


class TestSpeechFromAVoiceServer:
    """A voice server is asked for WAV and may answer in anything. Ficary saves what came under a name that says nothing about its format, so ffmpeg has only the content to go by."""

    @pytest.mark.parametrize("name, seconds", SOUNDS, ids=[sound[0] for sound in SOUNDS])
    def test_an_answer_in_any_format_becomes_a_sample_to_listen_to(self, tmp_path, name, seconds):
        answer = (FIXTURES / "sounds" / name).read_bytes()
        sample = tmp_path / "sample.wav"
        server._write_audio(answer, sample)

        rate, channels = assert_it_is_the_tone(sample, seconds, name)
        assert rate == tts.AUDIO_SAMPLE_RATE
        assert channels == 1
        assert not sample.with_suffix(".server-audio").exists(), "the server's own file was left behind"

    @pytest.mark.parametrize("name, seconds", [("tone.pcm_s16le.wav", 0.5), ("tone.opus.ogg", 0.5)])
    def test_an_answer_becomes_mp3_for_the_book(self, tmp_path, name, seconds):
        answer = (FIXTURES / "sounds" / name).read_bytes()
        speech = tmp_path / "speech.mp3"
        server._write_audio(answer, speech)

        report = probe(speech)
        (sound,) = streams_of(report, "audio")
        assert sound["codec_name"] == "mp3"
        assert int(sound["sample_rate"]) == tts.AUDIO_SAMPLE_RATE
        assert sound["channels"] == 1
        assert seconds - SECONDS_SHORT_ALLOWED <= float(report["format"]["duration"]) <= seconds + SECONDS_LONG_ALLOWED

        # And it is the tone: decode it again the way the reader decodes a sound file.
        decoded, _is_temporary = engine._OpenALBackend._decode_to_wav(None, speech)
        try:
            assert_it_is_the_tone(decoded, seconds, f"{name} as MP3")
        finally:
            decoded.unlink()

    @pytest.mark.parametrize("name, seconds", SOUNDS_WITH_A_PICTURE, ids=[sound[0] for sound in SOUNDS_WITH_A_PICTURE])
    @pytest.mark.parametrize("kept_as", ["speech.mp3", "sample.wav"])
    def test_an_answer_with_a_picture_in_it_becomes_sound_alone(self, tmp_path, name, seconds, kept_as):
        """An MP3 takes a picture along unless told not to, and the download's ffmpeg has no encoder to write one with: without -vn the book's speech failed here."""
        answer = (FIXTURES / "sounds" / name).read_bytes()
        output = tmp_path / kept_as
        server._write_audio(answer, output)

        report = probe(output)
        assert streams_of(report, "video") == [], f"the picture in {name} was kept in {kept_as}"
        (sound,) = streams_of(report, "audio")
        assert int(sound["sample_rate"]) == tts.AUDIO_SAMPLE_RATE
        assert sound["channels"] == 1
        if output.suffix == ".wav":
            assert_it_is_the_tone(output, seconds, f"{name} as WAV")
            return
        decoded, _is_temporary = engine._OpenALBackend._decode_to_wav(None, output)
        try:
            assert_it_is_the_tone(decoded, seconds, f"{name} as MP3")
        finally:
            decoded.unlink()


class TestTheReadersSounds:
    @pytest.mark.parametrize("name, seconds", READER_SOUNDS, ids=[sound[0] for sound in READER_SOUNDS])
    def test_a_sound_file_is_decoded_for_playing(self, tmp_path, name, seconds):
        # Under the name it would have in someone's sounds folder; this job goes by the file's name as well as its content.
        sound_file = tmp_path / name
        shutil.copyfile(FIXTURES / "sounds" / name, sound_file)
        # The step uses nothing of the sound engine but ffmpeg, so it is run without one: there is no sound device on a build machine to make an engine with.
        decoded, is_temporary = engine._OpenALBackend._decode_to_wav(None, sound_file)
        assert decoded is not None, f"ffmpeg could not decode {name}"
        try:
            assert is_temporary is True
            assert_it_is_the_tone(decoded, seconds, name)
        finally:
            decoded.unlink()
