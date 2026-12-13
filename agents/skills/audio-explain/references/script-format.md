# Script Format and Synthesizer Reference

`scripts/synthesize.py` parses a structured Markdown script (`script.md`), lints it for spoken-audio readability (including catching leaked symbols, equations, precision decimals, raw URLs, and deep paths), estimates duration and OpenAI cost, synthesizes each chunk with content-addressed caching and retries, stitches turns with natural pauses, and outputs numbered MP3 files (plus optional chaptered M4B or WAV) and `manifest.json`.

## Markdown script syntax

```markdown
# wbl-eval Stack 2157 Overview

## Episode 1: The Big Picture
<!-- summary: Why the overhaul spans nine stacked PRs and how the pieces fit together conceptually. -->

So here's what actually happened in wbl-eval. Over time, the repo picked up more than a megabyte of written rules and docs for coding agents, and nobody could tell which parts actually helped.

[PAUSE 0.8s]

Picture the nine PRs as three big layers stacked from the ground up. First, the test and CI floor...
```

### Grammar rules

- **Series title:** First top-level heading (`# Title`). Used for album metadata and optional `.m4b` title. If omitted, falls back to the script filename stem.
- **Episode headings:** Second-level headings (`## Episode 1: Title` or `## Title`). Each `## ` heading creates one output audio file (`01-<slug>.mp3`, `02-<slug>.mp3`, ...). If the file has no `## ` headings, the entire body becomes Episode 1.
- **Episode summary comment (optional):** `<!-- summary: ... -->` inside an episode sets its summary in `manifest.json`.
- **Speaker tags:**
  - Single-host (`--style briefing`): speaker tags are optional; all text uses Host A's voice (`--voice`, default `marin`, a warm casual woman's voice).
  - Two-host (`--style podcast`): place `[HOST_A]` / `[HOST_B]` (aliases: `[EXPERT]` -> `A`, `[PEER]` -> `B`) on their own line before each speaker's paragraphs. Inline `[HOST_A]: text` is also accepted.
- **Explicit pauses:** `[PAUSE 0.8s]` or `[PAUSE 800ms]` on its own line inserts silence (clamped between 0.1s and 5.0s).
- **Paragraph breaks:** Blank lines between spoken paragraphs automatically insert a 350ms pause; switching speakers inserts a 450ms pause.
- **Disallowed in spoken body:** Fenced code blocks (` ``` `) and Markdown tables (`| --- |`) fail linting. Math/Greek symbols, LaTeX commands, high-precision decimals (3+ decimal places), raw URLs, deep file paths (3+ slashes), overly long episodes (>10 min estimated), and Korean Hangul tech transliterations (in `--lang ko`) trigger lint warnings.

## Running `synthesize.py`

Always run via `uv run --no-project` so PEP 723 metadata installs `openai[realtime]` in an isolated cache without touching any project virtual environment:

```bash
# 1. Lint and estimate cost (makes zero API calls)
uv run --no-project <skill-dir>/scripts/synthesize.py outputs/audio-stack-2157/script.md \
  --out-dir outputs/audio-stack-2157 \
  --lang en \
  --style briefing \
  --dry-run

# 2. Synthesize numbered MP3 episodes (and optional chaptered M4B)
uv run --no-project <skill-dir>/scripts/synthesize.py outputs/audio-stack-2157/script.md \
  --out-dir outputs/audio-stack-2157 \
  --lang en \
  --style briefing \
  --m4b
```

## CLI options

- `--out-dir <dir>`: Output directory for audio files, `manifest.json`, and `.audio-cache/` (default: script file's parent directory).
- `--lang en|ko`: Spoken language preset and lint rules (default: `en`).
- `--style briefing|podcast`: Single-host casual overview or two-host casual discussion (default: `briefing`).
- `--api realtime|speech`: OpenAI API transport (default: `realtime`).
  - `realtime`: OpenAI Realtime WebSocket API, default model `gpt-realtime-2.1-mini` (recommended replacement for OpenAI's deprecated Speech API). Outputs mono 24 kHz 16-bit PCM.
  - `speech`: OpenAI `/v1/audio/speech` endpoint, default model `gpt-4o-mini-tts`. Useful for OpenAI-compatible proxies (`--base-url`) or explicit legacy use before the January 6, 2027 shutdown.
- `--model <id>`: Override the OpenAI model ID (defaults to `gpt-realtime-2.1-mini` for `realtime`, `gpt-4o-mini-tts` for `speech`).
- `--voice <name>`: Host A voice (default: `marin`, female). Realtime voices: `marin`, `cedar`, `alloy`, `ash`, `ballad`, `coral`, `echo`, `sage`, `shimmer`, `verse`.
- `--voice-b <name>`: Host B voice in podcast mode (default: `cedar`).
- `--speed <float>`: Speech rate multiplier, 0.75 to 1.5 (default: `1.0`).
- `--format mp3|wav`: Per-episode output format (default: `mp3`, requires `ffmpeg`; use `wav` when `ffmpeg` is absent).
- `--bitrate <rate>`: MP3 bitrate for `ffmpeg` (default: `128k`).
- `--m4b`: Also assemble a single chaptered `<slug>.m4b` audiobook with clickable episode chapters (requires `ffmpeg`).
- `--max-chars <n>`: Override per-chunk character limit (defaults to `1200` for `en`, `700` for `ko` on `realtime`; `3200` on `speech`).
- `--episodes <spec>`: Synthesize only selected 1-based episodes, such as `1` or `1,3-4` (useful for iterating on one episode).
- `--base-url <url>`: Optional OpenAI-compatible base URL (for `--api speech` gateways).
- `--no-cache`: Bypass `.audio-cache/` and re-synthesize chunks.
- `--strict-lint`: Treat spoken-audio lint warnings as errors.
- `--dry-run`: Parse, lint, and estimate cost without calling any API or writing audio files.

## Credentials

`synthesize.py` looks for an OpenAI API key in this order and never prints or logs key values:

1. `OPENAI_API_KEY` environment variable.
2. `~/.config/openai/api_key` (first non-empty stripped line; store with `chmod 600 ~/.config/openai/api_key`).

## Caching, retries, and fidelity checks

- Every synthesized chunk is cached under `<out-dir>/.audio-cache/<sha256>.wav` keyed by `(api, model, voice, speed, instructions, text)`. Editing one paragraph or retrying after a network interruption reuses all unchanged chunks at zero extra cost.
- Realtime sessions open one WebSocket connection per voice and send each chunk with `conversation: "none"` (out-of-band) so conversation history never grows across chunks and voice timbre stays fixed. Connections automatically refresh every 40 chunks to stay well under the 60-minute session limit.
- Each Realtime chunk checks `response.status == "completed"`, non-empty PCM audio, and rough word-count coverage of `response.output_audio_transcript.delta` against the input chunk. If a chunk appears severely truncated or drifted, the script retries once on a fresh connection and records any remaining warning in `manifest.json`.
