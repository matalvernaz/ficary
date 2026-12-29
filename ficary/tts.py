"""Text-to-speech audiobook generation with character voice mapping."""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import legacy as _legacy
from .models import chapter_display_numbers as _chapter_display_numbers
from .models import format_chapter_heading as _format_chapter_heading

# edge_tts is only required when actually synthesizing audio — importing
# this module (e.g. from the exporters' FFMETADATA escape helper or from
# a unit test) should work without the `audio` optional extra installed.
# The lazy loader below is used by the two call sites that need it.
try:
    import edge_tts as _edge_tts  # noqa: F401
except ImportError:
    _edge_tts = None


def _require_edge_tts():
    global _edge_tts
    if _edge_tts is None:
        try:
            import edge_tts as _m
        except ImportError as exc:
            raise RuntimeError(
                "edge-tts is required for audiobook generation. "
                "Install with: pip install 'ficary[audio]'"
            ) from exc
        _edge_tts = _m
    return _edge_tts


def _find_tool(name):
    """Find ffmpeg/ffprobe — bundled with PyInstaller or on PATH."""
    if getattr(sys, "frozen", False):
        bundled = Path(sys._MEIPASS) / (name + (".exe" if os.name == "nt" else ""))
        if bundled.exists():
            return str(bundled)
    return shutil.which(name) or name


def _run_silent(cmd, **kwargs):
    """``subprocess.run`` with stdin=DEVNULL forced unless overridden.

    Why: ffmpeg/ffprobe inherit the parent process's stdin by default.
    When ficary runs from a console (or in some scripted contexts) the
    child can attempt a blocking read on tty stdin during codec
    negotiation or interactive prompts. On Windows the parent's
    ``terminate()`` can't unstick that read, freezing the audiobook
    render indefinitely. ``stdin=subprocess.DEVNULL`` closes the loophole.

    Every subprocess.run callsite in this module should route through
    here — a callsite that wants its own stdin can still pass
    ``stdin=<...>`` explicitly and override the default.
    """
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(cmd, **kwargs)

from .exporters import (
    _NoteCheckWhereabouts,
    _is_part_marker_divider,
    _story_ornament_tokens,
    strip_note_paragraphs,
)
from .note_sections import NoteRules, note_rules_for_book

logger = logging.getLogger(__name__)

# ── Audio format ──────────────────────────────────────────────────

# The sample rate every piece of an audiobook is made at: Edge's own, and what the silence clips
# are made at. A chapter's pieces are joined by copying (``_concat_mp3s``), so a piece at another
# rate (an 11 kHz voice, a 22 kHz one) made a stream of mixed rates, and the book took its rate
# from whichever piece came first: a book narrated by an 11 kHz voice was encoded at 11 kHz,
# muffling every voice in it, and its MP3 pieces lost their top on the way. Providers that make
# audio at another rate convert to this one.
AUDIO_SAMPLE_RATE = 24000

# The audiobook's AAC bitrate. Edge sends its speech as 48 kbps MP3, which 64 kbps keeps. Voices
# whose provider gives the audio uncompressed (``lossless``: a speech server, Piper) are worth
# more: formant voices like Eloquence make sharp clicks for p and t and bursts of noise for s, and
# at 64 kbps those came out smeared (measured on Eloquence: about 15 dB clean between 2 and 5 kHz
# through the old MP3-then-64k path, about 30 dB at 96k).
AUDIOBOOK_BITRATE = "64k"
AUDIOBOOK_BITRATE_FOR_LOSSLESS_VOICES = "96k"

# ── Voice pools ───────────────────────────────────────────────────

# Narrator voice — calm, clear storytelling voice
NARRATOR_VOICE = "en-US-AriaNeural"

# Character voice pools by detected gender
MALE_VOICES = [
    "en-US-GuyNeural",
    "en-GB-RyanNeural",
    "en-US-ChristopherNeural",
    "en-AU-WilliamMultilingualNeural",
    "en-US-EricNeural",
    "en-GB-ThomasNeural",
    "en-CA-LiamNeural",
    "en-US-RogerNeural",
    "en-IE-ConnorNeural",
    "en-US-SteffanNeural",
    "en-NZ-MitchellNeural",
    "en-US-BrianNeural",
]

FEMALE_VOICES = [
    "en-US-JennyNeural",
    "en-GB-SoniaNeural",
    "en-US-EmmaNeural",
    "en-US-MichelleNeural",
    "en-AU-NatashaNeural",
    "en-GB-LibbyNeural",
    "en-CA-ClaraNeural",
    "en-US-AvaNeural",
    "en-IE-EmilyNeural",
    "en-NZ-MollyNeural",
    "en-IN-NeerjaExpressiveNeural",
    "en-GB-MaisieNeural",
]

NEUTRAL_VOICES = MALE_VOICES + FEMALE_VOICES

# Dialogue attribution verbs → SSML style (for voices that support it)
# Dialogue attribution verbs → prosody adjustments (rate, volume, pitch)
EMOTION_MAP = {
    "whispered": "whisper",
    "murmured": "whisper",
    "muttered": "whisper",
    "hissed": "whisper",
    "shouted": "shout",
    "yelled": "shout",
    "screamed": "shout",
    "bellowed": "shout",
    "exclaimed": "excited",
    "laughed": "cheerful",
    "chuckled": "cheerful",
    "giggled": "cheerful",
    "joked": "cheerful",
    "sobbed": "sad",
    "cried": "sad",
    "wailed": "sad",
    "whimpered": "sad",
    "snapped": "angry",
    "snarled": "angry",
    "growled": "angry",
    "demanded": "angry",
}

# Emotion → edge-tts prosody parameters
EMOTION_PROSODY = {
    "whisper":  {"rate": "-15%", "volume": "-30%", "pitch": "-5Hz"},
    "shout":    {"rate": "+10%", "volume": "+20%", "pitch": "+10Hz"},
    "excited":  {"rate": "+15%", "volume": "+10%", "pitch": "+5Hz"},
    "cheerful": {"rate": "+10%", "volume": "+5%",  "pitch": "+8Hz"},
    "sad":      {"rate": "-20%", "volume": "-10%", "pitch": "-10Hz"},
    "angry":    {"rate": "+10%", "volume": "+15%", "pitch": "-5Hz"},
}


# ── Dialogue parsing ──────────────────────────────────────────────


# Match quoted speech — handles straight, curly, and mixed quote styles.
# Minimum 2 chars so short exclamations ("Hi!", "No!", "Box?") still
# register as dialogue.
_ANY_QUOTE = '[\"\u201c\u201d]'
_DIALOGUE_RE = re.compile(
    rf'{_ANY_QUOTE}(?P<speech>[^\"\u201c\u201d]{{2,}}){_ANY_QUOTE}'
)


def _balance_quotes(text):
    """Strip unbalanced stray quotes that confuse dialogue pairing.

    A single typo like ``leave."`` with no opener (real example: FFN
    13985352 ch.2) shifts every subsequent dialogue/narration pair
    by one quote, so narration ends up tagged as speech and vice-versa
    for the rest of the chapter. This pre-pass classifies each quote
    as opener or closer from its neighbors and drops orphans before
    the dialogue regex runs.
    """
    chars = list(text)
    inside = False
    for i, c in enumerate(chars):
        if c == '\u201c':
            kind = 'open'
        elif c == '\u201d':
            kind = 'close'
        elif c == '"':
            prev = chars[i - 1] if i > 0 else ' '
            nxt = chars[i + 1] if i + 1 < len(chars) else ' '
            looks_open = (
                prev.isspace() and not nxt.isspace()
                and nxt not in ('"', '\u201c', '\u201d')
            )
            looks_close = (
                (not prev.isspace())
                and (nxt.isspace() or nxt in '.,;:!?)]}>' or i == len(chars) - 1)
            )
            if looks_open and not looks_close:
                kind = 'open'
            elif looks_close and not looks_open:
                kind = 'close'
            else:
                kind = 'close' if inside else 'open'
        else:
            continue
        if not inside:
            if kind == 'close':
                # Stray closer with no opener — drop it.
                chars[i] = ''
                continue
            inside = True
        else:
            if kind == 'open':
                # New opener while still inside a quote — previous open
                # never got closed. Drop this orphan; the existing open
                # state will pair with the next true closer.
                chars[i] = ''
                continue
            inside = False
    return ''.join(chars)

# After a closing quote: "dialogue," Name verbed  OR  "dialogue," verbed Name
# Name matches: optional honorific/title ("Mrs.", "Professor", "Aunt", etc.)
# followed by 1–2 proper-noun tokens — OR a pronoun. This keeps titled
# speakers intact ("Mrs. Weasley", "Professor McGonagall") instead of
# splitting them into two fake characters.
_TITLE_PREFIX = (
    r"(?:"
    r"Mr\.?|Mrs\.?|Ms\.?|Miss|Mister|Mistress|"
    r"Dr\.?|Prof\.?|Professor|"
    r"Sir|Lord|Lady|Madam|Madame|Dame|"
    r"Aunt|Auntie|Uncle|Master|"
    r"Captain|Cap|Colonel|Commander|General|Major|Lieutenant|Lt\.?|"
    r"Sergeant|Sgt\.?|Officer|Agent|Detective|"
    r"Headmaster|Headmistress|Auror|Deputy|"
    r"King|Queen|Prince|Princess|Duke|Duchess|Count|Countess|"
    r"Brother|Sister|Father|Mother|Reverend|Cardinal|Bishop"
    r")\s+"
)
# Allow camelcase / mid-word caps / apostrophes so names like McGonagall,
# MacArthur, and O'Brien register as a single proper-noun token.
_PROPER_TOKENS = r"[A-Z][a-zA-Z']*[a-z](?:\s+[A-Z][a-zA-Z']*[a-z])?"
_NAME_PAT = (
    r"(?P<name>"
    rf"(?:{_TITLE_PREFIX})?{_PROPER_TOKENS}"
    r"|"
    r"(?:he|she|they|it|He|She|They|It)"
    r")"
)
# Optional adverb between name and verb (or verb and name). Lowercase
# only so proper nouns ending in -ly ("Sally", "Riley", "Holly") aren't
# swallowed as manner adverbs and stripped from attribution.
_ADVERB_OPT = r"(?:[a-z]+ly\s+)?"
_AFTER_NAME_VERB = re.compile(rf"\s*{_NAME_PAT}\s+{_ADVERB_OPT}(?P<verb>\w+)")
_AFTER_VERB_NAME = re.compile(
    rf"\s*{_ADVERB_OPT}(?P<verb>\w+)\s+{_NAME_PAT}"
    r"(?:\s|[.,;!?])"  # require word boundary after name
)

# Before an opening quote: Name verbed, "dialogue"
_BEFORE_ATTRIB = re.compile(
    r"(?P<name>"
    rf"(?:{_TITLE_PREFIX})?{_PROPER_TOKENS}"
    r")"
    rf'\s+{_ADVERB_OPT}(?P<verb>\w+)\s*,\s*$'
)

# Common attribution verbs. Fanfic writers reach for non-speech verbs
# ("pressed", "nodded", "grinned") to tag dialogue more often than
# traditional fiction, so this list is deliberately broad.
_SPEECH_VERBS = {
    # Canonical speech
    "said", "asked", "replied", "answered", "whispered", "murmured",
    "muttered", "shouted", "yelled", "screamed", "exclaimed", "cried",
    "called", "told", "added", "continued", "began", "suggested",
    "demanded", "insisted", "agreed", "protested", "snapped", "snarled",
    "growled", "laughed", "chuckled", "giggled", "sobbed", "sighed",
    "groaned", "moaned", "hissed", "bellowed", "wailed", "whimpered",
    "stammered", "stuttered", "blurted", "joked", "remarked", "noted",
    "observed", "commented", "declared", "announced", "explained",
    "offered", "interrupted", "repeated", "admitted", "confessed",
    "acknowledged", "rasped", "breathed", "grunted", "stated",
    # Commands / emphasis
    "ordered", "commanded", "barked", "scolded", "warned", "chided",
    "teased", "retorted", "countered", "responded", "intoned",
    "pressed", "prodded", "pushed", "urged", "prompted",
    # Manner
    "drawled", "mumbled", "complained", "whined", "grumbled",
    "gasped", "snorted", "scoffed", "huffed", "sneered", "spat",
    "pleaded", "begged", "prayed", "greeted", "crooned", "cooed",
    "lisped", "spluttered", "babbled", "squeaked", "squealed",
    "piped", "chirped", "quipped", "boasted", "bragged", "promised",
    "vowed", "swore", "confided", "asserted", "argued",
    "cautioned", "reminded", "advised", "counseled", "counselled",
    "encouraged", "lectured", "reproached", "admonished",
    "assured", "reassured", "soothed", "coaxed", "consoled",
    "reasoned", "clarified", "elaborated", "finished", "concluded",
    "corrected", "apologized", "apologised",
    # Fanfic-style verbs — non-verbal actions commonly paired with a
    # quote to attribute it. We accept these to avoid losing speakers
    # like "…" Lee pressed, "…" Harry nodded.
    "nodded", "shook",  # "he shook his head"
    "grinned", "smirked", "smiled", "beamed", "frowned", "grimaced",
    "scowled", "pouted", "blinked", "shrugged", "gestured",
    "nodded", "glared", "motioned",
    "called", "yelled", "crowed", "cackled", "roared",
    "sang", "hummed",
    "wondered", "mused", "speculated", "thought", "pondered",
    "inquired", "queried", "quizzed", "questioned",
    "repeated", "reiterated", "echoed", "parroted",
    "conceded", "conceded", "concurred", "yielded",
    "spoke", "voiced", "uttered", "exhaled", "inhaled",
    "informed", "notified", "instructed", "directed",
    "suggested", "proposed", "recommended",
    "began", "started", "resumed", "ended", "stopped",
    "interjected", "cut", "butted",  # "butted in"
    # Between-dialogue pause verbs — speaker is the same character
    # doing an action between two lines of their own speech:
    # "Hi," Harry paused, "how are you?"
    "paused", "hesitated", "stopped",
    "drawled", "purred", "rumbled",
    "hollered", "whooped",
    "trailed", "faltered", "finished",
    "agreed", "disagreed", "confirmed", "denied",
    "supplied", "volunteered", "ventured",
    "commented", "opined", "noted",
    "acknowledged", "conceded",
    "huffed", "chuckled", "snickered", "tittered",
    "translated", "recited", "dictated", "read",
    "deadpanned", "drawled",
    "accused", "challenged", "defended",
    "soothed",
    # "-ed" narrations that often take dialogue in fanfic
    "breathed", "whispered", "hissed", "growled",
}

# Verbs that genuinely INVERT in English prose — `"...," said Harry` —
# so verb-then-name order safely names the speaker. The broad
# _SPEECH_VERBS set deliberately includes action verbs ("shook",
# "pressed", "nodded") for name-then-verb order, but in verb-then-name
# order those usually take the name as OBJECT: `"...," shook Hermione's
# hand` attributed the line to Hermione. _AFTER_VERB_NAME accepts a
# non-canonical verb only when the name is already a confirmed speaker.
_CANONICAL_SPEECH_VERBS = {
    "said", "asked", "replied", "answered", "whispered", "murmured",
    "muttered", "shouted", "yelled", "screamed", "exclaimed", "cried",
    "called", "added", "continued", "began", "suggested", "demanded",
    "insisted", "agreed", "protested", "snapped", "snarled", "growled",
    "laughed", "chuckled", "giggled", "sobbed", "sighed", "groaned",
    "moaned", "hissed", "bellowed", "wailed", "whimpered", "stammered",
    "stuttered", "blurted", "joked", "remarked", "noted", "observed",
    "commented", "declared", "announced", "explained", "offered",
    "interrupted", "repeated", "admitted", "confessed", "acknowledged",
    "rasped", "breathed", "grunted", "stated", "ordered", "commanded",
    "barked", "warned", "retorted", "countered", "responded", "intoned",
    "urged", "drawled", "mumbled", "complained", "whined", "grumbled",
    "gasped", "snorted", "scoffed", "huffed", "sneered", "spat",
    "pleaded", "begged", "crooned", "cooed", "spluttered", "babbled",
    "squeaked", "squealed", "piped", "chirped", "quipped", "boasted",
    "bragged", "promised", "vowed", "swore", "asserted", "argued",
    "cautioned", "reasoned", "clarified", "elaborated", "finished",
    "concluded", "corrected", "apologized", "apologised", "wondered",
    "mused", "speculated", "pondered", "inquired", "queried", "echoed",
    "conceded", "concurred", "spoke", "crowed", "cackled", "roared",
    "hollered", "whooped", "purred", "rumbled", "deadpanned", "opined",
    "ventured", "supplied", "volunteered", "proposed", "recommended",
    "recited", "interjected", "teased", "soothed", "snickered",
    "tittered", "confirmed", "denied", "disagreed",
}


class Segment:
    """A piece of text to be spoken."""

    def __init__(self, text, speaker=None, emotion=None, scene_break=False):
        self.text = "" if scene_break else text.strip()
        self.speaker = speaker  # None = narrator
        self.emotion = emotion  # SSML style name or None
        # Marker segments don't carry audio of their own — the chapter
        # stitcher substitutes a longer silence clip at their position.
        self.scene_break = scene_break


_PRONOUNS = {"he", "she", "they", "it"}
# Proper-name regex: allows internal caps (McGonagall, MacKenzie, O'Brien)
# and apostrophes. Length ≥ 3 so 2-letter abbreviations (Mr, Dr) are skipped.
# Also matches possessive forms ("Harry's") — _strip_possessive below
# normalizes them before use.
_PROPER_NAME_RE = re.compile(r"\b([A-Z][a-zA-Z']{1,}[a-z])\b")


def _is_possessive(name):
    return name.endswith("'s") or name.endswith("\u2019s")


def _strip_possessive(name):
    if name.endswith("'s") or name.endswith("\u2019s"):
        return name[:-2]
    return name


# Common capitalized English words that regularly appear at sentence
# starts and get falsely detected as character names. Includes vocatives
# inside dialogue and typical narrator interjections.
_SENTENCE_STARTERS = {
    # Articles / demonstratives / pronouns (capitalized sentence-start)
    "The", "This", "That", "These", "Those", "But", "And", "Or",
    "She", "His", "Her", "Him", "They", "Their", "Them", "You", "Your",
    "Our", "Ours", "Its", "It", "We", "Us", "My", "Mine",
    # Adverbs / conjunctions that often start a sentence
    "Then", "When", "Where", "What", "Which", "Who", "Whom", "Whose",
    "Why", "How", "Not", "Now", "Yes", "No",
    "Well", "So", "If", "While", "Since", "Once", "Twice",
    "Perhaps", "Maybe", "Somehow", "Sometimes", "Often", "Always",
    "Never", "Rarely", "Just", "Only", "Only", "Barely",
    "After", "Before", "During", "Until", "Unless",
    "Actually", "Apparently", "Obviously", "Clearly",
    "Most", "Mostly", "Some", "Many", "Few", "All", "Each", "Every",
    "Either", "Neither", "Both",
    "Are", "Is", "Was", "Were", "Be", "Being", "Been",
    "Do", "Does", "Did", "Has", "Have", "Had",
    "Can", "Could", "Will", "Would", "Shall", "Should", "May", "Might",
    "Good", "Bad", "Great", "Nice", "Fine", "Okay", "Right",
    "Hey", "Hi", "Hello", "Oh", "Oi", "Eh", "Ah", "Aha",
    # Common vocatives inside dialogue
    "Boys", "Girls", "Children", "Kids", "Gentlemen",
    "Ladies", "Everyone", "Anyone", "Someone", "Nobody",
    "Friends", "Folks", "Lads", "Lasses", "Guys", "Fellas",
    # Common narrator-side fragments / typos
    "Yeah", "Yep", "Yup", "Nope", "Nah",
    # Short action / verb-ish words often mistaken
    "Run", "Go", "Come", "Stop", "Wait", "Stay", "Look",
    "Dead", "Alive", "Lost", "Found",
    "Head", "Hand", "Back", "Side", "Front",
    "Hook", "Tooth", "Nail", "Book", "Page", "Line", "Chapter",
    # Adjectives/nationalities often capitalised mid-sentence that are
    # not characters by themselves in most fic.
    "French", "English", "Spanish", "Italian", "German", "Russian",
    "Chinese", "Japanese", "American", "British", "Irish", "Scottish",
    "Welsh", "Indian", "African", "European", "Asian",
    "Bulgarian", "Romanian", "Hungarian", "Polish", "Greek",
    # Common HP location nouns that aren't characters
    "Hogwarts", "Gryffindor", "Slytherin", "Ravenclaw", "Hufflepuff",
    "Diagon", "Hogsmeade", "Azkaban",
    # Month / day / holiday names
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
    "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
    "Halloween", "Christmas", "Easter", "Hanukkah", "Diwali",
    "Yule", "Samhain", "Beltane", "Imbolc",
    # Sentence-start prepositions / connectives capitalised mid-narration
    "Behind", "Beside", "Beneath", "Underneath", "Above", "Below",
    "Across", "Among", "Amongst", "Around", "Between", "Beyond",
    "Inside", "Outside", "Toward", "Towards", "Against", "Along",
    "Onto", "Upon", "Within", "Throughout", "Through",
    "Without", "Despite", "Although", "Though", "Whereas",
    # Common interjections / fanfic narration starters
    "Blimey", "Bloody", "Merlin", "Magic", "Magicals", "Mage", "Magical",
    "Earth", "Heaven", "Hell", "God", "Lord",  # vocatives, not characters
    "Box", "Trolley", "Trunk", "Wand", "Owl", "Cake", "Tea",
    "Breathe", "Breath", "Sigh", "Pause",
    "Thank", "Thanks", "Sorry", "Please",
    "Principle", "Aspect", "Charm", "Spell", "Hex", "Jinx", "Curse",
    # Suspect dangling possessives that often start lines
    "I'll", "I'd", "I've", "I'm", "Let", "Let's", "You'll", "You'd",
    "You've", "You're", "We'll", "We'd", "We've", "We're",
    "He'll", "He'd", "He's", "She'll", "She'd", "She's",
    "They'll", "They'd", "They've", "They're", "It'll", "It's",
}

# Honorifics/titles that should NOT be treated as standalone character
# names when resolving a pronoun back to a speaker.
_NAME_SKIP_TITLES = {
    "Mr", "Mrs", "Ms", "Miss", "Mister", "Mistress",
    "Dr", "Prof", "Professor",
    "Sir", "Lord", "Lady", "Madam", "Madame", "Dame",
    "Aunt", "Auntie", "Uncle", "Master",
    "Captain", "Cap", "Colonel", "Commander", "General",
    "Major", "Lieutenant", "Sergeant", "Officer", "Agent", "Detective",
    "Headmaster", "Headmistress", "Auror", "Deputy",
    "King", "Queen", "Prince", "Princess",
    "Duke", "Duchess", "Count", "Countess",
    "Brother", "Sister", "Father", "Mother",
    "Reverend", "Cardinal", "Bishop",
}


def _collect_confirmed_speakers(text):
    """Pre-scan the text for names attributed via explicit speech verbs.

    Returns a set containing both full attribution strings and their
    individual capitalized tokens. The pre-action heuristic later
    filters its candidate names against this set so that capitalized
    common nouns ("Halloween", "Reluctantly", "Magicals", "Behind")
    are rejected when they happen to fall in the action beat before
    a quote.
    """
    confirmed = set()

    def _add(name):
        cleaned = _strip_possessive((name or '').strip().rstrip(",.;:!?"))
        if not cleaned:
            return
        if cleaned in _SENTENCE_STARTERS or cleaned in _NAME_SKIP_TITLES:
            return
        if cleaned.lower() in _PRONOUNS:
            return
        confirmed.add(cleaned)
        for tok in cleaned.split():
            tok_clean = _strip_possessive(tok.rstrip(",.;:!?'\u2019"))
            if (
                tok_clean
                and tok_clean[0].isupper()
                and tok_clean not in _SENTENCE_STARTERS
                and tok_clean not in _NAME_SKIP_TITLES
            ):
                confirmed.add(tok_clean)

    for m in _DIALOGUE_RE.finditer(text):
        after = text[m.end() : m.end() + 80]
        am = _AFTER_NAME_VERB.match(after)
        if am and am.group("verb").lower() in _SPEECH_VERBS:
            _add(am.group("name"))
        am = _AFTER_VERB_NAME.match(after)
        # Canonical verbs only: seeding from the broad set let object
        # names ("..." shook Hermione's hand) poison the confirmed-
        # speaker set that the soft branches then trust.
        if am and am.group("verb").lower() in _CANONICAL_SPEECH_VERBS:
            _add(am.group("name"))
        before = text[max(0, m.start() - 80) : m.start()]
        bm = _BEFORE_ATTRIB.search(before)
        if bm and bm.group("verb").lower() in _SPEECH_VERBS:
            _add(bm.group("name"))
    return confirmed


def parse_segments(text):
    """Split story text into narration and dialogue segments.

    Tracks the last identified speaker so that pronoun-only attribution
    ("she said") and unattributed dialogue in a back-and-forth exchange
    carry forward correctly.
    """
    text = _balance_quotes(text)
    confirmed_speakers = _collect_confirmed_speakers(text)

    segments = []
    pos = 0
    last_speaker = None
    prev_speaker = None  # speaker before last_speaker, for 2-way alternation

    for match in _DIALOGUE_RE.finditer(text):
        # Narration before this dialogue
        pre = text[pos : match.start()].strip()
        if pre:
            segments.append(Segment(pre))

        speech = match.group("speech").strip()
        speaker = None
        emotion = None

        # Try attribution after the quote: "dialogue," Name verbed
        after_text = text[match.end() : match.end() + 80]

        def _resolve_pronoun(pronoun=None):
            """When attribution uses a pronoun, find the nearest name in
            the preceding narration text. Returns a full titled name
            when the match is preceded by an honorific ("Mrs. Weasley",
            "Professor McGonagall") so speakers are not split into a
            spurious "Weasley" character.

            When a pronoun ("he"/"she") is passed, prefer candidates
            whose gender matches — "Hermione called. 'X,' he said."
            should resolve `he` to a male character, not Hermione.
            """
            pronoun_gender = None
            if pronoun:
                p = pronoun.lower()
                if p in ("he", "him", "his", "himself"):
                    pronoun_gender = "male"
                elif p in ("she", "her", "hers", "herself"):
                    pronoun_gender = "female"

            window = text[max(0, match.start() - 200) : match.start()]
            matches = [(m.start(), m.group(1)) for m in _PROPER_NAME_RE.finditer(window)]
            candidates = [
                (pos, n) for pos, n in matches
                if n not in _SENTENCE_STARTERS
                and n not in _NAME_SKIP_TITLES
                and not _is_possessive(n)
            ]
            if not candidates:
                # Fall back to possessive-only context:
                # "Harry's eyes narrowed. 'Hi,' he said." should still
                # resolve the pronoun to Harry.
                candidates = [
                    (pos, n) for pos, n in matches
                    if n not in _SENTENCE_STARTERS
                    and n not in _NAME_SKIP_TITLES
                ]
            if not candidates:
                return last_speaker

            def _titled(pos, name):
                name = _strip_possessive(name)
                preceding = window[max(0, pos - 20):pos].rstrip()
                for title in _NAME_SKIP_TITLES:
                    if preceding.endswith(title) or preceding.endswith(title + "."):
                        return f"{title} {name}"
                return name

            # Gender-aware pick: walk candidates latest-first and return
            # the first whose detected gender matches the pronoun.
            if pronoun_gender:
                for pos, name in reversed(candidates):
                    full = _titled(pos, name)
                    g = _guess_gender_from_name(full)
                    if g == pronoun_gender:
                        return full
                # No gender match — fall through to nearest-name default

            pos, name = candidates[-1]
            return _titled(pos, name)

        def _clean_speaker(raw_name):
            """Normalize a captured speaker name: strip possessive 's,
            reject common sentence starters / bare titles, keep titled
            names intact."""
            if not raw_name:
                return None
            raw_name = _strip_possessive(raw_name.strip())
            # Reject single-word sentence starters / noise
            if raw_name in _SENTENCE_STARTERS:
                return None
            # Reject a bare honorific with no following name
            if raw_name in _NAME_SKIP_TITLES:
                return None
            # If the first word of a multi-word name is a sentence
            # starter ("Not Percy", "Now Harry"), drop the starter —
            # the rest is the real name.
            tokens = raw_name.split()
            while tokens and tokens[0] in _SENTENCE_STARTERS:
                tokens = tokens[1:]
            if not tokens:
                return None
            return " ".join(tokens)

        # Detect post-dialogue attribution. When found, we still need
        # the listener to hear "Harry said", so the attribution text is
        # emitted as its own narrator segment after the dialogue — and
        # `attrib_end` advances so the NEXT iteration's pre-text doesn't
        # re-include the same words (which would confuse the pre-action
        # heuristic below by counting the just-used name again).
        attrib_end = match.end()
        am = _AFTER_NAME_VERB.match(after_text)
        if am and am.group("verb").lower() in _SPEECH_VERBS:
            name = am.group("name")
            verb = am.group("verb").lower()
            if name.lower() not in _PRONOUNS:
                speaker = _clean_speaker(name)
            else:
                speaker = _resolve_pronoun(name)
            emotion = EMOTION_MAP.get(verb)
            attrib_end = match.end() + am.end()

        if not speaker:
            am = _AFTER_VERB_NAME.match(after_text)
            if am and am.group("verb").lower() in _SPEECH_VERBS:
                name = am.group("name")
                verb = am.group("verb").lower()
                if name.lower() not in _PRONOUNS:
                    candidate = _clean_speaker(name)
                    # Non-canonical (action) verbs in verb-then-name
                    # order usually take the name as object — `"...,"
                    # shook Hermione's hand` is not Hermione speaking.
                    # Require the name to be a confirmed speaker before
                    # trusting the inversion.
                    if (
                        verb in _CANONICAL_SPEECH_VERBS
                        or (candidate and candidate in confirmed_speakers)
                    ):
                        speaker = candidate
                else:
                    if verb in _CANONICAL_SPEECH_VERBS:
                        speaker = _resolve_pronoun(name)
                if speaker:
                    emotion = EMOTION_MAP.get(verb)
                    attrib_end = match.end() + am.end()

        if not speaker:
            before_text = text[max(0, match.start() - 80) : match.start()]
            bm = _BEFORE_ATTRIB.search(before_text)
            if bm and bm.group("verb").lower() in _SPEECH_VERBS:
                speaker = _clean_speaker(bm.group("name"))
                emotion = EMOTION_MAP.get(bm.group("verb").lower())

        # Soft post-attribution: "Name verbed [object]" with a non-speech
        # action verb. Accept only when Name is a confirmed speaker
        # elsewhere in the chapter — catches "Sirius ran his hands over
        # his face." and "Hermione motioned to the timid-looking boy."
        # without opening the door to every capitalized common noun.
        if not speaker:
            am = _AFTER_NAME_VERB.match(after_text)
            if am:
                raw_name = am.group("name")
                if raw_name and raw_name.lower() not in _PRONOUNS:
                    cleaned = _clean_speaker(raw_name)
                    if cleaned and cleaned in confirmed_speakers:
                        speaker = cleaned
                        attrib_end = match.end() + am.end()

        # Pre-action attribution — "Ron looked up. 'Trouble?'" — a
        # very common fanfic pattern where the speaker is named in
        # the immediately-preceding narration but without a speech
        # verb. If only one name appears in the action beat, use it.
        # If several do, fall back to the *last sentence's subject*:
        # "Harry grinned at Ron. 'Hi.'" resolves to Harry, not Ron,
        # because the subject of the sentence the quote follows is
        # almost always the speaker in fanfic prose.
        if not speaker:
            pre_text = text[pos : match.start()]
            stripped = pre_text.strip()
            # Skip pre-action when the orphan tail of a previous post-
            # attribution starts mid-sentence ("…cradling Harry."): the
            # only name there is almost always the OBJECT of the prior
            # speaker's action, not the next speaker.
            starts_lower = bool(stripped) and stripped[0].islower()
            if 0 < len(stripped) <= 200 and not starts_lower:
                def _clean_unique(hay):
                    out = []
                    for n in _PROPER_NAME_RE.findall(hay):
                        n = _strip_possessive(n)
                        if n in _SENTENCE_STARTERS or n in _NAME_SKIP_TITLES:
                            continue
                        # Adverbs sneak through the proper-noun regex when
                        # capitalised at sentence start ("Reluctantly,
                        # Sirius passed…"). Drop -ly tokens unless the
                        # name was confirmed elsewhere.
                        if n.endswith("ly") and n not in confirmed_speakers:
                            continue
                        if n not in out:
                            out.append(n)
                    # When at least one confirmed speaker is present,
                    # restrict to confirmed candidates so capitalised
                    # common nouns (Halloween, Magicals, Box, …) don't
                    # win the pre-action lottery.
                    if confirmed_speakers:
                        confirmed_only = [
                            n for n in out if n in confirmed_speakers
                        ]
                        if confirmed_only:
                            return confirmed_only
                    return out

                def _apply_title(hay, candidate):
                    idx = hay.rfind(candidate)
                    if idx < 0:
                        return candidate
                    preceding = hay[max(0, idx - 20):idx].rstrip()
                    for title in _NAME_SKIP_TITLES:
                        if preceding.endswith(title) or preceding.endswith(title + "."):
                            return f"{title} {candidate}"
                    return candidate

                clean_names = _clean_unique(stripped)
                if len(clean_names) == 1:
                    speaker = _apply_title(stripped, clean_names[0])
                elif len(clean_names) >= 2:
                    sentences = [
                        s.strip()
                        for s in re.split(r"(?<=[.!?])\s+", stripped)
                        if s.strip()
                    ]
                    if sentences:
                        last_sent = sentences[-1]
                        last_names = _clean_unique(last_sent)
                        if last_names:
                            # First name in the last sentence ≈ subject
                            speaker = _apply_title(last_sent, last_names[0])

        # Consecutive-quote fallback: if this dialogue has no attribution
        # and the text between it and the previous quote is short OR
        # references the previous speaker by name, it is most likely the
        # same speaker continuing.
        #   "Hi," Hermione said. "Where have you been?"
        #              └── gap mentions "Hermione" → carry forward
        # For pure-whitespace gaps in a two-speaker exchange, alternate
        # between last_speaker and prev_speaker so quick back-and-forth
        # dialogue reads correctly instead of sticking to one voice.
        if not speaker and last_speaker:
            pre_text = text[pos : match.start()]
            stripped = pre_text.strip()
            non_ws = len(stripped)
            has_words = any(c.isalnum() for c in stripped)
            if not has_words and prev_speaker and prev_speaker != last_speaker:
                # No actual words between quotes (pure whitespace or
                # just stray punctuation left over from consumed
                # attribution) and two distinct speakers are in play —
                # alternate between them.
                speaker = prev_speaker
            elif non_ws <= 15:
                speaker = last_speaker
            elif non_ws <= 200:
                # Carry forward when the gap has no OTHER proper name in
                # play — absence of a new character = same speaker
                # continuing. "X said. Y walked in. 'hi'" would wrongly
                # keep X, so this is gated on no other names appearing.
                last_first = last_speaker.split()[0]
                last_tail = last_speaker.split()[-1]
                # Possessives count as "other names present" so an action
                # beat like "…on his cousin Andromeda's home." doesn't
                # silently keep Sirius as speaker when the next line is
                # actually Andromeda. The original strict-non-possessive
                # filter was too generous on long orphan-tail gaps.
                long_orphan_tail = (
                    non_ws > 60 and stripped[:1].islower()
                )
                other_names = [
                    n for n in _PROPER_NAME_RE.findall(stripped)
                    if _strip_possessive(n) not in _SENTENCE_STARTERS
                    and _strip_possessive(n) not in _NAME_SKIP_TITLES
                    and _strip_possessive(n) != last_first
                    and _strip_possessive(n) != last_tail
                    and (long_orphan_tail or not _is_possessive(n))
                ]
                if not other_names:
                    speaker = last_speaker

        if speaker:
            if speaker != last_speaker:
                prev_speaker = last_speaker
            last_speaker = speaker

        # Truly unattributable dialogue — no speaker, no pronoun, no
        # preceding/trailing name. Render it as narrator speech but
        # keep the quote marks so TTS renders it with dialogue-like
        # intonation instead of sounding like plain exposition.
        seg_text = speech
        if speaker is None:
            seg_text = f'"{speech}"'
        segments.append(Segment(seg_text, speaker=speaker, emotion=emotion))
        # If we consumed after-attribution text ("Harry said"), emit it
        # as its own narrator segment so the listener hears it — while
        # keeping pos advanced past it for clean subsequent parsing.
        if attrib_end > match.end():
            attrib_text = text[match.end():attrib_end].strip()
            if attrib_text:
                segments.append(Segment(attrib_text))
        pos = attrib_end

    # Trailing narration
    trailing = text[pos:].strip()
    if trailing:
        segments.append(Segment(trailing))

    return segments


# ── Gender detection ──────────────────────────────────────────────


# Name-based gender detection: suffixes and common overrides.
# Pronoun analysis is unreliable in POV narratives where one gender
# dominates the prose, so we lean on names as the primary signal.
_FEMALE_SUFFIXES = (
    "ella", "anna", "ette", "ine", "elle", "issa", "ina",
    "lia", "ria", "dia", "sia", "nie", "ley", "lie",
)

# Titles and honorifics. Stripped from name parts; gendered variants also
# directly imply a gender (strongest hint — overrides name lookup).
_MALE_TITLES = {
    "mr", "mister", "sir", "lord", "master", "uncle",
    "king", "prince", "duke", "count", "baron", "earl",
    "brother", "father", "bro", "grandpa", "grandfather",
    "headmaster",
}
_FEMALE_TITLES = {
    "mrs", "ms", "miss", "madam", "madame", "lady",
    "mistress", "aunt", "auntie",
    "queen", "princess", "duchess", "countess", "baroness",
    "sister", "mother", "mum", "mom", "grandma", "grandmother",
    "headmistress", "dame",
}
_NEUTRAL_TITLES = {
    "professor", "prof", "doctor", "dr",
    "captain", "cap", "colonel", "commander", "general",
    "major", "lieutenant", "lt", "sergeant", "sgt",
    "officer", "agent", "detective",
    "elder", "senator", "councillor", "mayor",
    "minister", "director", "chief",
    "reverend", "rev", "cardinal", "bishop",
    "auror", "deputy",
}

# ----------------------------------------------------------------
# First-name overrides. These are canonical characters from widely
# written fandoms where the first name alone pins the gender. Kept
# lowercase; names with ambiguous real-world use (e.g. Lee, Morgan,
# Robin) are included ONLY when the fandom dominates usage in
# fanfiction corpora.
# ----------------------------------------------------------------
_FEMALE_NAMES = {
    # Harry Potter
    "hermione", "ginny", "ginevra", "luna", "fleur", "lily", "rose",
    "molly", "lucy", "roxanne", "dominique", "victoire", "audrey",
    "petunia", "marge", "bellatrix", "narcissa", "andromeda",
    "nymphadora", "dora", "tonks", "minerva", "pomona", "poppy",
    "sybill", "sybil", "rolanda", "aurora", "septima", "charity",
    "bathsheda", "dolores", "umbridge", "amelia", "astoria", "daphne",
    "pansy", "millicent", "tracey", "katie", "angelina", "alicia",
    "cho", "romilda", "lavender", "parvati", "padma", "marietta",
    "penelope", "queenie", "porpentina", "tina", "olympe", "perenelle",
    "hestia", "rita", "hannah", "susan", "megan", "ariana", "kendra",
    "gabrielle", "apolline", "ivy", "alicia", "vernity", "fluer",
    "hedwig", "mrs.norris", "nagini", "myrtle", "mrytle",
    "hooch", "sprout", "pomfrey", "sinistra", "vector", "burbage",
    "babbling", "skeeter", "mcgonagall", "trelawney",
    # Worm (Parahumans)
    "taylor", "lisa", "tattletale", "bitch", "rachel", "dinah",
    "skitter", "weaver", "amy", "panacea", "vicky", "victoria",
    "aisha", "imp", "riley", "bonesaw", "emma",
    "madison", "sophia", "shadowstalker", "missy", "vista",
    "theresa", "alexandria", "rebecca", "contessa", "fortuna",
    "ciara", "valkyrie", "cauldron", "bakuda", "purity",
    "noelle", "sundancer", "marissa", "narwhal",
    # Buffy / Angel
    "buffy", "willow", "dawn", "faith", "anya", "tara", "cordelia",
    "kendra", "darla", "drusilla", "harmony", "glory",
    # note: Buffy's "Fred" (Winifred Burkle) is F but collides with HP's
    # Fred Weasley (M) — HP dominance in fanfic corpora wins, so "fred"
    # is in _MALE_NAMES only. Buffy fic using Winifred's nickname will
    # need manual voice-map override.
    "winifred",
    "joyce", "jenny", "kate", "lilah", "eve",
    # Game of Thrones / ASOIAF
    "arya", "sansa", "cersei", "catelyn", "daenerys", "dany",
    "margaery", "shae", "ygritte", "brienne", "melisandre",
    "myrcella", "gilly", "lysa", "olenna", "ellaria", "missandei",
    "yara", "asha", "osha",
    # Lord of the Rings
    "eowyn", "arwen", "galadriel", "rosie", "lobelia",
    # Percy Jackson / Riordan
    "annabeth", "thalia", "hazel", "rachel", "silena", "bianca",
    "calypso", "piper",  # already above
    "clarisse", "zoe", "reyna", "drew", "artemis", "aphrodite",
    "athena", "hera", "persephone", "demeter", "hestia",
    # Marvel (MCU / 616)
    "natasha", "wanda", "pepper", "jane", "darcy", "peggy",
    "nebula", "gamora", "mantis", "okoye", "shuri", "nakia",
    "ramonda", "valkyrie",  # name collision with Worm ok
    "carol", "maria", "monica", "jessica", "kamala", "ava",
    "hope", "yelena", "melina", "morgan",  # morgan stark
    "may", "mj", "michelle", "liz", "betty",
    # DC
    "diana", "lois", "selina", "barbara", "kara", "harley",
    "ivy", "donna", "cassandra", "stephanie", "zatanna",
    "raven", "starfire", "koriand'r", "mera", "iris",
    # Naruto
    "sakura", "hinata", "ino", "tenten", "temari", "kushina",
    "tsunade", "anko", "kurenai", "konan", "mei", "mebuki",
    "karin", "shizune",
    # Bleach
    "rukia", "orihime", "yoruichi", "rangiku", "momo", "hinamori",
    "nemu", "soifon", "unohana", "nanao", "isane", "kiyone",
    "retsu", "neliel", "nel", "harribel", "apacci", "mila",
    # One Piece
    "nami", "robin", "boa", "hancock", "nico", "vivi", "shirahoshi",
    "carrot", "reiju", "tashigi", "hina", "perona", "tsuru",
    # Fullmetal Alchemist
    "winry", "riza", "hawkeye", "izumi", "lan", "lanfan", "mei",
    # Miscellaneous common / fantasy
    "alice", "claire", "eve", "grace", "iris", "jane", "joy",
    "kate", "mae", "may", "faith", "hope", "dawn", "willow",
    "joan", "ann", "beth", "ruth", "jean", "nell", "fern",
    "rachel", "lillian", "madison", "morgan", "misty",
    "sarah", "mary", "nancy", "helen", "karen", "wendy",
    "janet", "robin", "amber", "crystal", "heather", "brooke",
    "paige", "quinn", "phoebe", "sansa", "piper",
    "emma", "olivia", "sophia", "ava", "mia", "isabella",
    "charlotte", "amelia", "harper", "evelyn", "abigail",
    "emily", "elizabeth", "avery", "sofia", "ella", "madison",
    "scarlett", "victoria", "aria", "grace", "chloe", "camila",
    "penelope", "riley", "zoey", "nora", "lily", "eleanor",
    "hannah", "lillian", "addison", "aubrey", "ellie", "stella",
    "natalie", "zoe", "leah", "hazel", "violet", "aurora",
    "savannah", "audrey", "brooklyn", "bella", "claire", "skylar",
    "lucy", "paisley", "everly", "anna", "caroline", "nova",
    "genesis", "emilia", "kennedy", "samantha", "maya", "willow",
    "kinsley", "naomi", "aaliyah", "elena", "sarah", "ariana",
    "allison", "gabriella", "alice", "madelyn", "cora", "ruby",
    "eva", "serenity", "autumn", "adeline", "hailey", "gianna",
    "valentina", "isla", "eliana", "quinn", "nevaeh", "ivy",
    "sadie", "piper", "lydia", "alexa", "josephine", "emery",
    "julia", "delilah", "arianna", "vivian", "kaylee", "sophie",
    "brielle", "madeline", "peyton", "rylee", "clara", "hadley",
    "melanie", "mackenzie", "reagan", "adalynn", "liliana",
    "aubree", "jade", "katherine", "isabelle", "natalia", "raelynn",
    "maria", "athena", "ximena", "arya",  # already above
}

_MALE_NAMES = {
    # Harry Potter — main cast
    "harry", "ron", "ronald", "draco", "james", "albus", "sirius",
    "remus", "severus", "neville", "dean", "seamus", "oliver",
    "cedric", "viktor", "lucius", "regulus", "kingsley", "rufus",
    "cornelius", "horace", "alastor", "filius", "gilderoy",
    "percy", "fred", "george", "arthur", "bill", "charlie",
    "hagrid", "rubeus", "voldemort", "tom", "riddle",
    "colin", "dennis", "peter", "pettigrew", "wormtail",
    "padfoot", "prongs", "moony", "hadrian",
    "igor", "karkaroff", "barty", "bartemius", "crouch",
    "dudley", "vernon", "quirrell", "quirinus",
    "aberforth", "gellert", "grindelwald", "argus", "filch",
    "bane", "firenze", "grawp", "dobby", "kreacher",
    "rodolphus", "rabastan", "evan", "rosier", "antonin",
    "dolohov", "walden", "macnair", "corban", "yaxley",
    "amycus", "augustus", "rookwood", "thorfinn", "rowle",
    "scrimgeour", "scabior", "fenrir", "greyback", "travers",
    "dedalus", "diggle", "elphias", "mundungus", "fletcher",
    "lee", "jordan",  # Lee Jordan — Fred & George's friend
    "blaise", "zabini", "theodore", "nott", "gregory", "goyle",
    "vincent", "crabbe", "marcus", "flint", "terry", "boot",
    "michael", "corner", "anthony", "goldstein", "ernie",
    "macmillan", "justin", "finch-fletchley", "zacharias",
    "smith", "wayne", "moon", "roger", "davies", "adrian",
    "pucey", "miles", "bletchley", "cormac", "mclaggen",
    "kevin", "entwhistle", "rolf", "newt", "newton", "theseus",
    "scamander", "graves", "jacob", "kowalski", "credence",
    "ollivander", "xenophilius", "ludo", "bagman", "ludovic",
    "augustus", "broderick", "bode", "sturgis", "podmore",
    "michael", "gibbon", "jugson", "selwyn", "nicolas", "flamel",
    "aberforth", "ignotus", "cadmus", "antioch", "peverell",
    "salazar", "godric", "wulfric", "percival", "brian",
    "teddy", "ted", "fabian", "gideon", "prewett", "marius",
    # Marauders / Weasley / misc shortenings
    "moony", "wormy", "padfoot", "prongs",
    # Worm / Parahumans
    "brian", "grue", "alec", "regent",
    "jeff", "clockblocker", "dean", "gallant", "carlos",
    "aegis", "chris", "armsmaster", "colin",
    "legend", "keith", "scion", "eidolon", "hero",
    "myrddin", "accord", "lung", "kaiser", "hookwolf",
    "stormtiger", "crusader", "krieg",
    "oni_lee", "uber", "leet", "skidmark", "mush",
    "aster", "theo", "coil", "calvert",
    # Buffy / Angel
    "xander", "giles", "rupert", "angel", "angelus", "spike",
    "william", "oz", "riley", "wesley", "gunn", "connor",
    "lorne", "doyle", "graham", "forrest",
    # Game of Thrones / ASOIAF
    "eddard", "ned", "robb", "jon", "bran", "rickon", "theon",
    "tyrion", "jaime", "tywin", "joffrey", "tommen", "stannis",
    "renly", "robert", "rhaegar", "viserys", "aemon", "aegon",
    "samwell", "sam", "gendry", "jorah", "tormund", "ramsay",
    "roose", "walder", "littlefinger", "petyr", "baelish",
    "varys", "bronn", "sandor", "gregor", "podrick", "edmure",
    "robin", "davos", "beric", "thoros", "mance", "jeor",
    # Lord of the Rings
    "frodo", "sam", "samwise", "merry", "meriadoc", "pippin",
    "peregrin", "gandalf", "mithrandir", "aragorn", "elessar",
    "legolas", "gimli", "boromir", "faramir", "denethor",
    "theoden", "eomer", "elrond", "celeborn", "thranduil",
    "saruman", "sauron", "bilbo", "gollum", "smeagol",
    "beorn", "radagast", "balin", "thorin", "dwalin", "oin",
    "gloin", "fili", "kili", "bofur", "bombur", "bifur",
    # Percy Jackson
    "percy", "grover", "luke", "chiron", "tyson", "nico",
    "jason", "leo", "frank", "malcolm", "connor", "travis",
    "will", "apollo", "ares", "zeus", "poseidon", "hades",
    "hermes", "hephaestus", "dionysus",
    # Marvel (MCU / 616)
    "tony", "steve", "bucky", "thor", "loki", "clint", "bruce",
    "stephen", "vision", "sam", "rhodey", "rhodes", "peter",
    "miles", "matt", "wade", "logan", "scott", "hank",
    "charles", "erik", "kurt", "bobby", "warren", "remy",
    "victor", "tchalla", "killmonger", "thanos", "nick", "fury",
    "phil", "coulson", "happy", "ned", "flash", "eugene",
    "johnny", "ben", "reed", "doc", "norman", "harry",  # already
    "eddie", "kraven", "vulture", "electro", "sandman",
    "mysterio", "quentin", "beck",
    # DC
    "bruce", "clark", "diana_m",  # Diana = F
    "arthur", "wally", "dick", "jason", "tim", "damian",
    "barry", "hal", "john_stewart", "kyle", "oliver",
    "lex", "joker", "riddler", "penguin", "oswald",
    # Naruto / Bleach / One Piece
    "naruto", "sasuke", "kakashi", "itachi", "obito", "madara",
    "minato", "jiraiya", "iruka", "shikamaru", "choji", "neji",
    "lee",  # Rock Lee — already covered
    "gaara", "kankuro", "kiba", "shino", "sai", "yamato",
    "orochimaru", "hashirama", "tobirama", "hiruzen", "asuma",
    "ichigo", "renji", "byakuya", "uryu", "chad", "sado", "aizen",
    "luffy", "zoro", "sanji", "usopp", "ace", "sabo",
    # Generic / modern / classic
    "jack", "john", "max", "ben", "tom", "dan", "bob", "jim",
    "brian", "kevin", "mark", "paul", "sean", "adam", "carl",
    "eric", "greg", "hugh", "ian", "karl", "leon", "neil",
    "owen", "alan", "chad", "luke", "finn", "ross", "kurt",
    "seth", "michael", "micheal", "danny", "robert", "william",
    "richard", "edward", "henry", "charles", "david", "joseph",
    "frank", "ray", "cole", "ryan", "nathan", "nathaniel",
    "zachary", "christopher", "christian", "christophe",
    "andrew", "joshua", "matthew", "daniel", "anthony",
    "thomas", "joseph", "steven", "stephen", "kenneth",
    "edward", "timothy", "jason", "jeffrey", "scott",
    "benjamin", "samuel", "raymond", "patrick", "alexander",
    "jack", "dennis", "jerry", "tyler", "aaron", "jose",
    "henry", "adam", "douglas", "nathan", "zachary", "walter",
    "kyle", "harold", "carl", "arthur", "roger", "lawrence",
    "terry", "albert", "jesse", "dylan", "bryan", "joe",
    "jordan", "billy", "bruce", "russell", "ronald",
    "philip", "craig", "alan", "shawn", "gary", "gerald",
    "bobby", "johnny", "ricky", "tony", "tommy", "louis",
    "wayne", "roy",
    # Pet/shortened fanfic-common
    "noah", "liam", "ethan", "mason", "caleb", "colton",
    "hunter", "owen", "wyatt", "grayson", "levi", "ezra",
    "jaxon", "asher", "carter", "landon", "blake",
}


# Single-gender canonical SURNAMES. Used when the speaker string has no
# first name (e.g. the text tags them as just "Snape" or "McGonagall").
# Only list surnames where ALL canonical characters with that surname
# share one gender — ambiguous family names (Weasley, Potter, Malfoy,
# Stark, Black) are deliberately omitted.
_MALE_SURNAMES = {
    "snape", "dumbledore", "hagrid", "voldemort", "riddle",
    "filch", "slughorn", "lockhart", "moody", "flitwick",
    "kingsley", "shacklebolt", "scrimgeour", "fudge",
    "diggory", "krum", "ollivander", "xenophilius",
    "grindelwald", "flamel", "dolohov", "yaxley", "greyback",
    "pettigrew", "wormtail", "scabior", "bagman",
    "quirrell", "karkaroff",
    "gandalf", "aragorn", "legolas", "gimli", "elrond",
    "saruman", "sauron", "bilbo", "frodo", "samwise",
    "skywalker",  # ambiguous across Star Wars — but fic usage = Luke dominant
    "kakashi", "itachi", "jiraiya", "orochimaru",
    "naruto", "sasuke",
    "grue", "regent", "armsmaster", "coil",
}
_FEMALE_SURNAMES = {
    "mcgonagall", "umbridge", "pomfrey", "sprout", "hooch",
    "trelawney", "sinistra", "vector", "burbage", "skeeter",
    "bones", "delacour", "granger", "greengrass",
    "parkinson", "bulstrode", "johnson", "spinnet", "bell",
    "chang", "vane", "brown", "patil", "norris",  # Mrs. Norris
    "tonks", "maxime", "pince", "padma",
    "galadriel", "arwen", "eowyn",
    "panacea",  # always Amy Dallon in Worm
    "skitter",  # always Taylor Hebert in Worm
    "tattletale",  # always Lisa Wilbourn in Worm
    "targaryen",  # ambiguous but Daenerys dominant in fic — skip
}
_FEMALE_SURNAMES.discard("targaryen")  # explicit: surname is ambiguous


def _strip_titles(parts):
    """Strip leading honorifics/titles from a name's words.

    Returns (remaining_parts, gender_hint_or_None). Gendered titles
    (Mr., Mrs., Aunt, Sir, Lady, …) set the hint; neutral titles
    (Professor, Doctor, Captain, …) are stripped without a hint.
    """
    hint = None
    cleaned = list(parts)
    while cleaned:
        token = cleaned[0].lower().rstrip(".,:;!?'\u2019")
        if token in _MALE_TITLES:
            hint = hint or "male"
            cleaned = cleaned[1:]
        elif token in _FEMALE_TITLES:
            hint = hint or "female"
            cleaned = cleaned[1:]
        elif token in _NEUTRAL_TITLES:
            cleaned = cleaned[1:]
        else:
            break
    return cleaned, hint


def _guess_gender_from_name(name):
    """Heuristic gender from a full speaker name string.

    Priority: gendered title > first-name lookup > canonical surname
    lookup > suffix heuristics. Returns None when ambiguous.
    """
    parts = name.split()
    if not parts:
        return None

    parts, title_hint = _strip_titles(parts)
    if title_hint:
        return title_hint

    if not parts:
        return None

    first = parts[0].lower().rstrip(".,:;!?'\u2019")
    last = parts[-1].lower().rstrip(".,:;!?'\u2019") if len(parts) > 1 else None

    if first in _FEMALE_NAMES:
        return "female"
    if first in _MALE_NAMES:
        return "male"

    # Canonical single-gender surname — only used when first name is
    # unknown (avoid overriding a known first name with a weaker signal).
    if last and last in _FEMALE_SURNAMES:
        return "female"
    if last and last in _MALE_SURNAMES:
        return "male"
    # If the speaker is tagged with JUST a surname (single token), check it.
    if first in _FEMALE_SURNAMES:
        return "female"
    if first in _MALE_SURNAMES:
        return "male"

    # Suffix heuristics on the first name
    if first.endswith(_FEMALE_SUFFIXES) or first.endswith("a"):
        return "female"

    # Names ending in hard consonants tend male
    if first.endswith(("ck", "rd", "ld", "rt", "rn", "us", "or", "er", "on")):
        return "male"

    return None  # ambiguous


def consolidate_speakers(speaker_counts):
    """Merge short and long name variants referring to the same
    character within a single story.

    Input:  dict / Counter of {speaker_name: count}
    Output: (canonical_name_map, merged_counts)
      - canonical_name_map: {original_name: canonical_name}
      - merged_counts: {canonical_name: total_count} (after merging)

    Rules:
    - Strip possessive "'s" (already done upstream, but done again
      defensively).
    - For each single-word speaker (e.g. "Ron"), if there is EXACTLY
      one multi-word speaker whose first OR last word matches it,
      merge the short form into the long form (e.g. "Ron" +
      "Ron Weasley" → "Ron Weasley"). The long form wins because it
      disambiguates.
    - Last-name merging is skipped when the surname is ambiguous
      (Weasley, Potter, Black, etc. — families with multiple members).
    """
    # Surnames where multiple canonical characters share them — never
    # merge on this basis alone.
    AMBIGUOUS_SURNAMES = {
        "weasley", "potter", "malfoy", "black", "longbottom",
        "granger", "dursley", "stark", "targaryen", "lannister",
        "baratheon", "tully", "tyrell", "greyjoy", "bolton",
        "parkinson", "greengrass", "scamander",
    }

    # Pre-pass: collapse punctuation/title-spelling variants of the same
    # name ("Mr. Dumbledore" ↔ "Mr Dumbledore") so they don't survive as
    # two distinct speakers with two different voices.
    def _norm_key(name):
        tokens = name.split()
        stripped, _ = _strip_titles(tokens)
        return tuple(t.lower().rstrip(".,:;!?'\u2019") for t in stripped)

    variant_groups = {}  # norm_key → [(name, count), ...]
    for name, cnt in speaker_counts.items():
        clean = _strip_possessive(name).strip()
        key = _norm_key(clean)
        if not key:
            continue
        variant_groups.setdefault(key, []).append((clean, cnt))

    # Canonical spelling per group: highest-count variant, preferring
    # the one with a period in its title ("Mr. Dumbledore" over "Mr
    # Dumbledore") on ties.
    variant_canon = {}  # any_variant → canonical_variant
    for key, variants in variant_groups.items():
        if len(variants) == 1:
            variant_canon[variants[0][0]] = variants[0][0]
            continue
        variants.sort(key=lambda x: (-x[1], 0 if "." in x[0] else 1))
        winner = variants[0][0]
        for v, _c in variants:
            variant_canon[v] = winner

    canonical = {}
    # Build candidate map: short-name → list of (long_name, count)
    by_first = {}
    by_last = {}
    multi_word = []
    for name, cnt in speaker_counts.items():
        clean = _strip_possessive(name).strip()
        clean = variant_canon.get(clean, clean)
        tokens = clean.split()
        if len(tokens) == 1:
            continue
        # Strip leading titles when indexing so "Mrs. Weasley" indexes
        # as both "Mrs" (title) and "Weasley".
        stripped_tokens, _ = _strip_titles(tokens)
        if not stripped_tokens:
            continue
        first = stripped_tokens[0]
        last = stripped_tokens[-1] if len(stripped_tokens) > 1 else None
        multi_word.append((clean, cnt, first, last))
        by_first.setdefault(first, []).append((clean, cnt))
        if last and last != first:
            by_last.setdefault(last, []).append((clean, cnt))

    for name, cnt in speaker_counts.items():
        clean = _strip_possessive(name).strip()
        clean = variant_canon.get(clean, clean)
        tokens = clean.split()
        if len(tokens) > 1:
            canonical[name] = clean
            continue
        # Single-word speaker. Try to merge into a multi-word variant.
        token = tokens[0]
        token_low = token.lower()
        first_matches = by_first.get(token, [])
        last_matches = by_last.get(token, [])
        # If surname is ambiguous and token is that surname, don't merge
        if token_low in AMBIGUOUS_SURNAMES and not first_matches:
            canonical[name] = clean
            continue
        # Prefer first-name matches (more specific) — merge if exactly 1
        if len(first_matches) == 1:
            canonical[name] = first_matches[0][0]
        elif len(last_matches) == 1 and token_low not in AMBIGUOUS_SURNAMES:
            canonical[name] = last_matches[0][0]
        else:
            canonical[name] = clean

    merged = Counter()
    for name, cnt in speaker_counts.items():
        merged[canonical[name]] += cnt

    return canonical, merged


def detect_character_genders(full_text, characters):
    """Detect gender using name heuristics first, pronouns as fallback."""
    genders = {}
    lower = full_text.lower()
    either_re = re.compile(r"\b(?:he|him|his|himself|she|her|hers|herself)\b")

    for name in characters:
        # Try name-based detection first (most reliable)
        name_gender = _guess_gender_from_name(name)
        if name_gender:
            genders[name] = name_gender
            continue

        # Fallback: first pronoun after each name mention
        male_score = 0
        female_score = 0
        for m in re.finditer(re.escape(name), full_text):
            after = lower[m.end() : m.end() + 60]
            pm = either_re.search(after)
            if pm:
                word = pm.group()
                if word in ("he", "him", "his", "himself"):
                    male_score += 1
                else:
                    female_score += 1

        if male_score > female_score:
            genders[name] = "male"
        elif female_score > male_score:
            genders[name] = "female"
        else:
            genders[name] = "neutral"

    return genders


# ── Voice mapping ─────────────────────────────────────────────────


class VoiceMapper:
    """Assigns and persists character → voice mappings.

    The mapper picks each character a voice from the candidate pool —
    by default the legacy edge-only ``MALE_VOICES`` / ``FEMALE_VOICES``
    constants (so behavior matches pre-2.2.0 unless callers opt in),
    but ``set_voice_pool`` lets the audiobook generator install a
    richer per-character pool built from the user's enabled providers,
    accent map, and (when LLM analysis ran) character-profile metadata.

    Voice ids written into the map JSON are now namespaced as
    ``provider:short_name``. Pre-2.2.0 maps with bare short_names are
    auto-prefixed with ``edge:`` on read so existing per-story
    mappings keep resolving.
    """

    def __init__(self, map_path=None):
        self.map_path = Path(map_path) if map_path else None
        self.mapping = {}  # character name → voice id ("provider:short_name")
        self._male_idx = 0
        self._female_idx = 0
        self._neutral_idx = 0
        # Default candidate lists — fed by the legacy edge-only
        # constants. ``set_voice_pool`` overrides to provide the
        # per-character pools the multi-provider / accent-aware
        # audiobook pipeline computes.
        self._fallback_male = [_namespace_legacy(v) for v in MALE_VOICES]
        self._fallback_female = [_namespace_legacy(v) for v in FEMALE_VOICES]
        self._fallback_neutral = [_namespace_legacy(v) for v in NEUTRAL_VOICES]
        self._per_character_pool: dict[str, list[str]] = {}
        # Round-robin cursor keyed by *pool identity* rather than by
        # character. Earlier shape used per-character indices that all
        # started at 0, so two characters sharing the same locale/gender
        # filter collapsed onto the same first voice — every male en-GB
        # speaker came out as the same Edge voice. Keying by the tuple
        # of voices in the pool means characters sharing a pool advance
        # through it together, distinct pools advance independently.
        self._pool_idx: dict[tuple[str, ...], int] = {}
        if self.map_path and self.map_path.exists():
            try:
                raw = json.loads(self.map_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError(
                        f"expected character names and voices, found a {type(raw).__name__}"
                    )
            except (OSError, ValueError) as exc:
                # ValueError covers bad JSON, a file that is not UTF-8 (a
                # UTF-16 save from Notepad) and the wrong shape. Any of
                # them used to escape as an exception and end the render.
                #
                # Quarantine the unreadable file rather than letting the
                # next save() silently overwrite a user-edited map that
                # had a typo. Voice consistency across a long fic is
                # part of how a listener tracks who's speaking, so
                # losing the map is a real regression — leaving a
                # ``.corrupt-<ts>.json`` sidecar lets the user (or
                # support) recover whatever survived the corruption.
                logger.warning("Voice map unreadable (%s); quarantining", exc)
                try:
                    from datetime import datetime

                    # Microseconds, because ``rename`` overwrites: two
                    # renders reading the same corrupt map inside one
                    # second would quarantine over each other, losing
                    # the map this whole branch exists to preserve.
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S.%f")
                    quarantine = self.map_path.with_name(
                        f"{self.map_path.stem}.corrupt-{stamp}"
                        f"{self.map_path.suffix}"
                    )
                    self.map_path.rename(quarantine)
                    logger.warning("Original voice map preserved at %s", quarantine)
                except OSError as rename_exc:
                    logger.warning(
                        "Could not quarantine corrupt voice map (%s); "
                        "starting fresh anyway",
                        rename_exc,
                    )
                raw = {}
            # A hand-edited entry whose voice is not text (a number, a
            # null) is left out instead of ending the render.
            self.mapping = {
                k: _namespace_legacy(v) for k, v in raw.items()
                if isinstance(k, str) and isinstance(v, str)
            }
            logger.info("Loaded voice map with %d characters", len(self.mapping))

    def save(self):
        """Persist the per-character voice map atomically.

        Why atomic: a Ctrl-C or OOM kill mid-write leaves a truncated
        JSON that the next run's ``json.loads`` rejects — silently
        discarding every learned mapping. ``atomic_write_text`` (temp +
        fsync + rename) keeps the previous map on disk if the new one
        didn't make it.
        """
        if self.map_path:
            from .atomic import atomic_write_text
            self.map_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(self.map_path, json.dumps(self.mapping, indent=2))

    def set_voice_pool(self, per_character: dict[str, list[str]]):
        """Install a per-character voice pool — VoiceMapper consults
        these lists first before falling back to the gender-based
        defaults. Each list is the gender / accent / locale-filtered
        candidate set for that character; we round-robin across it so
        repeated characters in the same fic don't collide on voice.
        Voice ids inside the pool may be bare or namespaced; both are
        normalised to the namespaced form."""
        self._per_character_pool = {
            name: [_namespace_legacy(v) for v in voices]
            for name, voices in per_character.items()
            if voices
        }
        # Reset the pool cursors. Any previously-loaded mapping in
        # ``self.mapping`` is honoured by ``assign``'s early-return,
        # so distinct characters with the same pool will pick up where
        # their pool last advanced rather than racing back to index 0.
        self._pool_idx = {}

    def assign(self, name, gender="neutral"):
        existing = self.mapping.get(name)
        if existing:
            return existing

        pool = self._per_character_pool.get(name)
        if pool:
            voice = self._next_from_pool(pool)
        elif gender == "male":
            voice = self._fallback_male[self._male_idx % len(self._fallback_male)]
            self._male_idx += 1
        elif gender == "female":
            voice = self._fallback_female[
                self._female_idx % len(self._fallback_female)
            ]
            self._female_idx += 1
        else:
            voice = self._fallback_neutral[
                self._neutral_idx % len(self._fallback_neutral)
            ]
            self._neutral_idx += 1

        # Don't assign the narrator voice to a character — but bail
        # cleanly if the only candidate IS the narrator (one-element
        # pool from an aggressive accent filter, or a one-element
        # fallback list). The previous unconditional `return self.assign(...)`
        # recursed forever in that case, eventually raising
        # RecursionError mid-render.
        narrator_ns = _namespace_legacy(NARRATOR_VOICE)
        if voice == narrator_ns:
            candidates = pool or self._fallback_male
            non_narrator = [v for v in candidates if v != narrator_ns]
            if non_narrator:
                voice = self._next_from_pool(non_narrator) if pool else non_narrator[0]
            # else: no alternative voice exists; accept the collision
            # rather than spin forever.

        self.mapping[name] = voice
        return voice

    def _next_from_pool(self, pool: list[str]) -> str:
        """Return the next voice from ``pool`` and advance its cursor.

        The cursor is keyed by the pool's own contents (as a tuple),
        so two characters whose pools happen to be identical round-
        robin through it together rather than both starting at index
        0 and colliding on the first voice. When a voice is already
        committed in ``self.mapping`` (e.g. carried over from a
        loaded voice map), prefer an as-yet-unused voice if any
        remain — that way a refreshed render adding a new character
        doesn't immediately collide with an existing assignment.
        """
        if not pool:
            return ""
        key = tuple(pool)
        used = set(self.mapping.values())
        unused = [v for v in pool if v not in used]
        if unused:
            chosen = unused[0]
            # Advance the cursor past this position so the next caller
            # doesn't pick the same unused voice twice in a row.
            try:
                self._pool_idx[key] = pool.index(chosen) + 1
            except ValueError:
                self._pool_idx[key] = self._pool_idx.get(key, 0) + 1
            return chosen
        idx = self._pool_idx.get(key, 0)
        voice = pool[idx % len(pool)]
        self._pool_idx[key] = idx + 1
        return voice

    def get(self, name, default=None):
        narrator = _namespace_legacy(default or NARRATOR_VOICE)
        return self.mapping.get(name, narrator)


def _namespace_legacy(voice: str) -> str:
    """Add a ``edge:`` prefix to a bare short_name. Legacy voice maps
    written before 2.2.0 have bare names; the provider dispatcher only
    accepts namespaced ids. Already-namespaced ids pass through."""
    if not voice or ":" in voice:
        return voice
    return f"edge:{voice}"


# ── Audio generation ──────────────────────────────────────────────


def _rate_str(pct):
    """Format a percent delta (int) as edge-tts rate string: '+20%' / '-15%'.
    None or 0 returns None (no rate override — edge-tts default).
    """
    if pct is None or pct == 0:
        return None
    return f"{pct:+d}%"


_RATE_CLAMP_MIN = -95
_RATE_CLAMP_MAX = 100
"""Provider-safe percent-delta range for combined rate strings. Edge-tts
silently rejects sub-100 rates and (less consistently) very large
positive ones with "No audio was received". The clamp keeps a user
override + emotion shift inside the range — e.g. ``-100`` user combined
with ``-20`` "sad" emotion would otherwise emit ``-120%`` and the
segment would come back empty."""


def _rate_ceiling(voice) -> int:
    """The fastest ``voice``'s provider may be asked to go, as a percent
    change from normal. Edge turns large rates away (``_RATE_CLAMP_MAX``)
    and Piper stops at twice normal, but a voice server says how fast it
    can go in its voice list: screen reader users listen at three times
    normal and more, NVDA's Eloquence at 60% being about 3.3."""
    from . import tts_providers

    provider_name, _ = tts_providers.parse_voice_id(_namespace_legacy(voice))
    provider = tts_providers.get_provider(provider_name)
    max_speed = getattr(provider, "max_speed", None)
    if not callable(max_speed):
        return _RATE_CLAMP_MAX
    try:
        return max(_RATE_CLAMP_MAX, round((float(max_speed()) - 1.0) * 100))
    except (TypeError, ValueError):
        return _RATE_CLAMP_MAX


def _combine_rate(base_pct, emotion_rate, ceiling=_RATE_CLAMP_MAX):
    """Combine a user rate override with an emotion's own rate shift.

    emotion_rate comes from EMOTION_PROSODY as a string like '+10%' or
    '-20%'. If either is absent the other wins; if both are present the
    deltas sum, then clamp to the provider-safe range so an aggressive
    user setting plus an emotion delta can't push the request below
    edge-tts's silent-rejection floor.
    """
    if not emotion_rate:
        return _rate_str(_clamp_rate(base_pct or 0, ceiling)) if base_pct else None
    try:
        emo_pct = int(emotion_rate.rstrip("%"))
    except ValueError:
        return _rate_str(_clamp_rate(base_pct or 0, ceiling)) if base_pct else emotion_rate
    total = _clamp_rate((base_pct or 0) + emo_pct, ceiling)
    return _rate_str(total) if total else None


def _clamp_rate(pct: int, ceiling: int = _RATE_CLAMP_MAX) -> int:
    """Clamp a percent rate delta to the provider-safe range; ``ceiling``
    is the voice's own top (``_rate_ceiling``)."""
    return max(_RATE_CLAMP_MIN, min(ceiling, int(pct)))


def _tts_kwargs_for_segment(segment, voice, speech_rate=0):
    """Build the edge-tts Communicate kwargs for a segment.

    Shared between the real synthesis path and the failure-diagnostic
    logger so both see exactly the same parameters.
    """
    kwargs = {"voice": voice}
    emotion_prosody = {}
    if segment.emotion:
        emotion_prosody = EMOTION_PROSODY.get(segment.emotion, {})
    rate = _combine_rate(speech_rate, emotion_prosody.get("rate"), _rate_ceiling(voice))
    if rate:
        kwargs["rate"] = rate
    for key in ("volume", "pitch"):
        if key in emotion_prosody:
            kwargs[key] = emotion_prosody[key]
    return kwargs


async def _generate_segment_audio(segment, voice, output_path, speech_rate=0):
    """Generate audio for a single segment via the chosen TTS provider.

    speech_rate is an integer percent delta applied on top of any
    emotion-driven rate adjustment. The voice id may be either a bare
    edge short_name (legacy, pre-2.2.0 voice maps) or the namespaced
    ``provider:short_name`` form — ``tts_providers.synthesize`` handles
    both.
    """
    text = segment.text.strip()
    # Skip only fragments that contain no actual speech — punctuation
    # alone, or empty after stripping. The earlier ``len(text) < 3``
    # gate silently dropped one- and two-character utterances, which
    # erased real dialogue ("No.", "Hi.", "OK", "I —", "Go!"). For a
    # blind audiobook listener that drop is direct content loss, so
    # the bar is now "is there any letter or digit in here?" rather
    # than a length threshold.
    if not text or text.strip(".,;:!?-–—' \"") == "":
        return False

    kwargs = _tts_kwargs_for_segment(segment, voice, speech_rate=speech_rate)
    from . import tts_providers

    voice_arg = kwargs.pop("voice", voice)
    # The provider dispatcher is sync; running it inside an async
    # function keeps the call-site shape unchanged (the audiobook
    # generator awaits this coroutine in a gather) but pushes the
    # actual subprocess / network work onto a worker thread so we
    # don't block the asyncio loop the audio generator runs on.
    await asyncio.to_thread(
        tts_providers.synthesize,
        voice_arg, text, output_path,
        rate=kwargs.get("rate"),
        volume=kwargs.get("volume"),
        pitch=kwargs.get("pitch"),
    )
    return True


# Upper bound on the text length handed to edge-tts per call. Above
# roughly this size edge-tts silently returns empty audio ("No audio was
# received") instead of synthesising. 2000 chars sits comfortably below
# that ceiling while still letting the chapter stitcher produce
# naturally-paced narration spans — smaller caps splinter long prose
# into choppy fragment joins.
_MAX_SEGMENT_CHARS = 2000

# Sentence-terminator split: matches whitespace after .!? while keeping
# the terminator with the preceding sentence. Used to split oversized
# narrator segments at natural boundaries.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _split_oversized_text(text, max_len=_MAX_SEGMENT_CHARS):
    """Split a string at sentence boundaries so no piece exceeds
    ``max_len``. Falls back to a hard whitespace split for pathologically
    long sentences so edge-tts still gets a bounded payload."""
    text = text.strip()
    if len(text) <= max_len:
        return [text]

    parts = []
    buf = ""
    for sentence in _SENTENCE_SPLIT_RE.split(text):
        if not sentence:
            continue
        # Pathological sentence (> max_len on its own): hard-wrap on
        # word boundaries rather than letting it through oversized.
        if len(sentence) > max_len:
            if buf:
                parts.append(buf)
                buf = ""
            words = sentence.split(" ")
            chunk = ""
            for w in words:
                # A single token longer than max_len (a URL, or a
                # run-on with no spaces) can't fit any chunk. Hard-slice
                # it so edge-tts never receives an over-ceiling payload —
                # which it answers with silent empty audio, losing the
                # segment entirely.
                if len(w) > max_len:
                    if chunk:
                        parts.append(chunk)
                        chunk = ""
                    for i in range(0, len(w), max_len):
                        parts.append(w[i:i + max_len])
                    continue
                if chunk and len(chunk) + 1 + len(w) > max_len:
                    parts.append(chunk)
                    chunk = w
                else:
                    chunk = f"{chunk} {w}" if chunk else w
            if chunk:
                buf = chunk
            continue
        if buf and len(buf) + 1 + len(sentence) > max_len:
            parts.append(buf)
            buf = sentence
        else:
            buf = f"{buf} {sentence}" if buf else sentence
    if buf:
        parts.append(buf)
    return parts


def _merge_small_segments(segments, min_len=30):
    """Tidy a chapter's pieces of speech before synthesis, without
    changing what is said or the order it is said in.

    Pass 1: join narration that sits side by side (bounded by
    ``_MAX_SEGMENT_CHARS`` so giant prose blocks don't fuse into a
    single payload edge-tts will reject). Fewer requests, same words.
    Pass 2: drop anything that's just punctuation.
    Pass 3: split any remaining oversized segment at sentence
    boundaries — covers segments that arrived already too big from
    upstream parsing.

    There used to be a pass that took every short piece of narration
    (under ``min_len`` characters: "Tom asked", "she said", "Two days
    later.") and added it to the end of the nearest *earlier* piece of
    narration, however many spoken lines stood in between. That said
    things out of order: in a quick exchange the narrator read "Tom
    asked. said Margaret." before either line had been spoken. And when
    a scene break came before any earlier narration, the short piece
    was not kept at all, so a scene that opened "Two days later." lost
    the line. Short narration now stays where it was written and is
    synthesised on its own, as a short line of dialogue always was.
    ``min_len`` is kept so existing callers still work; it no longer
    does anything.
    """
    if not segments:
        return []

    # Pass 1: merge adjacent narration (bounded)
    merged = []
    for seg in segments:
        if seg.scene_break:
            merged.append(seg)
            continue
        if not seg.text:
            continue
        can_merge = (
            merged
            and not merged[-1].scene_break
            and seg.speaker is None
            and merged[-1].speaker is None
            and len(merged[-1].text) + 1 + len(seg.text) <= _MAX_SEGMENT_CHARS
        )
        if can_merge:
            # The narration after a quote often arrives as the words and
            # then its full stop or comma as a piece of its own. Joined
            # with a space that read "Tom asked ." and "Tom asked ,
            # leaning on the wall".
            joiner = "" if seg.text[:1] in ".,;:!?" else " "
            merged[-1].text += joiner + seg.text
        else:
            merged.append(Segment(seg.text, seg.speaker, seg.emotion))

    # Pass 2: drop empty / punctuation-only segments, but preserve
    # scene-break markers.
    filtered = [
        s for s in merged
        if s.scene_break or s.text.strip(".,;:!?-–—' \"")
    ]

    # Pass 3: split any segment still over the cap at sentence
    # boundaries. Covers oversized inputs (rare) and belt-and-braces
    # against earlier passes.
    result = []
    for seg in filtered:
        if seg.scene_break or len(seg.text) <= _MAX_SEGMENT_CHARS:
            result.append(seg)
            continue
        for piece in _split_oversized_text(seg.text):
            result.append(Segment(piece, speaker=seg.speaker, emotion=seg.emotion))
    return result


# Max concurrent edge-tts API calls per chapter
_TTS_CONCURRENCY = 5

# How long a piece of speech waits before its next fallback attempt.
_TTS_RETRY_PAUSE_SECONDS = 2

# Pause inserted between segments when the speaker changes. Makes
# multi-voice playback sound less like a rushed relay handoff.
_SPEAKER_CHANGE_PAUSE_MS = 400

# Longer pause substituted for <hr/> scene breaks so listeners get a
# recognisable beat between scenes instead of a synthesised "asterisk
# asterisk asterisk".
_SCENE_BREAK_PAUSE_MS = 1500

# Sentinel placed in chapter text where a <hr/> scene break appeared.
# Uses U+241E (SYMBOL FOR INFORMATION SEPARATOR TWO) — outside the range
# of anything a scraper would emit, so it survives parse_segments cleanly.
_SCENE_BREAK_MARKER = "\u241e"

# Characters that can appear in a decorative scene-break line. Fanfic
# authors invent every variation imaginable — ``---``, ``===``, ``* * *``,
# ``~~~``, ``###``, ``oOo``, ``xXx``, ``o0o``, ``•••``, em-dash runs —
# so the detector is permissive. Letter ornaments are limited to
# ``oOxX0`` since those are the only letter-shaped chars routinely used
# as dividers; broader alphabetic matches would trip on short real words.
_SCENE_BREAK_DECO_CHARS = set(
    "-=_~*#+.,;:!?/\\|"
    " \t"
    "oOxX0"
    "•·×"
    "★☆♦♠♥♣♢♤♡♧"
    "‡†§❦❧✦✧❖⟡"
    "⋆⸺⸻—–‒"
)

# A lone ellipsis paragraph is usually dramatic pause prose, not a
# divider; excluding it avoids inserting silence for "..." beats.
_ELLIPSIS_ONLY_RE = re.compile(r"^[\.…\s]+$")


def _is_scene_break_line(text, ornament_tokens=frozenset()):
    """Detect a line composed entirely of decorative/divider characters.

    Matches ``---``, ``===``, ``* * *``, ``~~~``, ``###``, ``oOo``,
    ``xXx``, ``o0o``, em-dash runs, long runs like
    ``-x-x-x-x-x-...`` that some FFN authors stretch to 60-80
    characters as a visual barrier, and ornament-wrapped part
    counters (``oooP1ooo`` — see ``exporters._is_part_marker_divider``).

    Length handling splits by character class:

    * Symbol-containing lines (anything outside ``oOxX0`` + whitespace)
      are divider-by-construction no matter how long — real prose
      can't consist solely of punctuation.
    * Pure ornamental-letter lines (only ``oOxX0`` + whitespace) stay
      capped at 40 chars and require a mixed-case or zero-digit
      pattern, so short real words like "ox" or a rating label "OOO"
      don't trigger.
    """
    s = text.strip()
    if len(s) < 3:
        return False
    if _ELLIPSIS_ONLY_RE.match(s):
        return False
    if ornament_tokens and re.sub(r"\s+", "", s) in ornament_tokens:
        return True
    if _is_part_marker_divider(s):
        return True
    if not all(c in _SCENE_BREAK_DECO_CHARS for c in s):
        return False
    # Line contains a non-letter symbol (``---``, ``* * *``, ``###``,
    # ``-x-x-x-``, etc.) — unambiguously a divider.
    if any(c not in "oOxX0 \t" for c in s):
        return True
    if len(s) > 40:
        return False
    # Pure ornamental-letter line: accept only distinctive patterns —
    # mixed case (``oOo``, ``xXx``, ``ooOoo``), containing a digit 0
    # (``o0o``), or a pure-uppercase X run (``XXX`` / ``XXXX`` /
    # ``X X X``). The last one is included because ``XXX`` is
    # overwhelmingly used as a scene break in fanfic; ``OOO`` is
    # deliberately still excluded since it's ambiguous with rating
    # labels, and lowercase ``ooo`` / ``xxx`` stay excluded as prose
    # affection/laugh markers.
    has_lower = any(c in "ox" for c in s)
    has_upper = any(c in "OX" for c in s)
    has_zero = "0" in s
    if (has_lower and has_upper) or has_zero:
        return True
    letters = [c for c in s if c.isalpha()]
    if len(letters) >= 3 and all(c == "X" for c in letters):
        return True
    return False


def _normalize_scene_break_lines(text, ornament_tokens=frozenset()):
    """Scan a block of text and replace any line that consists solely of
    decorative scene-break characters with the scene-break marker."""
    if not text:
        return text
    lines = text.split("\n")
    changed = False
    for i, line in enumerate(lines):
        if _is_scene_break_line(line, ornament_tokens):
            lines[i] = _SCENE_BREAK_MARKER
            changed = True
    return "\n".join(lines) if changed else text


def _llm_strip_an_paragraphs(
    text: str, llm_config: dict | None, *,
    note_check=None, chapter_label: str = "chapter",
) -> str:
    """Backstop pass: when ``--strip-notes`` is on AND the LLM
    attribution backend is configured, send every top-level paragraph
    of the post-regex chapter text to the LLM for an A/N decision and
    drop the flagged ones.

    Runs after ``strip_note_paragraphs`` so the regex catches the easy
    80% (explicit ``A/N:`` labels, structural pre/post-divider blocks)
    without burning LLM tokens. The LLM is the second pass that picks
    up the disguised cases — outros that don't reach the structural
    keyword gate, shout-outs in the middle of a chapter, etc.

    Two safety passes run on the LLM output before paragraphs are
    actually dropped — same gates the export path
    (:func:`ficary.exporters.strip_an_via_llm`) uses, so audiobook
    listeners aren't more exposed than EPUB readers to a mis-classifying
    model:

    * Provider-aware boundary constraint — Ollama flags outside the
      head/tail windows are dropped (small local models'
      mid-chapter false positives are the dominant failure mode),
      and so are its flags on lines of dialogue.
    * Block expansion — once a flag lands in the natural head/tail
      A/N region, sweep its neighbours so the listener doesn't hear
      a half-stripped outro. Not over lines of dialogue, and not past
      what a note holds.

    ``note_check`` is the render's running tally
    (:class:`~ficary.attribution.NoteCheckRun`). When one is given it
    is told how the chapter went, and it is what decides, after a
    failure, whether the remaining chapters are still worth asking
    about. ``chapter_label`` names the chapter in the lines it words.
    """
    if not text or not llm_config:
        return text
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return text
    from . import attribution

    # Catch LLM-side failures here so a flaky Ollama, an unreachable
    # cloud endpoint or an account out of credit downgrades to
    # "regex-only A/N stripping" rather than aborting the whole
    # audiobook render. The exporter path does the same; mirroring it
    # keeps audiobook listeners no worse off than EPUB readers when
    # the backend blinks. Any non-LLM exception still propagates —
    # those are unexpected and worth surfacing.
    incomplete = None
    try:
        flagged = attribution.classify_authors_notes_via_llm(
            paragraphs, llm_config=llm_config,
        )
    except attribution.LLMIncompleteAnswer as exc:
        if not exc.answered_batches:
            return _llm_note_check_failed(exc, note_check, chapter_label, text)
        # Some batches did answer. Strip what they found; a listener
        # is better off with half an outro gone than all of it read.
        flagged = exc.flagged
        incomplete = exc
    except (attribution.LLMUnavailable, attribution.LLMRejected) as exc:
        return _llm_note_check_failed(exc, note_check, chapter_label, text)

    if flagged:
        # For every model: a line that moves the story on in time is
        # story, and so is what was flagged along with it.
        flagged = attribution.drop_an_flag_runs_on_time_skips(flagged, paragraphs)
    if flagged:
        provider = (llm_config.get("provider") or "")
        if attribution.should_constrain_an_to_boundaries(provider):
            flagged = attribution.drop_an_flags_on_dialogue(flagged, paragraphs)
            flagged = attribution.constrain_an_to_boundaries(
                flagged, len(paragraphs),
            )
        flagged = attribution.expand_an_block(
            flagged, len(paragraphs), paragraphs,
        )

    if note_check is not None:
        if incomplete is None:
            note_check.chapter_checked(removed=len(flagged))
        else:
            note_check.chapter_partly_checked(incomplete)
    if incomplete is not None:
        logger.warning(
            "AI A/N check: part of %s could not be checked (%s)",
            chapter_label, incomplete.reason,
        )

    if not flagged:
        return text
    kept = [p for i, p in enumerate(paragraphs) if i not in flagged]
    return "\n\n".join(kept)


def _llm_note_check_failed(exc, note_check, chapter_label: str, text: str) -> str:
    """Handle a chapter the LLM could not check at all: log why, and
    hand back the text as the regex pass left it.

    With a tally, the tally words the line and decides whether the
    rest of the book is still worth asking about.
    """
    if note_check is None:
        logger.warning(
            "AI A/N check skipped (%s); using the regex result alone",
            exc,
        )
        return text
    logger.warning(
        "%s", note_check.chapter_failed(exc, chapter_label).strip(),
    )
    return text


def _html_to_audiobook_text(html, strip_notes=False, hr_as_stars=False,
                            chapter_notes="keep",
                            ornament_tokens=frozenset(),
                            note_rules=NoteRules()):
    """HTML → plain text tuned for TTS, gated on the user-facing flags.

    ``note_rules`` is what note stripping may do in this chapter (see
    ``note_sections.note_rules_for_book``).

    When ``strip_notes`` is set, paragraph-level author's notes are
    removed before synthesis. When ``hr_as_stars`` is set, every scene
    divider — real ``<hr/>`` tags plus text-based dividers (``---``,
    ``* * *``, ``oOo``, etc.) — is replaced with a scene-break sentinel
    so the chapter stitcher can insert a silence pause instead of
    synthesising the divider as literal speech. ``chapter_notes="omit"``
    drops a site's structured per-chapter note asides (AO3 Chapter
    Summary / Notes / End Notes) so they aren't narrated; ``collapse``
    is HTML-display-only and reads as ``keep`` here.

    With everything off, this degrades to the legacy ``html_to_text``
    behaviour: A/Ns are read aloud and ``<hr/>`` becomes "* * *" (which
    edge-tts reads as "asterisk asterisk asterisk"). Listeners who
    actually want that can opt in by leaving both checkboxes clear.
    """
    from bs4 import BeautifulSoup, NavigableString, Tag

    from .exporters import _apply_chapter_notes_mode

    cleaned = html
    if chapter_notes == "omit":
        cleaned = _apply_chapter_notes_mode(cleaned, "omit")
    if strip_notes:
        cleaned = strip_note_paragraphs(
            cleaned, note_rules.structural, note_rules.signs, note_rules.recheck,
        )
    soup = BeautifulSoup(cleaned, "html.parser")

    for br in soup.find_all("br"):
        br.replace_with("\n")

    parts = []
    for child in soup.children:
        if isinstance(child, NavigableString):
            text = str(child).strip()
            if not text:
                continue
            if hr_as_stars:
                text = _normalize_scene_break_lines(text, ornament_tokens)
            parts.append(text)
        elif isinstance(child, Tag):
            if child.name == "hr":
                parts.append(_SCENE_BREAK_MARKER if hr_as_stars else "* * *")
                continue
            # ``separator="\n"`` so nested block elements (paragraphs
            # inside a wrapper ``<div>``, lists, blockquotes) stay
            # split on word boundaries. The default empty-string
            # separator concatenates "Harry opened the door." and
            # "\"Hello,\" Hermione said." into one run-on string,
            # which mangles dialogue attribution and forces TTS to
            # smush words together.
            text = child.get_text(separator="\n").strip()
            if not text:
                continue
            if hr_as_stars:
                text = _normalize_scene_break_lines(text, ornament_tokens)
            parts.append(text)

    return "\n\n".join(parts)


def _segment_chapter_text(text):
    """Run parse_segments over each scene of a chapter, separated by the
    scene-break marker, and splice a scene-break Segment between scenes
    so the audio stitcher can insert a pause."""
    if _SCENE_BREAK_MARKER not in text:
        return parse_segments(text)
    out = []
    scenes = text.split(_SCENE_BREAK_MARKER)
    for i, scene in enumerate(scenes):
        scene = scene.strip()
        if scene:
            out.extend(parse_segments(scene))
        if i < len(scenes) - 1:
            out.append(Segment("", scene_break=True))
    return out


def _make_silence_clip(tmp_dir, duration_s):
    """Generate a short silent MP3 clip matching edge-tts output format
    (24 kHz mono MP3) so it can be concat-demuxed with -c copy."""
    path = tmp_dir / f"silence_{int(duration_s * 1000)}ms.mp3"
    try:
        result = _run_silent(
            [
                FFMPEG, "-y",
                "-f", "lavfi", "-i", f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=mono",
                "-t", f"{duration_s}",
                "-ac", "1", "-ar", str(AUDIO_SAMPLE_RATE),
                "-codec:a", "libmp3lame", "-b:a", "48k",
                str(path),
            ],
            capture_output=True,
            timeout=_FFMPEG_CLIP_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        logger.warning("Silence-clip generation timed out after %ds", _FFMPEG_CLIP_TIMEOUT_S)
        return None
    if result.returncode != 0 or not path.exists() or path.stat().st_size == 0:
        return None
    return path


def _apply_pronunciation_map(text, pron_map):
    """Apply pronunciation overrides from a user / LLM-seeded map.

    Ordering: longest keys first, so "Hermione Granger" matches before
    "Hermione". Case-sensitive by design — fanfic OC names often collide
    with common English words when lowercased.

    Substitutions respect word boundaries via ``(?<!\\w)key(?!\\w)``
    lookarounds. Without that, a short LLM-seeded entry like
    ``"Tom" → "T-AHM"`` would mangle every "Tomorrow" / "Atomic" /
    "customer" in the prose. The lookaround form (vs ``\\b``) keeps
    keys starting or ending with non-word characters
    (``"'Mione"``, ``"Mrs."``) working correctly.
    """
    if not pron_map or not text:
        return text
    keys = sorted((k for k in pron_map.keys() if k), key=len, reverse=True)
    if not keys:
        return text
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(k) for k in keys) + r")(?!\w)"
    )
    return pattern.sub(lambda m: pron_map[m.group(0)], text)


def _load_pronunciation_map(path):
    """Load a pronunciation override map from JSON. Keys starting with
    '_' are treated as comments and filtered out. Returns empty dict on
    any parse error so a broken map doesn't break audiobook generation.

    Empty / whitespace-only values are rejected with a warning instead
    of silently erasing every occurrence of the key from the
    audiobook. Content-removal heuristics in this codebase need ≥2
    corroborating signals; an empty pronunciation map value has none
    and a user typo (``"Hermione": ""``) would otherwise wipe the
    character out of the narration without any log entry.
    """
    try:
        if path and Path(path).exists():
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                out: dict[str, str] = {}
                for k, v in data.items():
                    if not k or str(k).startswith("_"):
                        continue
                    str_k = str(k)
                    str_v = str(v)
                    if not str_v.strip():
                        logger.warning(
                            "Pronunciation map: ignoring empty replacement "
                            "for %r (would have erased every occurrence "
                            "from the audiobook).",
                            str_k,
                        )
                        continue
                    out[str_k] = str_v
                return out
    except (ValueError, OSError) as exc:
        # ValueError covers JSONDecodeError AND UnicodeDecodeError — the
        # map is hand-editable and a UTF-16 save from Notepad used to
        # crash the render here instead of degrading.
        logger.warning("Pronunciation map at %s unreadable: %s", path, exc)
    return {}


def _seed_pronunciation_file(path, suggestions) -> bool:
    """Add the AI's suggested pronunciations to a story's pronunciation
    file, keeping every entry already in it. Returns whether it wrote.

    A file that is there but cannot be read is left exactly as it is:
    it is the user's own list with a typo in it, and writing the
    suggestions over it used to throw away everything they had typed.
    The write is atomic, so a power cut part-way leaves the old file.
    """
    from .atomic import atomic_write_text

    path = Path(path)
    existing: dict = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            existing = exc
        if not isinstance(existing, dict):
            logger.warning(
                "The AI's suggested pronunciations were not added to %s, "
                "because that file could not be read; it was left as it "
                "is. Fix it and make the audiobook again to use both.",
                path,
            )
            return False
    for key, value in suggestions.items():
        existing.setdefault(key, value)
    atomic_write_text(path, json.dumps(existing, indent=2) + "\n")
    return True


def _build_voice_pool(
    *, characters: list[str],
    genders: dict[str, str],
    profiles: dict[str, dict],
    accents: dict[str, str],
    enabled_providers: list[str] | None,
    narrator_voice: str,
    character_voices: list[str] | None = None,
    mix_groups: bool = False,
) -> dict[str, list[str]]:
    """Build the per-character candidate voice list the VoiceMapper
    rotates through.

    Layered prior, strongest first:

    1. Per-character accent map override (``en-GB``, ``fr-FR``, ...).
    2. LLM-derived profile accent (when present).
    3. No accent known: any accent of the story's language, which is
       taken to be the narrator voice's language. The curated
       ``MALE_VOICES`` / ``FEMALE_VOICES`` come first, then the
       narrator's own locale, then the language's other accents.

    An accent with no voice falls back to the story's language and only
    then to every voice of the right gender. Before this, a character
    with no accent drew from the whole catalog in its alphabetical
    order, so English stories gave their first speakers Afrikaans,
    Albanian and Amharic voices.

    ``character_voices``, when given, is the only voices characters may
    have (the web page's "same engine as the narrator"). Inside it a
    character whose gender has no voice gets any of them rather than
    one from outside it, and with nothing else left, the narrator's.

    ``mix_groups`` deals each pool out family by family (one Edge voice,
    one Eloquence voice, one DECtalk voice, ...), for a cast drawn from
    every engine. Without it the first family in the catalog would voice
    nearly everyone.

    Gender comes from the profile when available, falling back to the
    name-based heuristic. The narrator voice is excluded from every
    pool so a character can't accidentally collide with the narrator.

    The returned dict maps character name → ordered list of namespaced
    voice ids (``"edge:en-GB-RyanNeural"``, ``"piper:en_GB-alan-medium"``,
    ...). VoiceMapper.assign rotates through the list when picking.
    """
    from . import tts_providers

    catalog = tts_providers.all_voices(providers=enabled_providers)
    narrator_id = _namespace_legacy(narrator_voice)
    if character_voices is not None:
        allowed = {_namespace_legacy(v) for v in character_voices}
        catalog = [v for v in catalog if v.id in allowed]
        if not catalog:
            # None of the chosen voices can be listed right now (a voice server not answering).
            # An empty pool would hand characters the mapper's built-in Edge voices, so they get
            # the narrator's instead; a one-voice book is exactly that anyway.
            return {name: [narrator_id] for name in characters}
    if not catalog:
        return {}

    by_id = {v.id: v for v in catalog}
    narrator_info = by_id.get(narrator_id)
    story_language = _voice_language(narrator_id, narrator_info)
    preferred = _preferred_order(narrator_id, narrator_info)

    def _gender_filter(target_gender: str):
        def _ok(v):
            if narrator_info is not None and v.id == narrator_info.id:
                return False
            if target_gender == "male" and v.gender.lower() != "male":
                return False
            if target_gender == "female" and v.gender.lower() != "female":
                return False
            return True
        return _ok

    out: dict[str, list[str]] = {}
    for name in characters:
        profile = profiles.get(name) or {}
        gender = (
            profile.get("gender")
            or genders.get(name)
            or "neutral"
        ).lower()
        accent = accents.get(name) or profile.get("accent") or "any"
        accent_lc = accent.lower()
        accent_lang = accent_lc.split("-", 1)[0] if "-" in accent_lc else accent_lc

        gender_ok = _gender_filter(gender)

        def _story_language_voices():
            """Voices of the right gender in the story's language, best
            first; every voice of the right gender when the language is
            unknown or has none."""
            right_gender = [v for v in catalog if gender_ok(v)]
            same_language = [
                v for v in right_gender
                if story_language and v.language.lower() == story_language
            ]
            return sorted(same_language, key=preferred) if same_language else right_gender

        # Three-tier preference: exact locale > language > any locale.
        # Take the best non-empty tier so a single en-GB pick beats a
        # noisy mix of en-US fallbacks polluting the rotation.
        if accent_lc in ("any", ""):
            candidates = _story_language_voices()
        else:
            tier_exact = [
                v for v in catalog
                if gender_ok(v) and v.locale.lower() == accent_lc
            ]
            tier_language = [
                v for v in catalog
                if gender_ok(v) and v.language.lower() == accent_lang
            ]
            if tier_exact:
                candidates = tier_exact
            elif tier_language:
                logger.info(
                    "Voice pool: no %s voices in exact locale %s for %s "
                    "— using language-level fallback (%s)",
                    gender, accent_lc, name, accent_lang,
                )
                candidates = tier_language
            else:
                logger.info(
                    "Voice pool: no %s voices match accent %s for %s "
                    "— falling back to the story's language",
                    gender, accent_lc, name,
                )
                candidates = _story_language_voices()

        if not candidates and character_voices is not None:
            # Inside a chosen set of voices, a voice of the wrong gender
            # is better than one from outside the set, and the narrator's
            # is the last resort: an empty pool would send the mapper to
            # its built-in Edge voices.
            others = sorted((v for v in catalog if v.id != narrator_id), key=preferred)
            out[name] = [v.id for v in others] or [narrator_id]
            continue

        if candidates:
            if mix_groups:
                candidates = _interleave_groups(candidates)
            out[name] = [v.id for v in candidates]
    return out


def _interleave_groups(voices):
    """The voices dealt out one family at a time, each family keeping
    its own order: [Edge 1, Eloquence 1, Edge 2, Eloquence 2, ...]."""
    from . import tts_providers

    families: dict[str, list] = {}
    for voice in voices:
        families.setdefault(tts_providers.group_of(voice), []).append(voice)
    dealt = []
    for round_index in range(max((len(f) for f in families.values()), default=0)):
        for family in families.values():
            if round_index < len(family):
                dealt.append(family[round_index])
    return dealt


def _voice_language(narrator_id: str, narrator_info) -> str:
    """The narrator voice's language ("en"), which is taken to be the
    story's; "" when it cannot be told. A narrator missing from the
    catalog (its provider switched off) is read from its Edge-style
    name, "en-US-AriaNeural"."""
    if narrator_info is not None and narrator_info.language:
        return narrator_info.language.lower()
    from . import tts_providers

    provider, short = tts_providers.parse_voice_id(narrator_id)
    if provider == "edge" and "-" in short:
        return short.split("-", 1)[0].lower()
    return ""


def _preferred_order(narrator_id: str, narrator_info):
    """A sort key putting the curated character voices first, in their
    own order, then voices in the narrator's own locale, then the rest
    in catalog order (the sort is stable)."""
    curated = [_namespace_legacy(v) for v in NEUTRAL_VOICES]
    rank = {voice: index for index, voice in enumerate(curated)}
    narrator_locale = narrator_info.locale.lower() if narrator_info is not None else ""

    def key(voice):
        if voice.id in rank:
            return (0, rank[voice.id])
        if narrator_locale and voice.locale.lower() == narrator_locale:
            return (1, 0)
        return (2, 0)

    return key


# A render gives up on its voices when this many pieces of speech in a
# row have failed on every fallback voice with none succeeding in
# between. Eight is more than one round of the five synthesised at once,
# so a single bad round cannot do it.
_VOICE_OUTAGE_MIN_FAILURES = 8

# ...and when that run of failures has also lasted this long, so a
# hiccup of a few seconds does not end a render with hours behind it.
# A service that refuses outright (see ``_voice_refused``) is not going
# to change its mind, so the wait is skipped for that.
_VOICE_OUTAGE_MIN_SECONDS = 20.0


def _voice_refused(error) -> bool:
    """True for a failure that will be the same on every request: the
    Edge voice service turning the connection away with a 401 or 403,
    which is what it does to a client it has stopped accepting."""
    from .tts_providers import is_refusal

    return is_refusal(error)


def _voice_is_out(error) -> bool:
    """True for a failure that says the voice itself is not working, as
    opposed to one piece of text not coming out. See
    ``tts_providers.voice_is_out``."""
    from .tts_providers import voice_is_out

    return voice_is_out(error)


# A render that has not voiced anything at all gives up after this many
# chapters in a row come back with no audio, whatever the reason. It is
# the catch for a book the chosen voices cannot speak (the wrong
# language for them, say), where each piece is answered with "no audio"
# and nothing says the service is down.
_SILENT_CHAPTERS_BEFORE_GIVING_UP = 3


class _VoiceHealth:
    """Keeps count, across one render, of the pieces of speech in a row
    that failed on every fallback voice.

    Without it a render whose voice service was down or refusing tried
    every piece of every chapter, three attempts each, reporting
    progress as if all were well, and failed at the very end with "No
    chapter audio was generated" and no reason. On a full-length book
    that is the better part of an hour or more.

    Pieces are synthesised several at once, so every method takes the
    lock. ``clock`` is replaceable so a test need not wait.
    """

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self.failures_in_a_row = 0
        self.pieces_succeeded = 0
        self.last_error = None
        self.gave_up = False
        self._streak_started = None

    def piece_succeeded(self) -> None:
        with self._lock:
            self.pieces_succeeded += 1
            self.failures_in_a_row = 0
            self._streak_started = None

    def piece_failed(self, error) -> None:
        """Note a piece that raised on its last fallback. A piece with
        nothing to say (punctuation alone) raises nothing and is not
        reported here at all.

        Only a failure that says the voice is out (refused, unreachable,
        not installed) counts towards giving up. The service answering
        "no audio" is what it does with text a voice cannot speak, and
        a whole chapter of that used to cost the book that one chapter.
        Counting it here ended the render instead, so the book was never
        made at all. Such a failure neither adds to the count nor starts
        it again."""
        with self._lock:
            self.last_error = error
            if not _voice_is_out(error):
                return
            now = self._clock()
            if self.failures_in_a_row == 0:
                self._streak_started = now
            self.failures_in_a_row += 1
            if self.failures_in_a_row < _VOICE_OUTAGE_MIN_FAILURES:
                return
            lasted = now - self._streak_started
            if _voice_refused(error) or lasted >= _VOICE_OUTAGE_MIN_SECONDS:
                self.gave_up = True


@dataclass
class ChapterAudioResult:
    """Outcome of synthesising one chapter's segments.

    ``bool(result)`` stays the old "did we write a file" answer so the
    existing call sites read the same, but the counts let the caller
    tell a complete chapter from one that quietly lost prose. A chapter
    that dropped segments must never be promoted into the shared audio
    cache, otherwise a transient provider failure is baked in forever
    and every later render replays the gap.
    """

    ok: bool
    attempted: int = 0
    succeeded: int = 0

    def __bool__(self) -> bool:
        return self.ok

    @property
    def missing(self) -> int:
        return max(0, self.attempted - self.succeeded)

    @property
    def complete(self) -> bool:
        return self.ok and self.missing == 0


def _voice_allowed(voice, enabled_providers) -> bool:
    """Is ``voice`` served by a provider the user left enabled?

    ``enabled_providers`` of ``None`` means "no restriction configured"
    — the historical behaviour. When the user has narrowed synthesis to
    a local provider, a fallback voice belonging to a cloud provider is
    not a valid substitute: honouring the setting matters more than
    filling the gap, because the alternative is silently uploading the
    story text to a service the user switched off.
    """
    if not enabled_providers:
        return True
    from . import tts_providers

    provider, _ = tts_providers.parse_voice_id(voice)
    return provider in set(enabled_providers)


async def _generate_with_semaphore(
    sem, seg, voice, path, idx, ch_num, speech_rate=0, narrator_voice=None,
    cancel_event=None, enabled_providers=None, voice_health=None,
):
    """Generate one segment with a concurrency limiter.

    Three attempts with progressive fallback — edge-tts can reproducibly
    reject a specific text+voice+emotion combo ("No audio was received"),
    so plain retries with identical parameters just burn the budget.
    Each attempt strips one more suspected culprit so a segment that
    fails at full config still has a chance of going through:

      1. Full kwargs — assigned character voice + emotion prosody.
      2. Emotion prosody stripped — same voice, user speech_rate only.
         Covers the common case where a rate/pitch/volume combo pushes
         edge-tts past what that specific voice supports.
      3. Narrator voice — last-ditch different voice + plain kwargs.
         The listener hears the line in the wrong voice rather than a
         silent gap, which is the tradeoff users consistently prefer.
    """
    fallback_voice = narrator_voice or NARRATOR_VOICE
    seg_no_emotion = (
        Segment(seg.text, speaker=seg.speaker, emotion=None,
                scene_break=seg.scene_break)
        if seg.emotion else seg
    )
    attempts = (
        ("full", voice, seg),
        ("no-emotion", voice, seg_no_emotion),
        ("narrator-fallback", fallback_voice, seg_no_emotion),
    )
    # If the narrator itself is a non-default (possibly Piper) voice, a
    # missing binary/model makes all three attempts above fail with the
    # same error and the segment is dropped — silently emptying the
    # whole book. Append a guaranteed last resort: the bare edge
    # narrator, which is always available whenever edge-tts is
    # installed. Better a wrong-voiced line than a silent gap.
    if fallback_voice != NARRATOR_VOICE:
        attempts = attempts + (
            ("edge-default", NARRATOR_VOICE, seg_no_emotion),
        )
    # ...unless the user restricted synthesis to a provider set that
    # doesn't include the last resort. NARRATOR_VOICE is an Edge (cloud)
    # voice, so an unfiltered fallback chain sends the prose to
    # Microsoft even when only the offline provider is enabled.
    allowed = [
        a for a in attempts if _voice_allowed(a[1], enabled_providers)
    ]
    if len(allowed) != len(attempts):
        dropped = sorted({a[1] for a in attempts if a not in allowed})
        logger.debug(
            "Segment %d (ch %d): skipping fallback voice(s) %s — provider "
            "not enabled",
            idx, ch_num, ", ".join(dropped),
        )
    attempts = tuple(allowed)
    if not attempts:
        logger.warning(
            "Segment %d (ch %d) has no voice from an enabled provider "
            "(requested %s); leaving it unsynthesised rather than using "
            "a disabled provider",
            idx, ch_num, voice,
        )
        return None
    if cancel_event is not None and cancel_event.is_set():
        return None
    if voice_health is not None and voice_health.gave_up:
        return None
    last_error = None
    async with sem:
        for attempt, (label, try_voice, try_seg) in enumerate(attempts, 1):
            if cancel_event is not None and cancel_event.is_set():
                # Cancellation granularity is one segment: whatever synth
                # is in flight finishes, queued segments return here.
                return None
            if voice_health is not None and voice_health.gave_up:
                # The render has stopped trusting its voices. Whatever
                # is still queued returns here, as it does for a cancel.
                return None
            try:
                ok = await _generate_segment_audio(
                    try_seg, try_voice, path, speech_rate=speech_rate,
                )
                if ok and path.exists() and path.stat().st_size > 0:
                    if attempt > 1:
                        logger.info(
                            "TTS segment %d (ch %d) recovered on attempt %d "
                            "(%s, voice=%s)",
                            idx, ch_num, attempt, label, try_voice,
                        )
                    if voice_health is not None:
                        voice_health.piece_succeeded()
                    return path
            except Exception as exc:
                last_error = exc
                kwargs = _tts_kwargs_for_segment(
                    try_seg, try_voice, speech_rate=speech_rate,
                )
                text_preview = seg.text[:200]
                if attempt < len(attempts):
                    logger.debug(
                        "TTS attempt %d/%d (%s) failed for segment %d (ch %d): %s | "
                        "speaker=%s emotion=%s kwargs=%s text=%r",
                        attempt, len(attempts), label, idx, ch_num, exc,
                        seg.speaker, seg.emotion, kwargs, text_preview,
                    )
                    await asyncio.sleep(_TTS_RETRY_PAUSE_SECONDS)
                else:
                    logger.warning(
                        "TTS failed after %d attempts for segment %d (ch %d): %s | "
                        "speaker=%s emotion=%s last_kwargs=%s text_len=%d text=%r",
                        len(attempts), idx, ch_num, exc,
                        seg.speaker, seg.emotion, kwargs, len(seg.text), text_preview,
                    )
    # Only a piece that raised counts against the voices. One with
    # nothing to say (punctuation alone) comes back empty without an
    # error, and a run of those is no sign of trouble.
    if voice_health is not None and last_error is not None:
        voice_health.piece_failed(last_error)
    return None


async def generate_chapter_audio(
    segments, voice_mapper, output_path,
    chapter_num=0, narrator_voice=None, speech_rate=0,
    cancel_event=None, enabled_providers=None, voice_health=None,
):
    """Generate audio for a full chapter's worth of segments.

    Produces chapter *body* audio only — the per-chapter spoken heading
    ("Chapter N. Title") is synthesised separately by the caller and
    concatenated at assembly time. Keeping the heading out of the body
    keeps chapter-body caching content-addressed on prose alone, so a
    retitled chapter doesn't invalidate thousands of synthesised
    segments.
    """
    narrator = narrator_voice or NARRATOR_VOICE
    segments = _merge_small_segments(segments)

    tmp_dir = Path(tempfile.mkdtemp(prefix="ffn-tts-"))
    try:
        return await _generate_chapter_audio_inner(
            segments, voice_mapper, output_path, tmp_dir,
            chapter_num=chapter_num, narrator=narrator,
            speech_rate=speech_rate, cancel_event=cancel_event,
            enabled_providers=enabled_providers,
            voice_health=voice_health,
        )
    finally:
        # Single cleanup point — any exception path between here and the
        # ffmpeg concat (mkstemp races, gather cancellation, list-file
        # write OSError) used to leak the temp directory.
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def _generate_chapter_audio_inner(
    segments, voice_mapper, output_path, tmp_dir,
    *, chapter_num, narrator, speech_rate, cancel_event=None,
    enabled_providers=None, voice_health=None,
):
    sem = asyncio.Semaphore(_TTS_CONCURRENCY)

    # Pre-generate a silence clip inserted at speaker boundaries so the
    # multi-voice playback isn't a breathless relay.
    silence_clip = _make_silence_clip(tmp_dir, _SPEAKER_CHANGE_PAUSE_MS / 1000)
    # Longer clip substituted for <hr/> scene breaks so the listener
    # actually hears a beat between scenes.
    scene_break_clip = _make_silence_clip(tmp_dir, _SCENE_BREAK_PAUSE_MS / 1000)

    # Launch all segment TTS calls concurrently (bounded by semaphore),
    # preserving the speaker for each so we can detect voice changes
    # when stitching the chapter together. Scene-break segments are not
    # synthesised — they become a silence clip inserted in-place.
    tasks = []
    plan = []  # [(kind, speaker, task_index_or_None)], preserves order
    for i, seg in enumerate(segments):
        if seg.scene_break:
            plan.append(("scene_break", None, None))
            continue
        if not seg.text:
            continue
        voice = voice_mapper.get(seg.speaker, narrator) if seg.speaker else narrator
        seg_path = tmp_dir / f"seg_{i:06d}.mp3"
        task_idx = len(tasks)
        tasks.append((i, seg_path, seg.speaker, _generate_with_semaphore(
            sem, seg, voice, seg_path, i, chapter_num,
            speech_rate=speech_rate, narrator_voice=narrator,
            cancel_event=cancel_event, enabled_providers=enabled_providers,
            voice_health=voice_health,
        )))
        plan.append(("speech", seg.speaker, task_idx))

    # ``return_exceptions=True`` so a non-Exception raise from one
    # segment (CancelledError on shutdown, an unexpected BaseException
    # leaking out of ``_generate_with_semaphore``) doesn't cancel the
    # whole gather and orphan the in-flight ``asyncio.to_thread``
    # subprocesses (each one is a separate Piper / edge-tts call). We
    # filter exception results out below the same way we'd treat a
    # ``None`` failed segment.
    results = await asyncio.gather(
        *(t[3] for t in tasks), return_exceptions=True,
    )

    # Build the ordered playback sequence, dropping failed TTS segments
    # but keeping scene-break pauses.
    ordered = []  # [(kind, speaker, path_or_None)]
    attempted = len(tasks)
    succeeded = 0
    for kind, speaker, task_idx in plan:
        if kind == "scene_break":
            if scene_break_clip is not None:
                ordered.append(("scene_break", None, scene_break_clip))
            continue
        r = results[task_idx]
        if isinstance(r, BaseException):
            logger.warning(
                "TTS segment %d raised %s: %s",
                task_idx, type(r).__name__, r,
            )
            continue
        if r is not None:
            ordered.append(("speech", speaker, r))
            succeeded += 1

    gave_up = voice_health is not None and voice_health.gave_up
    if succeeded < attempted and not gave_up:
        # Not said when the render has given up on its voices: most of
        # what is missing was then never tried, and the render is about
        # to stop with the real reason.
        logger.warning(
            "Chapter %d: %d of %d speech segment(s) could not be "
            "synthesised; this chapter will not be cached so a retry "
            "can fill the gap",
            chapter_num, attempted - succeeded, attempted,
        )

    # Drop leading/trailing scene-break pauses — a chapter that opens or
    # closes on silence sounds like a bug, not a beat.
    while ordered and ordered[0][0] == "scene_break":
        ordered.pop(0)
    while ordered and ordered[-1][0] == "scene_break":
        ordered.pop()

    if not any(kind == "speech" for kind, _, _ in ordered):
        return ChapterAudioResult(False, attempted, succeeded)

    # Merge segments into one chapter file using ffmpeg, inserting the
    # speaker-change silence clip between consecutive segments whose
    # speakers differ, and the scene-break clip at each marker.
    list_file = tmp_dir / "segments.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        prev_speaker = None
        first = True
        last_was_scene_break = False
        for kind, speaker, sf in ordered:
            if kind == "scene_break":
                f.write(_concat_entry(sf))
                last_was_scene_break = True
                # Don't reset prev_speaker — the scene-break pause
                # already covers the speaker-change gap, so the first
                # speech segment after it shouldn't get another pause
                # stacked on top.
                continue
            if (
                silence_clip is not None
                and not first
                and not last_was_scene_break
                and speaker != prev_speaker
            ):
                f.write(_concat_entry(silence_clip))
            f.write(_concat_entry(sf))
            prev_speaker = speaker
            first = False
            last_was_scene_break = False

    try:
        result = _run_silent(
            [
                FFMPEG, "-y", "-f", "concat", "-safe", "0",
                "-i", str(list_file), "-c", "copy", str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=_FFMPEG_BUILD_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        logger.warning(
            "ffmpeg concat for ch %d timed out after %ds",
            chapter_num, _FFMPEG_BUILD_TIMEOUT_S,
        )
        return ChapterAudioResult(False, attempted, succeeded)

    if result.returncode != 0:
        tail = _decode_stderr(result.stderr).strip()[-400:]
        logger.warning("ffmpeg concat failed for ch %d: %s", chapter_num, tail)
        # Dump the concat list so the user can see what ffmpeg was asked
        # to stitch. Real failures here ("please specify the format
        # manually") often turn out to be a zero-byte segment or a bad
        # silence clip; without the list it's impossible to tell which
        # file tripped the concat demuxer.
        if logger.isEnabledFor(logging.DEBUG):
            try:
                logger.debug(
                    "ffmpeg concat list for ch %d:\n%s",
                    chapter_num, list_file.read_text(encoding="utf-8"),
                )
            except OSError:
                pass
        return ChapterAudioResult(False, attempted, succeeded)

    return ChapterAudioResult(True, attempted, succeeded)


def _escape_ffmeta(value) -> str:
    """Escape special characters for FFMETADATA1 format. The spec requires
    backslash-escaping '=', ';', '#', '\\', and any newline in both keys
    and values. Fanfic titles routinely carry `=`, `;`, or newlines from
    HTML-stripping edge cases, and ffmpeg silently fails to parse the
    whole file when any one value trips the grammar.

    Lone ``\\r`` (without a following ``\\n``) shows up in scraped HTML
    that was authored on legacy DOS-tooling and is normally invisible to
    the user, but FFMETADATA1's line-based parser can prematurely
    terminate a value when one slips through — silently dropping every
    subsequent chapter marker. Normalising lone CRs to ``\\n`` before
    the newline-escape pass keeps the value intact.
    """
    s = "" if value is None else str(value)
    return (
        s
        .replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\\n")
    )


# Map known fanfic-host suffixes to TTS-friendly display names for the
# audiobook intro line. Keys are matched as suffixes against the parsed
# netloc, so both bare and "www." hosts hit the same entry.
_SITE_DISPLAY_NAMES = {
    "archiveofourown.org": "Archive of Our Own",
    "fanfiction.net": "fanfiction dot net",
    "fictionpress.com": "fictionpress dot com",
    "royalroad.com": "Royal Road",
    "wattpad.com": "Wattpad",
    "literotica.com": "Literotica",
    "mediaminer.org": "Media Miner",
    "ficwad.com": "Fic Wad",
}


def _site_display_name(url):
    """TTS-friendly name for the source site behind ``url``.

    Falls back to the bare host (minus ``www.``) so an unknown site
    still produces a speakable phrase rather than being omitted.
    """
    from urllib.parse import urlparse

    host = (urlparse(url).netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    for suffix, name in _SITE_DISPLAY_NAMES.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return host or "the web"


async def _synthesize_heading(text, voice, output_path, speech_rate=0):
    """Synthesize a single narrator line (intro / chapter heading).

    Uses a stripped-down Segment so emotion prosody and speech-rate
    handling stay consistent with the per-segment pipeline, but without
    the attribution/pronunciation machinery that applies to prose.
    """
    seg = Segment(text)
    return await _generate_segment_audio(
        seg, voice, output_path, speech_rate=speech_rate,
    )


def _decode_stderr(value) -> str:
    """Return ``value`` as a str, robust to subprocess returning bytes.

    ``subprocess.run(..., text=True)`` is *supposed* to decode stderr for
    us, but on some frozen Windows builds it hands back a ``bytes`` object
    instead — when that slips through, ``%s`` formats as ``b'...'`` and
    the real error message is masked behind a stringified bytes repr that
    truncates the actual tail. Decoding defensively here keeps the
    warning-path output readable no matter what subprocess returned.
    """
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _concat_entry(path) -> str:
    """Format a path for an ffmpeg concat-demuxer list file. Resolves to
    an absolute POSIX-style path: the concat demuxer parses single-quoted
    values with escape-sequence semantics, so a Windows `C:\\Users\\...\\Temp\\ffn-tts-x`
    gets `\\t`/`\\n`/etc. interpreted and the file lookup fails. Forward
    slashes are accepted by ffmpeg on both platforms.
    """
    s = str(Path(path).resolve()).replace("\\", "/")
    s = s.replace("'", "'\\''")
    return f"file '{s}'\n"


# Timeout ceilings — high enough that legitimate work never trips them,
# low enough that a wedged child doesn't stall the whole pipeline.
_FFMPEG_BUILD_TIMEOUT_S = 30 * 60
_FFMPEG_CLIP_TIMEOUT_S = 60
_FFPROBE_TIMEOUT_S = 30


def _run_ffmpeg(cmd, *, step, timeout=_FFMPEG_BUILD_TIMEOUT_S):
    """Run an ffmpeg/ffprobe invocation and surface stderr on failure.
    The default `subprocess.run(check=True, capture_output=True)` raises
    CalledProcessError with the ffmpeg message hidden in `.stderr`; we
    want that in the user's face so audiobook errors are debuggable.
    """
    try:
        result = _run_silent(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"ffmpeg timed out during {step} after {timeout}s "
            f"(no progress; check disk / cpu / hung child)"
        ) from exc
    if result.returncode != 0:
        tail = _decode_stderr(result.stderr).strip().splitlines()[-20:]
        message = "\n".join(tail) or "(no ffmpeg stderr)"
        raise RuntimeError(
            f"ffmpeg failed during {step} (exit {result.returncode}):\n{message}"
        )
    return result


def build_m4b(chapter_files, story, output_path, cover_path=None, intro_file=None,
              *, cancel_event=None, audio_bitrate=AUDIOBOOK_BITRATE):
    """Merge per-chapter MP3s into a single M4B with chapter markers.

    The audiobook is made under a temporary name beside ``output_path``
    and put in place only once it is complete. ffmpeg used to write the
    final name directly, so a power cut or a crash during the last step
    left a cut-off audiobook that looked finished, and a failed re-make
    wrecked the good one already there. A new audiobook gets the
    system's usual permissions, like the other book formats; one that
    is replaced keeps the old file's. ``cancel_event``, set while the
    audiobook was being put together, stops it before it replaces
    anything.

    ``chapter_files`` is either:

    * a flat list of audio paths (legacy shape — title is taken from
      ``story.chapters[i]`` by position), or
    * a list of ``(audio_path, title)`` tuples, which the producer
      uses when some chapters' synth was skipped so titles stay
      aligned with the audio that was actually generated.

    ``intro_file``, if given, is concatenated before the first chapter
    and gets its own "Introduction" chapter marker so listeners can
    skip back to the attribution without scrubbing.
    """
    if not chapter_files:
        return None

    # build_m4b always muxes via ffmpeg, so verify it's present here
    # too — not just in generate_audiobook. Callers that invoke
    # build_m4b directly (re-mux, tests, advanced flows) otherwise hit
    # a deep RuntimeError from the first ffmpeg call instead of the
    # friendly install message.
    _check_ffmpeg()

    # Serialise writers to this output path: two renders targeting the
    # same .m4b (e.g. the same story queued twice from different entry
    # points) would otherwise have ffmpeg write over each other.
    from . import single_flight
    from .atomic import atomic_path
    with single_flight.path_lock(output_path):
        # ".m4b" last, so ffmpeg picks the same container from the
        # temporary name as from the real one.
        with atomic_path(output_path, suffix=".m4b", shared=True) as partial:
            _build_m4b_locked(
                chapter_files, story, partial, cover_path, intro_file,
                audio_bitrate=audio_bitrate,
            )
            _raise_if_cancelled(
                cancel_event,
                "Audiobook render cancelled during the final assembly.",
            )
        return output_path


def _build_m4b_locked(chapter_files, story, output_path, cover_path, intro_file,
                      *, audio_bitrate=AUDIOBOOK_BITRATE):

    # Normalise to (path, title) tuples internally.
    normalised: list[tuple[Path, str]] = []
    for i, item in enumerate(chapter_files):
        if isinstance(item, tuple):
            path, title = item
            normalised.append((Path(path), str(title)))
        else:
            path = Path(item)
            ch_title = (
                story.chapters[i].title if i < len(story.chapters)
                else f"Chapter {i + 1}"
            )
            normalised.append((path, ch_title))
    chapter_files = normalised

    tmp_dir = Path(tempfile.mkdtemp(prefix="ffn-m4b-"))
    try:
        return _build_m4b_inner(
            chapter_files, story, output_path, tmp_dir,
            cover_path=cover_path, intro_file=intro_file,
            audio_bitrate=audio_bitrate,
        )
    finally:
        # _run_ffmpeg raises RuntimeError on failure or timeout. Without
        # this finally the merged.mp3 (potentially several hundred MB)
        # leaks into /tmp on every failed mux.
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _build_m4b_inner(
    chapter_files, story, output_path, tmp_dir,
    *, cover_path=None, intro_file=None, audio_bitrate=AUDIOBOOK_BITRATE,
):

    # Build ffmpeg concat list. Paths must be absolute: ffmpeg resolves
    # `file` entries relative to the list file's own directory, so a bare
    # "ch_0001.mp3" here would be looked up inside tmp_dir.
    list_file = tmp_dir / "chapters.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        if intro_file and Path(intro_file).exists():
            f.write(_concat_entry(intro_file))
        for cf, _title in chapter_files:
            f.write(_concat_entry(cf))

    # First pass: merge all MP3s into one
    merged = tmp_dir / "merged.mp3"
    _run_ffmpeg(
        [
            FFMPEG, "-y", "-f", "concat", "-safe", "0",
            "-i", str(list_file), "-c", "copy", str(merged),
        ],
        step="concat",
    )

    def _probe_ms(path):
        # Fail closed: a chapter marker with START==END (or stale offset
        # because every subsequent marker inherited a 0-ms slot) is
        # actively harmful for a blind listener relying on M4B chapter
        # navigation. Better to surface the bad probe than write a
        # poisoned ToC.
        try:
            probe = _run_silent(
                [
                    FFPROBE, "-v", "quiet", "-show_entries",
                    "format=duration", "-of", "csv=p=0", str(path),
                ],
                capture_output=True,
                text=True,
                timeout=_FFPROBE_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"ffprobe timed out probing {path} after {_FFPROBE_TIMEOUT_S}s"
            ) from exc
        if probe.returncode != 0:
            tail = _decode_stderr(probe.stderr).strip()[-400:]
            raise RuntimeError(
                f"ffprobe failed probing {path} (exit {probe.returncode}): "
                f"{tail or '(no stderr)'}"
            )
        raw = probe.stdout.strip()
        # ffprobe emits ``N/A`` for streams whose duration it can't read
        # (occasionally observed on concat'd MP3 outputs with missing
        # Xing headers). ``float('N/A')`` raises ValueError, which
        # would otherwise abort the build at the very end of synthesis.
        if not raw or raw.upper() == "N/A":
            raise RuntimeError(
                f"ffprobe returned unusable duration for {path}: {raw!r}"
            )
        try:
            seconds = float(raw)
        except ValueError as exc:
            raise RuntimeError(
                f"ffprobe returned non-numeric duration for {path}: {raw!r}"
            ) from exc
        ms = int(round(seconds * 1000))
        if ms <= 0:
            raise RuntimeError(
                f"ffprobe returned non-positive duration for {path}: {raw!r}"
            )
        return ms

    # Get chapter durations for metadata
    chapters_meta = tmp_dir / "chapters_meta.txt"
    with open(chapters_meta, "w", encoding="utf-8") as f:
        f.write(";FFMETADATA1\n")
        f.write(f"title={_escape_ffmeta(story.title)}\n")
        f.write(f"artist={_escape_ffmeta(story.author)}\n")
        f.write(f"album={_escape_ffmeta(story.title)}\n")
        f.write("genre=Audiobook\n\n")

        offset_ms = 0
        if intro_file and Path(intro_file).exists():
            intro_ms = _probe_ms(intro_file)
            if intro_ms > 0:
                f.write("[CHAPTER]\n")
                f.write("TIMEBASE=1/1000\n")
                f.write(f"START={offset_ms}\n")
                f.write(f"END={offset_ms + intro_ms}\n")
                f.write("title=Introduction\n\n")
                offset_ms += intro_ms

        for cf, ch_title in chapter_files:
            duration_ms = _probe_ms(cf)
            f.write("[CHAPTER]\n")
            f.write("TIMEBASE=1/1000\n")
            f.write(f"START={offset_ms}\n")
            f.write(f"END={offset_ms + duration_ms}\n")
            f.write(f"title={_escape_ffmeta(ch_title)}\n\n")
            offset_ms += duration_ms

    # Convert to M4B (AAC in M4A container) with chapter metadata.
    # All -i inputs must come before output options like -map_metadata;
    # otherwise ffmpeg rejects the cover -i as "input option on output file".
    cmd = [
        FFMPEG, "-y",
        "-i", str(merged),
        "-i", str(chapters_meta),
    ]
    if cover_path and Path(cover_path).exists():
        cmd.extend(["-i", str(cover_path)])
        # -c:v mjpeg forces JPEG-encoded cover art; without it the ipod
        # muxer defaults to libx264, which refuses odd-dimension images
        # (e.g. a 75x100 webp thumbnail) and aborts the whole mux.
        cmd.extend(["-map_metadata", "1", "-map", "0:a", "-map", "2:v",
                     "-c:v", "mjpeg",
                     "-disposition:v", "attached_pic"])
    else:
        cmd.extend(["-map_metadata", "1"])
    cmd.extend([
        # The rate is set rather than taken from the first piece, so chapter audio made before
        # every provider converted to it (still in the chapter cache) cannot bring a book down
        # to 11 kHz.
        "-c:a", "aac", "-b:a", audio_bitrate, "-ar", str(AUDIO_SAMPLE_RATE),
        "-movflags", "+faststart",
        str(output_path),
    ])

    _run_ffmpeg(cmd, step="m4b mux")
    return output_path


# ── Main entry point ──────────────────────────────────────────────


FFMPEG = _find_tool("ffmpeg")
FFPROBE = _find_tool("ffprobe")
FFPLAY = _find_tool("ffplay")


# ── Voice preview ─────────────────────────────────────────────────

def detect_voices(story, map_path=None, strip_notes=False, hr_as_stars=False,
                  chapter_notes="keep"):
    """Run the character + voice pipeline on a Story without synthesising.

    Returns a list of {"name", "gender", "voice"} dicts in frequency order
    (most-mentioned speakers first). Existing mappings in map_path are
    preserved; newly-seen characters are assigned a voice and written back
    on save. ``strip_notes`` / ``hr_as_stars`` match the audiobook flags
    so preview numbers line up with what the listener will actually hear.
    """
    mapper = VoiceMapper(map_path)

    ornament_tokens = _story_ornament_tokens(story.chapters if hr_as_stars else ())
    note_rules_for = note_rules_for_book(story, strip_notes)
    full_text = ""
    all_segments = []
    for ch in story.chapters:
        text = _html_to_audiobook_text(
            ch.html, strip_notes=strip_notes, hr_as_stars=hr_as_stars,
            chapter_notes=chapter_notes,
            ornament_tokens=ornament_tokens,
            note_rules=note_rules_for(ch),
        )
        full_text += text + "\n"
        all_segments.append(_segment_chapter_text(text))

    raw_char_counts = Counter()
    for segs in all_segments:
        for seg in segs:
            if seg.speaker:
                raw_char_counts[seg.speaker] += 1

    canonical_map, char_counts = consolidate_speakers(raw_char_counts)
    characters = [name for name, count in char_counts.most_common() if count >= 2]
    genders = detect_character_genders(full_text, characters)

    results = []
    for name in characters:
        gender = genders.get(name, "neutral")
        voice = mapper.assign(name, gender)
        results.append({
            "name": name,
            "gender": gender,
            "voice": voice,
            "count": char_counts[name],
        })

    mapper.save()
    return results, mapper


def synthesize_sample(voice, text, output_path):
    """Synthesize a short preview clip to output_path (MP3) via the
    voice's provider. Accepts both legacy bare voice names and the
    ``provider:short_name`` form."""
    from . import tts_providers

    tts_providers.synthesize(voice, text, Path(output_path))
    return Path(output_path)


def play_audio_file(path):
    """Play an audio file in the background. Returns the Popen handle so
    the caller can terminate it if the user starts another preview.
    """
    try:
        return subprocess.Popen(
            [FFPLAY, "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "ffplay is required to play voice samples but was not found. "
            "Install ffmpeg (which bundles ffplay)."
        )


def _check_ffmpeg():
    """Verify ffmpeg AND ffprobe are available, raise a helpful error if not.

    The mux step at the end of audiobook generation calls ``ffprobe``
    to read each chapter MP3's duration before stitching the M4B; an
    earlier shape only checked ``ffmpeg`` here, so a system that had
    ffmpeg installed without ffprobe (some distro-stripped builds,
    minimal Docker images) would synthesise every chapter — minutes
    or hours of work — and only fail at the very last step. Probing
    both up-front gives the user the install instruction before any
    synthesis starts.
    """
    for tool, label in ((FFMPEG, "ffmpeg"), (FFPROBE, "ffprobe")):
        try:
            _run_silent(
                [tool, "-version"], capture_output=True, check=True, timeout=10,
            )
        except FileNotFoundError:
            raise RuntimeError(
                f"{label} is required for audiobook generation but was not found.\n"
                "Install ffmpeg (which bundles ffprobe) from "
                "https://ffmpeg.org/download.html\n"
                "On Windows: winget install ffmpeg\n"
                "On macOS: brew install ffmpeg\n"
                "On Linux: sudo apt install ffmpeg"
            )


# ── Attribution cache ─────────────────────────────────────────────
#
# BookNLP attribution takes minutes per book and is deterministic in the
# chapter text + backend + model-size. Caching per-chapter (hash of the
# chapter text as key) means:
#   * Re-runs after a TTS crash skip BookNLP entirely for every chapter
#     whose text hasn't changed.
#   * Fanfics that grow by one chapter only pay attribution cost for the
#     new chapter; existing chapters hit cache.
#   * A chapter edited by the author (typo fix, rewrite) is naturally
#     re-attributed because its hash no longer matches.
#
# The cache lives under ``<portable_root>/cache/attribution/`` — the
# same ``cache/`` folder that already holds HuggingFace downloads and
# chapter cache, so everything reusable across runs sits in one place.
# Two people who download the same story share attribution results
# across different output directories. One file per chapter
# (content-addressed by sha256) means concurrent renders never collide
# and a single torn write only loses one chapter.
# Version 2 (2.20.9): BookNLP results cached under version 1 were really
# the built-in attribution (its output was read from the wrong columns),
# and 2.20.8's fastcoref results named speakers after phrases like "his
# grandfather and Red", so neither may be reused.
_ATTR_CACHE_VERSION = 2


def _attr_cache_root():
    """Shared attribution-cache directory, independent of output dir."""
    from . import portable
    return portable.cache_dir() / "attribution" / f"v{_ATTR_CACHE_VERSION}"


def _attr_cache_entry_path(backend, model_size, text_hash):
    size_bucket = model_size if model_size else "_"
    return _attr_cache_root() / backend / size_bucket / f"{text_hash}.json"


def _hash_chapter_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_character_list(story):
    """Return the per-story character list as a list of strings.

    Each scraper merges the inner ``extra`` dict directly onto
    ``Story.metadata`` (see e.g. ``FFNScraper.download``,
    ``AO3Scraper.download``), so the cast lives at
    ``story.metadata["characters"]`` regardless of site. The string
    is comma-separated for FFN/FicWad/AO3; we also split on "/" so
    pairing-style entries ("Harry/Ginny") yield two names.
    """
    metadata = getattr(story, "metadata", None) or {}
    raw = metadata.get("characters") if isinstance(metadata, dict) else None
    if not raw or not isinstance(raw, str):
        return []
    parts: list[str] = []
    for chunk in raw.split(","):
        for sub in chunk.split("/"):
            name = sub.strip()
            if name:
                parts.append(name)
    return parts


def _segment_to_dict(seg):
    return {
        "text": seg.text,
        "speaker": seg.speaker,
        "emotion": seg.emotion,
        "scene_break": seg.scene_break,
    }


def _segment_from_dict(d):
    # Segment.__init__ zeroes text when scene_break=True, so pass the
    # original text through and let it do the right thing.
    return Segment(
        d.get("text", ""),
        speaker=d.get("speaker"),
        emotion=d.get("emotion"),
        scene_break=bool(d.get("scene_break", False)),
    )


def _load_attr_entry(backend, model_size, text_hash):
    """Return the cached segment dict-list for this chapter, or None."""
    path = _attr_cache_entry_path(backend, model_size, text_hash)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Attribution cache entry unreadable (%s); ignoring", exc)
        return None
    if not isinstance(data, list):
        return None
    return data


def _save_attr_entry(backend, model_size, text_hash, segment_dicts):
    """Atomically write one chapter's attribution result to the shared cache."""
    path = _attr_cache_entry_path(backend, model_size, text_hash)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(segment_dicts), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        logger.warning("Could not write attribution cache entry: %s", exc)
        try:
            if tmp.exists():
                tmp.unlink()
        except (OSError, NameError):
            pass


# ── Chapter audio cache ───────────────────────────────────────────
#
# Per-chapter TTS is the single most expensive step in the pipeline —
# a 44-chapter book is thousands of Edge-TTS round trips, each subject
# to sporadic 503s, and a failed M4B mux at the end used to mean
# re-synthesising the whole book on the next run. We content-address
# the chapter *body* audio on (segments + voice assignments + narrator
# + rate) so re-runs after any downstream failure, and re-runs with a
# different cover or different chapter titles, reuse the expensive
# synthesis. Headings are deliberately excluded from the key: they're
# cheap to regenerate and were also the source of an earlier bug where
# cached chapters silently lacked the spoken title.
_CHAPTER_CACHE_VERSION = 1


def _safe_progress(cb, i, total, title):
    """Call a user-supplied progress callback, swallowing exceptions
    so a GUI implementor's stale-frame ``wx.CallAfter`` (or any other
    raise) can't kill an audiobook render mid-flight. The render is
    the long-running work; the callback is just a status update.
    Exceptions are logged for diagnosis."""
    if cb is None:
        return
    try:
        cb(i, total, title)
    except Exception:
        logger.exception(
            "progress_callback raised at chapter %d/%d (%r); continuing render",
            i, total, title,
        )


def _chapter_audio_cache_base():
    """The folder every story's cached chapter audio lives under."""
    from . import portable

    return portable.cache_dir() / "chapter_audio"


def _chapter_cache_root(story_id):
    """Per-story cache dir for chapter body MP3s."""
    safe_id = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(story_id or "anon"))[:64]
    return (
        _chapter_audio_cache_base()
        / f"v{_CHAPTER_CACHE_VERSION}"
        / safe_id
    )


# Finished chapter audio is kept so that a render which failed part-way
# can carry on, and so that a book can be made again when chapters are
# added without synthesising the old ones a second time. Nothing used
# to clear it: every chapter of every audiobook ever made stayed, about
# 22 MB for each hour of audio, which is as much disk again as the
# audiobooks themselves. Chapter audio that no render has used for this
# many days is now removed at the end of a render. Nothing is removed
# for the first that-many days after the clean-up first runs on a cache;
# see ``_CLEANUP_STARTED_NAME``.
_CHAPTER_AUDIO_KEEP_DAYS = 30.0

# Changes the number of days. 0, "forever" or "never" keeps everything,
# which is how it used to be.
_ENV_CHAPTER_AUDIO_KEEP_DAYS = "FICARY_CHAPTER_AUDIO_KEEP_DAYS"

_SECONDS_PER_DAY = 86400.0


def _chapter_audio_keep_days():
    """How many days unused chapter audio is kept, or None for "never
    remove any". A setting that cannot be read gives the usual number:
    a typing mistake must not turn into keeping, or deleting, everything."""
    raw = os.environ.get(_ENV_CHAPTER_AUDIO_KEEP_DAYS, "").strip().lower()
    if not raw:
        return _CHAPTER_AUDIO_KEEP_DAYS
    if raw in ("forever", "never"):
        return None
    try:
        days = float(raw)
    except ValueError:
        logger.warning(
            "%s=%r is not a number of days; keeping chapter audio for %g days",
            _ENV_CHAPTER_AUDIO_KEEP_DAYS, raw, _CHAPTER_AUDIO_KEEP_DAYS,
        )
        return _CHAPTER_AUDIO_KEEP_DAYS
    if days != days or days in (float("inf"), float("-inf")) or days < 0:
        logger.warning(
            "%s=%r is not a number of days; keeping chapter audio for %g days",
            _ENV_CHAPTER_AUDIO_KEEP_DAYS, raw, _CHAPTER_AUDIO_KEEP_DAYS,
        )
        return _CHAPTER_AUDIO_KEEP_DAYS
    if days == 0:
        return None
    return days


def _mark_chapter_audio_used(path) -> None:
    """Note that a render has just used this cached chapter, by setting
    its modified time to now. That time is what the clean-up goes by:
    the "last opened" time is not kept up to date on Windows or on many
    Linux disks."""
    try:
        os.utime(path, None)
    except OSError:
        logger.debug("Could not mark %s as used", path, exc_info=True)


# Stands for "read the keep time from the setting". None cannot be used
# for that, because None is itself an answer: keep everything.
_KEEP_DAYS_FROM_SETTING = object()

# A small file in the cache folder holding the time the clean-up first
# ran there. Before the clean-up existed a chapter was never marked when
# it was reused, so the time on its file says when it was made, not when
# it was last used: a book made two months ago and added to last week
# has chapters that look two months unused. Nothing can tell those from
# chapters that really are unused, so every file is treated as used no
# earlier than this time, and nothing is removed until the keep time has
# passed since it.
_CLEANUP_STARTED_NAME = ".clean-up-started"


def _cleanup_started(base, now):
    """When the clean-up first ran on this cache, noting that down if
    this is the first time. None when it can be neither read nor noted,
    in which case nothing should be removed."""
    marker = Path(base) / _CLEANUP_STARTED_NAME
    try:
        started = float(marker.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        started = None
    # A time that is not a number, or is later than now (the clock has
    # been put back), cannot be trusted: start counting again from now.
    if started is not None and started == started and started <= now:
        return started
    try:
        marker.write_text(f"{now}\n", encoding="utf-8")
    except OSError:
        logger.debug("Could not note when the chapter audio clean-up started", exc_info=True)
        return None
    return now


def _sweep_chapter_audio_cache(*, base=None, keep_days=_KEEP_DAYS_FROM_SETTING, now=None):
    """Remove cached chapter audio that no render has used for
    ``keep_days`` (None keeps everything; left out, the setting is
    read). Returns ``(files removed, bytes freed)``.

    Only ``.mp3`` files two folders down from the cache's own folder
    (version, then story) are ever removed, and a story's folder once it
    is empty. Links are left alone. Anything that cannot be read or
    removed is skipped: clearing out a cache must never be the reason a
    render fails.
    """
    if keep_days is _KEEP_DAYS_FROM_SETTING:
        keep_days = _chapter_audio_keep_days()
    if keep_days is None:
        return 0, 0
    if base is None:
        base = _chapter_audio_cache_base()
    base = Path(base)
    if now is None:
        now = time.time()
    cutoff = now - keep_days * _SECONDS_PER_DAY
    removed = 0
    freed = 0
    try:
        version_folders = [p for p in base.iterdir() if p.is_dir() and not p.is_symlink()]
    except OSError:
        return 0, 0
    started = _cleanup_started(base, now)
    if started is None or started > cutoff:
        # Either it is not known when chapters began to be marked as
        # used, or that was less than the keep time ago: nothing can be
        # called unused for long enough yet. Once it is further back
        # than the keep time, a file's own time is enough to go by: one
        # not marked since before then has not been used since.
        return 0, 0
    for version_folder in version_folders:
        try:
            story_folders = [p for p in version_folder.iterdir() if p.is_dir() and not p.is_symlink()]
        except OSError:
            continue
        for story_folder in story_folders:
            try:
                files = list(story_folder.iterdir())
            except OSError:
                continue
            for file in files:
                try:
                    if file.suffix.lower() != ".mp3" or file.is_symlink() or not file.is_file():
                        continue
                    details = file.stat()
                    if details.st_mtime > cutoff:
                        continue
                    file.unlink()
                except OSError:
                    continue
                removed += 1
                freed += details.st_size
            try:
                # Fails, harmlessly, while anything is left in it.
                story_folder.rmdir()
            except OSError:
                pass
    if removed:
        logger.info(
            "Chapter audio cache: removed %d chapter%s not used for %g days, "
            "freeing %.0f MB (%s)",
            removed, "" if removed == 1 else "s", keep_days, freed / 1e6, base,
        )
    return removed, freed


def _chapter_cache_key(segs, voice_mapper, narrator, speech_rate):
    """Content-address the chapter body audio.

    Must cover every input that affects the rendered WAV bytes: the
    ordered segment texts/speakers/emotions/scene-breaks, the voice
    each speaker resolves to in this story, the narrator fallback, and
    the speech rate. Pronunciation overrides don't need their own
    fingerprint — they're applied to ``seg.text`` before this runs.
    """
    speakers = sorted({s.speaker for s in segs if s.speaker})
    voice_fp = {sp: voice_mapper.get(sp, narrator) for sp in speakers}
    blob = json.dumps(
        {
            "v": _CHAPTER_CACHE_VERSION,
            "segs": [
                [s.text, s.speaker, s.emotion, bool(s.scene_break)]
                for s in segs
            ],
            "voices": voice_fp,
            "narrator": narrator,
            "rate": speech_rate,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _concat_mp3s(inputs, output):
    """Lossless concat of MP3 inputs into ``output`` using the concat demuxer."""
    inputs = [Path(p) for p in inputs if p and Path(p).exists()]
    if not inputs:
        return False
    if len(inputs) == 1:
        shutil.copyfile(inputs[0], output)
        return True
    tmp_dir = Path(tempfile.mkdtemp(prefix="ffn-concat-"))
    try:
        list_file = tmp_dir / "list.txt"
        with open(list_file, "w", encoding="utf-8") as f:
            for p in inputs:
                f.write(_concat_entry(p))
        try:
            result = _run_silent(
                [
                    FFMPEG, "-y", "-f", "concat", "-safe", "0",
                    "-i", str(list_file), "-c", "copy", str(output),
                ],
                capture_output=True,
                text=True,
                timeout=_FFMPEG_BUILD_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            logger.warning(
                "ffmpeg concat timed out after %ds", _FFMPEG_BUILD_TIMEOUT_S,
            )
            return False
        if result.returncode != 0:
            logger.warning(
                "ffmpeg concat failed (%s); stderr tail: %s",
                result.returncode, (result.stderr or "").strip()[-300:],
            )
            return False
        return True
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


class AudiobookCancelled(RuntimeError):
    """Raised when a render is cancelled via ``cancel_event``. Unwinds
    through the same cleanup paths as any other failure (tmp bodies
    unlinked, build_tmp swept) — cancellation must not leave debris."""


class AudiobookVoiceUnavailable(RuntimeError):
    """Raised when a render's voices have stopped producing audio (see
    ``_VoiceHealth``), so it stops instead of trying every remaining
    piece of the book. The message says why and what was kept. Unwinds
    through the same cleanup paths as a cancel."""


def _nothing_voiced_message(voice_health, *, chapters, total) -> str:
    """What to tell the user when a render stops because its first
    chapters all came back with no audio."""
    from .tts_providers import explain_synthesis_error

    return (
        f"The audiobook was not made: the first {chapters} of its {total} "
        "chapters produced no audio at all, so the rest were not tried. "
        + explain_synthesis_error(
            voice_health.last_error,
            retry_hint="then make the audiobook again",
        )
        + " If the story is not in a language the chosen voices speak, "
        "pick voices for its language."
    )


def _voice_gave_up_message(voice_health, *, chapter, total, chapters_made) -> str:
    """What to tell the user when a render stops because its voices have
    stopped producing audio."""
    from .tts_providers import explain_synthesis_error

    parts = [
        f"The audiobook was not made: the voices stopped producing audio "
        f"at chapter {chapter} of {total}, after "
        f"{voice_health.failures_in_a_row} pieces of speech in a row failed.",
        explain_synthesis_error(
            voice_health.last_error,
            retry_hint="then make the audiobook again",
        ),
    ]
    if chapters_made:
        parts.append(
            f"The {chapters_made} chapter"
            f"{'' if chapters_made == 1 else 's'} already made "
            f"{'is' if chapters_made == 1 else 'are'} kept, so making this "
            "audiobook again carries on from there."
        )
    return " ".join(parts)


def generate_audiobook(
    story, output_dir,
    progress_callback=None,
    narrator_voice=None,
    speech_rate=0,
    attribution_backend="builtin",
    attribution_model_size=None,
    attribution_llm_config=None,
    llm_an_config=None,
    enabled_tts_providers=None,
    strip_notes=False,
    hr_as_stars=False,
    chapter_notes="keep",
    cancel_event=None,
    incomplete_callback=None,
    character_voices=None,
    mix_character_engines=False,
    *,
    note_progress=None,
):
    """Generate an M4B audiobook from a Story with character voice mapping.

    note_progress(place, chapters) is told which chapter the AI note
    check is on, and (None, chapters) once that check is over: every
    chapter is checked before any is read aloud, and working out who
    speaks each line comes after it, so this is not progress_callback's
    count (see ``exporters._NoteCheckWhereabouts``).

    narrator_voice overrides the default NARRATOR_VOICE constant.
    character_voices, when given, is the list of voice ids characters
    may be given (the web page's "same engine as the narrator"); None
    leaves every voice of the enabled providers open to them. A voice a
    loaded voice map already gave a character is kept either way.
    mix_character_engines deals characters voices from each family in
    turn (the web page's "every engine"), so one engine does not voice
    the whole cast.
    speech_rate is an integer percent delta (-50..+100 sensible range)
    applied to every TTS synthesis call on top of any emotion prosody.
    attribution_backend selects the speaker-attribution refinement pass:
    "builtin" (regex only), "fastcoref", "booknlp", or "llm". Unknown
    or uninstalled backends silently fall back to builtin.
    attribution_model_size picks a size variant for backends that
    expose one (BookNLP: "small" or "big"; ignored otherwise).
    attribution_llm_config is required when attribution_backend=="llm":
    a dict with keys ``provider``, ``model``, ``api_key``, ``endpoint``.
    llm_an_config supplies the LLM connection for the author's-note
    stripping pass. It is independent of attribution_llm_config: either
    feature can be selected without the other. When omitted it falls
    back to attribution_llm_config for an "llm" attribution backend,
    which is how callers used to reach it.
    strip_notes, when True, drops paragraph-level author's notes before
    synthesis (listeners who want A/Ns read aloud can leave it off).
    hr_as_stars, when True, replaces every scene divider (<hr/> plus
    text-based patterns like ``---``, ``* * *``, ``oOo``) with a 1.5s
    silence clip so the chapter stitcher inserts a real beat instead of
    synthesising the divider as literal speech.
    progress_callback(current_chapter, total_chapters, title) is called
    after each chapter is synthesized.
    """
    _check_ffmpeg()
    narrator = narrator_voice or NARRATOR_VOICE
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Voice map persists per story
    map_path = _legacy.migrate_sidecar(output_dir / f".ficary-voices-{story.id}.json")
    mapper = VoiceMapper(map_path)

    # Pronunciation overrides — optional user-editable JSON map:
    # {"Tom Riddle": "Tom Rid-ull", "Nym-a-dora": "Nim-fa-dora", ...}
    # Case-sensitive literal substitution applied before TTS. Per-story
    # so edits survive re-renders of the same audiobook.
    pron_path = _legacy.migrate_sidecar(output_dir / f".ficary-pronunciations-{story.id}.json")
    pronunciation_map = _load_pronunciation_map(pron_path)
    if not pron_path.exists():
        skeleton = {
            "_comment": (
                "Pronunciation overrides for TTS. Keys are replaced "
                "verbatim in every segment before synthesis (case-"
                "sensitive). Keys starting with '_' are ignored. "
                "Example: \"Hermione\": \"Her-my-oh-nee\""
            )
        }
        from .atomic import atomic_write_text

        atomic_write_text(pron_path, json.dumps(skeleton, indent=2) + "\n")

    # Unified per-story LLM analysis — one round-trip producing
    # pronunciations + profiles + narrator suggestion in a single
    # response. Replaces three separate calls that each shipped the
    # same 40 KB excerpt and character list (~3x the bill on cloud
    # providers, three round-trips on Ollama). Result is consumed by
    # the pronunciation block here, the profile block after attribution,
    # and the narrator block at voice-assignment time. Empty/None on
    # any failure so each consumer no-ops naturally.
    unified_analysis: dict | None = None
    _raise_if_cancelled(cancel_event, "Audiobook render cancelled.")
    if attribution_backend == "llm" and attribution_llm_config:
        from . import character_profile

        seed_text = "\n\n".join(
            ch.html for ch in story.chapters[:2]
        )[:40000]
        unified_analysis = character_profile.analyze_story_via_llm(
            character_list=_extract_character_list(story),
            full_text=seed_text,
            llm_config=attribution_llm_config,
        )

    # Pronunciation seeding — only fires on first render of a story
    # (existing user-edited maps are never overwritten). Reads from
    # the unified analysis above instead of making its own call.
    if (
        not pronunciation_map
        and unified_analysis
        and unified_analysis.get("pronunciations")
    ):
        seeded_pron = unified_analysis["pronunciations"]
        if _seed_pronunciation_file(pron_path, seeded_pron):
            pronunciation_map = _load_pronunciation_map(pron_path)
            logger.info(
                "AI suggested %d pronunciations", len(seeded_pron),
            )

    if pronunciation_map:
        logger.info("Loaded %d pronunciation overrides", len(pronunciation_map))

    # Gather full text for gender detection — honours the caller's
    # strip-notes / hr-as-stars preferences so A/Ns and dividers are
    # handled consistently with what the listener will hear.
    # LLM note-stripping is its own setting. It used to be reachable
    # only when the attribution backend also happened to be "llm", so
    # asking for one feature silently required the other.
    an_config = llm_an_config
    if an_config is None and attribution_backend == "llm":
        an_config = attribution_llm_config
    from . import attribution as _note_attribution
    note_check = _note_attribution.NoteCheckRun(
        an_config if strip_notes else None,
    )
    ornament_tokens = _story_ornament_tokens(story.chapters if hr_as_stars else ())
    note_rules_for = note_rules_for_book(story, strip_notes)
    full_text = ""
    chapter_texts = []
    whereabouts = _NoteCheckWhereabouts(note_progress, len(story.chapters))
    for place, ch in enumerate(story.chapters, 1):
        # Each pass here can be an LLM round-trip per chapter, so a
        # Cancel during preprocessing used to keep billing requests for
        # the whole book before the first chapter-loop check.
        _raise_if_cancelled(
            cancel_event, "Audiobook render cancelled during preprocessing."
        )
        text = _html_to_audiobook_text(
            ch.html, strip_notes=strip_notes, hr_as_stars=hr_as_stars,
            chapter_notes=chapter_notes,
            ornament_tokens=ornament_tokens,
            note_rules=note_rules_for(ch),
        )
        if note_check.config is not None:
            # Backstop: regex-based strip_note_paragraphs may have left
            # disguised A/Ns (mid-chapter outros, beta thanks dressed as
            # prose). Ask the LLM to flag any remaining ones.
            whereabouts.checking(place)
            text = _llm_strip_an_paragraphs(
                text, note_check.config,
                note_check=note_check,
                chapter_label=f"chapter {ch.number}",
            )
        else:
            whereabouts.not_checking()
            if note_check.stopped:
                # The check was given up on earlier in this book. Count
                # the chapter, so the closing line says how many went
                # without.
                note_check.chapter_skipped()
        chapter_texts.append(text)
        full_text += text + "\n"
    # Before the voices are worked out, which can take as long again.
    whereabouts.not_checking()

    # Say how the note check went before the long part of the render
    # starts. A listener otherwise finds out from hearing the notes.
    note_check_summary = note_check.summary()
    if note_check_summary:
        logger.log(
            logging.WARNING if note_check.had_problems else logging.INFO,
            "%s", note_check_summary,
        )

    # Parse all segments to find character names, honouring scene breaks.
    all_segments = []
    for text in chapter_texts:
        segs = _segment_chapter_text(text)
        all_segments.append(segs)

    # Pull the metadata-derived character list (AO3 character tags,
    # FFN's third bare segment, FicWad's story-characters span) and
    # use it as a closed-world prior for both the LLM prompt and
    # heuristic post-refinement.
    character_list = _extract_character_list(story)

    # Optional neural refinement pass — replaces / augments the regex
    # speaker attribution. Silently no-ops if the backend isn't
    # installed, so the render never fails on a missing dep.
    if attribution_backend and attribution_backend != "builtin":
        from . import attribution

        # The cache key encodes (backend, size_bucket, chapter_hash).
        # For the LLM backend the (provider, model) pair determines
        # the answer, so encode that into the size_bucket slot.
        if attribution_backend == "llm" and attribution_llm_config:
            cache_size_bucket = attribution.llm_cache_token(
                attribution_llm_config.get("provider", ""),
                attribution_llm_config.get("model", ""),
            )
        else:
            cache_size_bucket = attribution_model_size

        hits = 0
        misses = 0
        for idx, (text, segs) in enumerate(zip(chapter_texts, all_segments)):
            _raise_if_cancelled(
                cancel_event,
                "Audiobook render cancelled during speaker attribution.",
            )
            key = _hash_chapter_text(text)
            cached = _load_attr_entry(
                attribution_backend, cache_size_bucket, key,
            )
            if cached is not None:
                all_segments[idx] = [_segment_from_dict(d) for d in cached]
                hits += 1
                continue
            refined = attribution.refine_speakers(
                segs, text,
                backend=attribution_backend,
                model_size=attribution_model_size,
                character_list=character_list,
                llm_config=attribution_llm_config,
            )
            all_segments[idx] = refined
            # Only persist when the backend actually ran. On fallback
            # (backend missing or raised) refine_speakers returns the
            # unrefined builtin segments — saving those under the
            # requested backend's cache key would make the next render
            # see a "cache hit" and skip the real refinement forever.
            if attribution.has_failed(
                attribution_backend, attribution_model_size,
                llm_config=attribution_llm_config,
            ):
                misses += 1
                continue
            # Persist immediately so an interrupted run preserves
            # per-chapter progress — re-running won't repeat completed
            # attribution work.
            _save_attr_entry(
                attribution_backend, cache_size_bucket, key,
                [_segment_to_dict(s) for s in refined],
            )
            misses += 1
        if hits or misses:
            logger.info(
                "Attribution cache: %d hit%s, %d miss%s (%s)",
                hits, "" if hits == 1 else "es",
                misses, "" if misses == 1 else "es",
                _attr_cache_root(),
            )

    # Backend-agnostic post-attribution refinement — runs on both
    # builtin and neural output (including cache-loaded segments), so
    # rebuilding audio from an existing attribution cache still picks
    # up the latest self-intro / junk-speaker passes.
    from . import attribution as _post_attribution
    _post_attribution.post_refine(all_segments, character_list=character_list)

    # Apply pronunciation overrides to every segment's text before TTS.
    if pronunciation_map:
        for segs in all_segments:
            for seg in segs:
                seg.text = _apply_pronunciation_map(seg.text, pronunciation_map)

    # Count character mentions across all chapters
    raw_char_counts = Counter()
    for segs in all_segments:
        for seg in segs:
            if seg.speaker:
                raw_char_counts[seg.speaker] += 1

    # Merge short/long name variants so Ron, Ron Weasley, Weasley all
    # map to the same voice within this story.
    canonical_map, char_counts = consolidate_speakers(raw_char_counts)
    if canonical_map:
        # Rewrite each segment's speaker to the canonical form.
        for segs in all_segments:
            for seg in segs:
                if seg.speaker and seg.speaker in canonical_map:
                    seg.speaker = canonical_map[seg.speaker]

    # Only assign voices to characters with 2+ dialogue instances
    characters = [name for name, count in char_counts.most_common() if count >= 2]
    genders = detect_character_genders(full_text, characters)

    # Accent + profile maps live next to the audiobook output. The
    # accent map is the user's hand-editable override; the profile
    # map is whatever the LLM most-recently classified. Both survive
    # re-renders so edits aren't clobbered. Only seed when empty.
    from . import accent_map as _accent_map
    accents_path = _legacy.migrate_sidecar(output_dir / f".ficary-accents-{story.id}.json")
    profile_path = _legacy.migrate_sidecar(output_dir / f".ficary-profile-{story.id}.json")
    accents = _accent_map.filter_user_entries(_accent_map.load_accents(accents_path))
    profiles = _accent_map.filter_user_entries(_accent_map.load_profiles(profile_path))

    if (
        unified_analysis
        and characters
        and (not profiles or not accents)
    ):
        from . import character_profile

        seeded = unified_analysis.get("profiles") or {}
        if seeded:
            # Only fill in keys the user hasn't already set — never
            # clobber a hand-edited entry.
            for name, profile in seeded.items():
                profiles.setdefault(name, profile)
            _accent_map.save_profiles(profile_path, profiles)
            for name, accent in character_profile.derive_accents_from_profiles(
                seeded
            ).items():
                accents.setdefault(name, accent)
            _accent_map.save_accents(accents_path, accents)
            logger.info(
                "AI filled in %d character profile entries",
                len(seeded),
            )

        # Narrator voice suggestion — only fires when the caller hasn't
        # forced ``narrator_voice``. The LLM picks gender + accent that
        # match the story's tone; we translate that into a real voice id
        # by filtering the live provider catalog.
        if not narrator_voice:
            narrator_profile = unified_analysis.get("narrator")
            if narrator_profile:
                picked = character_profile.pick_narrator_voice_for_profile(
                    profile=narrator_profile,
                    enabled_providers=enabled_tts_providers,
                    fallback=narrator,
                )
                if picked and picked != narrator:
                    logger.info(
                        "AI narrator-voice suggestion: %s (%s — %s)",
                        picked,
                        narrator_profile.get("accent") or "any",
                        narrator_profile.get("rationale") or "",
                    )
                    narrator = picked

    if not accents_path.exists():
        _accent_map.save_accents(accents_path, accents)
    if not profile_path.exists():
        _accent_map.save_profiles(profile_path, profiles)

    pool = _build_voice_pool(
        characters=characters,
        genders=genders,
        profiles=profiles,
        accents=accents,
        enabled_providers=enabled_tts_providers,
        narrator_voice=narrator,
        character_voices=character_voices,
        mix_groups=mix_character_engines,
    )
    if pool:
        mapper.set_voice_pool(pool)

    logger.info("Detected %d speaking characters (merged from %d raw)",
                len(characters), len(raw_char_counts))
    # Assign every speaker — earlier code limited this to the first 15
    # which silently routed every 16-th-and-beyond character through
    # the narrator voice (the unmapped fallback in mapper.get). Logging
    # stays capped so a fic with 80 named speakers doesn't drown the
    # status pane in voice-pick lines.
    log_cap = 15
    for idx, name in enumerate(characters):
        profile = profiles.get(name) or {}
        gender = profile.get("gender") or genders.get(name) or "neutral"
        voice = mapper.assign(name, gender)
        accent = accents.get(name) or profile.get("accent") or "any"
        if idx < log_cap:
            logger.info("  %s (%s, %s) → %s", name, gender, accent, voice)
    if len(characters) > log_cap:
        logger.info(
            "  ... and %d more (assigned, log truncated for brevity)",
            len(characters) - log_cap,
        )

    mapper.save()

    # Generate audio for each chapter.
    #
    # Body (prose) and heading ("Chapter N. Title") are produced and
    # cached separately:
    #   * Body is expensive (hundreds of TTS calls) and content-addressed
    #     in the persistent cache under portable.cache_dir(), so re-runs
    #     after a failed mux or cover download skip re-synthesis.
    #   * Heading is cheap (one TTS call) and regenerated per run —
    #     a title edit or a prior heading-synth failure can't poison
    #     future runs the way an inline-with-body cache would.
    cache_root = _chapter_cache_root(story.id)
    cache_root.mkdir(parents=True, exist_ok=True)
    build_tmp = Path(tempfile.mkdtemp(prefix="ffn-audiobook-", dir=output_dir))

    try:
        return _generate_audiobook_inner(
            story=story,
            output_dir=output_dir,
            build_tmp=build_tmp,
            cache_root=cache_root,
            mapper=mapper,
            narrator=narrator,
            speech_rate=speech_rate,
            progress_callback=progress_callback,
            all_segments=all_segments,
            cancel_event=cancel_event,
            enabled_providers=enabled_tts_providers,
            incomplete_callback=incomplete_callback,
        )
    finally:
        # Single cleanup point — any exception before the original
        # build_m4b's finally clause (cover fetch raise, intro TTS
        # bug, progress_callback raise mid-loop) used to leak the
        # per-run scratch dir holding assembled chapter MP3s. Cache
        # under ``portable.cache_dir()`` is intentionally left alone.
        shutil.rmtree(build_tmp, ignore_errors=True)


def _raise_if_cancelled(cancel_event, message):
    """Abort the render when the user has pressed Cancel.

    The per-chapter loop already checks, but the tail of a render
    (cover fetch, intro synthesis, M4B mux) used to run to completion
    regardless, so Cancel during the last chapter still produced — and
    auto-uploaded — a finished book.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise AudiobookCancelled(message)


def _format_incomplete_report(incomplete, total) -> str:
    """One line naming the chapters that lost prose."""
    shown = [
        f"ch {num} ({missing}/{attempted} segments missing)"
        for num, _title, missing, attempted in incomplete[:5]
    ]
    if len(incomplete) > 5:
        shown.append(f"and {len(incomplete) - 5} more")
    return (
        f"Incomplete audiobook: {len(incomplete)} of {total} chapter(s) "
        f"are missing speech — {', '.join(shown)}. Those chapters were "
        "not cached; re-run the render to retry them."
    )


def _book_bitrate(voices) -> str:
    """The audiobook's AAC bitrate for the voices in it: higher when any of them comes from a
    provider that gives its audio uncompressed (``lossless``), whose detail 64 kbps would lose."""
    from . import tts_providers

    for voice in voices:
        provider_name, _ = tts_providers.parse_voice_id(_namespace_legacy(voice))
        if getattr(tts_providers.get_provider(provider_name), "lossless", False):
            return AUDIOBOOK_BITRATE_FOR_LOSSLESS_VOICES
    return AUDIOBOOK_BITRATE


def _generate_audiobook_inner(
    *,
    story, output_dir, build_tmp, cache_root,
    mapper, narrator, speech_rate, progress_callback, all_segments,
    cancel_event=None, enabled_providers=None, incomplete_callback=None,
):
    chapter_files = []
    total = len(story.chapters)
    cache_hits = 0
    cache_misses = 0
    # (chapter number, title, missing segments, attempted segments) for
    # every chapter that lost prose. Reported at the end so the listener
    # learns the book is short of the source before they play it.
    incomplete: list[tuple] = []
    # One tally for the whole render, so a voice service that is down
    # or refusing stops it within seconds instead of at the last chapter.
    voice_health = _VoiceHealth()
    # Chapters that were attempted and came back with no audio at all.
    silent_chapters = 0

    display_ns = _chapter_display_numbers(
        (i, c.title) for i, c in enumerate(story.chapters, 1)
    )
    for i, (ch, segs) in enumerate(zip(story.chapters, all_segments), 1):
        if cancel_event is not None and cancel_event.is_set():
            raise AudiobookCancelled(
                f"Audiobook render cancelled after chapter {i - 1} of {total}."
            )
        body_key = _chapter_cache_key(segs, mapper, narrator, speech_rate)
        body_path = cache_root / f"{body_key}.mp3"

        if body_path.exists() and body_path.stat().st_size > 0:
            cache_hits += 1
            # So the clean-up at the end counts this chapter as in use.
            _mark_chapter_audio_used(body_path)
        else:
            # Keep the .mp3 extension last so ffmpeg can infer the output
            # format; a trailing ".tmp" confuses the muxer with "Invalid
            # argument". os.replace still handles the atomic swap.
            tmp_body = body_path.with_name(body_path.stem + ".tmp" + body_path.suffix)
            # try/finally — the persistent cache lives under
            # portable.cache_dir() and isn't swept by build_tmp's
            # cleanup. If ``asyncio.run`` raises (CancelledError,
            # OOM, ffmpeg-not-found mid-render, Piper crash, etc.) the
            # tmp body must still be unlinked or future runs accumulate
            # zero-byte / partial files in the cache root.
            try:
                success = asyncio.run(
                    generate_chapter_audio(
                        segs, mapper, tmp_body,
                        chapter_num=i, narrator_voice=narrator,
                        speech_rate=speech_rate,
                        cancel_event=cancel_event,
                        enabled_providers=enabled_providers,
                        voice_health=voice_health,
                    )
                )
                if cancel_event is not None and cancel_event.is_set():
                    # The chapter came back partial (queued segments
                    # returned early) — don't cache it as complete.
                    if tmp_body.exists():
                        tmp_body.unlink(missing_ok=True)
                    raise AudiobookCancelled(
                        f"Audiobook render cancelled during chapter {i} of {total}."
                    )
                if voice_health.gave_up:
                    # Same shape as a cancel: the chapter came back
                    # partial, and the except below removes its file.
                    raise AudiobookVoiceUnavailable(
                        _voice_gave_up_message(
                            voice_health, chapter=i, total=total,
                            chapters_made=cache_hits + cache_misses,
                        )
                    )
            except BaseException:
                if tmp_body.exists():
                    tmp_body.unlink(missing_ok=True)
                raise
            if success and tmp_body.exists() and tmp_body.stat().st_size > 0:
                if getattr(success, "complete", True):
                    os.replace(tmp_body, body_path)
                    cache_misses += 1
                else:
                    # The chapter is missing prose. Use what we have for
                    # this build so the render still produces something
                    # playable, but keep it out of the shared cache: a
                    # cached partial is indistinguishable from a complete
                    # chapter, so the gap would survive every retry.
                    partial_body = build_tmp / f"partial_{i:04d}.mp3"
                    os.replace(tmp_body, partial_body)
                    body_path = partial_body
                    incomplete.append(
                        (i, ch.title, success.missing, success.attempted)
                    )
            else:
                logger.warning("No audio generated for chapter %d", i)
                attempted = getattr(success, "attempted", 0) or 0
                incomplete.append((i, ch.title, attempted, attempted))
                if tmp_body.exists():
                    tmp_body.unlink(missing_ok=True)
                if attempted:
                    silent_chapters += 1
                nothing_voiced_yet = (
                    cache_hits == 0 and voice_health.pieces_succeeded == 0
                )
                if (
                    nothing_voiced_yet
                    and silent_chapters >= _SILENT_CHAPTERS_BEFORE_GIVING_UP
                ):
                    raise AudiobookVoiceUnavailable(
                        _nothing_voiced_message(
                            voice_health, chapters=silent_chapters, total=total,
                        )
                    )
                _safe_progress(progress_callback, i, total, ch.title)
                continue

        # Heading synth per run — if it fails we fall back to the body
        # alone so the chapter is still audible, just untitled.
        heading_text = _format_chapter_heading(display_ns[i], ch.title)
        heading_path = build_tmp / f"heading_{i:04d}.mp3"
        try:
            heading_ok = asyncio.run(
                _synthesize_heading(
                    heading_text, narrator, heading_path,
                    speech_rate=speech_rate,
                )
            )
        except Exception as exc:
            logger.warning(
                "Chapter %d heading TTS failed (%s); chapter will play untitled",
                i, exc,
            )
            heading_ok = False

        assembled = build_tmp / f"ch_{i:04d}.mp3"
        if heading_ok and heading_path.exists() and heading_path.stat().st_size > 0:
            if not _concat_mp3s([heading_path, body_path], assembled):
                # Concat failed — fall back to body only.
                shutil.copyfile(body_path, assembled)
        else:
            shutil.copyfile(body_path, assembled)
        # Keep the chapter's title alongside its audio so a chapter
        # whose synth was skipped earlier can't shift every subsequent
        # title in the M4B metadata.
        chapter_files.append((assembled, ch.title))

        _safe_progress(progress_callback, i, total, ch.title)

    if not chapter_files:
        raise RuntimeError("No chapter audio was generated.")

    # Every chapter this render reused has been marked as used by now,
    # so this only removes audio that belongs to books nobody has made
    # or re-made lately.
    try:
        _sweep_chapter_audio_cache()
    except Exception:  # noqa: BLE001 — tidying up must not fail the render
        logger.debug("Chapter audio cache clean-up failed", exc_info=True)

    if incomplete:
        summary = _format_incomplete_report(incomplete, total)
        logger.warning("%s", summary)
        _safe_progress(progress_callback, total, total, summary)
        if incomplete_callback is not None:
            try:
                incomplete_callback(summary, list(incomplete))
            except Exception:
                logger.exception(
                    "incomplete_callback raised; continuing render",
                )

    logger.info(
        "Chapter audio cache: %d hit%s, %d miss%s (%s)",
        cache_hits, "" if cache_hits == 1 else "s",
        cache_misses, "" if cache_misses == 1 else "es",
        cache_root,
    )

    _raise_if_cancelled(
        cancel_event, f"Audiobook render cancelled after {total} chapter(s)."
    )

    # Download cover image for embedding
    cover_path = None
    cover_url = story.metadata.get("cover_url")
    if cover_url:
        from .exporters import _fetch_cover_image

        result = _fetch_cover_image(cover_url)
        if result:
            img_bytes, media_type = result
            ext = "jpg" if "jpeg" in media_type else media_type.split("/")[-1]
            cover_path = build_tmp / f"cover.{ext}"
            cover_path.write_bytes(img_bytes)

    # Synthesize a short attribution intro — "Title, by Author.
    # Downloaded from <site>." — so the opening of the audiobook names
    # what it is rather than dropping the listener straight into prose.
    intro_path = build_tmp / "intro.mp3"
    intro_text = (
        f"{story.title}, by {story.author}. "
        f"Downloaded from {_site_display_name(story.url)}."
    )
    try:
        intro_ok = asyncio.run(
            _synthesize_heading(intro_text, narrator, intro_path, speech_rate=speech_rate)
        )
        if not intro_ok or not intro_path.exists() or intro_path.stat().st_size == 0:
            intro_path = None
    except Exception as exc:
        logger.warning("Audiobook intro TTS failed (%s); continuing without it", exc)
        intro_path = None

    # Build final M4B
    from .exporters import _safe_filename

    filename = f"{_safe_filename(story.title)} - {_safe_filename(story.author)}.m4b"
    m4b_path = output_dir / filename

    _raise_if_cancelled(
        cancel_event, "Audiobook render cancelled before the final assembly."
    )

    logger.info("Building M4B with %d chapters...", len(chapter_files))
    # build_tmp cleanup is handled by the outer ``generate_audiobook``
    # finally clause so any exception path before this point also clears
    # the per-run scratch dir.
    build_m4b(
        chapter_files, story, m4b_path, cover_path, intro_file=intro_path,
        cancel_event=cancel_event,
        audio_bitrate=_book_bitrate({narrator, *mapper.mapping.values()}),
    )

    if cancel_event is not None and cancel_event.is_set():
        # Cancel landed during the mux. Don't hand back a file the user
        # asked us to stop making — a later auto-upload would ship it.
        m4b_path.unlink(missing_ok=True)
        raise AudiobookCancelled(
            "Audiobook render cancelled during the final assembly."
        )

    return m4b_path
