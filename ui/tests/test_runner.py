import os
import time

import pytest

import runfiles
from runner import Busy, RunError, Runner, _command, find_skill_dir

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_claude.py")


MODELS = {"build": "haiku"}  # a model for every agent in the fake skill


@pytest.fixture
def workspace(tmp_path):
    skill = tmp_path / "project" / ".claude" / "skills" / "code-factory"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("fake")
    (skill / "agents").mkdir()
    (skill / "agents" / "build.md").write_text("---\nmodel: sonnet\n---\n# Build agent\n")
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
    runner.start("add a thing", MODELS)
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


def test_run_without_status_json_is_read_from_markdown(runner, workspace, monkeypatch):
    state = run_to_end(runner, monkeypatch, "legacy")
    assert not list(workspace.glob("code-factory-runs/*/status.json"))
    assert (state["state"], state["summary"]["rounds"]) == ("passed", 1)


def test_stop_ends_the_run_as_stopped(runner, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    runner.start("add a thing", MODELS)
    runner.stop()
    state = runner.state()
    assert (state["state"], state["active"]) == ("stopped", False)
    assert "reason" not in state or state["reason"] is None
    assert "details" not in state


def test_stop_without_an_active_run_changes_nothing(runner, monkeypatch):
    runner.stop()
    assert runner.state()["state"] == "idle"
    run_to_end(runner, monkeypatch, "pass")
    runner.stop()
    assert runner.state()["state"] == "passed"


def test_a_new_run_after_a_stop_is_not_stopped(runner, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    runner.start("add a thing", MODELS)
    runner.stop()
    assert run_to_end(runner, monkeypatch, "crash")["state"] == "failed"


def test_run_files_are_listed_with_the_winner(runner, monkeypatch):
    assert runner.files() == {"run": None, "winner": None, "files": []}
    run_to_end(runner, monkeypatch, "retry")
    listing = runner.files()
    assert listing["winner"] == "conservative"
    assert [item["path"] for item in listing["files"]] == [
        "request.md",
        "spec.md",
        "plan/creative.md",
        "plan/conservative.md",
        "plan/decision.md",
        "build/round-1.md",
        "build/round-2.md",
        "review/round-1.md",
        "review/round-2.md",
        "status.md",
    ]
    assert runner.read_file("review/round-1.md") == {
        "path": "review/round-1.md",
        "content": "Verdict: FAIL\n",
        "truncated": False,
    }


@pytest.fixture
def run_dir(runner, workspace, monkeypatch):
    run_to_end(runner, monkeypatch, "pass")
    return workspace / "code-factory-runs" / runner.files()["run"]


@pytest.mark.parametrize(
    "path",
    ["", "..", "../secret", "plan/../../secret", "/etc/passwd", "plan", "status.json", "%2e%2e/secret"],
)
def test_only_run_files_can_be_read(runner, run_dir, path):
    (run_dir.parent / "secret").write_text("secret")
    assert runner.read_file(path) is None


def test_symlinks_leaving_the_run_folder_are_refused(runner, run_dir, tmp_path):
    (tmp_path / "secret").write_text("secret")
    (run_dir / "spec.md").unlink()
    (run_dir / "spec.md").symlink_to(tmp_path / "secret")
    assert runner.read_file("spec.md") is None
    assert "spec.md" not in [item["path"] for item in runner.files()["files"]]


def test_large_files_are_cut_off(runner, run_dir):
    (run_dir / "spec.md").write_text("x" * (runfiles.MAX_FILE + 1))
    found = runner.read_file("spec.md")
    assert (len(found["content"]), found["truncated"]) == (runfiles.MAX_FILE, True)


def test_unexpected_exit(runner, monkeypatch):
    state = run_to_end(runner, monkeypatch, "crash")
    assert (state["state"], state["stage"]) == ("failed", "plan")
    assert state["reason"] == "Run ended unexpectedly"
    assert state["exit_code"] == 1
    assert "API request failed: 529 overloaded" in state["details"]


def test_only_one_run_at_a_time(runner, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    runner.start("first", MODELS)
    with pytest.raises(Busy):
        runner.start("second", MODELS)
    assert runner.state()["state"] == "running"


def test_older_runs_are_ignored(runner, workspace, monkeypatch):
    old = workspace / "code-factory-runs" / "20200101-000000-old"
    old.mkdir(parents=True)
    (old / "request.md").write_text("add a thing\n")
    (old / "status.md").write_text("Finished: 2020-01-01T00:00:00Z — PASS after 1 round\n")
    monkeypatch.setenv("FAKE_MODE", "hang")
    runner.start("add a thing", MODELS)
    assert runner.state()["state"] == "running"


@pytest.mark.parametrize("request_text", ["--help", "-x do it", "여러 줄\n요청"])
def test_request_text_is_passed_through_verbatim(runner, workspace, request_text):
    runner.start(request_text, MODELS)
    assert wait_until_done(runner)["state"] == "passed"
    (run,) = (workspace / "code-factory-runs").iterdir()
    assert (run / "request.md").read_text() == request_text + "\n"


def test_overrides_are_added_to_the_command():
    command = _command("claude", "/skill", {"spec": "haiku", "build": "opus"})
    assert command[-2:] == [
        "--append-system-prompt",
        "Code Factory model overrides: build=opus, spec=haiku",
    ]


def test_no_overrides_leaves_the_system_prompt_alone():
    assert "--append-system-prompt" not in _command("claude", "/skill", {})


def test_run_with_an_override(runner):
    runner.start("add a thing", {"build": "opus"})
    assert wait_until_done(runner)["state"] == "passed"


@pytest.mark.parametrize("models", [{"nobody": "opus"}, {"build": "gpt"}])
def test_unknown_agent_or_model_is_refused(runner, models):
    with pytest.raises(RunError, match="Unknown"):
        runner.start("add a thing", models)
    assert runner.state()["state"] == "idle"


@pytest.mark.parametrize("models", [None, {}, {"build": "haiku"}])
def test_run_without_a_model_for_every_agent_is_refused(runner, workspace, models):
    skill = workspace / ".claude" / "skills" / "code-factory"
    (skill / "agents" / "review.md").write_text("# Review agent\n")
    with pytest.raises(RunError, match="Missing: .*review"):
        runner.start("add a thing", models)
    assert runner.state()["state"] == "idle"


def test_agents_come_from_the_installed_skill(runner):
    assert runner.agents() == [{"id": "build", "name": "Build", "model": "sonnet"}]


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
