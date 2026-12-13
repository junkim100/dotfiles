#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "openai[realtime]>=3.36.1",
# ]
# ///
"""Synthesize technical audio briefings from structured Markdown scripts via OpenAI.

Defaults to the OpenAI Realtime API (gpt-realtime-2.1-mini), which replaces the
deprecated /v1/audio/speech models scheduled for shutdown on January 6, 2027.
Also supports --api speech for OpenAI-compatible gateways or explicit legacy use.

Core parsing, linting, chunking, caching, stitching, and packaging use only the
Python standard library so tests and --dry-run work without installing openai.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Callable, Iterable
import wave

SAMPLE_RATE = 24000
SAMPLE_WIDTH = 2  # 16-bit signed PCM
CHANNELS = 1
BYTES_PER_SECOND = SAMPLE_RATE * SAMPLE_WIDTH * CHANNELS

PARAGRAPH_PAUSE_S = 0.35
SPEAKER_SWITCH_PAUSE_S = 0.45
EPISODE_LEAD_IN_S = 0.20
EPISODE_TAIL_OUT_S = 0.45
M4B_INTER_EPISODE_PAUSE_S = 1.20
MIN_PAUSE_S = 0.10
MAX_PAUSE_S = 5.00

DEFAULT_REALTIME_MODEL = "gpt-realtime-2.1-mini"
DEFAULT_SPEECH_MODEL = "gpt-4o-mini-tts"
DEPRECATED_SPEECH_MODELS = frozenset({
    "tts-1",
    "tts-1-hd",
    "gpt-4o-mini-tts",
    "gpt-4o-mini-tts-2025-03-20",
    "gpt-4o-mini-tts-2025-12-15",
})
NO_INSTRUCTIONS_SPEECH_MODELS = frozenset({"tts-1", "tts-1-hd"})

REALTIME_VOICES = (
    "cedar",
    "marin",
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "sage",
    "shimmer",
    "verse",
)
SPEECH_VOICES = REALTIME_VOICES + ("fable", "nova", "onyx")

DEFAULT_VOICE_A = "marin"
DEFAULT_VOICE_B = "cedar"

# Rough planning estimates (USD per spoken minute) for --dry-run budget checks.
EST_USD_PER_MIN = {
    "realtime": 0.024,
    "speech": 0.015,
}
EST_WORDS_PER_MIN_EN = 150.0
EST_CHARS_PER_MIN_KO = 320.0

DEFAULT_MAX_CHARS = {
    ("realtime", "en"): 1200,
    ("realtime", "ko"): 700,
    ("speech", "en"): 3200,
    ("speech", "ko"): 1800,
}

MAX_CHUNKS_PER_REALTIME_CONN = 40
CHUNK_TIMEOUT_SECONDS = 180.0
SESSION_UPDATE_TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 3

SPEAKER_ALIASES = {
    "HOST": "A",
    "HOST_A": "A",
    "HOSTA": "A",
    "EXPERT": "A",
    "A": "A",
    "HOST_B": "B",
    "HOSTB": "B",
    "PEER": "B",
    "B": "B",
}

# Disallowed phonetic Hangul transliterations of English technical terms (in --lang ko).
KOREAN_TRANSLITERATION_TERMS = (
    "하네스",
    "샌드박스",
    "스펙",
    "스키마",
    "플래그",
    "샘플",
    "머지",
    "서빙",
    "토큰",
    "프롬프트",
    "에이전트",
    "워크플로우",
    "트레이드오프",
    "체크포인트",
    "파라미터",
    "메타데이터",
    "클러스터",
    "컨텍스트",
    "로깅",
    "디버깅",
    "파이프라인",
)

RE_EPISODE_HEADING = re.compile(r"^##\s+(.+?)\s*$")
RE_SERIES_HEADING = re.compile(r"^#\s+(.+?)\s*$")
RE_SUBHEADING = re.compile(r"^#{3,6}\s+(.+?)\s*$")
RE_SUMMARY_COMMENT = re.compile(r"^<!--\s*summary\s*:\s*(.+?)\s*-->$", re.IGNORECASE)
RE_HTML_COMMENT = re.compile(r"^<!--.*?-->$")
RE_SPEAKER_LINE = re.compile(r"^\[([A-Za-z_]+)\]\s*(?::\s*(.*))?$")
RE_SPEAKER_PLAIN = re.compile(r"^(HOST_A|HOST_B|HOST|EXPERT|PEER)\s*:\s*(.+)$", re.IGNORECASE)
RE_PAUSE_LINE = re.compile(r"^\[PAUSE(?:\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s)?)?\]\s*$", re.IGNORECASE)
RE_TABLE_SEP = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
RE_RAW_URL = re.compile(r"https?://\S+")
RE_DEEP_PATH = re.compile(r"(?:[A-Za-z0-9._-]+/){3,}[A-Za-z0-9._-]+")
RE_MATH_SYMBOL = re.compile(r"[\u0394\u2206\u03a0\u03a3\u03ba\u03b2\u03c4\u03bb\u03b8\u2207\u2264\u2265\u00b1\u00d7\u2208\u27e8\u27e9\u2225]|\\(?:frac|sum|text|mathbb|mathcal|Delta|Pi|Sigma|beta|tau)\b|\$[^$]+\$")
RE_HIGH_PRECISION_DECIMAL = re.compile(r"\b\d+\.\d{3,}\b")
RE_EPISODE_PREFIX = re.compile(r"^(?:episode|ep\.?|part|chapter)\s*\d+\s*[:.]\s*", re.IGNORECASE)


@dataclass
class Segment:
    kind: str  # "speech" or "pause"
    speaker: str = "A"  # "A" or "B"
    text: str = ""
    seconds: float = 0.0
    line_no: int = 0


@dataclass
class Episode:
    index: int
    title: str
    slug: str
    summary: str = ""
    segments: list[Segment] = field(default_factory=list)


@dataclass
class ScriptDocument:
    title: str
    episodes: list[Episode]
    raw_lines: list[str] = field(default_factory=list)


@dataclass
class LintIssue:
    severity: str  # "error" or "warning"
    episode: int  # 0 for document-level
    line_no: int
    message: str


@dataclass
class ChunkResult:
    pcm: bytes
    transcript: str = ""
    from_cache: bool = False
    fidelity_warning: str | None = None


def slugify(text: str, fallback: str) -> str:
    stripped = RE_EPISODE_PREFIX.sub("", text).strip()
    has_non_ascii = any(ord(ch) > 127 for ch in stripped)
    cleaned = re.sub(r"[^a-z0-9]+", "-", stripped.lower()).strip("-")
    if not cleaned:
        return fallback
    if has_non_ascii and len(re.findall(r"[a-z]", cleaned)) < 4:
        return fallback
    if len(cleaned) <= 64:
        return cleaned
    trimmed = cleaned[:65]
    if "-" in trimmed:
        trimmed = trimmed.rsplit("-", 1)[0]
    else:
        trimmed = cleaned[:64]
    return trimmed.rstrip("-") or fallback


def clean_spoken_text(text: str) -> str:
    """Strip light Markdown syntax while preserving natural spoken text."""
    # Convert [label](url) to label.
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Strip inline backticks.
    text = re.sub(r"`([^`]+)`", r"\1", text)
    # Strip bold/italic markers without disturbing snake_case identifiers.
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"(?<!\w)\*([^*]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", text)
    # Collapse internal whitespace.
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_pause_seconds(amount: str | None, unit: str | None) -> float:
    if not amount:
        return 0.8
    val = float(amount)
    if (unit or "s").lower() == "ms":
        val = val / 1000.0
    return max(MIN_PAUSE_S, min(MAX_PAUSE_S, val))


def parse_script(markdown_text: str, default_title: str = "Audio Briefing") -> ScriptDocument:
    """Parse structured episode Markdown into a ScriptDocument."""
    text = markdown_text.lstrip("\ufeff")
    lines = text.splitlines()
    series_title = default_title
    episodes: list[Episode] = []
    current_episode: Episode | None = None
    current_speaker = "A"
    para_lines: list[str] = []
    para_start_line = 0
    in_code_fence = False

    def ensure_episode(line_no: int) -> Episode:
        nonlocal current_episode
        if current_episode is None:
            current_episode = Episode(
                index=1,
                title=series_title,
                slug=slugify(series_title, "episode"),
            )
            episodes.append(current_episode)
        return current_episode

    def flush_paragraph() -> None:
        nonlocal para_lines, para_start_line
        if not para_lines:
            return
        ep = ensure_episode(para_start_line)
        joined = " ".join(part.strip() for part in para_lines if part.strip())
        cleaned = clean_spoken_text(joined)
        if cleaned:
            ep.segments.append(
                Segment(
                    kind="speech",
                    speaker=current_speaker,
                    text=cleaned,
                    line_no=para_start_line,
                )
            )
        para_lines = []
        para_start_line = 0

    for line_no, raw_line in enumerate(lines, 1):
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            in_code_fence = not in_code_fence
            continue

        if in_code_fence:
            continue

        if not stripped:
            flush_paragraph()
            continue

        m_series = RE_SERIES_HEADING.match(stripped)
        if m_series and not episodes and current_episode is None and not para_lines:
            series_title = m_series.group(1).strip()
            continue

        m_ep = RE_EPISODE_HEADING.match(stripped)
        if m_ep:
            flush_paragraph()
            idx = len(episodes) + 1
            ep_title = m_ep.group(1).strip()
            current_episode = Episode(
                index=idx,
                title=ep_title,
                slug=slugify(ep_title, "episode"),
            )
            episodes.append(current_episode)
            current_speaker = "A"
            continue

        m_sum = RE_SUMMARY_COMMENT.match(stripped)
        if m_sum:
            flush_paragraph()
            ep = ensure_episode(line_no)
            ep.summary = m_sum.group(1).strip()
            continue

        if RE_HTML_COMMENT.match(stripped):
            continue

        m_pause = RE_PAUSE_LINE.match(stripped)
        if m_pause:
            flush_paragraph()
            ep = ensure_episode(line_no)
            ep.segments.append(
                Segment(
                    kind="pause",
                    seconds=parse_pause_seconds(m_pause.group(1), m_pause.group(2)),
                    line_no=line_no,
                )
            )
            continue

        m_spk = RE_SPEAKER_LINE.match(stripped)
        if m_spk and m_spk.group(1).upper() in SPEAKER_ALIASES:
            flush_paragraph()
            current_speaker = SPEAKER_ALIASES[m_spk.group(1).upper()]
            remainder = (m_spk.group(2) or "").strip()
            if remainder:
                para_lines = [remainder]
                para_start_line = line_no
            continue

        m_plain = RE_SPEAKER_PLAIN.match(stripped)
        if m_plain and m_plain.group(1).upper() in SPEAKER_ALIASES:
            flush_paragraph()
            current_speaker = SPEAKER_ALIASES[m_plain.group(1).upper()]
            para_lines = [m_plain.group(2).strip()]
            para_start_line = line_no
            continue

        if RE_SUBHEADING.match(stripped):
            flush_paragraph()
            ep = ensure_episode(line_no)
            ep.segments.append(Segment(kind="pause", seconds=0.6, line_no=line_no))
            continue

        if RE_TABLE_SEP.match(stripped):
            continue

        if not para_lines:
            para_start_line = line_no
        para_lines.append(stripped)

    flush_paragraph()
    return ScriptDocument(title=series_title, episodes=episodes, raw_lines=lines)


def select_episodes(doc: ScriptDocument, spec: str | None) -> list[Episode]:
    """Select 1-based episodes matching a spec like '1,3-5'."""
    if not spec:
        return list(doc.episodes)
    wanted: set[int] = set()
    max_idx = len(doc.episodes)
    for token in spec.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            pieces = part.split("-", 1)
            if not (pieces[0].isdigit() and pieces[1].isdigit()):
                raise ValueError(f"Invalid episode range: {part!r}")
            start, end = int(pieces[0]), int(pieces[1])
            if start < 1 or end < start or end > max_idx:
                raise ValueError(f"Episode range {part!r} is outside 1..{max_idx}")
            wanted.update(range(start, end + 1))
        else:
            if not part.isdigit():
                raise ValueError(f"Invalid episode number: {part!r}")
            num = int(part)
            if num < 1 or num > max_idx:
                raise ValueError(f"Episode {num} is outside 1..{max_idx}")
            wanted.add(num)
    if not wanted:
        raise ValueError("Episode selection matched no episodes.")
    return [ep for ep in doc.episodes if ep.index in wanted]


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def count_nonspace_chars(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def estimate_duration_seconds(text: str, lang: str, speed: float = 1.0) -> float:
    rate = max(0.5, speed)
    if lang == "ko":
        chars = count_nonspace_chars(text)
        return (chars / EST_CHARS_PER_MIN_KO) * 60.0 / rate
    words = count_words(text)
    return (words / EST_WORDS_PER_MIN_EN) * 60.0 / rate


def lint_script(doc: ScriptDocument, episodes: list[Episode], style: str, lang: str) -> list[LintIssue]:
    """Check raw Markdown and parsed episodes for spoken-audio problems."""
    issues: list[LintIssue] = []

    # Raw-line structural checks across the selected episodes (or whole doc if no ## headings).
    selected_indices = {ep.index for ep in episodes}
    current_ep = 0
    in_fence = False
    for line_no, raw_line in enumerate(doc.raw_lines, 1):
        stripped = raw_line.strip()
        if RE_EPISODE_HEADING.match(stripped) and not in_fence:
            current_ep += 1
            continue
        in_scope = current_ep == 0 or current_ep in selected_indices
        if stripped.startswith("```"):
            if not in_fence and in_scope:
                issues.append(
                    LintIssue(
                        "error",
                        current_ep,
                        line_no,
                        "Fenced code block found in script; summarize code in speech and move snippets to show-notes.md.",
                    )
                )
            in_fence = not in_fence
            continue
        if in_fence or not in_scope:
            continue
        if RE_TABLE_SEP.match(stripped):
            issues.append(
                LintIssue(
                    "error",
                    current_ep,
                    line_no,
                    "Markdown table found in script; narrate key contrasts in prose and move tables to show-notes.md.",
                )
            )
        if RE_SUBHEADING.match(stripped):
            issues.append(
                LintIssue(
                    "warning",
                    current_ep,
                    line_no,
                    "Markdown subheading inside episode is skipped; use spoken transitions and [PAUSE 0.8s] instead.",
                )
            )

    if not episodes:
        issues.append(LintIssue("error", 0, 1, "No episodes or spoken content found in script."))
        return issues

    speakers_seen: set[str] = set()
    for ep in episodes:
        speech_segments = [seg for seg in ep.segments if seg.kind == "speech"]
        if not speech_segments:
            issues.append(LintIssue("error", ep.index, 0, f"Episode {ep.index} ({ep.title}) has no spoken text."))
            continue
        ep_text = " ".join(seg.text for seg in speech_segments)
        ep_minutes = estimate_duration_seconds(ep_text, lang) / 60.0
        if ep_minutes > 10.0:
            issues.append(
                LintIssue(
                    "warning",
                    ep.index,
                    speech_segments[0].line_no,
                    f"Episode {ep.index} estimates ~{ep_minutes:.1f} min; keep overviews crisp at 4 to 8 minutes and move details to show-notes.md.",
                )
            )
        for seg in speech_segments:
            speakers_seen.add(seg.speaker)
            if RE_RAW_URL.search(seg.text):
                issues.append(
                    LintIssue(
                        "warning",
                        ep.index,
                        seg.line_no,
                        "Raw URL in spoken text; refer to the source by name and put the URL in show-notes.md.",
                    )
                )
            if RE_DEEP_PATH.search(seg.text):
                issues.append(
                    LintIssue(
                        "warning",
                        ep.index,
                        seg.line_no,
                        "Deep file path in spoken text; name the module naturally and put exact paths in show-notes.md.",
                    )
                )
            if RE_MATH_SYMBOL.search(seg.text):
                issues.append(
                    LintIssue(
                        "warning",
                        ep.index,
                        seg.line_no,
                        "Math symbol or equation in spoken text; explain the intuition in plain words and put equations in show-notes.md.",
                    )
                )
            if RE_HIGH_PRECISION_DECIMAL.search(seg.text):
                issues.append(
                    LintIssue(
                        "warning",
                        ep.index,
                        seg.line_no,
                        "High-precision decimal in spoken text; round numbers for listening and keep exact figures in show-notes.md.",
                    )
                )
            if lang == "ko":
                for bad in KOREAN_TRANSLITERATION_TERMS:
                    if bad in seg.text:
                        issues.append(
                            LintIssue(
                                "warning",
                                ep.index,
                                seg.line_no,
                                f"Hangul tech transliteration '{bad}' in Korean script; use the English term or native Korean noun.",
                            )
                        )

    if style == "podcast" and len(speakers_seen) < 2:
        issues.append(
            LintIssue(
                "error",
                0,
                1,
                "Podcast style requires two speakers ([HOST_A] and [HOST_B]); found fewer than two.",
            )
        )

    return issues


def split_sentences(text: str) -> list[str]:
    """Split text into sentences while preserving punctuation."""
    # Split after sentence-ending punctuation followed by whitespace.
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def split_long_sentence(sentence: str, max_chars: int) -> list[str]:
    """Split an oversized single sentence at clause or word boundaries."""
    if len(sentence) <= max_chars:
        return [sentence]
    chunks: list[str] = []
    remaining = sentence.strip()
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        cut = -1
        for sep in ("; ", ": ", ", ", " "):
            pos = window.rfind(sep)
            if pos >= max_chars // 3:
                cut = pos + len(sep)
                break
        if cut <= 0:
            cut = max_chars
        piece = remaining[:cut].strip()
        if piece:
            chunks.append(piece)
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def chunk_text(text: str, max_chars: int) -> list[str]:
    """Pack sentences into TTS chunks bounded by max_chars."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    units: list[str] = []
    for sentence in split_sentences(cleaned):
        units.extend(split_long_sentence(sentence, max_chars))

    chunks: list[str] = []
    current = ""
    for unit in units:
        if not current:
            current = unit
        elif len(current) + 1 + len(unit) <= max_chars:
            current = f"{current} {unit}"
        else:
            chunks.append(current)
            current = unit
    if current:
        chunks.append(current)
    return chunks


def build_voice_instructions(lang: str, style: str, speaker: str) -> str:
    """Build strict verbatim narration instructions calibrated for casual, easy-to-listen audio."""
    base = (
        "You are reading a casual audio overview verbatim. "
        "Read ONLY the exact words inside <script>...</script> aloud, word for word. "
        "Never add greetings, commentary, summaries, or sign-offs. "
        "Never skip sentences, never answer rhetorical questions inside the script, "
        "and never pronounce the <script> tags. "
    )
    if lang == "ko":
        lang_guidance = (
            "Speak very casual, warm, natural Korean, like a smart colleague explaining the big picture "
            "to a friend over coffee. Keep the pacing relaxed and conversational, not stiff or formal. "
            "Pronounce embedded English technical terms cleanly and smoothly in English."
        )
    else:
        lang_guidance = (
            "Speak in a very casual, warm, relaxed conversational tone, like a sharp friend walking "
            "a colleague through the big picture over coffee or on a walk. Sound completely natural "
            "and human, with light warmth, easy conversational rhythm, and natural pauses. "
            "Never sound like a stiff academic lecture, a textbook, or an overhyped radio announcer."
        )
    if style == "podcast":
        if speaker == "A":
            role = " Keep it relaxed, clear, and easy to picture mentally."
        else:
            role = " Sound like a casual, curious engineering friend asking genuine gut-check questions."
    else:
        role = ""
    return base + lang_guidance + role


def resolve_api_key() -> str:
    """Load OpenAI API key from OPENAI_API_KEY or ~/.config/openai/api_key without logging it."""
    env_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if env_key:
        return env_key
    key_path = Path.home() / ".config/openai/api_key"
    if not key_path.exists():
        raise RuntimeError(
            "OpenAI API key not found. Set OPENAI_API_KEY or store your key in "
            "~/.config/openai/api_key (chmod 600)."
        )
    try:
        for line in key_path.read_text(encoding="utf-8").splitlines():
            candidate = line.strip()
            if candidate and not candidate.startswith("#"):
                return candidate
    except OSError as exc:
        raise RuntimeError(f"Could not read ~/.config/openai/api_key: {exc}") from exc
    raise RuntimeError("~/.config/openai/api_key exists but contains no API key.")


def chunk_cache_key(
    *,
    api: str,
    model: str,
    voice: str,
    speed: float,
    instructions: str,
    text: str,
) -> str:
    payload = json.dumps(
        {
            "v": 1,
            "api": api,
            "model": model,
            "voice": voice,
            "speed": round(speed, 3),
            "instructions": instructions,
            "text": text,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def pcm_silence(seconds: float) -> bytes:
    frames = max(0, int(round(seconds * SAMPLE_RATE)))
    return b"\x00\x00" * frames


def write_wav_pcm(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)


def read_wav_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != CHANNELS or wf.getsampwidth() != SAMPLE_WIDTH or wf.getframerate() != SAMPLE_RATE:
            raise ValueError(
                f"Cached WAV {path.name} has unexpected format "
                f"({wf.getnchannels()}ch, {wf.getsampwidth() * 8}bit, {wf.getframerate()}Hz)."
            )
        return wf.readframes(wf.getnframes())


def wav_bytes_to_standard_pcm(wav_bytes: bytes) -> bytes:
    """Decode WAV bytes to 24kHz 16-bit mono PCM, resampling with ffmpeg if needed."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if ch == CHANNELS and sw == SAMPLE_WIDTH and sr == SAMPLE_RATE:
        return frames
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            f"Speech endpoint returned {sr}Hz/{ch}ch/{sw * 8}bit WAV and ffmpeg is unavailable to normalize it."
        )
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            "-ac",
            str(CHANNELS),
            "-ar",
            str(SAMPLE_RATE),
            "pipe:1",
        ],
        input=wav_bytes,
        capture_output=True,
        check=True,
    )
    return proc.stdout


def check_transcript_fidelity(expected: str, transcript: str, lang: str) -> str | None:
    """Return a warning message if Realtime spoken transcript diverges sharply from input."""
    if not transcript.strip():
        return None
    if lang == "ko":
        exp_len = count_nonspace_chars(expected)
        got_len = count_nonspace_chars(transcript)
        if exp_len < 30:
            return None
        ratio = got_len / exp_len
        if ratio < 0.55 or ratio > 1.65:
            return f"spoken length ratio {ratio:.2f} (expected ~{exp_len} chars, transcript {got_len} chars)"
        return None
    exp_words = count_words(expected)
    got_words = count_words(transcript)
    if exp_words < 10:
        return None
    ratio = got_words / exp_words
    if ratio < 0.60 or ratio > 1.55:
        return f"spoken word ratio {ratio:.2f} (expected {exp_words} words, transcript {got_words} words)"
    return None


def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def escape_ffmetadata(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
    )


def build_ffmetadata(series_title: str, chapters: list[tuple[str, int, int]]) -> str:
    """Build an FFMETADATA1 chapter file with millisecond timebase."""
    lines = [
        ";FFMETADATA1",
        f"title={escape_ffmetadata(series_title)}",
        "artist=Audio Explain",
    ]
    for title, start_ms, end_ms in chapters:
        lines.extend([
            "",
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={start_ms}",
            f"END={end_ms}",
            f"title={escape_ffmetadata(title)}",
        ])
    return "\n".join(lines) + "\n"


def encode_mp3(
    wav_path: Path,
    mp3_path: Path,
    *,
    bitrate: str,
    title: str,
    album: str,
    track: int,
    total_tracks: int,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required for MP3 encoding (or pass --format wav).")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(wav_path),
            "-vn",
            "-c:a",
            "libmp3lame",
            "-b:a",
            bitrate,
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            str(CHANNELS),
            "-metadata",
            f"title={title}",
            "-metadata",
            f"album={album}",
            "-metadata",
            "artist=Audio Explain",
            "-metadata",
            f"track={track}/{total_tracks}",
            str(mp3_path),
        ],
        check=True,
    )


def encode_m4b(
    episode_pcms: list[tuple[str, bytes]],
    m4b_path: Path,
    *,
    series_title: str,
    bitrate: str = "96k",
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required for M4B encoding.")
    gap_pcm = pcm_silence(M4B_INTER_EPISODE_PAUSE_S)
    combined = bytearray()
    chapters: list[tuple[str, int, int]] = []
    cursor_bytes = 0
    for idx, (ep_title, pcm) in enumerate(episode_pcms):
        start_ms = int(round((cursor_bytes / BYTES_PER_SECOND) * 1000))
        combined.extend(pcm)
        cursor_bytes += len(pcm)
        end_ms = int(round((cursor_bytes / BYTES_PER_SECOND) * 1000))
        chapters.append((ep_title, start_ms, max(start_ms + 1, end_ms)))
        if idx + 1 < len(episode_pcms):
            combined.extend(gap_pcm)
            cursor_bytes += len(gap_pcm)

    with tempfile.TemporaryDirectory(prefix="audio-explain-m4b-") as tmp:
        tmp_dir = Path(tmp)
        wav_path = tmp_dir / "combined.wav"
        meta_path = tmp_dir / "chapters.ffmeta"
        write_wav_pcm(wav_path, bytes(combined))
        meta_path.write_text(build_ffmetadata(series_title, chapters), encoding="utf-8")
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                str(wav_path),
                "-i",
                str(meta_path),
                "-map_metadata",
                "1",
                "-map_chapters",
                "1",
                "-vn",
                "-c:a",
                "aac",
                "-b:a",
                bitrate,
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                str(CHANNELS),
                "-f",
                "mp4",
                "-movflags",
                "+faststart",
                str(m4b_path),
            ],
            check=True,
        )


def is_auth_error(exc: Exception) -> bool:
    name = type(exc).__name__
    msg = str(exc).lower()
    return "authentication" in name.lower() or "401" in msg or "invalid_api_key" in msg


class RealtimeSynthesizer:
    """OpenAI Realtime WebSocket TTS using one connection per voice and conversation='none'."""

    def __init__(self, api_key: str, model: str, speed: float) -> None:
        self.api_key = api_key
        self.model = model
        self.speed = speed
        self._client = None
        self._sessions: dict[str, tuple[object, object, int]] = {}  # voice -> (cm, conn, used_count)

    async def __aenter__(self) -> RealtimeSynthesizer:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=self.api_key)
        await self._client.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        for voice in list(self._sessions):
            await self._close_voice(voice)
        if self._client is not None:
            await self._client.__aexit__(exc_type, exc, tb)
            self._client = None

    async def _close_voice(self, voice: str) -> None:
        entry = self._sessions.pop(voice, None)
        if entry is None:
            return
        cm, _conn, _count = entry
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            pass

    async def _get_connection(self, voice: str, instructions: str):
        entry = self._sessions.get(voice)
        if entry is not None:
            cm, conn, count = entry
            if count < MAX_CHUNKS_PER_REALTIME_CONN:
                return conn
            await self._close_voice(voice)

        assert self._client is not None
        cm = self._client.realtime.connect(model=self.model)
        conn = await cm.__aenter__()
        try:
            await conn.session.update(
                session={
                    "type": "realtime",
                    "output_modalities": ["audio"],
                    "instructions": instructions,
                    "audio": {
                        "output": {
                            "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                            "voice": voice,
                            "speed": self.speed,
                        }
                    },
                }
            )
            await asyncio.wait_for(self._wait_session_updated(conn), timeout=SESSION_UPDATE_TIMEOUT_SECONDS)
        except Exception:
            await cm.__aexit__(None, None, None)
            raise
        self._sessions[voice] = (cm, conn, 0)
        return conn

    @staticmethod
    async def _wait_session_updated(conn) -> None:
        async for event in conn:
            if event.type == "session.updated":
                return
            if event.type == "error":
                err = getattr(event, "error", None)
                detail = getattr(err, "message", str(event))
                code = getattr(err, "code", "")
                raise RuntimeError(f"Realtime session.update rejected ({code}): {detail}")
        raise RuntimeError("Realtime WebSocket closed before session.updated.")

    async def _synthesize_once(self, voice: str, instructions: str, text: str) -> tuple[bytes, str]:
        conn = await self._get_connection(voice, instructions)
        prompt = (
            "Read the text inside <script> aloud verbatim. "
            "Do not add, skip, summarize, or answer anything.\n\n"
            f"<script>\n{text}\n</script>"
        )
        await conn.response.create(
            response={
                "conversation": "none",
                "output_modalities": ["audio"],
                "instructions": instructions,
                "max_output_tokens": "inf",
                "input": [
                    {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": prompt}],
                    }
                ],
            }
        )
        pcm = bytearray()
        transcript_parts: list[str] = []

        async def collect() -> None:
            async for event in conn:
                if event.type == "response.output_audio.delta":
                    pcm.extend(base64.b64decode(event.delta, validate=True))
                elif event.type == "response.output_audio_transcript.delta":
                    transcript_parts.append(event.delta)
                elif event.type == "error":
                    err = getattr(event, "error", None)
                    detail = getattr(err, "message", str(event))
                    code = getattr(err, "code", "")
                    raise RuntimeError(f"Realtime error ({code}): {detail}")
                elif event.type == "response.done":
                    status = getattr(event.response, "status", None)
                    if status != "completed":
                        details = getattr(event.response, "status_details", None)
                        raise RuntimeError(f"Realtime response incomplete (status={status}, details={details})")
                    if not pcm:
                        raise RuntimeError("Realtime response completed with zero audio bytes.")
                    return
            raise RuntimeError("Realtime WebSocket closed before response.done.")

        await asyncio.wait_for(collect(), timeout=CHUNK_TIMEOUT_SECONDS)
        cm, c, count = self._sessions[voice]
        self._sessions[voice] = (cm, c, count + 1)
        return bytes(pcm), "".join(transcript_parts).strip()

    async def synthesize(self, voice: str, instructions: str, text: str, lang: str) -> ChunkResult:
        best_result: ChunkResult | None = None
        last_error: Exception | None = None

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                pcm, transcript = await self._synthesize_once(voice, instructions, text)
                warning = check_transcript_fidelity(text, transcript, lang)
                result = ChunkResult(pcm=pcm, transcript=transcript, fidelity_warning=warning)
                if warning is None:
                    return result
                best_result = result
                # Retry once on a fresh connection if severe truncation or drift occurred.
                if attempt == 1:
                    await self._close_voice(voice)
                    continue
                return best_result
            except Exception as exc:
                if is_auth_error(exc):
                    raise
                last_error = exc
                await self._close_voice(voice)
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(2.0 * attempt)

        if best_result is not None:
            return best_result
        raise RuntimeError(f"Realtime synthesis failed after {MAX_RETRIES} attempts: {last_error}") from last_error


class SpeechSynthesizer:
    """OpenAI /v1/audio/speech synthesizer (fallback or OpenAI-compatible proxy)."""

    def __init__(self, api_key: str, model: str, speed: float, base_url: str | None = None) -> None:
        from openai import OpenAI

        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = OpenAI(**kwargs)
        self.model = model
        self.speed = speed

    async def __aenter__(self) -> SpeechSynthesizer:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._client.close()

    def _call_sync(self, voice: str, instructions: str, text: str) -> bytes:
        params: dict[str, object] = {
            "model": self.model,
            "voice": voice,
            "input": text,
            "response_format": "wav",
            "speed": self.speed,
        }
        if self.model not in NO_INSTRUCTIONS_SPEECH_MODELS:
            params["instructions"] = instructions
        with self._client.audio.speech.with_streaming_response.create(**params) as response:
            return response.read()

    async def synthesize(self, voice: str, instructions: str, text: str, lang: str) -> ChunkResult:
        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                wav_bytes = await asyncio.to_thread(self._call_sync, voice, instructions, text)
                pcm = wav_bytes_to_standard_pcm(wav_bytes)
                if not pcm:
                    raise RuntimeError("Speech endpoint returned empty audio.")
                return ChunkResult(pcm=pcm)
            except Exception as exc:
                if is_auth_error(exc):
                    raise
                last_error = exc
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(2.0 * attempt)
        raise RuntimeError(f"Speech synthesis failed after {MAX_RETRIES} attempts: {last_error}") from last_error


@dataclass
class EpisodePlan:
    episode: Episode
    filename: str
    chunks: list[tuple[str, str, int]]  # (speaker, chunk_text, line_no)
    word_count: int
    char_count: int
    est_seconds: float


def plan_episodes(
    episodes: list[Episode],
    *,
    lang: str,
    speed: float,
    max_chars: int,
    audio_format: str,
) -> list[EpisodePlan]:
    plans: list[EpisodePlan] = []
    for ep in episodes:
        chunks: list[tuple[str, str, int]] = []
        total_words = 0
        total_chars = 0
        pause_total = EPISODE_LEAD_IN_S + EPISODE_TAIL_OUT_S
        prev_speaker: str | None = None
        for seg in ep.segments:
            if seg.kind == "pause":
                pause_total += seg.seconds
                continue
            if prev_speaker is not None:
                pause_total += SPEAKER_SWITCH_PAUSE_S if seg.speaker != prev_speaker else PARAGRAPH_PAUSE_S
            prev_speaker = seg.speaker
            total_words += count_words(seg.text)
            total_chars += len(seg.text)
            for piece in chunk_text(seg.text, max_chars):
                chunks.append((seg.speaker, piece, seg.line_no))
        all_text = " ".join(seg.text for seg in ep.segments if seg.kind == "speech")
        est_sec = estimate_duration_seconds(all_text, lang, speed) + pause_total
        filename = f"{ep.index:02d}-{ep.slug}.{audio_format}"
        plans.append(
            EpisodePlan(
                episode=ep,
                filename=filename,
                chunks=chunks,
                word_count=total_words,
                char_count=total_chars,
                est_seconds=est_sec,
            )
        )
    return plans


async def synthesize_document(
    doc: ScriptDocument,
    episodes: list[Episode],
    *,
    out_dir: Path,
    api: str,
    model: str,
    lang: str,
    style: str,
    voice_a: str,
    voice_b: str,
    speed: float,
    audio_format: str,
    bitrate: str,
    max_chars: int,
    make_m4b: bool,
    use_cache: bool,
    synth_fn: Callable[[str, str, str, str], asyncio.Future | object] | None = None,
    base_url: str | None = None,
    script_path: Path | None = None,
) -> dict[str, object]:
    """Synthesize episodes, stitch PCM, encode outputs, and write manifest.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / ".audio-cache"
    if use_cache:
        cache_dir.mkdir(parents=True, exist_ok=True)

    plans = plan_episodes(
        episodes,
        lang=lang,
        speed=speed,
        max_chars=max_chars,
        audio_format=audio_format,
    )
    voices = {"A": voice_a, "B": voice_b}
    instructions_map = {
        "A": build_voice_instructions(lang, style, "A"),
        "B": build_voice_instructions(lang, style, "B"),
    }

    cache_hits = 0
    synthesized_chunks = 0
    warnings_list: list[dict[str, object]] = []
    manifest_episodes: list[dict[str, object]] = []
    m4b_inputs: list[tuple[str, bytes]] = []
    total_episodes = len(plans)

    async def run_with_synth(call_synth) -> None:
        nonlocal cache_hits, synthesized_chunks
        for pos, plan in enumerate(plans, 1):
            ep = plan.episode
            ep_pcm = bytearray(pcm_silence(EPISODE_LEAD_IN_S))
            prev_speaker: str | None = None
            chunk_idx = 0

            for seg in ep.segments:
                if seg.kind == "pause":
                    ep_pcm.extend(pcm_silence(seg.seconds))
                    continue

                if prev_speaker is not None:
                    gap = SPEAKER_SWITCH_PAUSE_S if seg.speaker != prev_speaker else PARAGRAPH_PAUSE_S
                    ep_pcm.extend(pcm_silence(gap))
                prev_speaker = seg.speaker

                voice = voices[seg.speaker]
                instr = instructions_map[seg.speaker]
                sub_chunks = chunk_text(seg.text, max_chars)
                for sub_pos, piece in enumerate(sub_chunks):
                    chunk_idx += 1
                    key = chunk_cache_key(
                        api=api,
                        model=model,
                        voice=voice,
                        speed=speed,
                        instructions=instr,
                        text=piece,
                    )
                    wav_cache = cache_dir / f"{key}.wav"
                    meta_cache = cache_dir / f"{key}.json"
                    if use_cache and wav_cache.is_file():
                        pcm = read_wav_pcm(wav_cache)
                        fidelity_warning = None
                        if meta_cache.is_file():
                            try:
                                fidelity_warning = json.loads(meta_cache.read_text(encoding="utf-8")).get(
                                    "fidelity_warning"
                                )
                            except Exception:
                                fidelity_warning = None
                        result = ChunkResult(pcm=pcm, from_cache=True, fidelity_warning=fidelity_warning)
                        cache_hits += 1
                    else:
                        raw_res = call_synth(voice, instr, piece, lang)
                        result = await raw_res if asyncio.iscoroutine(raw_res) else raw_res
                        synthesized_chunks += 1
                        if use_cache:
                            write_wav_pcm(wav_cache, result.pcm)
                            meta_cache.write_text(
                                json.dumps(
                                    {
                                        "voice": voice,
                                        "chars": len(piece),
                                        "duration_seconds": round(len(result.pcm) / BYTES_PER_SECOND, 2),
                                        "fidelity_warning": result.fidelity_warning,
                                    },
                                    indent=2,
                                ),
                                encoding="utf-8",
                            )

                    if result.fidelity_warning:
                        warnings_list.append(
                            {
                                "episode": ep.index,
                                "chunk": chunk_idx,
                                "line": seg.line_no,
                                "warning": result.fidelity_warning,
                            }
                        )
                    ep_pcm.extend(result.pcm)
                    if sub_pos + 1 < len(sub_chunks):
                        ep_pcm.extend(pcm_silence(0.12))

            ep_pcm.extend(pcm_silence(EPISODE_TAIL_OUT_S))
            final_pcm = bytes(ep_pcm)
            duration_s = len(final_pcm) / BYTES_PER_SECOND
            out_file = out_dir / plan.filename

            if audio_format == "wav":
                write_wav_pcm(out_file, final_pcm)
            else:
                with tempfile.TemporaryDirectory(prefix="audio-explain-ep-") as tmp:
                    tmp_wav = Path(tmp) / "episode.wav"
                    write_wav_pcm(tmp_wav, final_pcm)
                    encode_mp3(
                        tmp_wav,
                        out_file,
                        bitrate=bitrate,
                        title=ep.title,
                        album=doc.title,
                        track=pos,
                        total_tracks=total_episodes,
                    )

            m4b_inputs.append((ep.title, final_pcm))
            manifest_episodes.append(
                {
                    "index": ep.index,
                    "title": ep.title,
                    "summary": ep.summary,
                    "file": out_file.name,
                    "duration_seconds": round(duration_s, 2),
                    "duration_formatted": format_duration(duration_s),
                    "word_count": plan.word_count,
                    "chunk_count": len(plan.chunks),
                }
            )
            print(
                f"[OK] Episode {ep.index}/{total_episodes}: {out_file.name} "
                f"({format_duration(duration_s)}, {len(plan.chunks)} chunks)",
                flush=True,
            )

    if synth_fn is not None:
        await run_with_synth(synth_fn)
    else:
        api_key = resolve_api_key()
        if api == "realtime":
            async with RealtimeSynthesizer(api_key=api_key, model=model, speed=speed) as synth:
                await run_with_synth(synth.synthesize)
        else:
            async with SpeechSynthesizer(api_key=api_key, model=model, speed=speed, base_url=base_url) as synth:
                await run_with_synth(synth.synthesize)

    m4b_name: str | None = None
    if make_m4b:
        m4b_name = f"{slugify(doc.title, 'audio-briefing')}.m4b"
        m4b_path = out_dir / m4b_name
        encode_m4b(m4b_inputs, m4b_path, series_title=doc.title)
        print(f"[OK] Audiobook: {m4b_path.name} ({len(m4b_inputs)} chapters)", flush=True)

    total_seconds = sum(ep["duration_seconds"] for ep in manifest_episodes)
    est_cost = (total_seconds / 60.0) * EST_USD_PER_MIN.get(api, 0.024)
    manifest = {
        "title": doc.title,
        "script": str(script_path) if script_path else None,
        "lang": lang,
        "style": style,
        "api": api,
        "model": model,
        "voices": {"A": voice_a, **({"B": voice_b} if style == "podcast" else {})},
        "speed": speed,
        "format": audio_format,
        "m4b": m4b_name,
        "total_duration_seconds": round(total_seconds, 2),
        "total_duration_formatted": format_duration(total_seconds),
        "estimated_usd": round(est_cost, 3),
        "chunks_synthesized": synthesized_chunks,
        "chunks_cached": cache_hits,
        "episodes": manifest_episodes,
        "fidelity_warnings": warnings_list,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Synthesize technical audio briefings from a structured Markdown script via OpenAI."
    )
    parser.add_argument("script", type=Path, help="Path to structured Markdown script.md")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory (default: script parent dir)")
    parser.add_argument("--lang", choices=("en", "ko"), default="en", help="Spoken language preset (default: en)")
    parser.add_argument(
        "--style",
        choices=("briefing", "podcast"),
        default="briefing",
        help="Single-host briefing or two-host podcast (default: briefing)",
    )
    parser.add_argument(
        "--api",
        choices=("realtime", "speech"),
        default="realtime",
        help="OpenAI API transport (default: realtime with gpt-realtime-2.1-mini)",
    )
    parser.add_argument("--model", default=None, help="Override OpenAI model ID")
    parser.add_argument("--voice", default=DEFAULT_VOICE_A, help=f"Host A voice (default: {DEFAULT_VOICE_A})")
    parser.add_argument("--voice-b", default=DEFAULT_VOICE_B, help=f"Host B voice for podcast (default: {DEFAULT_VOICE_B})")
    parser.add_argument("--speed", type=float, default=1.0, help="Speech speed multiplier 0.75..1.5 (default: 1.0)")
    parser.add_argument("--format", choices=("mp3", "wav"), default="mp3", help="Episode audio format (default: mp3)")
    parser.add_argument("--bitrate", default="128k", help="MP3 bitrate for ffmpeg (default: 128k)")
    parser.add_argument("--m4b", action="store_true", help="Also build a single chaptered .m4b audiobook")
    parser.add_argument("--max-chars", type=int, default=None, help="Override maximum characters per TTS chunk")
    parser.add_argument("--episodes", default=None, help="1-based episode subset, e.g. '1' or '1,3-4'")
    parser.add_argument("--base-url", default=None, help="Optional OpenAI-compatible base URL (for --api speech)")
    parser.add_argument("--no-cache", action="store_true", help="Disable .audio-cache chunk reuse")
    parser.add_argument("--strict-lint", action="store_true", help="Treat spoken-audio lint warnings as errors")
    parser.add_argument("--dry-run", action="store_true", help="Parse, lint, and estimate cost without calling any API")
    return parser


def validate_args(args: argparse.Namespace) -> tuple[str, int]:
    if not (0.75 <= args.speed <= 1.5):
        raise ValueError(f"--speed must be between 0.75 and 1.5 (got {args.speed})")
    model = args.model or (DEFAULT_REALTIME_MODEL if args.api == "realtime" else DEFAULT_SPEECH_MODEL)
    max_chars = args.max_chars or DEFAULT_MAX_CHARS[(args.api, args.lang)]
    if max_chars < 100 or max_chars > 4000:
        raise ValueError(f"--max-chars must be between 100 and 4000 (got {max_chars})")
    if args.api == "realtime" and args.base_url:
        raise ValueError("--base-url is only supported with --api speech.")
    allowed_voices = REALTIME_VOICES if args.api == "realtime" else SPEECH_VOICES
    if args.voice not in allowed_voices:
        raise ValueError(f"Unsupported voice {args.voice!r} for --api {args.api}. Allowed: {', '.join(allowed_voices)}")
    if args.style == "podcast" and args.voice_b not in allowed_voices:
        raise ValueError(
            f"Unsupported --voice-b {args.voice_b!r} for --api {args.api}. Allowed: {', '.join(allowed_voices)}"
        )
    return model, max_chars


def print_dry_run(
    doc: ScriptDocument,
    plans: list[EpisodePlan],
    *,
    api: str,
    model: str,
    lang: str,
    style: str,
    voice_a: str,
    voice_b: str,
    make_m4b: bool,
) -> None:
    total_sec = sum(p.est_seconds for p in plans)
    total_chunks = sum(len(p.chunks) for p in plans)
    total_words = sum(p.word_count for p in plans)
    total_chars = sum(p.char_count for p in plans)
    est_cost = (total_sec / 60.0) * EST_USD_PER_MIN.get(api, 0.024)
    voices_label = f"{voice_a} + {voice_b}" if style == "podcast" else voice_a

    print(f"Series: {doc.title}")
    print(f"Mode:   api={api} model={model} lang={lang} style={style} voices={voices_label}")
    print(f"Plan:   {len(plans)} episode(s), {total_chunks} chunk(s), {total_words} words, {total_chars} chars")
    print(f"Est.:   ~{format_duration(total_sec)} total audio, ~${est_cost:.2f} USD (estimate)")
    for plan in plans:
        print(
            f"  - {plan.filename}: {plan.episode.title} "
            f"(~{format_duration(plan.est_seconds)}, {plan.word_count} words, {len(plan.chunks)} chunks)"
        )
    if make_m4b:
        print(f"  + {slugify(doc.title, 'audio-briefing')}.m4b ({len(plans)} chapters)")


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not args.script.is_file():
        print(f"error: script file not found: {args.script}", file=sys.stderr)
        return 2

    try:
        model, max_chars = validate_args(args)
        doc = parse_script(args.script.read_text(encoding="utf-8"), default_title=args.script.stem)
        episodes = select_episodes(doc, args.episodes)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    issues = lint_script(doc, episodes, style=args.style, lang=args.lang)
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    for issue in issues:
        loc = f"ep {issue.episode}, line {issue.line_no}" if issue.line_no else f"ep {issue.episode}"
        print(f"[{issue.severity.upper()}] ({loc}) {issue.message}", file=sys.stderr)

    if errors or (args.strict_lint and warnings):
        print(
            f"Lint failed: {len(errors)} error(s), {len(warnings)} warning(s).",
            file=sys.stderr,
        )
        return 1

    if args.api == "speech" and not args.base_url and model in DEPRECATED_SPEECH_MODELS:
        print(
            f"[WARN] OpenAI model {model} on /v1/audio/speech is scheduled for shutdown on January 6, 2027. "
            "Prefer the default --api realtime (gpt-realtime-2.1-mini).",
            file=sys.stderr,
        )

    plans = plan_episodes(
        episodes,
        lang=args.lang,
        speed=args.speed,
        max_chars=max_chars,
        audio_format=args.format,
    )

    if args.dry_run:
        print_dry_run(
            doc,
            plans,
            api=args.api,
            model=model,
            lang=args.lang,
            style=args.style,
            voice_a=args.voice,
            voice_b=args.voice_b,
            make_m4b=args.m4b,
        )
        return 0

    if (args.format == "mp3" or args.m4b) and not shutil.which("ffmpeg"):
        print(
            "error: ffmpeg is not installed on PATH. Install ffmpeg (brew install ffmpeg) or pass --format wav without --m4b.",
            file=sys.stderr,
        )
        return 2

    out_dir = args.out_dir or args.script.parent
    try:
        manifest = asyncio.run(
            synthesize_document(
                doc,
                episodes,
                out_dir=out_dir,
                api=args.api,
                model=model,
                lang=args.lang,
                style=args.style,
                voice_a=args.voice,
                voice_b=args.voice_b,
                speed=args.speed,
                audio_format=args.format,
                bitrate=args.bitrate,
                max_chars=max_chars,
                make_m4b=args.m4b,
                use_cache=not args.no_cache,
                base_url=args.base_url,
                script_path=args.script.resolve(),
            )
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Done: {len(manifest['episodes'])} episode(s), {manifest['total_duration_formatted']} total, "
        f"~${manifest['estimated_usd']:.2f} est., "
        f"{manifest['chunks_synthesized']} synthesized / {manifest['chunks_cached']} cached."
    )
    if manifest["fidelity_warnings"]:
        print(
            f"[WARN] {len(manifest['fidelity_warnings'])} chunk(s) flagged for transcript fidelity; "
            f"inspect {out_dir / 'manifest.json'}.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
