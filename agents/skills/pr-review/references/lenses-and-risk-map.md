# Risk map boundaries and review lenses (Phases 1.5 and 2)

Read this before Phase 1.5 and Phase 2.

## Risk map boundary table (Phase 1.5)

For each boundary record a `RISK` with the evidence this table requires (the risk map comes after the guideline checklist and covers what the checklist does not):

| kind | look for | evidence required before the boundary counts as covered |
|---|---|---|
| consumer | a field, unit, status, verdict, file, path, or log line the diff adds, changes, or removes | every real reader, found by grepping the exact name across the repository (dashboards, notifiers, summaries, exporters, resume and requeue logic, tests, and docs, READMEs, prompts, or help text outside the diff that describe it); whether each reader honors the producer's meaning (an error stays an error, not a warning that still gets committed); the unit and population written down (task, trial, record; fraction or percent); one round trip feeding the producer's actual output into each in-repo reader when that is cheap; for a usage or token counter, the producer's definition at its pinned version as well: when it increments and whether reasoning or cached tokens are already included |
| state | branches that interact: stop reason × payload, error × cleanup, retry × partial artifact, resume × terminal failure, cancellation, concurrency | the combinations the diff makes reachable, each marked probed, cleared by reading, or blocked; at least one mixed probe (one success plus one failure, truncation plus a tool call, a failure during cleanup); for every execution backend the change supports, separate witnesses for a missing setup or input, a nonzero runner exit, a missing result, a corrupt result, a failed artifact transfer, a numeric grader verdict that carries an error annotation, and a timeout with partial work, each traced through the real result parser to the final `main_score` and health counts and compared with the repository's rule rather than with what the PR's tests expect. Two failures that end in the same zero are separate findings when they start in different controllers or need different fixes |
| config | a knob from a config file, profile, CLI flag, or env var | the chain to the final consumer at its installed or pinned version, written down hop by hop: profile value → emitted config → client or SDK option → wire key and value. Probe it through the pinned client (fetch the exact npm or PyPI version when it is not installed) with one non-default value, one value above any client-side cap for budgets, and one explicit off value (`none`, `off`, `false`). Model or catalog metadata is not a request option. Recorded metadata must equal the effective value. If the pinned client cannot be fetched or run, the boundary and its dependent checklist items are `not-checked`, never `pass`, and never inferred from adapter tests or an upstream sample config |
| consequence | unchanged code whose purpose or failure consequence the diff changes | the old role of that code versus its new role: a guard whose only user was removed, a step that became pure cost, an exception that now escapes a narrower handler |
| variant | a call through an interface with several implementations, or a new value added to an existing dimension (an engine, backend, provider, launcher mode, sandbox type, API kind) | every implementation enumerated by grep (subclasses, registrations, provider maps), never one guessed file. For a new value of a dimension, grep every place that branches on the dimension's existing values (string literals such as `"vllm"`, enum members, `if engine == ...`, provider and backend maps, cleanup patterns, metadata injectors, docs and comments that name the old values) and record for each whether the new value is handled; an unhandled branch is a candidate. Representative real inputs (dataset rows, upstream fixtures), not only synthetic ones |
| upstream | a port or wrapper of upstream code, a vendored tree, an external service | byte fidelity (L6) and execution policy: entrypoint, denominator, failure and retry policy, timezone, network and tool availability, dependency state; and, whenever the diff maps an external field, metric, status, or usage counter onto its own name, the upstream definition of that value: what it counts (which memory pools, whether reasoning tokens are included) and when it updates (every token or only when a request finishes); when the change puts a component between the evaluation and the model server (a router, proxy, bridge, gateway), everything clients read through it (`/v1/models` fields such as `max_model_len`, health checks, metrics, error formats, headers) and whether each still arrives |
| secrets | credentials, tokens, keys, or env vars that the change reads, copies, mounts, forwards, logs, or redacts | every place each credential can end up (files inside a sandbox or container the evaluated agent can read, logs, traces, artifacts, uploaded results), limited to what the task needs; redaction tested on realistic payloads (JSON with booleans and nested strings, not only the secret itself), because a pattern applied to serialized text can break the output or miss the value |
| contract | a new public contract: error type, parameter name, tags or attribution, retry behavior, result shape | how sibling modules implement the same contract, quoted |
| test | a test the PR adds or changes, or one cited as coverage | whether the branch under test actually runs where CI runs it (a stub that makes an import fail, a skip marker, a path filter); whether its assertions could fail for the bug (an always-true check, a fixture that never reaches the code); fixture shape versus real data |
| policy | a rule, threshold, or documented exception the code relies on or enforces | where the rule comes from: older than this PR, or added by this PR, its stack, or `convention_drift`; if new, whether it is authorized (a linked decision or owner) and consistent with the rest of the contract; when the code enforces a rule, whether its definitions (which paths, cases, or names count) match every place the contract defines the same concept |
| scope | from step 3 | the purpose of each changed file |

For each new engine, provider, or execution backend the PR adds, also write a witness table with one row per supported mode it can enter (launcher modes such as Slurm, Docker, Backend.AI, and API; single and multi node; with and without a router or bridge): how the mode is selected, the endpoint or input shape it produces, the final consumer, and the failure policy. Include combinations the code and docs permit even when no checked-in experiment selects the whole combination. A row you did not check is an explicit gap, never implicit coverage.

## Review lenses (Phase 2)

Apply every selected lens against `WT` and record a `LENS_RESULT`. A boundary is covered only when its required evidence exists; a file that was opened is not coverage. When evidence cannot be produced (a runtime input, an environment, or credentials are missing), put the boundary in `blocked` with the exact missing input instead of guessing.

Surface every candidate with a concrete failure scenario, including uncertain ones; verification decides. Do not pad: a candidate without a nameable failure scenario is not a candidate. Prove by running code wherever you can. Put checks that came back clean in `cleared`, one line each.

### L1: References and consumers

For every new symbol, attribute, config key, env var, or output field the diff introduces, reads, or changes, locate its definition and every consumer.

- Not defined, or not consumed where it must be → `High`, `broken-reference`, evidence = where it should have been.
- Watch aliasing: `input_schema` with alias `inputSchema`; an env var another module must read; snake_case written and camelCase read.
- For a changed output (field, unit, status, file layout), read each real consumer and run the round trip the consumer boundary requires. A producer test passing proves nothing about the reader. A reader that silently misreads the new value (a percent read as a fraction, a new status counted as success, a missing key that aborts a batch upload) → `Medium` or `High` by consequence, `contract-mismatch`.
- For each value the diff sets (timeout, default, flag, resource spec), trace how it is consumed:
  - overwritten or ignored before first use → `Nit`, `dead-code`.
  - forced (`{**os.environ, **forced}`) while docs call it optional or overridable → `Medium`, `contract-mismatch`.
  - the same literal duplicated where the copies must stay equal → `Nit`, fix = hoist to one constant.

### L2: Argument flow

Every knob has two chains. Walk both end to end and classify what each hop does to the value: `passed | renamed | dropped | defaulted | rewritten | overwritten`.

- config chain: registry or spec → loader (what does it pop, strip, or rename?) → constructor → CLI flags or config file the child reads → the consuming code → the native key it finally reaches.
- model chain: profile parameters → shared resolver → the file or env the child reads → the client object → the actual request payload.

Findings:

- dropped or defaulted with only a log line or comment as the guard → `Medium`, `silent-override`, claim = "`<key>` never reaches the model or harness; the effective value is `<x>`".
- an unset value becoming an explicit non-provider default on the wire (a vendored dataclass default temperature or max_tokens) → `Medium`, `silent-override`. Null means "use the default", but whose default?
- renamed or rewritten (provider remap, model name override, a list truncated to its first element) → fine if documented at the site, `Note` if not.
- a declared spec key no code path consumes → `Nit` if inert, `Medium` if it would silently mis-size or mis-route work.
- reverse provenance: what the result records (metadata, summary fields, logs) must equal the value actually sent. A record built from the spec while the request used a resolved value (profile first, spec as fallback) → `Medium`, `silent-override`.

Check the reverse direction too: a vendored default that looks like it shadows the wrapper (`setdefault("max_tokens", 16384)`). Grep every read of that field before flagging. A default nobody reads is dead, not an override.

### L3: Invariants and units

For every invariant the feature depends on (pairing, name match, ordering, two code paths that must agree, a count and its denominator), identify the sites that must agree and how each derives its value.

- Write the unit and population first (task, trial, record, turn; fraction or percent) before checking any arithmetic. Most count bugs are a unit mismatch.
- Sites derive from different sources or at different resolution depth → `Medium`+, `fragile-invariant`, claim = "A uses `<x>`, B uses `<y>`; they agree only for the tested case".
- Sites agree by construction → `cleared`.
- Does any test exercise the invariant? None on a load-bearing invariant → `Medium`, `missing-test`, unless L8 proved it by execution (say so in `cleared`).

### L4: Failure, robustness, and state

For new or changed error handling, retries, cleanup, concurrency, external calls, and state machines:

- Enumerate the state combinations the diff makes reachable (the state boundary). Typical misses: a continuation or pause response that carries partial output (text or citations lost when only the last response is rendered); truncation together with a tool call (the tool branch runs before the truncation check); malformed tool input that aborts the whole sample where siblings return a recoverable tool error; one success plus one failure in the same batch; a failure inside cleanup that replaces the real result; cancellation between two writes.
- Fail-fast where best effort is expected (`asyncio.gather` without `return_exceptions` on an optional step) → `High`, `robustness`.
- Catch → pass, or warn-and-continue on a value that changes the measurement → `Medium`, `silent-failure`. A log line is not a guard.
- An existence gate that passes on a partial artifact ("if dir exists and is non-empty: return"). Check whether the writer is atomic. Atomic writer = clean; direct write = `Medium`.
- A fallback that downgrades to a permissive default when input is missing (`None → True`, missing timestamp → "always in window"). Trace what the input actually is in production; if it is always missing, the guard never engages → `Medium`, `silent-failure`.
- Operational consequence: say what the handling loses (diagnostics, retry or regrade material, completed work, attribution of leaked resources), not only that an exception is caught. A handler that replaces a specific failure reason with a generic one loses the diagnosis.
- Processes and cleanup: separate the local launcher, the ssh client, the remote shell, and the served processes, and check each kill or signal in the process where it runs. `pkill -f <pattern>` also matches the shell whose command line contains that pattern, so a remote `bash -c "pkill -f A; pkill -f B"` can kill itself at the first command and never run the rest. At each subprocess or remote boundary, trace the exit code, stdout, stderr, and exception message into durable evidence before teardown.
- Cancellation and timeouts: a broad handler (`except BaseException`, a bare `except`) around an await inside a timeout or cancellation scope swallows the cancellation, so the timeout never surfaces as a timeout and the outer status is wrong.
- Recovery usefulness: does the retry budget cover the exceptions that actually occur (provider errors, not only schema errors)? Multiply inner and outer concurrency. Is a 100% gate plus a common recoverable failure a total-loss mode?
- How errors are scored, and whether an all-failed or zero-coverage run is valid, is repository policy. Read it in the contract (for wbl-eval, `references/wbl-eval.md`); never assume a scoring rule.
- Unbounded concurrency or a missing timeout on an external call → `Medium`, `robustness`.
- Secrets (the secrets boundary): a credential copied, mounted, or forwarded beyond what the task needs, or readable by the evaluated agent → `High`. Redaction that rewrites serialized text by pattern instead of replacing known secret values or parsed fields → probe it with a realistic payload; corrupted output or a leaked value → `High`.

### L5: Contract conformance and provenance

You have the repository's rules in `conventions`, quoted with their ids, and the drift in `convention_drift`. Walk the diff against them item by item.

- Flag only a violation you can pin to an exact rule and an exact line. Quote both. No style preferences, no "spirit of the doc" inferences.
- Start from the Phase 1.4 checklist: every `violation` there is a candidate here, anchored at the violating line, with the item quoted.
- The rule that binds is the one at `target_sha`. A rule that landed on the base after `merge_base` (a new result field, an error-handling rule, a documentation requirement) and that the PR has not adopted is a finding of type `integration` when merging would violate it.
- Provenance: a rule this PR, its stack, or `convention_drift` adds or changes cannot by itself clear the code that follows it. Check that the rule is authorized (a linked decision, an owner, a record in the migration log) and consistent with the rest of the contract. A documented case-specific exception can be legitimate. Raise a `policy` question only when the authority is missing or the rule contradicts another rule; a PR that generalizes a one-off exception into global policy is the common case.
- If the diff follows an older, established rule that someone might think it breaks, put that in `cleared` so a later phase does not re-raise it. Precedent is not a rule: matching the legacy implementation, a documented alias, or a setting the PR calls deliberate never clears a violation of the guideline, a T4 outcome the rule forbids, or a G5 provenance question.
- When a deliberate difference from upstream or from the contract is verified and the only missing fact is who authorized it or why, draft the house-rule G5 question for the author in this order: the verified difference with a pinned link to each upstream source it names, the question about the reason or decision, then a conditional fix (never order the change first and append the question); do not hand that lookup back to the user. An author calling a change "policy" is evidence of intent, not of authority. An acceptance the user gave for this PR is authoritative; record it instead.
- A deliberate exception written in the code (a comment that names the rule it departs from) is a provenance question even when the guideline forbids the behavior: state the verified fact, ask whether the new case should join the exception, then give the conditional fix. Order the change outright only when the exception has no stated reason.

### L6: Vendored and upstream fidelity

Fetch and probe. Do not trust the PR body.

For each vendored pin:

```
mkdir -p <scratch>/up && curl -sL https://github.com/<org>/<repo>/archive/<pin>.tar.gz | tar xz -C <scratch>/up --strip-components=1
diff -r --brief <scratch>/up <WT>/<vendored dir>
```

- Any file differs → `Medium`, `vendor-drift`, with exactly which files and how. Check every doc that asserts byte identity. Why the upstream edit was needed is the author's knowledge, so that part is a question.
- Only "Only in upstream" for assets, docs, or large archives → clean, but note anything the runtime needs that is not vendored.
- Execution policy, beyond bytes: compare the upstream entrypoint the evaluation actually runs (not a similarly named helper) for denominator, failure and retry policy, timezone, network and tool availability, and dependency state. Cite the upstream function you compared with a pinned permalink; comparing the wrong function produces confident wrong claims.

External dependencies, as cheap probes:

- HF dataset or model: `curl -s -o /dev/null -w "%{http_code}" https://huggingface.co/api/datasets/<repo>`. 200 = public; 401 = private or nonexistent, which anonymous access cannot distinguish, so say so.
- Configs and splits matching the code's constants: `https://datasets-server.huggingface.co/splits?dataset=<repo>`, then `/rows` to check column names and row shapes against the parsing code.
- Container image: registry v2 anonymous token → manifest → config blob, which also reveals the listen port, CMD, and env.
- The code's constants disagree with the live schema → `High`, `broken-reference`.
- A resource that is missing or private and is the only runtime source → report it as `external-dep` and note who can act.
- A needed artifact is gitignored and absent from a fresh checkout → verify the fallback exists and fails loudly, then report the same way.

### L7: Churn and siblings

- If `churn_suspected`: grep the net diff for keywords of anything added then removed across `commits` (model names, deleted modules, temporary flags). A leftover reference → `Nit` or `Medium` by impact, `churn-leftover`. A clean net diff goes in `cleared`.
- For every contract boundary, compare with how sibling modules implement the same contract (error type raised to the user, canonical parameter names, tags or attribution on created resources, recoverable tool errors, retry and backoff). Structural deviation not explained by the change's intent → `Medium` or `Note`, `sibling-deviation`. Recommend the sibling's remedy only after confirming it handles the same mechanism.
- "Is this normal?" is answered with repository data, not taste. Rank the thing against its siblings and quote the distribution.

### L8: Execution proof

Pure logic can be exercised without the cluster, the GPUs, or a paid API. Do that, under R9.

- Copy the changed module from `WT` into scratch, or import it from `WT` with a scratch environment. Stub only heavy imports; keep the real helper modules.
- Drive aggregation, limit, sampling, resume, parsing, and state-machine functions with synthetic inputs, including degenerate cases (empty, truncated JSON, stale leftovers, error-only, one record, zero records) and the mixed states from the risk map.
- Use the real implementation variants and representative real inputs (an actual dataset row, the real provider class with its real attribute shape), not a fake that has the shape you expect.
- Reproduce third-party library behavior in a throwaway venv with the pinned version rather than reasoning from memory.
- A function misbehaves → candidate with the reproducing input in `evidence`. Everything passes → each exercised function goes in `cleared` with its inputs; that is what licenses not commenting there.
