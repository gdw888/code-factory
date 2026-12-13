---
name: code-factory
description: Run a feature request through an automated Spec → Plan → Build → Review pipeline, where two planners propose competing plans, a fresh reviewer picks one, a fresh builder implements it, and a fresh reviewer checks each build, with failed builds retrying for up to 3 rounds. Use when the user says "code factory", "run this through the factory", or gives a feature request and asks for it to be built and independently reviewed automatically.
---

# Code Factory — orchestrator

You (the main session) are the **orchestrator**. You receive a feature request, start each stage's agent in turn, track status, and report the result. You do **not** write the spec, write a plan, write code, or judge the code yourself: every stage is done by a fresh agent.

Role files (each agent reads its own). `<SKILL_DIR>` is the "Base directory for this skill" path shown when this skill is loaded; substitute it everywhere below.
- `<SKILL_DIR>/agents/spec.md`
- `<SKILL_DIR>/agents/plan-creative.md`
- `<SKILL_DIR>/agents/plan-conservative.md`
- `<SKILL_DIR>/agents/plan-review.md`
- `<SKILL_DIR>/agents/build.md`
- `<SKILL_DIR>/agents/review.md`

## Models
Before starting any agent, work out the model for each one. The agent's id is its role file name without `.md` (for example `plan-creative`). Use the first of these that applies:
1. An override for that id on a `Code Factory model overrides:` line in your system prompt, such as `Code Factory model overrides: build=opus, spec=haiku`.
2. The `model:` value in the front matter at the top of its role file.
3. Neither: leave `model` unset.

Pass the result as the `model` parameter of every `Agent` call for that role, including retry rounds.

## Rules
- **Every agent is fresh.** Start each Spec, Planner, Plan Reviewer, Build and Review agent with a new `Agent` call (`subagent_type: general-purpose`). Never continue one with SendMessage. Round 2 and 3 builders are new agents too.
- **Files are the handoff.** Agents communicate only through files in the run folder and the project tree. Pass paths, never summaries. On retry, pass the full review file path; don't paraphrase it.
- **Max 3 rounds** of Build + Review. Never start a round 4.
- Run agents in the foreground. Stages run one after another, with one exception: the two planners start together (see the Plan stage).

## 1. Set up the run
- `<workspace>` = the current working directory (the project the code goes into).
- `<run-id>` = `YYYYMMDD-HHMMSS-<slug>`, where slug is 2–4 kebab-case words from the request.
- Create `<workspace>/code-factory-runs/<run-id>/` with `plan/`, `build/` and `review/` subfolders.
- Write `<run>/request.md` containing the feature request verbatim.
- Write `<run>/status.md`:

```markdown
# Code Factory run <run-id>
Request: <one-line summary>
Started: <ISO timestamp>
Models: <id>=<model>, ... (`inherit` where unset)

| Time | Stage | Round | Result |
|------|-------|-------|--------|
```

- Write `<run>/status.json`, as described under **status.json** below.

Append a row after every stage finishes. Mirror progress in your task list (Spec, Plan, Build/Review round 1, …).

### status.json
`status.md` is the log for people. `<run>/status.json` is the same progress for programs (the web UI reads it), so keep both up to date. Rewrite the whole file with the `Write` tool each time; it must always be valid JSON with exactly these keys:

```json
{
  "run_id": "<run-id>",
  "request": "<one-line summary>",
  "started": "<ISO timestamp>",
  "finished": null,
  "stage": "spec",
  "round": null,
  "stages": [
    {"stage": "spec", "round": null, "status": "running", "time": "<ISO timestamp>"}
  ],
  "winner": null,
  "outcome": null,
  "failure_reason": null
}
```

- `stage` is `spec`, `plan`, `build` or `review`: the stage running now, or the last one that ran. `round` is `1`, `2` or `3` for `build` and `review`, and `null` for `spec` and `plan`.
- `stages` has one entry per stage per round. The two planners and the Plan Reviewer together are the single `plan` entry. `status` is `running`, `passed` or `failed`; `time` is when that status was set.
- `winner` is `null`, `"creative"` or `"conservative"`.
- `outcome` is `null` until the run ends, then `"PASS"` or `"FAIL"`.
- `failure_reason` is a short sentence, without file paths, set only when Spec or Plan fails. Otherwise `null`.

Update it at these moments:
1. **Run set up:** the content above.
2. **Before starting a stage's agents:** set `stage` and `round`, and add its entry as `running` (the `spec` entry is already there).
3. **After a stage finishes:** set its entry to `passed` or `failed`. A Review entry is `passed` only for `Verdict: PASS`. A Build that produced no notes is `failed`. After the Plan Reviewer picks, also set `winner`.
4. **When the run ends**, including a stop in Spec or Plan: set `finished` and `outcome` (and `failure_reason` for a Spec or Plan failure).

## 2. Spec stage
Agent prompt:

```
You are the Spec agent in a Code Factory run.
Read <SKILL_DIR>/agents/spec.md and follow it exactly.

Inputs:
- Feature request: <run>/request.md
- Project root (workspace): <workspace>
- Write the spec to: <run>/spec.md
```

Afterwards check `<run>/spec.md` exists and is non-empty. If not, stop and report the failure to the user.

## 3. Plan stage
Two planners run **in parallel**: send both `Agent` calls in the same message, and wait for both to finish.

### Creative Planner
```
You are the Creative Planner in a Code Factory run.
Read <SKILL_DIR>/agents/plan-creative.md and follow it exactly.

Inputs:
- Spec: <run>/spec.md
- Project root (inspect only, do not modify): <workspace>
- Write your plan to: <run>/plan/creative.md
```

### Conservative Planner
```
You are the Conservative Planner in a Code Factory run.
Read <SKILL_DIR>/agents/plan-conservative.md and follow it exactly.

Inputs:
- Spec: <run>/spec.md
- Project root (inspect only, do not modify): <workspace>
- Write your plan to: <run>/plan/conservative.md
```

Afterwards check that **both** `<run>/plan/creative.md` and `<run>/plan/conservative.md` exist and are non-empty. Record each planner's result in `status.md`. If either is missing or empty, stop, report the failure to the user (name the missing file), and **do not start Build**. Do not pick a plan for the failed planner.

### Plan Reviewer
Start only after both planners have produced their files.

```
You are the Plan Reviewer in a Code Factory run.
You have no memory of the planners; judge only what is on disk.
Read <SKILL_DIR>/agents/plan-review.md and follow it exactly.

Inputs:
- Spec: <run>/spec.md
- Creative plan: <run>/plan/creative.md
- Conservative plan: <run>/plan/conservative.md
- Project root (inspect only, do not modify): <workspace>
- Write your decision to: <run>/plan/decision.md
```

### Read the selection
Read `<run>/plan/decision.md` yourself and find its `Winner:` line. It must match exactly one of:
- `Winner: creative`
- `Winner: conservative`

If the file is missing, or has no `Winner:` line, two `Winner:` lines, or any value other than `creative` or `conservative` → record the row as FAIL ("malformed plan decision"), stop, and report the failure to the user. Do not re-run the reviewer, do not guess a winner, and do not start Build.

If it is valid, record `Plan review: winner = <creative|conservative>` in `status.md` and set:
- **`<winning-plan>`** = `<run>/plan/creative.md` or `<run>/plan/conservative.md`, matching the winner.

Pass `<winning-plan>` to every Build agent below. Do not read or summarize the plans for the Build agent; pass the path.

## 4. Build → Review loop (n = 1, 2, 3)

### Build agent, round n
```
You are the Build agent in a Code Factory run, round <n> of at most 3.
Read <SKILL_DIR>/agents/build.md and follow it exactly.

Inputs:
- Spec: <run>/spec.md
- Winning plan (follow it; the spec still governs what must be met): <winning-plan>
- Project root (write code here): <workspace>
- Write your build notes to: <run>/build/round-<n>.md
[n > 1 only:]
- Previous build notes (lists the code from last round): <run>/build/round-<n-1>.md
- Review you must respond to: <run>/review/round-<n-1>.md
  Fix every blocker issue; minor issues best effort. Answer each issue by number in your build notes.
```

Check `<run>/build/round-<n>.md` exists. If not, record the round as FAIL ("build produced no notes") and continue to the next round.

### Review agent, round n
```
You are the Review agent in a Code Factory run, round <n>.
You have no memory of the build; judge only what is on disk.
Read <SKILL_DIR>/agents/review.md and follow it exactly.

Inputs:
- Spec: <run>/spec.md
- Build notes (list of changed files): <run>/build/round-<n>.md
- Project root: <workspace>
- Write your review to: <run>/review/round-<n>.md
```

### Read the verdict
Read `<run>/review/round-<n>.md` yourself and find the `Verdict:` line.
- `Verdict: PASS` → record it and go to **5. Report (success)**.
- `Verdict: FAIL` → record it. If n < 3, start round n+1. If n = 3, go to **5. Report (stopped)**.
- Missing or unreadable verdict line → treat as FAIL, note "malformed review" in `status.md`, and continue as for FAIL. Do not re-run the reviewer.

## 5. Report to the user
Append a final line to `status.md` (`Finished: <timestamp> — PASS|FAIL after <n> rounds`), set `finished` and `outcome` in `status.json`, then tell the user:

**Success:** verdict PASS, the winning plan (creative or conservative) and its path, round count, files changed (from the last `build/round-<n>.md`), any `minor` issues the reviewer listed, and the run folder path.

**Stopped after a Plan-stage failure:** which planner or the Plan Reviewer failed, and the run folder path. Build did not start.

**Stopped after round 3:** final verdict FAIL, the full list of unresolved `blocker` issues from `review/round-3.md` (copied as written), and the paths to every round file:
- `<run>/spec.md`
- `<run>/plan/creative.md`, `<run>/plan/conservative.md`, `<run>/plan/decision.md`
- `<run>/build/round-1.md` … `round-3.md`
- `<run>/review/round-1.md` … `round-3.md`

Do not attempt further fixes yourself after round 3.
