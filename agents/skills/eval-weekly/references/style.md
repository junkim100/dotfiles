# Writing references

The user's own recent entries are the format reference for every run, and they outrank this file wherever they disagree. Page dates are not reporting dates: a page holds the report for the week after its `Created Date`.

## The user's corrections

Each rule below comes from something the user changed or asked to change in a real report. The examples are made up.

**Explain nothing twice.** The user has had to ask for this more than once, so check it line by line against last week's entry. If last week's entry explained something, do not explain it again. For work that continued this week, the PR title or project name is enough, plus only what is new this week: a status change, a new result, or a review response. A merge of previously reported work is one line. This covers the motivation, the design, and the cause of a problem as well as the wording, because the team read it last week.

**Merge date decides which week a PR belongs to.** Use the merge timestamp in KST, not the date of the previous report. A PR merged during the previous report's Monday to Sunday week stays out of this entry, even when it merged after that report was written and the previous entry still called it under review. A PR merged during this report's week gets its `merge 완료` line even when the previous entry already explained it. A bullet about this week's work can describe the change a last-week PR made without linking that PR.

**Keep only what this item adds.** The team works on the same benchmarks and infrastructure, so leave out shared background and state what is specific to this item. Write `FooBench만 시작 단계에서 URL을 막고 있었음`, not a paragraph on how sandboxes reach internal endpoints.

**Every line must survive being read aloud.** Before keeping a sentence, ask whether the user could answer "what does that mean?" about each term in it.

- Keep established English terms in English: `public URL`, `proxy`, `merge`. Do not coin a Korean rendering such as `공개 URL`.
- Do not use a bare referent like `이 검사`, `그 문제`, or `해당 로직`. Name the concrete thing: `URL이 public인지 확인하는 if 문`, or the function name in inline code.
- Do not compress an event into a label like `#1234 리뷰(key 노출)`. Write the sentence: `#1234 리뷰에서 실제 key가 sandbox 안에 있다는 문제를 지적함`.
- Split a causal chain into bullets rather than chaining it with `→` or nested parentheses.
- A term that comes from someone else's PR gets a short plain description, or stays out.

**Bug fixes use labelled sub-bullets.** `문제:` is what could not be done and how it showed up. `원인:` is how the code came to be this way, in time order: what was introduced, what changed later, what was left behind. `수정:` is what changed. `참고:` is a related gap or follow-up. Say what the user caught in their own review plainly. Put a long causal analysis in a toggle and keep results and the fix outside it.

**Match the length of recent entries, even for large work.** A stack of PRs gets one status line per PR, such as `리뷰 코멘트 반영, 승인 완료 → 머지 준비 완료` or `재리뷰 대기`. Leave out the list of individual review comments, rebases, and internal rule numbers like `item 30`; describe the rule instead.

**A PR review is one line:** benchmark or topic, action, status, link. Add findings only when the user asks.

**Wording.** A merged PR is `merge 완료`, never `main 머지`. Typical endings are `리뷰 및 승인, merge 완료`, `리뷰 진행 중`, `재리뷰 대기`, `머지 준비 완료`.

**Placement.** Avoid a catch-all `[ETC]` when an item fits a workstream. An item the user named that fits none goes under `[기타]` as one line, with no invented detail. Omit `[Skill Lab Related]` and any other heading with nothing under it. `[산학과제: Degeneration Research]` gets one or two lines when a meeting happened that week; the detailed notes stay in their own report.

**Leave out** interviews the user conducted, hiring, personal or dotfiles work, the review bots and skills themselves, and any mention of agent sessions. Caveats about what was not verified go in the chat reply.

## Format

The author's display name is `Jun(김동준)`. The section is under `Weekly Progress`, and it is not the first contributor's section.

Korean progress notes with English benchmark and system names. Fourth-level bracketed topic headings with a blue background (`#### <span color="blue_bg">\[Topic\]</span>`), and bold status groups inside a topic where useful (`<b>\[DONE\]</b>`, `<b>\[WIP\]</b>`). Headings name actual workstreams, such as `[PR 리뷰]`, `[wbl-eval 정리 / 버그 수정]`, `[벤치마크 평가 로그 통합 수집 파이프라인]`, `[산학과제: Degeneration Research]`, `[Skill Lab Related]`, `[기타]`. Research or coordination notes can sit directly under a topic with no status label.

Order topics to fit the week. Either `[PR 리뷰]` or the main engineering workstream can lead, so follow the latest entry and do not force a fixed order.

Lead each bullet with the task and its concrete action or result. Put the PR link, native Notion mention, or Slack reference on the task bullet. Use a link labeled `#1234` rather than the whole title or URL. Inline code marks commands, parameters, paths, models, and schema fields when their exact spelling matters.

Give the user's own substantial work enough detail to be useful: what changed or was found, how it was checked, numbers with settings and denominators, limits, and remaining work. One or two levels of indented bullets are common. Use compact tables for genuinely comparative evidence, with units and sample counts adjacent, and a toggle for optional detail.

Keep related implementation, review, and verification details together. The entry is not a chronological log, an executive summary, or a list of sessions.

```markdown
#### [PR 리뷰]

**[DONE]**

- {벤치마크} 리뷰 및 승인, merge 완료 {PR 링크}

**[WIP]**

- {주제} PR 리뷰 진행 중 {PR 링크}

#### [wbl-eval 정리 / 버그 수정]

**[DONE]**

- {무엇을 할 수 있게 고쳤는지}, merge 완료 {PR 링크}
  - 문제: {무엇이 안 됐고 어떻게 드러났는지}
  - 원인: {코드가 왜 이렇게 됐는지, 시간 순서로}
  - 수정: {무엇을 바꿨는지}
```

This sketch shows nesting only. There is no mandatory category or bullet count. Keep one logical line per paragraph or list item. Do not use em dashes or en dashes.

## Finding writing samples

Meeting pages live in the `Eval TODOs` data source (`collection://2f3e45d0-0025-80aa-9a8f-000b095aadb4`) with the title `LLM Evaluation Weekly Meeting`. Use `notion-search` with `filters.created_date_range` to reach a given week, then fetch the page and read the user's section. Skip empty sections. Do not use search snippets or page timestamps as writing samples. If the series is inaccessible, use this file and say that fresh sampling was unavailable.
