# Merge, Audit, Follow-up, and Session Feedback Modes

Read the matching section only when running Merge mode (`merge=...`), Audit mode (`audit=...`), Follow-up mode (`followup` is true), or recording same-session user feedback.

## Merge mode

Applies when the caller passes two or more finished review records of the same PR head (`merge=<record dir>,<record dir>`). Independent reviews of a large PR find overlapping but different sets of issues, so a coordinator can run several reviewers and merge them; the merge is a review step, not a vote.

1. Check that every record reviewed the same HEAD; refuse to merge records of different heads.
2. Pool every finding from every record's `report.md` and `review.json`, including not-recommended and report-only ones. Deduplicate by mechanism and fix site, keeping the most concrete evidence of each.
3. The pooled findings are not the coverage record. Rebuild T1 to T8 (`references/evidence-tables.md`) from both inputs: rows never disappear in a merge, so carry every input row, including ones labeled gap, limitation, cleared, or not-checked, and drop one only with a recorded refutation; then fill every row neither input covered (each public entrypoint of a selected provider, each changed docstring, each maintained doc section for the extended dimension) before routing.
4. Run Phase 3 on the pooled set yourself against `WT`: a finding that only one record has is verified like any other, and a disagreement between records (one cleared what another flagged, different impact or label) is settled with code, not by majority.
5. Rebuild the guideline checklist (Phase 4.4) from the merged findings, then route and draft once (Phase 7), so the output has one consistent set of drafts. Do not collapse two findings because one scenario triggers both: merge them only when you can show the same edit resolves each independently, and run the T7 audit again on the merged drafts instead of trusting a child's fix site or label.
6. Audit the clearances, not only the findings, and rerun each clearance both inputs share with an input built to break it rather than the input that cleared it. For every item an input review cleared, refuted, held as `inherited`, or kept report-only, look for the strongest counter-evidence before accepting it: the active implementation rather than a similarly named one, the process where a command really runs, the meaning of a reused metric, the before and after reachability of an old defect, and the upstream behavior around a vendored fallback. A clearance that both inputs share is the likeliest blind spot of the pair, so check those first.
7. Report which record contributed each finding and which disagreements and clearances you settled, then save one ledger record for the merged review.

## Audit mode

Applies when the caller passes one finished record (`audit=<record dir>`), usually a merge. It never runs on its own: a normal review ends at Phase 7, and the audit is a separate run in a fresh session or worker, because its value is a reader that did not write the review. The `pr-review-orchestrate` skill runs reviews, a merge, and an audit in order. Reviewers, and mergers even more, approve their own text: most remaining defects of merged reviews are clauses a fresh reader disproves in minutes (a bundled second ask, an example path the code rejects, a remedy that breaks another rule, a checklist pass beside a finding that violates the item). The audit is that fresh reader. It looks for errors in what will be shown, not for new findings.

1. Materialize the same HEAD and read the record's `review.md`, `report.md`, and `review.json`, plus the input records it names when it is a merge.
2. For every recommended draft, check each factual clause against code, a pinned source, or a witness you rerun: delete or narrow what you cannot back, including examples, counts, scope words, and claims about data you did not read. Run the one-ask test from T7 (`references/evidence-tables.md`) on the final text, and split where a second ask survives the first edit. Check the fix against the cited item and, for a scoring remedy, against every failure branch (T7). Re-anchor.
3. For every checklist row, recompute it from all findings, held and report-only ones included, and check that an `n/a` row's applicability predicate is really absent.
4. For a merge, check that no input finding or table row was dropped without a recorded refutation. A restored row, or a row an input labeled gap, limitation, cleared, or not-checked while its own evidence shows a defect, is a candidate: verify it (Phase 3) and route it (Phase 7) like any finding. A documented limitation does not waive a repository rule, and a proven violation does not stay report-only because no input drafted it.
5. For every hold, test the reason against the rule it cites, including that rule's stated exceptions.
6. Write the corrected `review.md` and `report.md` with a short `Audit changes` section listing each change and its evidence, and save one ledger record.

## Follow-up mode

Applies when `followup` is true: the user reviewed this PR before, a prior record exists, or the user asks for a re-review.

1. For each earlier thread by `GH_LOGIN`, and each open thread by anyone, decide at HEAD whether it is resolved, partly resolved, or unresolved, with evidence. The author's "fixed" is a claim (R2).
2. Review the fix as new code. Diff the previously reviewed head (from the prior record or the thread's commit) to HEAD and run the risk map on that diff: a fix can be overstrict, move the bug, or break a sibling path.
3. Scale to the change. When the new commits are a small fix, review the fix diff and its consequences rather than the whole PR again, and say so (R8). Re-run the full review only when the new commits change behavior broadly.
4. Do not re-raise what the user accepted or declined: prior records' feedback, the user's own replies in threads, and earlier recommended drafts the user chose not to post (run `ledger.py outcomes --repo <owner/repo> --pr <N>` first; a finding whose earlier draft is marked `not_posted` goes under `Not recommended to post` with reason `accepted` unless new evidence makes it more severe). Do not repeat resolved items.
5. Refresh every pending finding at the new HEAD before drafting it again; a finding fixed in the meantime is dropped with its evidence.
6. Unresolved items from earlier rounds get one short reminder draft without bullets, naming each `file:line` (`references/house-rules.md`).

## Session feedback

When the user reacts to the drafts in the same session:

- Record it with `ledger.py feedback <dir> --action <edit|drop|accept|missed|wrong|rule> [--draft <id>] --text "<the user's words>"`, and re-save the record with the revised drafts (`save` keeps each draft's first version as `first_body`).
- A preference that applies beyond this PR ("don't mention X", a tone, a repo convention): add it to `references/house-rules.md` with its scope and source, and say so in the reply. A decision about this PR only stays in the ledger. A read-only or unattended run (for example a delegated Slack reviewer) never edits house rules; it reports the suggested rule instead.
- A pointed-out miss is a missing lens (N5): trace it against `WT`, fold the result into the findings and drafts, then ask which other boundary of the same kind the risk map skipped.
