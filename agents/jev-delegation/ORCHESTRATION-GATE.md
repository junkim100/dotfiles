# Orca delegation gate

Canonical source for the jev-delegation gate. The compact operative trigger lives in `agents/AGENTS.md`, linked into `~/.claude/rules/agents.md` for Claude Code, Codex homes as `AGENTS.md`, and `~/.gemini/AGENTS.md` for agy. Edit this protocol first, then update the shared trigger if its boundary changes.

## Applicability

This gate applies only inside an Orca Run, in one of two roles.

- **Dispatched worker**: your opening preamble names a coordinator terminal handle and a dispatch capability. You are at depth 1 or deeper.
- **Root coordinator**: you are driving an Orca Run and no coordinator handle was given to you. You are at depth 0.

Any other session ignores this gate entirely. Native read-only subagents inside your own workspace (for searches and reads) do not need this gate; it governs Orca worker terminals (`worker-start` and worker escalations).

On macOS inside Orca, `orca` is on `PATH`; on Linux, resolve `ORCA="${ORCA_CLI_COMMAND:-$(command -v orca-ide || command -v orca)}"` so you never invoke GNOME's `/usr/bin/orca` screen reader.

## When to run it

Run the gate the moment you catch yourself thinking that a separate Orca worker would help, and before you create or request one.

Do not run it for work you would finish in a handful of tool calls. The gate is for candidates substantial enough to deserve their own terminal, and each call costs an API round trip.

Run it at most twice for the same candidate: once as conceived, and once more only if the first verdict was FLAT on `coupling_risk` and you have genuinely narrowed the child's scope in response.

## The call

Pass all four flags every time. Task names alone are not enough for a useful verdict.

`--context` is the field that most changes the outcome, because it carries the orchestration facts that cannot be inferred from a task name. Include whichever of these apply: which files or subsystems the parent is actively modifying, whether the child would be read-only, what the child depends on, which other workers are currently live and what scope they already own, whether any live worker would block waiting on this child's output, and whether the parent retains sole authority to run or land what the child produces.

```sh
jev-delegation \
  --parent-task "<what you are working on now>" \
  --proposed-task "<the specific candidate task>" \
  --reason "<why a separate worker looks useful>" \
  --context "<file overlap, dependencies, live workers, shared state, execution authority>"
```

`jev-delegation` prints the full pretty-printed JSON verdict to stdout and appends one compact timestamped line directly to `~/.local/share/jev-delegation/decisions.jsonl` (so no shell pipe or `jq` wrapper is needed, and its exit status stays intact).

## Reading the verdict

Branch on `decision` and nothing else.

Never branch on `topology`. That field is the model's raw pick, and it disagrees with `decision` exactly on the borderline cases this gate exists to catch. When the two disagree, `policy_override` is true. In testing, a task where root held sole execution authority scored 0.97 on delegate probability and was still correctly refused on coupling.

- **`decision: DELEGATE`**. See the depth rule below.
- **`decision: FLAT`**. Do the work yourself in this terminal, and do not request a worker. Read `failed_gates` to understand why. A `coupling_risk` failure is the one worth reacting to: narrowing the child to something read-only or non-overlapping may legitimately flip it.
- **`decision: UNAVAILABLE`**. The gate could not run: no SDK, no API key, or the service was unreachable or timed out. This is not a verdict, and it must not collapse into FLAT, because forcing every dispatch flat during an outage would disable orchestration more thoroughly than having no gate at all. Decide for yourself, using the same criteria the gate uses, and record in your request that the gate was unavailable so the call can be reviewed later.
- **Anything else**. A non-zero exit, unparseable output, or a body carrying `failed_closed: true` means stay flat and do the work yourself. Those indicate a real fault or an answer that cannot be trusted, which is different from an outage.

## Depth rule

**Never hardcode a depth.** You cannot determine your own depth from inside a worker; you can only tell that you are one, from your preamble. Orca knows, and it tells you when it matters.

On DELEGATE, attempt `"$ORCA" orchestration worker-start`. If Orca permits it, the dispatch proceeds. If Orca refuses, it returns the code `nested_worker_depth_exceeded` with a message naming both your depth and the current cap, and you then request the worker from your coordinator instead.

That makes this rule correct at any "Nested worker depth" setting, with nothing to edit when you change it. A refused attempt costs one cheap CLI call, and only on the rare dispatch path.

Orca's own next-steps text on that refusal tells you to complete the task in this terminal. Ignore that line. Escalating to your coordinator preserves the chance of parallel work; absorbing the task yourself forecloses it.

The root coordinator sits at depth 0 and is never refused, so it starts workers directly on a DELEGATE verdict.

## Requesting a worker after a depth refusal

When Orca refuses the dispatch, send the request with the escalation form from your own preamble, substituting your real handles. Escalation is deliberate rather than `ask`: it does not block, so you keep making progress on your own task while the coordinator decides. If the coordinator never answers, you simply finish the work yourself, which is the safe outcome.

```sh
"$ORCA" orchestration send --from <your-terminal> --dispatch-capability <your-dcap> \
  --type escalation \
  --subject "Worker request: <short candidate name>" \
  --body "Requesting one additional worker. CANDIDATE: <proposed task>. SCOPE: <files and directories the child would own>. WHY SAFE: <independence and non-overlap argument>. JEV: decision=DELEGATE independent=<x> value=<x> coupling=<x> delegate_p=<x> failed_gates=none. I am continuing my own task meanwhile and will not start this child myself." \
  --task-id <your-task-id> --dispatch-id <your-dispatch-id>
```

Always include the four Jev probabilities in the body. The coordinator uses them to decide without re-running the gate, and they are what makes the decision auditable afterwards.

Use `"$ORCA" orchestration ask` instead of escalation only when you genuinely cannot make any further progress without the answer.

## Coordinator side

Run the same gate before each `worker-start` you are about to issue, using the same four flags.

### Supervising is the job, not a background task

**Once you have dispatched anything, tending the mailbox is your only job until every worker settles.** Do not start substantial work of your own while supervising.

The hybrid is the failure mode, and it is not a hypothetical: dispatch, get absorbed in your own task, poll file state to feel informed, and a worker sits blocked on an answer you never send. It then either stalls or invents a workaround you would never have approved. A worker waiting on you is the most expensive state in the system, a whole terminal burning wall clock to do nothing, so answer in minutes rather than hours.

If the work is too interesting to hand over, that is a signal you should not have delegated it. Either delegate and coordinate, or do it yourself.

### The loop

```sh
# Block until something arrives (540000 ms stays under Claude Code's 600 s Bash timeout). Keepalive lines go to stderr every 15s, so silence on stdout means waiting rather than hung.
"$ORCA" orchestration check --terminal <your-handle> --wait --timeout-ms 540000 --json

# Process EVERY message in the batch before you move on:
#   question    -> reply to it, now
#   escalation  -> decide, and tell the worker the decision
#   worker_done -> validate against the Dispatch you expected to settle
#   heartbeat   -> nothing to do, but it tells you the worker is alive
# Decide each settled terminal's next owner before acknowledging.

# Acknowledge the batch you just handled as part of the next wait.
"$ORCA" orchestration check --terminal <your-handle> --ack <delivery_id> --wait --timeout-ms 540000 --json
```

**Messages are durable; they wait for you.** `check` is non-destructive until you pass `--ack`, so an unacknowledged batch replays and nothing is lost by reading it. The danger is not consuming messages, it is never looking.

<!-- UPSTREAM stablyai/orca. Recheck when Orca's mailbox reporting changes; delete this paragraph if `inbox` becomes trustworthy. -->
**Read with `--all`, not with `inbox`.** On a live Run where two workers had sent four questions and escalations, `orca orchestration inbox --terminal <handle>` reported zero messages while `check --terminal <handle> --all` returned all thirty-one. Believing `inbox` cost that run three hours of a blocked worker. Treat `check --all` as the source of truth for what is waiting, `--peek` for unread only, and `--wait` to block for the next arrival.

Polling the filesystem instead of the mailbox is the deeper version of the same mistake: it tells you what a worker produced and nothing about what it is stuck on.

### Answering well

When an escalation arrives carrying a Jev result, trust the attached numbers rather than re-running the gate, unless the worker's stated scope conflicts with a scope you have already assigned to a live worker.

Deny the request when the proposed scope overlaps a live worker's files, when you are actively modifying the same subsystem, or when you would need to re-inspect the output before it counts as done. Those three patterns are what produced the rework rounds the thresholds were tuned on.

When a worker reports that something you own is blocking it, fix your thing. A worker that cannot edit the file that is stopping it, and cannot reach you, will route around the obstacle instead, and the workaround lands in the deliverable.

## Upstream-dependent claims

Anything here that is true only because an upstream tool is currently broken carries an `UPSTREAM` marker naming the project, so the whole set is one grep away:

```sh
rg -n "UPSTREAM" agents/
```

Recheck those when the named project ships a release. Everything without a marker is a standing rule that survives upstream fixes, which is most of this file: the gate decides whether to delegate, and the depth rule reads Orca's refusal rather than assuming a number, so neither goes stale when the orchestration plumbing changes.
