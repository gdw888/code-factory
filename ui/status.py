"""Turn a run's status.md into the stage and summary the UI shows.

status.md is written by the orchestrator in prose-like Markdown, so matching is
deliberately forgiving. A table row is appended only after a stage finishes,
which means the stage in progress is the one *after* the last row.
"""
import re
from datetime import datetime

MAX_ROUNDS = 3

_WINNER = re.compile(r"winner\s*[=:]\s*\**\s*(creative|conservative)", re.I)
_FINISHED = re.compile(r"^\s*\|?\s*Finished:\s*(\S+)(.*)$", re.M)
_STARTED = re.compile(r"^Started:\s*(\S+)", re.M)
_FAIL = re.compile(r"\bFAIL(?:ED)?\b")
_PASS = re.compile(r"\bPASS(?:ED)?\b")


def parse(text):
    """Return a dict with keys stage, round, outcome, reason and summary.

    outcome is None while the run is in progress, otherwise "PASS" or "FAIL".
    reason is set only for a failure in Spec or Plan. summary is set only once
    the run has an outcome and reached Build.
    """
    finished = _FINISHED.search(text)
    # Anything after the Finished line (such as manual notes) is not part of the run.
    body = text[: finished.start()] if finished else text
    rows = _rows(body)
    stage, round_no = _current_stage(rows, bool(_WINNER.search(body)))
    result = {"stage": stage, "round": round_no, "outcome": None, "reason": None, "summary": None}

    reached_build = any(kind in ("build", "review") for kind, _, _ in rows)
    if not reached_build:
        for kind, _, cell in rows:
            if _FAIL.search(cell):
                result.update(stage=kind, round=None, outcome="FAIL", reason=_reason(cell))
                return result

    if not finished:
        return result

    tail = finished.group(2)
    result["outcome"] = "PASS" if _PASS.search(tail) and not _FAIL.search(tail) else "FAIL"
    if not reached_build:
        return result

    last_kind, last_round, _ = [r for r in rows if r[0] in ("build", "review")][-1]
    rounds = max(r for kind, r, _ in rows if kind in ("build", "review"))
    result.update(stage=last_kind, round=last_round)
    result["summary"] = {
        "rounds": rounds,
        "reviews": sum(1 for kind, _, _ in rows if kind == "review"),
        "retries": rounds - 1,
        "duration_seconds": _duration(body, finished.group(1)),
    }
    return result


def _rows(text):
    """Return (kind, round, result_cell) for each recognised table row."""
    rows = []
    columns = None
    last_round = 1
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        lowered = [c.lower() for c in cells]
        if "stage" in lowered and "result" in lowered:
            columns = {name: i for i, name in enumerate(lowered)}
            continue
        if columns is None or len(cells) <= max(columns["stage"], columns["result"]):
            continue
        kind = _kind(cells[columns["stage"]])
        if kind is None:
            continue
        round_cell = cells[columns["round"]] if "round" in columns else ""
        number = re.search(r"\d+", round_cell) or re.search(r"round\s*(\d+)", cells[columns["stage"]], re.I)
        if kind in ("build", "review"):
            if number:
                last_round = int(number.group(number.lastindex or 0))
            rows.append((kind, last_round, cells[columns["result"]]))
        else:
            rows.append((kind, None, cells[columns["result"]]))
    return rows


def _kind(stage_cell):
    name = stage_cell.lower().strip("* ")
    if name.startswith("spec"):
        return "spec"
    # Checked before "review" so that "Plan review" counts as Plan.
    if "plan" in name or "creative" in name or "conservative" in name:
        return "plan"
    if name.startswith("build"):
        return "build"
    if name.startswith("review"):
        return "review"
    return None


def _current_stage(rows, has_winner):
    if not rows:
        return "spec", None
    kind, round_no, cell = rows[-1]
    if kind in ("spec", "plan"):
        if has_winner:
            return "build", 1
        return "plan", None
    if kind == "build":
        # A build that produced no notes is recorded as FAIL and skips its review.
        if _FAIL.search(cell) and round_no < MAX_ROUNDS:
            return "build", round_no + 1
        return "review", round_no
    if _FAIL.search(cell) and round_no < MAX_ROUNDS:
        return "build", round_no + 1
    return "review", round_no


def _reason(cell):
    text = _FAIL.sub("", cell, count=1).strip(" -—–:()\"'`")
    # The UI never shows paths, so keep only the file name.
    text = re.sub(r"\S*/(\S+)", r"\1", text)
    return text or None


def _duration(text, finished_at):
    started = _STARTED.search(text)
    if not started:
        return None
    try:
        begin, end = (_timestamp(v) for v in (started.group(1), finished_at))
        seconds = int((end - begin).total_seconds())
    except (ValueError, TypeError):
        return None
    return seconds if seconds >= 0 else None


def _timestamp(value):
    return datetime.fromisoformat(value.rstrip(",;.").replace("Z", "+00:00"))
