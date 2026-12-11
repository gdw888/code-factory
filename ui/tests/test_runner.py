import os
import time

import pytest

from runner import Busy, RunError, Runner, find_skill_dir

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_claude.py")


@pytest.fixture
def workspace(tmp_path):
    skill = tmp_path / "project" / ".claude" / "skills" / "code-factory"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("fake")
    return tmp_path / "project"


@pytest.fixture
def runner(workspace, tmp_path):
    instance = Runner(str(workspace), claude_bin=FAKE, home=str(tmp_path / "home"))
    yield instance
    instance.stop()


def wait_until_done(runner):
    deadline = time.time() + 10
    while time.time() < deadline:
        state = runner.state()
        if not state["active"]:
            return state
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def run_to_end(runner, monkeypatch, mode):
    """Run the fake CLI in the given mode and return the final state."""
    monkeypatch.setenv("FAKE_MODE", mode)
    runner.start("add a thing")
    return wait_until_done(runner)


@pytest.mark.parametrize(
    "mode, expected, rounds",
    [("pass", "passed", 1), ("retry", "passed", 2), ("fail", "failed", 3)],
)
def test_finished_runs(runner, monkeypatch, mode, expected, rounds):
    state = run_to_end(runner, monkeypatch, mode)
    assert state["state"] == expected
    assert state["summary"]["rounds"] == rounds


def test_plan_failure(runner, monkeypatch):
    state = run_to_end(runner, monkeypatch, "bad-plan")
    assert (state["state"], state["stage"]) == ("failed", "plan")
    assert state["reason"] == "malformed plan decision"


def test_unexpected_exit(runner, monkeypatch):
    state = run_to_end(runner, monkeypatch, "crash")
    assert (state["state"], state["stage"]) == ("failed", "plan")
    assert state["reason"] == "Run ended unexpectedly"


def test_only_one_run_at_a_time(runner, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    runner.start("first")
    with pytest.raises(Busy):
        runner.start("second")
    assert runner.state()["state"] == "running"


def test_older_runs_are_ignored(runner, workspace, monkeypatch):
    old = workspace / "code-factory-runs" / "20200101-000000-old"
    old.mkdir(parents=True)
    (old / "request.md").write_text("add a thing\n")
    (old / "status.md").write_text("Finished: 2020-01-01T00:00:00Z — PASS after 1 round\n")
    monkeypatch.setenv("FAKE_MODE", "hang")
    runner.start("add a thing")
    assert runner.state()["state"] == "running"


@pytest.mark.parametrize("request_text", ["--help", "-x do it", "여러 줄\n요청"])
def test_request_text_is_passed_through_verbatim(runner, workspace, request_text):
    runner.start(request_text)
    assert wait_until_done(runner)["state"] == "passed"
    (run,) = (workspace / "code-factory-runs").iterdir()
    assert (run / "request.md").read_text() == request_text + "\n"


def test_empty_request(runner):
    with pytest.raises(RunError):
        runner.start("   ")


def test_missing_claude(workspace):
    with pytest.raises(RunError, match="claude"):
        Runner(str(workspace), claude_bin="no-such-command").start("x")


def test_missing_skill(tmp_path):
    runner = Runner(str(tmp_path), claude_bin=FAKE, home=str(tmp_path / "home"))
    with pytest.raises(RunError, match="skill"):
        runner.start("x")


def test_skill_found_in_parent_folder(workspace):
    child = workspace / "sub"
    child.mkdir()
    assert find_skill_dir(str(child)) == str(workspace / ".claude" / "skills" / "code-factory")
