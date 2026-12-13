#!/usr/bin/env python3
"""Unit and integration tests for agents/skills/audio-explain/scripts/synthesize.py.

Uses only the Python standard library and never makes live API calls.
When ffmpeg/ffprobe are available on PATH, also validates real MP3 and chaptered M4B output.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SYNTH_PATH = ROOT / "agents/skills/audio-explain/scripts/synthesize.py"


def load_synth():
    spec = importlib.util.spec_from_file_location("audio_explain_synthesize", SYNTH_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


SYNTH = load_synth()


def sine_pcm(seconds: float = 0.25, freq: float = 440.0) -> bytes:
    """Generate valid 24kHz 16-bit mono PCM sine wave bytes for testing."""
    n = int(SYNTH.SAMPLE_RATE * seconds)
    samples = [int(8000 * math.sin(2.0 * math.pi * freq * i / SYNTH.SAMPLE_RATE)) for i in range(n)]
    return struct.pack(f"<{n}h", *samples)


SAMPLE_PODCAST = """# wbl-eval Stack 2157

## Episode 1: The Full Stack Map
<!-- summary: Why the overhaul spans nine PRs and how the layers fit together. -->

[HOST_A]
The `wbl_eval` codebase accumulated over one million bytes of agent prose. This **nine-PR** stack replaces enforceable prose with deterministic CI checks.

[PAUSE 800ms]

[HOST_B]
Why split it across nine stacked PRs instead of landing one refactor?

[HOST_A]: Each layer isolates one invariant so reviewers can inspect CI plumbing separately from rule pruning.

## Episode 2: CI Foundation and Guideline IDs
<!-- summary: Static lint coverage and the seventy-rule table. -->

[HOST_A]
Layer three compresses the checklist into seventy rule IDs in `GUIDELINE.md`.

[PEER]
Which rules stay review-only rather than deterministic?
"""


class AudioExplainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_parse_script_episodes_speakers_pauses_and_markdown_cleanup(self):
        doc = SYNTH.parse_script(SAMPLE_PODCAST)
        self.assertEqual(doc.title, "wbl-eval Stack 2157")
        self.assertEqual(len(doc.episodes), 2)

        ep1 = doc.episodes[0]
        self.assertEqual(ep1.index, 1)
        self.assertEqual(ep1.slug, "the-full-stack-map")
        self.assertIn("nine PRs", ep1.summary)
        kinds = [(s.kind, s.speaker) for s in ep1.segments]
        self.assertEqual(
            kinds,
            [
                ("speech", "A"),
                ("pause", "A"),
                ("speech", "B"),
                ("speech", "A"),
            ],
        )
        # Snake case preserved, backticks and bold stripped cleanly.
        self.assertIn("wbl_eval", ep1.segments[0].text)
        self.assertNotIn("`", ep1.segments[0].text)
        self.assertNotIn("**", ep1.segments[0].text)
        self.assertAlmostEqual(ep1.segments[1].seconds, 0.8, places=2)

        ep2 = doc.episodes[1]
        self.assertEqual(ep2.slug, "ci-foundation-and-guideline-ids")
        self.assertEqual([s.speaker for s in ep2.segments], ["A", "B"])

    def test_slugify_falls_back_cleanly_for_korean_titles(self):
        doc = SYNTH.parse_script("# 정리\n\n## Episode 1: 전체 구조와 9개 PR의 역할\n본문입니다.\n")
        self.assertEqual(doc.episodes[0].slug, "episode")
        # English-heavy bilingual title keeps a readable ASCII slug.
        doc2 = SYNTH.parse_script("# wbl-eval Stack 2157 정리\n\n## Episode 1: wbl-eval CI 구조\n본문입니다.\n")
        self.assertEqual(doc2.episodes[0].slug, "wbl-eval-ci")
        # Long English title truncates cleanly at a hyphen word boundary (never mid-word).
        long_slug = SYNTH.slugify(
            "Episode 2: Multi-Architecture Closure, Ultra-Sparse Band-Pass SVD, and Thorough Controls",
            "episode",
        )
        self.assertLessEqual(len(long_slug), 64)
        self.assertEqual(long_slug, "multi-architecture-closure-ultra-sparse-band-pass-svd-and")

    def test_parse_single_episode_fallback_without_h2(self):
        doc = SYNTH.parse_script("# Quick Paper Briefing\n\nJust one spoken paragraph here.\n")
        self.assertEqual(len(doc.episodes), 1)
        self.assertEqual(doc.episodes[0].title, "Quick Paper Briefing")
        self.assertEqual(doc.episodes[0].segments[0].text, "Just one spoken paragraph here.")

    def test_select_episodes_ranges_and_bounds(self):
        doc = SYNTH.parse_script("# S\n\n## Ep 1: One\nA.\n\n## Ep 2: Two\nB.\n\n## Ep 3: Three\nC.\n")
        picked = SYNTH.select_episodes(doc, "1,3")
        self.assertEqual([e.index for e in picked], [1, 3])
        picked_range = SYNTH.select_episodes(doc, "2-3")
        self.assertEqual([e.index for e in picked_range], [2, 3])
        with self.assertRaises(ValueError):
            SYNTH.select_episodes(doc, "4")
        with self.assertRaises(ValueError):
            SYNTH.select_episodes(doc, "3-1")

    def test_lint_catches_code_blocks_tables_single_speaker_podcast_and_korean_loanwords(self):
        bad_script = (
            "# Bad\n\n"
            "## Episode 1: Broken\n"
            "Visit https://example.com and open src/wbl_eval/evals/benchmarks/foo.py.\n\n"
            "The filter \u03a0[4,64) scores 0.9917 AUROC.\n\n"
            "| A | B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n\n"
            "```python\nprint(1)\n```\n"
        )
        doc = SYNTH.parse_script(bad_script)
        issues = SYNTH.lint_script(doc, doc.episodes, style="podcast", lang="en")
        errors = [i.message for i in issues if i.severity == "error"]
        warnings = [i.message for i in issues if i.severity == "warning"]
        self.assertTrue(any("Fenced code block" in m for m in errors))
        self.assertTrue(any("Markdown table" in m for m in errors))
        self.assertTrue(any("two speakers" in m for m in errors))
        self.assertTrue(any("Raw URL" in m for m in warnings))
        self.assertTrue(any("Deep file path" in m for m in warnings))
        self.assertTrue(any("Math symbol" in m for m in warnings))
        self.assertTrue(any("High-precision decimal" in m for m in warnings))

        ko_script = "# KO\n\n## Episode 1: 구조\n이 하네스는 샌드박스 안에서 실행됩니다.\n"
        ko_doc = SYNTH.parse_script(ko_script)
        ko_warnings = [i.message for i in SYNTH.lint_script(ko_doc, ko_doc.episodes, style="briefing", lang="ko")]
        self.assertTrue(any("하네스" in m for m in ko_warnings))
        self.assertTrue(any("샌드박스" in m for m in ko_warnings))

    def test_default_voices_use_female_marin_primary(self):
        self.assertEqual(SYNTH.DEFAULT_VOICE_A, "marin")
        self.assertEqual(SYNTH.DEFAULT_VOICE_B, "cedar")

    def test_chunk_text_respects_max_chars_and_preserves_words(self):
        long_para = " ".join(f"Sentence number {i} explains a real invariant cleanly." for i in range(40))
        chunks = SYNTH.chunk_text(long_para, max_chars=200)
        self.assertGreater(len(chunks), 4)
        for ch in chunks:
            self.assertLessEqual(len(ch), 200)
        self.assertEqual(" ".join(chunks), long_para)

        # Single unbroken long sentence splits cleanly at clause/word boundaries.
        giant_sentence = "alpha, " * 50 + "omega."
        giant_chunks = SYNTH.chunk_text(giant_sentence, max_chars=120)
        self.assertTrue(all(len(c) <= 120 for c in giant_chunks))
        self.assertEqual(" ".join(giant_chunks).split(), giant_sentence.split())

    def test_resolve_api_key_precedence_and_missing_error(self):
        fake_home = self.root / "home"
        key_file = fake_home / ".config/openai/api_key"
        key_file.parent.mkdir(parents=True)
        key_file.write_text("# comment\nfile-secret-key\n", encoding="utf-8")

        old_env = os.environ.get("OPENAI_API_KEY")
        old_home = os.environ.get("HOME")
        try:
            os.environ["HOME"] = str(fake_home)
            os.environ["OPENAI_API_KEY"] = "env-secret-key"
            self.assertEqual(SYNTH.resolve_api_key(), "env-secret-key")

            os.environ.pop("OPENAI_API_KEY", None)
            self.assertEqual(SYNTH.resolve_api_key(), "file-secret-key")

            key_file.unlink()
            with self.assertRaises(RuntimeError) as ctx:
                SYNTH.resolve_api_key()
            self.assertIn("OPENAI_API_KEY", str(ctx.exception))
            self.assertNotIn("secret", str(ctx.exception))
        finally:
            if old_env is None:
                os.environ.pop("OPENAI_API_KEY", None)
            else:
                os.environ["OPENAI_API_KEY"] = old_env
            if old_home is not None:
                os.environ["HOME"] = old_home

    def test_transcript_fidelity_check_detects_truncation_and_hallucination(self):
        expected = " ".join(f"word{i}" for i in range(30))
        self.assertIsNone(SYNTH.check_transcript_fidelity(expected, expected, "en"))
        truncated = " ".join(f"word{i}" for i in range(10))
        self.assertIsNotNone(SYNTH.check_transcript_fidelity(expected, truncated, "en"))
        bloated = " ".join(f"word{i}" for i in range(60))
        self.assertIsNotNone(SYNTH.check_transcript_fidelity(expected, bloated, "en"))

    def test_synthesize_document_caches_chunks_and_encodes_wav_mp3_and_m4b(self):
        doc = SYNTH.parse_script(SAMPLE_PODCAST)
        out_dir = self.root / "out"
        calls: list[tuple[str, str]] = []

        async def fake_synth(voice: str, instructions: str, text: str, lang: str):
            calls.append((voice, text))
            freq = 440.0 if voice == "cedar" else 587.0
            return SYNTH.ChunkResult(pcm=sine_pcm(0.25, freq=freq), transcript=text)

        # First run: WAV output exercises pure-stdlib stitching + caching.
        with contextlib.redirect_stdout(io.StringIO()):
            manifest1 = asyncio.run(
                SYNTH.synthesize_document(
                    doc,
                    doc.episodes,
                    out_dir=out_dir,
                    api="realtime",
                    model="gpt-realtime-2.1-mini",
                    lang="en",
                    style="podcast",
                    voice_a="cedar",
                    voice_b="marin",
                    speed=1.0,
                    audio_format="wav",
                    bitrate="128k",
                    max_chars=1200,
                    make_m4b=False,
                    use_cache=True,
                    synth_fn=fake_synth,
                )
            )
        self.assertEqual(manifest1["chunks_synthesized"], 5)
        self.assertEqual(manifest1["chunks_cached"], 0)
        self.assertEqual(len(calls), 5)
        self.assertEqual({v for v, _ in calls}, {"cedar", "marin"})
        ep1_wav = out_dir / "01-the-full-stack-map.wav"
        ep2_wav = out_dir / "02-ci-foundation-and-guideline-ids.wav"
        self.assertTrue(ep1_wav.is_file() and ep2_wav.is_file())
        with wave.open(str(ep1_wav), "rb") as wf:
            self.assertEqual(wf.getframerate(), 24000)
            self.assertEqual(wf.getnchannels(), 1)
            self.assertGreater(wf.getnframes(), 24000)  # 3 chunks + pauses > 1s

        # Second run: 100% cache hit, zero calls to fake_synth.
        calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            manifest2 = asyncio.run(
                SYNTH.synthesize_document(
                    doc,
                    doc.episodes,
                    out_dir=out_dir,
                    api="realtime",
                    model="gpt-realtime-2.1-mini",
                    lang="en",
                    style="podcast",
                    voice_a="cedar",
                    voice_b="marin",
                    speed=1.0,
                    audio_format="wav",
                    bitrate="128k",
                    max_chars=1200,
                    make_m4b=False,
                    use_cache=True,
                    synth_fn=fake_synth,
                )
            )
        self.assertEqual(len(calls), 0)
        self.assertEqual(manifest2["chunks_synthesized"], 0)
        self.assertEqual(manifest2["chunks_cached"], 5)

        # When ffmpeg and ffprobe exist, also verify real MP3 + chaptered M4B output.
        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            mp3_dir = self.root / "mp3-out"
            with contextlib.redirect_stdout(io.StringIO()):
                manifest3 = asyncio.run(
                    SYNTH.synthesize_document(
                        doc,
                        doc.episodes,
                        out_dir=mp3_dir,
                        api="realtime",
                        model="gpt-realtime-2.1-mini",
                        lang="en",
                        style="podcast",
                        voice_a="cedar",
                        voice_b="marin",
                        speed=1.0,
                        audio_format="mp3",
                        bitrate="128k",
                        max_chars=1200,
                        make_m4b=True,
                        use_cache=True,
                        synth_fn=fake_synth,
                    )
                )
            mp3_file = mp3_dir / "01-the-full-stack-map.mp3"
            m4b_file = mp3_dir / manifest3["m4b"]
            self.assertTrue(mp3_file.is_file() and mp3_file.stat().st_size > 1000)
            self.assertTrue(m4b_file.is_file() and m4b_file.stat().st_size > 1000)

            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_chapters",
                    "-show_format",
                    "-of",
                    "json",
                    str(m4b_file),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            info = json.loads(probe.stdout)
            chapter_titles = [ch["tags"]["title"] for ch in info["chapters"]]
            self.assertEqual(
                chapter_titles,
                ["Episode 1: The Full Stack Map", "Episode 2: CI Foundation and Guideline IDs"],
            )

    def test_cli_dry_run_writes_nothing_and_fails_fast_without_ffmpeg(self):
        script_path = self.root / "script.md"
        script_path.write_text(SAMPLE_PODCAST, encoding="utf-8")
        out_dir = self.root / "dry-out"

        # Dry run succeeds without OPENAI_API_KEY and creates no output directory.
        env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
        env["HOME"] = str(self.root / "empty-home")
        res = subprocess.run(
            [
                sys.executable,
                str(SYNTH_PATH),
                str(script_path),
                "--out-dir",
                str(out_dir),
                "--style",
                "podcast",
                "--m4b",
                "--dry-run",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("2 episode(s)", res.stdout)
        self.assertIn("wbl-eval-stack-2157.m4b", res.stdout)
        self.assertFalse(out_dir.exists())

        # Missing ffmpeg fails before touching API keys when MP3 is requested.
        no_ffmpeg_env = dict(env, PATH="/nonexistent")
        bad = subprocess.run(
            [
                sys.executable,
                str(SYNTH_PATH),
                str(script_path),
                "--out-dir",
                str(out_dir),
                "--style",
                "podcast",
            ],
            env=no_ffmpeg_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("ffmpeg", bad.stderr)


if __name__ == "__main__":
    unittest.main()
