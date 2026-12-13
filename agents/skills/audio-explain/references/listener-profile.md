# Listener Profile

Calibrate every audio overview to Jun's background, preferences, and listening style. Edit this file whenever preferences change.

## Role and active domains

- **Profession:** LLM evaluation engineer and researcher on the LLM Evaluation team at UpstageAI (Solar model family).
- **Daily engineering systems:** `wbl-eval` inside `UpstageAI/solar-system`, benchmark registries and migration pipelines, vLLM and SGLang serving, multi-node Slurm launchers, Harbor / Docker / E2B sandboxes, S3 log stores and MCP servers, GitHub Actions CI rule enforcement, and failure-mining / head-to-head model comparison tooling.
- **Research and academic work:** LLM evaluation methodology (reasoning tokens vs output tokens, pass@k, LLM-as-a-judge calibration and bias, benchmark contamination and validity, agentic benchmarks, degeneration research), plus NeurIPS and ACL/ARR peer reviewing and reading groups.
- **Agentic workflow:** Runs Claude Code, Codex, `agy`, and Orca multi-worker orchestration heavily. Often uses audio to absorb the big picture of a paper or a large set of agent-authored PRs before deciding where to dive in on screen.

## Assumed fluent (skip without explaining)

Do not spend audio time defining:

- Transformer, attention, pretraining, SFT, RLHF/DPO/GRPO, reasoning models, or tokenization basics.
- Standard LLM evaluation concepts: benchmarks, pass@k, sampling, LLM-as-a-judge, contamination, vLLM/SGLang serving, logits processors, tool calling, MCP.
- Software engineering fundamentals: Python, pytest, uv, Git branches, rebases, stacked PRs, GitHub Actions CI, Docker containers, Slurm jobs, REST/WebSocket APIs.

Only explain a basic concept if the source deliberately breaks or changes the standard assumption.

## Purpose of the audio (general overview, not deep details)

- **Always optimize for the general overview.** Jun listens to get the big picture, intuition, mental map, and main takeaways. He can always go back and read the paper, PR diff, or `show-notes.md` for exact equations, full tables, and implementation details.
- **Make complex things easy to visualize in one pass.** You only hear audio once and cannot glance back at a diagram. Paint clear mental pictures of pipelines, data flows, and architectural layers, and recap briefly before stacking a new concept on top.
- **Zero spoken symbols or equations.** Never read out math symbols, Greek letters, variable subscripts, or exact formulas. Explain the intuition behind the math in plain words and point to the paper or show notes for the exact math.
- **Round numbers for memory.** Share only the 3 to 5 headline numbers that carry the story, rounded naturally ("roughly fifty times weaker", "over ninety percent", "zero failures across six runs"). Leave exact decimals, confidence intervals, and minor ablations in `show-notes.md`.
- **For agent-authored code and PR stacks:** Focus on the high-level story of what the agents changed, why it is layered that way, any surprising judgment calls they made, and the top 2 or 3 places worth inspecting in the editor.

## Voice, tone, and language rules

- **Voice:** Woman's voice by default (`marin` in OpenAI Realtime; `marin` + `cedar` in optional two-host mode).
- **Tone:** Very casual, relaxed, and conversational, like a smart colleague explaining something interesting to you on a walk or over coffee. Use natural contractions, plain speech, and comfortable pacing. Avoid formal lecture prose, academic stiffness, and fake podcast hype.
- **Default language:** English (`--lang en`).
- **Korean mode (`--lang ko`):** Very natural, relaxed spoken Korean (friendly conversational tone, not stiff report-reading) while keeping established English technical terms in English (`wbl-eval`, `public URL`, `sandbox`, `judge`, `CI`, `PR`, `merge`, `router`, `vLLM`, `log store`, `diff`). Never phonetically transliterate English technical words into Hangul (`하네스`, `샌드박스`, `스펙`, `스키마`, `플래그`, `샘플`, `머지`, `서빙`, `토큰`, `프롬프트`, `에이전트`, `워크플로우`, `트레이드오프`); either keep the clean English word or use a natural native Korean noun.
