"""Turn a run's status.md into the stage and summary the UI shows.

status.md is written by the orchestrator in prose-like Markdown, so matching is
deliberately forgiving. A table row is appended only after a stage finishes,
which means the stage in progress is the one *after* the last row.
"""
import re
from datetime import datetime
from typing import NamedTuple, Optional

MAX_ROUNDS = 3
ROUND_STAGES = ("build", "review")

_WINNER = re.compile(r"winner\s*[=:]\s*\**\s*(creative|conservative)", re.I)
_FINISHED = re.compile(r"^\s*\|?\s*Finished:\s*(\S+)(.*)$", re.M)
_STARTED = re.compile(r"^Started:\s*(\S+)", re.M)
_FAIL = re.compile(r"\bFAIL(?:ED)?\b")
_PASS = re.compile(r"\bPASS(?:ED)?\b")


class Row(NamedTuple):
    stage: str
    round: Optional[int]  # set only for Build and Review
    result: str


def parse(text):
    """Return a dict with keys stage, round, outcome, reason and summary.

    outcome is None while the run is in progress, otherwise "PASS" or "FAIL".
    reason is set only for a failure in Spec or Plan. summary is set only once
    the run has an outcome and reached Build.
    """
    finished = _FINISHED.search(text)
    # Anything after the Finished line (such as manual notes) is not part of the run.
    body = text[: finished.start()] if finished else text
    rows = _parse_rows(body)
    round_rows = [row for row in rows if row.stage in ROUND_STAGES]

    # A failure before Build ends the run, with or without a Finished line.
    if not round_rows:
        for row in rows:
            if _FAIL.search(row.result):
                return _report(row.stage, outcome="FAIL", reason=_failure_reason(row.result))

    stage, round_no = _current_stage(rows, has_winner=bool(_WINNER.search(body)))
    if not finished:
        return _report(stage, round_no)

    finished_at, verdict = finished.groups()
    passed = _PASS.search(verdict) and not _FAIL.search(verdict)
    outcome = "PASS" if passed else "FAIL"
    if not round_rows:
        return _report(stage, round_no, outcome)

    last = round_rows[-1]
    summary = _summarize(round_rows, _duration(body, finished_at))
    return _report(last.stage, last.round, outcome, summary=summary)


def _report(stage, round_no=None, outcome=None, reason=None, summary=None):
    return {"stage": stage, "round": round_no, "outcome": outcome, "reason": reason, "summary": summary}


def _parse_rows(text):
    """Return a Row for each recognised table row."""
    rows = []
    columns = None
    round_no = 1  # a row without a round number belongs to the last one seen
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        names = [cell.lower() for cell in cells]
        if "stage" in names and "result" in names:
            columns = {name: index for index, name in enumerate(names)}
            continue
        if columns is None or len(cells) <= max(columns["stage"], columns["result"]):
            continue

        stage_cell = cells[columns["stage"]]
        stage = _stage_name(stage_cell)
        if stage is None:
            continue
        result = cells[columns["result"]]
        if stage not in ROUND_STAGES:
            rows.append(Row(stage, None, result))
            continue

        round_cell = cells[columns["round"]] if "round" in columns else ""
        number = re.search(r"(\d+)", round_cell) or re.search(r"round\s*(\d+)", stage_cell, re.I)
        if number:
            round_no = int(number.group(1))
        rows.append(Row(stage, round_no, result))
    return rows


def _stage_name(cell):
    name = cell.lower().strip("* ")
    if name.startswith("spec"):
        return "spec"
    # Checked before "review" so that "Plan review" counts as Plan.
    if any(word in name for word in ("plan", "creative", "conservative")):
        return "plan"
    for stage in ROUND_STAGES:
        if name.startswith(stage):
            return stage
    return None


def _current_stage(rows, has_winner):
    """Return (stage, round) for the work that follows the last row."""
    if not rows:
        return "spec", None
    last = rows[-1]
    if last.stage not in ROUND_STAGES:
        return ("build", 1) if has_winner else ("plan", None)
    # A failed review starts the next round. So does a failed build: it produced
    # no notes, so its review is skipped.
    if _FAIL.search(last.result) and last.round < MAX_ROUNDS:
        return "build", last.round + 1
    return "review", last.round


def _summarize(round_rows, duration_seconds):
    rounds = max(row.round for row in round_rows)
    return {
        "rounds": rounds,
        "reviews": sum(row.stage == "review" for row in round_rows),
        "retries": rounds - 1,
        "duration_seconds": duration_seconds,
    }


def _failure_reason(result):
    reason = _FAIL.sub("", result, count=1).strip(" -—–:()\"'`")
    # The UI never shows paths, so keep only the file name.
    reason = re.sub(r"\S*/(\S+)", r"\1", reason)
    return reason or None


def _duration(text, finished_at):
    """Return whole seconds from the Started line to finished_at, if both are usable."""
    started = _STARTED.search(text)
    if not started:
        return None
    try:
        elapsed = _timestamp(finished_at) - _timestamp(started.group(1))
    except (ValueError, TypeError):
        return None
    seconds = int(elapsed.total_seconds())
    return seconds if seconds >= 0 else None


def _timestamp(value):
    return datetime.fromisoformat(value.rstrip(",;.").replace("Z", "+00:00"))
