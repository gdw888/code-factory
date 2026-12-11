import pytest

from status import parse

HEADER = """# Code Factory run 20261210-131304-demo
Request: demo
Started: 2026-12-10T18:13:04Z

| Time | Stage | Round | Result |
|------|-------|-------|--------|
"""

SPEC = "| 13:13 | Spec | – | spec.md written |\n"
PLANNERS = (
    "| 13:14 | Creative Planner | – | plan/creative.md written |\n"
    "| 13:14 | Conservative Planner | – | plan/conservative.md written |\n"
)
DECIDED = "| 13:15 | Plan review | – | Plan review: winner = conservative |\n"


def build(n, result=None):
    return "| 13:16 | Build | %d | %s |\n" % (n, result or "build/round-%d.md written" % n)


def review(n, verdict):
    return "| 13:17 | Review | %d | %s |\n" % (n, verdict)


PLANNED = SPEC + PLANNERS + DECIDED


def finished(time, verdict):
    return "Finished: 2026-12-10T%sZ — %s\n" % (time, verdict)


@pytest.mark.parametrize(
    "rows, stage, round_no",
    [
        ("", "spec", None),
        (SPEC, "plan", None),
        (SPEC + PLANNERS, "plan", None),
        (PLANNED, "build", 1),
        (PLANNED + build(1), "review", 1),
        (PLANNED + build(1) + review(1, "FAIL"), "build", 2),
        (PLANNED + build(1, 'FAIL ("build produced no notes")'), "build", 2),
        (PLANNED + build(3) + review(3, "FAIL"), "review", 3),
        (PLANNED + build(1) + review(1, "PASS"), "review", 1),
    ],
)
def test_stage_in_progress(rows, stage, round_no):
    result = parse(HEADER + rows)
    assert (result["stage"], result["round"], result["outcome"]) == (stage, round_no, None)


def test_winner_recorded_outside_the_table():
    result = parse(HEADER + SPEC + PLANNERS + "\nPlan review: winner = creative\n")
    assert (result["stage"], result["round"]) == ("build", 1)


def test_passed_run():
    text = HEADER + PLANNED + build(1) + review(1, "PASS")
    result = parse(text + finished("18:15:23", "PASS after 1 round"))
    assert result["outcome"] == "PASS"
    assert result["summary"] == {"rounds": 1, "reviews": 1, "retries": 0, "duration_seconds": 139}


def test_failed_after_three_rounds_ignores_later_manual_rows():
    rows = "".join(build(n) + review(n, "FAIL") for n in (1, 2, 3))
    text = HEADER + SPEC + rows
    text += finished("18:19:02", "FAIL after 3 rounds (stopped)")
    text += "| 13:26 | Manual fix | – | R17 removed; 69 tests pass |\n"
    result = parse(text)
    assert result["outcome"] == "FAIL"
    assert (result["stage"], result["round"]) == ("review", 3)
    summary = result["summary"]
    assert (summary["rounds"], summary["reviews"], summary["retries"]) == (3, 3, 2)


def test_malformed_plan_decision():
    row = '| 13:15 | Plan review | – | FAIL ("malformed plan decision") |\n'
    result = parse(HEADER + SPEC + PLANNERS + row)
    assert (result["outcome"], result["stage"]) == ("FAIL", "plan")
    assert result["reason"] == "malformed plan decision"
    assert result["summary"] is None


def test_failure_reason_never_contains_a_path():
    row = "| 13:14 | Creative Planner | – | FAIL: /tmp/run/plan/creative.md missing |\n"
    assert parse(HEADER + SPEC + row)["reason"] == "creative.md missing"


def test_extra_columns_are_tolerated():
    text = (
        "| Time | Stage | Round | Model | Result |\n"
        "|---|---|---|---|---|\n"
        "| 13:13 | Spec | – | sonnet | spec.md written |\n"
    )
    assert parse(text)["stage"] == "plan"
