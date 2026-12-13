# code-factory

[![CI](https://github.com/gdw888/code-factory/actions/workflows/ci.yml/badge.svg)](https://github.com/gdw888/code-factory/actions/workflows/ci.yml)

A [Claude Code](https://claude.com/claude-code) skill that turns a feature request into code through an automated **Spec → Plan → Build → Review** pipeline.

Every stage runs in a **fresh agent** that has no memory of the previous stage. Two planners propose competing plans, a plan reviewer picks one, a reviewer checks each build against the spec, and failed builds are retried for up to **3 rounds**. Agents communicate only through files on disk.

## How it works

```
request ──► Spec agent ──► spec.md
                              │
                 ┌────────────┴────────────┐
                 │                         │
        ┌────────▼────────┐      ┌─────────▼───────┐
        │ Creative        │      │ Conservative    │   (run in parallel)
        │ Planner         │      │ Planner         │
        └────────┬────────┘      └─────────┬───────┘
                 │  plan/creative.md       │  plan/conservative.md
                 └────────────┬────────────┘
                 ┌────────────▼────────────┐
                 │  Plan Reviewer          │ ──► plan/decision.md (Winner: …)
                 └────────────┬────────────┘
                              │  winning plan
                 ┌────────────▼────────────┐
                 │  Build agent (round n)  │ ──► build/round-n.md
                 └────────────┬────────────┘
                 ┌────────────▼────────────┐
                 │ Review agent (round n)  │ ──► review/round-n.md
                 └────────────┬────────────┘
                     PASS ────┴──── FAIL
                       │            │
                     done      n < 3 → next round
                               n = 3 → stop and report
```

- **Spec agent** turns the request into numbered, testable requirements (`R1…`) and acceptance checks (`A1…`). It records assumptions instead of asking questions.
- **Creative Planner** and **Conservative Planner** read the spec and the project, then write competing implementation plans. The creative one is open to bigger changes; the conservative one stays close to the existing code. Neither writes code. They run in parallel.
- **Plan Reviewer** compares the two plans and picks exactly one winner (`Winner: creative` or `Winner: conservative`). It never merges them.
- **Build agent** writes code in the project, following the winning plan and still meeting the spec. It records the files it changed. On a retry it answers each review issue by number.
- **Review agent** is read-only. It checks the code against the spec and writes a verdict in a fixed format: `Verdict: PASS` or `Verdict: FAIL`. A FAIL must include at least one `blocker`.
- **Orchestrator** (the main Claude Code session) starts each agent, reads the planner and reviewer outputs, and reports the result. It does not write code, plans or judge the code. If a planner or the Plan Reviewer produces no usable output, the run stops before Build.

## Install

Clone into your user skills folder:

```bash
git clone https://github.com/gdw888/code-factory.git ~/.claude/skills/code-factory
```

Claude Code loads it on next start. You can then invoke it as `/code-factory`, or say "code factory" with a feature request.

## Usage

Run it from the project you want the code written into:

```
/code-factory Add a command-line todo manager in Python with add, list, complete, and delete subcommands. Store tasks in a JSON file in the user's home directory, handle a missing or corrupted file gracefully, and include pytest tests for each subcommand.
```

Each run creates a folder that keeps a full history:

```
code-factory-runs/<YYYYMMDD-HHMMSS>-<slug>/
├── request.md        # the request, verbatim
├── spec.md           # Spec agent output
├── status.md         # timestamped log of every stage, for people
├── status.json       # the same progress, for programs such as the web UI
├── plan/
│   ├── creative.md       # Creative Planner output
│   ├── conservative.md   # Conservative Planner output
│   └── decision.md       # Plan Reviewer's pick + reasoning
├── build/
│   └── round-<n>.md  # what the Build agent changed, and why
└── review/
    └── round-<n>.md  # Review agent verdict and issues
```

When the run finishes you get either a **PASS** summary (winning plan, files changed, minor issues, run folder path) or, after round 3 still fails, the unresolved blockers and paths to every round file. If a planner or the Plan Reviewer fails, you get the name of the missing output and the run folder path; Build does not start.

## Models

Each role file in `agents/` declares its default model in front matter:

| Agent | Default |
|---|---|
| Spec | `sonnet` |
| Creative Planner | `opus` |
| Conservative Planner | `haiku` |
| Plan Reviewer | `opus` |
| Build | `sonnet` |
| Review | `opus` |

These defaults apply when you run the skill from Claude Code; edit the `model:` line to change one. The web UI doesn't use them: it sends its own choice for every agent.

## Web UI

A small local page for submitting a request and watching it move through Spec → Plan → Build → Review. It wraps the skill without changing it, and needs only Python 3.8+ and the `claude` command, signed in.

Start it when you need it, and stop it with Ctrl+C:

```bash
python3 ~/.claude/skills/code-factory/ui/server.py --workspace /path/to/your/project
```

Then open http://127.0.0.1:8765. `--workspace` is the project the code is written into (default: current folder); the skill must be installed for it. Use `--port` to change the port.

- Each agent has a model picker, set to `haiku`. Every run sends a model for every agent, and a run missing one is refused. Your choice applies to that run only. The pickers are built from the files in `agents/`; a new file gets one automatically, though the agent only runs once `SKILL.md` has a stage for it.
- The run's files (request, spec, plans and the winner, build notes, reviews and `status.md`) are listed under the stage tracker as they appear. Click a file to read it as plain text, or click a stage to see only its files. Only the run started in this server session is shown.
- One run at a time. The **Stop** button ends the active run; files already written to the project are left as they are. Stopping the server also stops the active run.
- Progress comes from the run's `status.json`; if it is missing or unreadable (older runs, for example), from `status.md`. When the run ends you see the result, rounds, reviews, retries and duration.
- The UI never commits or pushes. Everything else about the run folder is the same as above.

**Permissions.** There is no one to answer prompts, so Claude Code runs with file edits auto-accepted and only `python`, `python3`, `pytest`, `mkdir`, `ls` and `date` pre-approved as shell commands. `git commit`, `git push`, `gh` and edits to the skill folder are blocked. A project that needs other commands (such as `npm test`) may fail; add them to `ALLOWED_TOOLS` in `ui/runner.py`. This is not a sandbox: Python code can do anything your user account can. Your own Claude Code settings still apply on top.

Tests: `python3 -m pytest ui/tests` (also run on every push and pull request by `.github/workflows/ci.yml`, together with `ruff check ui`)

## Files

```
code-factory/
├── SKILL.md              # orchestrator instructions: pipeline, plan selection, retry loop, reporting
├── ui/                   # local web UI (server.py, runner.py, runfiles.py, agents.py, status.py, index.html, tests/)
└── agents/
    ├── spec.md           # Spec agent role
    ├── plan-creative.md  # Creative Planner role
    ├── plan-conservative.md  # Conservative Planner role
    ├── plan-review.md    # Plan Reviewer role
    ├── build.md          # Build agent role
    └── review.md         # Review agent role
```

`SKILL.md` refers to the role files through `<SKILL_DIR>`, the skill's base directory that Claude Code reports when it loads the skill. So the skill works in any location without editing paths.

## Notes

- The skill only defines the process. The code it produces depends on the project it runs in, and the Build agent follows that project's language and test setup.
- Review quality depends on the spec. If the spec contradicts itself, the review will fail every round. Check the `spec.md` in a failed run first.
- Plan selection is one plan, verbatim: the Plan Reviewer never blends the two. If both plans look wrong, check `plan/decision.md` and the two plan files in the run folder.
- Run folders are written into the project you run the skill from. Add `code-factory-runs/` to that project's `.gitignore` if you don't want them committed.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
