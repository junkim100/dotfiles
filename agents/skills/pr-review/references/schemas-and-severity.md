# Review records, severity, impact, and blocking

Read this before Phase 1 (for record shapes) and Phase 3 (for severity, impact, and blocking classification).

## Review records

```
BRIEF = {                       # built in Phases 0-1, shared by every pass
  repo, pr, head, wt,           # owner/repo, PR number, head SHA, checkout path
  base_branch, merge_base,      # the PR's actual base branch and the merge base with it
  target_sha,                   # tip of the base branch at review time
  stacked_on: str | null,       # owner/repo#N whose head is this PR's base, if any
  title, body_claims: str[],    # claims the PR body makes, each independently checkable
  files: str[], commits: str[], # changed paths; oid[:9] + headline
  churn_suspected: bool,
  conventions: str[],           # repo rules quoted with their ids, as of target_sha
  convention_drift: str[],      # rules this PR adds or changes, and rules that landed on the
                                # base after merge_base that the merged code must satisfy
  house_rules: str[],           # ids from references/house-rules.md whose scope matches
  checklist: CHECK[],           # Phase 1.4: every applicable guideline item and its result
  context: str[],               # linked PRs, decisions, requester notes; each is a claim
  threads: THREAD[],            # everything already said on the PR
  prior_records: str[],         # ledger directories of earlier reviews of this PR
  vendor_pins: {dir, repo, pin}[],
  followup: bool
}

CHECK = { item: str,           # the guideline's own id: "item 7", "25c", "P9"
          result: "pass" | "violation" | "n/a" | "not-checked",
          evidence: str }        # path:line, command output, or why it does not apply / could not run

THREAD = { author, kind: "inline" | "review" | "issue", commit, file, line, gist,
           state: "open" | "resolved" | "outdated", author_reply: str | null }

RISK = {                        # one changed boundary from the Phase 1.5 risk map
  id: str,                      # "B1", "B2", ...
  kind: "consumer" | "state" | "config" | "consequence" | "variant"
      | "upstream" | "secrets" | "contract" | "test" | "policy" | "scope",
  where: str,                   # file:line@HEAD
  why: str,                     # what goes wrong for whom if this boundary is wrong
  evidence_required: str,       # from references/lenses-and-risk-map.md
  evidence: str | null,         # what was actually produced; null means not covered (R8)
  lens: str
}

LENS_RESULT = {
  lens: str,                    # "L1".."L8"
  candidates: CANDIDATE[],
  boundaries: str[],            # RISK ids this lens produced evidence for
  files_read: str[],
  cleared: str[],               # checks run that came back clean, one line each
  blocked: str[]                # checks that could NOT be run, why, and what input was missing
}

CANDIDATE = {
  lens, file, line,             # line in WT, i.e. at HEAD
  claim: str,                   # what is wrong, one sentence
  failure: str,                 # inputs/state -> wrong outcome
  evidence: str,                # "path:line" (+ quoted line) proving it
  severity: "High" | "Medium" | "Note" | "Nit",
  type: str                     # see FINDING.type
}

VERDICT = {
  state: "CONFIRMED" | "PLAUSIBLE" | "REFUTED",
  quote: str,                   # the line that proves the verdict, either way
  reason: str,                  # CONFIRMED: the triggering inputs/state. PLAUSIBLE: what would
                                # confirm it. REFUTED: what makes the claim factually wrong.
  method: "executed" | "read"   # executed outranks read; see Phase 3.5
}

FINDING = {
  id: int,
  severity: "High" | "Medium" | "Note" | "Nit",
  type: "broken-reference" | "dead-code" | "contract-mismatch" | "fragile-invariant"
      | "churn-leftover" | "sibling-deviation" | "robustness" | "missing-test"
      | "silent-override" | "silent-failure" | "vendor-drift" | "external-dep"
      | "scope" | "policy" | "integration" | "other",
  file, line_at_head,
  problem: str,
  consequence: str,             # who sees what wrong outcome; required
  impact: "primary" | "edge" | "auxiliary",
  introduced: "new" | "worsened" | "newly-harmful" | "inherited",
  trigger: "normal" | "reachable-edge" | "unreachable-in-practice",
  fix: str | null,
  evidence: str,
  verdict: VERDICT
}

DRAFT = {
  id: str,                      # internal id for the ledger only; never printed
  finding: int,
  channel: "post" | "held",     # held = printed under Not recommended to post; findings that fail the truth gate get no draft (Phase 7.1)
  held_reason: str | null,      # one code from Phase 7.2 when channel is held
  kind: "defect" | "question",  # question = intent or policy, asked after the facts are verified
  blocking: bool,
  change: "code" | "docs",      # docs = the requested edit touches only prose: a documentation file, the PR body, or a comment or docstring; anything else, specs and config included, is code
  file, line, body,             # body in the writing style of Phase 7.4
  why: str,                     # one plain-English line for the user: the consequence, not the code
  mechanism: str                # short kebab-case slug, stable across rounds
}
```

## Severity, impact, and blocking

Severity says how bad the outcome is:

- High: live regression, total-failure mode, data or credential leak, broken reference that fails at runtime, or a wrong published number.
- Medium: latent fragility the feature depends on, contract mismatch, missing test for a load-bearing invariant, misleading recorded metadata.
- Note: intended behavior worth conscious awareness (an override, a plan assumption).
- Nit: cosmetic, dead-but-harmless, wording.

Impact says whose work it touches, and it is what the user's posting decisions follow most closely:

- `primary`: changes what the evaluation reports, or whether it runs, in a configuration people actually use (the default or documented path, official specs, and any provider, model, or option that a profile or spec in the repository selects); breaks shared infrastructure, other benchmarks, other users' resources, or the repository's own CI and build checks; leaks credentials or data; or loses completed work. A guideline violation whose purpose is the reported number (a generation parameter dropped or overridden, a score invented for missing input, a wrong denominator) is primary when a checked-in spec or profile hits it.
- `edge`: wrong results or failures only under a specific reachable condition that no checked-in configuration selects yet (an unused provider path, a partial failure, resume, an optional flag); misleading recorded metadata or diagnostics; a violated rule of the repository's contract; user-facing docs or help that would make a reader do or conclude something wrong; a test the PR adds or relies on that cannot fail for its bug, or whose branch never runs in CI; anything that breaks the shared developer workflow (lint, build, test collection).
- `auxiliary`: defects in optional developer tooling around the change that neither the evaluation, its results, nor CI depend on (generators, preflight or checker scripts, patch tooling, helpers of a single test), stale wording with no wrong action behind it, and other polish.

To call a finding `primary`, name one witness: the default path, a documented supported path (a launcher mode or backend the README or docs describe), or a checked-in spec, profile, or model that can exercise the condition. No single experiment file has to select the whole combination. Apply the primary tests before the edge tests and record which clause a `primary` finding satisfies. A conditional trigger does not demote shared-resource retention (GPUs or processes left running), corruption of a common reported measurement, loss of a completed verdict, or breaking another benchmark; neither does another finding already breaking the same path, a future fix that might disable it, or the absence of an experiment that combines the supported options. Search before you settle on `edge`: grep `registry/` (profiles, specs, experiments) and the docs for a configuration that reaches the condition (for example a checked-in model profile with the triggering provider or reasoning behavior), and record the search; `edge` means you looked and found no witness. When the changed path runs for any model or spec of a kind (a shared harness, a provider, a common result writer), a checked-in profile or spec of that kind is a witness on its own; you do not need an experiment file that pairs them. A consequence that is "bounded" or "conservative" (one reply's worth of tokens, an earlier summary) is still a changed result, not a reason to clear it. A normal model outcome inside a selected grader (a missing deliverable, a wrong answer, partial credit) is the main path, not an edge. Misleading saved metadata or diagnostics are at least `edge` even when no code reads them, because people read those artifacts; "no consumer in the repository" never makes them `auxiliary`.

A finding is **blocking** when its impact is `primary` and its trigger is not `unreachable-in-practice`. Everything else is non-blocking. The verdict follows from the findings: any blocking finding means not mergeable as is.
