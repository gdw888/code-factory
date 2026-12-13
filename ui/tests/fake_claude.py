#!/usr/bin/env python3
"""Stands in for `claude -p`: writes a run folder the way the skill does.

FAKE_MODE: pass (default), retry, fail, bad-plan, crash, hang, legacy (no status.json).
FAKE_DELAY: seconds to wait between stages.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

mode = os.environ.get("FAKE_MODE", "pass")
delay = float(os.environ.get("FAKE_DELAY", "0"))
request = sys.stdin.read().replace("/code-factory ", "", 1)


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


run = os.path.join("code-factory-runs", "%s-fake-run" % datetime.now().strftime("%Y%m%d-%H%M%S%f"))
os.makedirs(run)
with open(os.path.join(run, "request.md"), "w") as handle:
    handle.write(request + "\n")


def log(line):
    with open(os.path.join(run, "status.md"), "a") as handle:
        handle.write(line + "\n")


state = {
    "run_id": os.path.basename(run),
    "request": request.strip(),
    "started": now(),
    "finished": None,
    "stage": "spec",
    "round": None,
    "stages": [],
    "winner": None,
    "outcome": None,
    "failure_reason": None,
}


def save():
    if mode == "legacy":
        return
    with open(os.path.join(run, "status.json"), "w") as handle:
        json.dump(state, handle)


def begin(stage, round_no=None):
    state.update(stage=stage, round=round_no)
    state["stages"].append({"stage": stage, "round": round_no, "status": "running", "time": now()})
    save()


def end(status="passed"):
    state["stages"][-1].update(status=status, time=now())
    save()


def finish(outcome, reason=None):
    state.update(finished=now(), outcome=outcome, failure_reason=reason)
    save()


def write(path, text):
    os.makedirs(os.path.dirname(os.path.join(run, path)), exist_ok=True)
    with open(os.path.join(run, path), "w") as handle:
        handle.write(text + "\n")


def row(stage, round_no, result):
    time.sleep(delay)
    log("| 00:00 | %s | %s | %s |" % (stage, round_no, result))


log("# Code Factory run fake\nStarted: %s\n" % now())
log("| Time | Stage | Round | Result |\n|------|-------|-------|--------|")
begin("spec")
if mode == "hang":
    time.sleep(60)
write("spec.md", "# Spec\nR1: " + request.strip())
row("Spec", "–", "spec.md written")
end()
begin("plan")
if mode == "crash":
    print("Error: API request failed: 529 overloaded", file=sys.stderr)
    sys.exit(1)
write("plan/creative.md", "# Creative plan")
write("plan/conservative.md", "# Conservative plan")
row("Creative Planner", "–", "plan/creative.md written")
row("Conservative Planner", "–", "plan/conservative.md written")
if mode == "bad-plan":
    row("Plan review", "–", 'FAIL ("malformed plan decision")')
    end("failed")
    finish("FAIL", "malformed plan decision")
    sys.exit(0)
write("plan/decision.md", "Winner: conservative\n\nIt stays close to the existing code.")
row("Plan review", "–", "Plan review: winner = conservative")
state["winner"] = "conservative"
end()

verdicts = {"retry": ["FAIL", "PASS"], "fail": ["FAIL"] * 3}.get(mode, ["PASS"])
for number, verdict in enumerate(verdicts, 1):
    begin("build", number)
    write("build/round-%d.md" % number, "# Build notes, round %d" % number)
    row("Build", number, "build/round-%d.md written" % number)
    end()
    begin("review", number)
    write("review/round-%d.md" % number, "Verdict: " + verdict)
    row("Review", number, verdict)
    end("passed" if verdict == "PASS" else "failed")
count = len(verdicts)
log("Finished: %s — %s after %d round%s" % (now(), verdicts[-1], count, "" if count == 1 else "s"))
finish(verdicts[-1])
