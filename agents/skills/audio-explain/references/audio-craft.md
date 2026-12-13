# Audio Craft and Show Notes

Writing for a listener's ears is a completely different craft from writing for a reader's eyes. A listener hears each sentence **once**, has no screen or diagram in front of them, and cannot skim back two paragraphs to check what a symbol meant. And remember: this audio is always for the **general overview**; the listener can go back to the paper, repo, or `show-notes.md` whenever they want the details.

## Core rules for one-pass listening

1. **Talk like a smart friend, not a paper.** Use a very casual, relaxed, conversational tone with contractions ("it's", "doesn't", "here's the cool part", "basically", "so what's actually going on is"). Start right into the story without formal lecture framing or cheesy podcast intros ("Hey everyone, welcome back!").
2. **Build mental pictures for pipelines and diagrams.** Whenever a paper has a pipeline figure or a repo has a multi-layer architecture, explicitly help the listener **see** it in their head before describing what moves through it:
   - Anchor the shape first ("Picture a three-step loop...", "Imagine the stack as three big chunks stacked bottom to top: first the test foundation, then the rule engine, and on top of that the cleanup.").
   - Walk through one concrete mental example from start to finish so the diagram clicks without looking at a screen.
   - Use physical, spatial intuitions ("two forces tugging sideways", "filtering out the loudest four background notes so the quieter signal pops out", "a long trace where good tokens and bad tokens cancel each other out like positive and negative weights on a scale").
3. **Recap and signpost gently.** Because listeners cannot glance back, anchor transitions with quick spoken breadcrumbs ("So that's step one, getting a rough fix direction. Step two is where the clever trick happens...", "Hold onto that idea, because it's the exact reason the next part breaks.", "Quick recap before we jump to the tradeoffs...").
4. **Never read symbols, equations, or variable names aloud.**
   - Ban Greek letters, formulas, subscripts, and symbolic shorthands in speech. Never say "delta W", "W-sub-B", "B-sub-D", "pi four to sixty-four", "beta equals zero point five", "Cohen's kappa", or "t equals minus three point three eight".
   - Translate every symbol into plain meaning: "the base model", "the fine-tuned model", "the fine-tuning weight update", "the repair direction", "dropping the top four clean directions and keeping the next sixty", "the part pointing along the fix versus the part pointing sideways".
   - Remind the listener lightly when appropriate that exact formulas, tables, and file paths are sitting in the show notes if they want to dig in later.
5. **Overview density, not detail overload.**
   - Pick only the **3 to 5 headline numbers** that actually prove the story, and round them to natural spoken magnitudes ("over fifty times weaker", "about half a percent poisoned rows", "over ninety percent recall", "zero misalignment across all six retrained runs").
   - Cut minor ablations, exact seed-by-seed tables, p-values, confidence interval bounds, hyperparameter lists, and secondary controls from the audio unless a control changes the core conclusion.
   - Keep sentences short and breezy (10 to 20 words), one idea per sentence, zero stacked parentheticals, zero lists longer than three items in one breath.
6. **Make code and paths conversational.** Never spell out long paths or snake_case symbols. Say "the change-checks script", "the sandbox runbook", or "the model-config helper", and keep the exact paths and symbol names in `show-notes.md`.
7. **Eliminate bare referents.** When two mechanisms were just discussed, name which one you mean ("that early gradient rotation" rather than "that issue") so the listener never has to mentally rewind.
8. **Handle casual questions cleanly for Realtime TTS.** Casual speech loves natural transitions like "So why does that happen?" or "Wait, doesn't that break when data is super sparse?". Always follow a rhetorical question immediately with its answer inside the same paragraph so the speech model reads straight through without pausing to answer on its own.
9. **Give the listener breathing room.** Use blank lines between conversational beats (350ms pause) and `[PAUSE 0.8s]` only between major sections.

## Episode sizing (overview-first)

- **Target length:** **4 to 8 minutes per episode** (~600 to 1,200 words in English; ~1,200 to 2,400 Korean syllables). If an episode runs past 10 minutes, you are almost certainly reading too much detail instead of giving an overview.
- **Single paper or single PR:** Usually **1 crisp episode** (5 to 8 minutes) that leaves the listener thinking "I totally get how this works, why it matters, and where the catches are."
- **Large PR stack, multi-paper comparison, or big codebase:** **2 to 4 short episodes** (4 to 7 minutes each). Episode 1 gives the complete birds-eye map so the listener can stop there or keep listening into the thematic chapters.

## Two-host casual mode (`--style podcast`)

- `[HOST_A]` (default voice `marin`, woman): relaxed, clear explainer who paints the mental picture and keeps the overview moving.
- `[HOST_B]` (default voice `cedar`): sharp, casual engineering friend asking the exact gut-check questions Jun would ask while listening ("Wait, why not just use an LLM judge?", "Okay, so where does this actually break?").
- Short, natural turns (2 to 5 sentences each), friendly and genuine, zero sycophancy ("Wow, incredible!").

## Korean with English technical terms (`--lang ko`)

- Relaxed, natural conversational Korean (`~해요` / `~거든요` / `~인 거죠`, consistent friendly tone) rather than stiff written report style.
- Keep established English technical nouns in English (`wbl-eval`, `public URL`, `sandbox`, `judge`, `CI`, `PR`, `merge`, `router`, `vLLM`, `log store`, `diff`).
- Never phonetically transliterate English technical words into Hangul (`하네스`, `샌드박스`, `스펙`, `스키마`, `플래그`, `샘플`, `머지`, `서빙`, `토큰`, `프롬프트`, `에이전트` are disallowed and flagged by `synthesize.py`).

## Companion `show-notes.md`

Because the audio intentionally stays high-level and symbol-free, `show-notes.md` is where all the concrete details live if Jun wants to look something up afterward:

1. **Header:** Title, source links (paper citation/path, PR/stack links, repo & commit SHA), date, duration, and style.
2. **Episode Guide:** Table with episode number, filename, exact duration, and one-line focus.
3. **Details Kept Out of Audio:** Exact equations, key result tables, PR dependency graph, or exact hyperparameters for quick reference.
4. **Where to Look If You Go Deeper:** Exact file paths, PR numbers, paper figures/tables, or commands worth checking first.
5. **Coverage Limits:** Anything unverified or skipped during source gathering.
