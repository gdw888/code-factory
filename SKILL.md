---
name: code-factory
description: Run a feature request through an automated Spec → Build → Review pipeline, where a fresh reviewer checks each build and failed builds retry for up to 3 rounds. Use when the user says "code factory", "run this through the factory", or gives a feature request and asks for it to be built and independently reviewed automatically.
---

# Code Factory — orchestrator

You (the main session) are the **orchestrator**. You receive a feature request, start each stage's agent in turn, track status, and report the result. You do **not** write the spec, write code, or judge the code yourself: every stage is done by a fresh agent.

Role files (each agent reads its own). `<SKILL_DIR>` is the "Base directory for this skill" path shown when this skill is loaded; substitute it everywhere below.
- `<SKILL_DIR>/agents/spec.md`
- `<SKILL_DIR>/agents/build.md`
- `<SKILL_DIR>/agents/review.md`

## Rules
- **Every agent is fresh.** Start each Spec, Build and Review agent with a new `Agent` call (`subagent_type: general-purpose`). Never continue one with SendMessage. Round 2 and 3 builders are new agents too.
- **Files are the handoff.** Agents communicate only through files in the run folder and the project tree. Pass paths, never summaries. On retry, pass the full review file path; don't paraphrase it.
- **Max 3 rounds** of Build + Review. Never start a round 4.
- Run agents in the foreground (one at a time); each stage depends on the previous one.

## 1. Set up the run
- `<workspace>` = the current working directory (the project the code goes into).
- `<run-id>` = `YYYYMMDD-HHMMSS-<slug>`, where slug is 2–4 kebab-case words from the request.
- Create `<workspace>/code-factory-runs/<run-id>/` with `build/` and `review/` subfolders.
- Write `<run>/request.md` containing the feature request verbatim.
- Write `<run>/status.md`:

```markdown
# Code Factory run <run-id>
Request: <one-line summary>
Started: <ISO timestamp>

| Time | Stage | Round | Result |
|------|-------|-------|--------|
```

Append a row after every stage finishes. Mirror progress in your task list (Spec, Build/Review round 1, …).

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

## 3. Build → Review loop (n = 1, 2, 3)

### Build agent, round n
```
You are the Build agent in a Code Factory run, round <n> of at most 3.
Read <SKILL_DIR>/agents/build.md and follow it exactly.

Inputs:
- Spec: <run>/spec.md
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
- `Verdict: PASS` → record it and go to **4. Report (success)**.
- `Verdict: FAIL` → record it. If n < 3, start round n+1. If n = 3, go to **4. Report (stopped)**.
- Missing or unreadable verdict line → treat as FAIL, note "malformed review" in `status.md`, and continue as for FAIL. Do not re-run the reviewer.

## 4. Report to the user
Append a final line to `status.md` (`Finished: <timestamp> — PASS|FAIL after <n> rounds`), then tell the user:

**Success:** verdict PASS, round count, files changed (from the last `build/round-<n>.md`), any `minor` issues the reviewer listed, and the run folder path.

**Stopped after round 3:** final verdict FAIL, the full list of unresolved `blocker` issues from `review/round-3.md` (copied as written), and the paths to every round file:
- `<run>/spec.md`
- `<run>/build/round-1.md` … `round-3.md`
- `<run>/review/round-1.md` … `round-3.md`

Do not attempt further fixes yourself after round 3.
