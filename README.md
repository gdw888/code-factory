# code-factory

A [Claude Code](https://claude.com/claude-code) skill that turns a feature request into code through an automated **Spec → Build → Review** pipeline.

Every stage runs in a **fresh agent** that has no memory of the previous stage. A reviewer checks each build against the spec, and failed builds are retried for up to **3 rounds**. Agents communicate only through files on disk.

## How it works

```
request ──► Spec agent ──► spec.md
                              │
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
- **Build agent** writes code in the project and records the files it changed. On a retry it answers each review issue by number.
- **Review agent** is read-only. It checks the code against the spec and writes a verdict in a fixed format: `Verdict: PASS` or `Verdict: FAIL`. A FAIL must include at least one `blocker`.
- **Orchestrator** (the main Claude Code session) starts each agent, reads the verdict, and reports the result. It does not write code or judge it.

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
├── status.md         # timestamped log of every stage
├── build/
│   └── round-<n>.md  # what the Build agent changed, and why
└── review/
    └── round-<n>.md  # Review agent verdict and issues
```

When the run finishes you get either a **PASS** summary (files changed, minor issues, run folder path) or, after round 3 still fails, the unresolved blockers and paths to every round file.

## Files

```
code-factory/
├── SKILL.md          # orchestrator instructions: pipeline, retry loop, reporting
└── agents/
    ├── spec.md       # Spec agent role
    ├── build.md      # Build agent role
    └── review.md     # Review agent role
```

`SKILL.md` refers to the role files through `<SKILL_DIR>`, the skill's base directory that Claude Code reports when it loads the skill. So the skill works in any location without editing paths.

## Notes

- The skill only defines the process. The code it produces depends on the project it runs in, and the Build agent follows that project's language and test setup.
- Review quality depends on the spec. If the spec contradicts itself, the review will fail every round. Check the `spec.md` in a failed run first.
- Run folders are written into the project you run the skill from. Add `code-factory-runs/` to that project's `.gitignore` if you don't want them committed.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
