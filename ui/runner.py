"""Start a code-factory run through the Claude Code CLI and report on it."""
import os
import shutil
import signal
import subprocess
import tempfile
import threading

import agents
import runfiles
import status

RUNS_DIR = "code-factory-runs"
MAX_DETAILS = 3000  # characters of Claude Code output shown for a failed run

ALLOWED_TOOLS = [
    "Agent",
    "Skill",
    "Read",
    "Glob",
    "Grep",
    "TodoWrite",
    "Bash(python3 *)",
    "Bash(python *)",
    "Bash(pytest *)",
    "Bash(mkdir *)",
    "Bash(ls *)",
    "Bash(date *)",
]
BLOCKED_TOOLS = ["Bash(git commit *)", "Bash(git push *)", "Bash(gh *)"]


class RunError(Exception):
    """A run could not be started. The message is shown in the UI."""

    http_status = 400


class Busy(RunError):
    """Another run is still going."""

    http_status = 409


def find_skill_dir(workspace, home=None):
    """Look where Claude Code does: the project, its parents, then the user folder."""
    for folder in [*_with_parents(workspace), home or os.path.expanduser("~")]:
        candidate = os.path.join(folder, ".claude", "skills", "code-factory")
        if os.path.isfile(os.path.join(candidate, "SKILL.md")):
            return candidate
    return None


class Runner:
    """Owns at most one run at a time."""

    def __init__(self, workspace, claude_bin="claude", home=None):
        self.workspace = os.path.abspath(workspace)
        self.claude_bin = claude_bin
        self.home = home
        self.log_path = None
        self._lock = threading.Lock()
        self._process = None
        self._request = None
        self._previous_runs = set()
        self._run_dir = None
        self._stopped = False

    def agents(self):
        """List the agents of the skill a run would use."""
        return agents.list_agents(self._require_skill_dir())

    def start(self, request, models=None):
        """Start a run, or raise RunError saying why it can't be started.

        models maps every agent id to the model it should use.
        """
        request = request.strip()
        if not request:
            raise RunError("Type a feature request first.")
        with self._lock:
            if self._active():
                raise Busy("A run is already in progress.")
            claude = shutil.which(self.claude_bin)
            if not claude:
                raise RunError("The `claude` command was not found.")
            skill_dir = self._require_skill_dir()
            models = models or {}
            _check_models(models, agents.list_agents(skill_dir))

            previous_runs = self._list_runs()
            self._process, self.log_path = self._launch(
                _command(claude, skill_dir, models), "/code-factory " + request
            )
            self._request = request
            self._previous_runs = previous_runs
            self._run_dir = None
            self._stopped = False

    def state(self):
        """Describe the current or most recent run for the UI."""
        with self._lock:
            if self._process is None:
                return {"state": "idle", "active": False}
            # Check the process before reading the log, so that a run that finishes
            # between the two steps is not reported as ended unexpectedly.
            active = self._active()
            exit_code = None if active else self._process.returncode
            run = self._read_status()
            output = _read(self.log_path) if self.log_path else ""

        outcome = run.pop("outcome")
        if outcome:
            run["state"] = "passed" if outcome == "PASS" else "failed"
        elif self._stopped:
            # Ended by stop(), so it is not reported as ended unexpectedly.
            run["state"] = "stopped"
        elif active:
            run["state"] = "running"
        else:
            run.update(state="failed", reason="Run ended unexpectedly")
        run["active"] = active
        if run["state"] == "failed":
            run["exit_code"] = exit_code
            run["details"] = _tail(output)
        return run

    def files(self):
        """List the current or most recent run's files, and which plan won."""
        with self._lock:
            run_dir = self._current_run_dir()
        if run_dir is None:
            return {"run": None, "winner": None, "files": []}
        return {
            "run": os.path.basename(run_dir),
            "winner": runfiles.winner(run_dir),
            "files": runfiles.list_files(run_dir),
        }

    def read_file(self, path):
        """Return one of that run's files, or None if it can't be served."""
        with self._lock:
            run_dir = self._current_run_dir()
        return runfiles.read_file(run_dir, path) if run_dir else None

    def stop(self):
        """Kill a run that is still going, including anything it started."""
        with self._lock:
            if not self._active():
                return
            self._stopped = True
            try:
                os.killpg(self._process.pid, signal.SIGTERM)
                self._process.wait(timeout=10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                os.killpg(self._process.pid, signal.SIGKILL)
                self._process.wait()

    def _require_skill_dir(self):
        skill_dir = find_skill_dir(self.workspace, self.home)
        if not skill_dir:
            raise RunError("The code-factory skill is not installed for this workspace.")
        return skill_dir

    def _launch(self, command, prompt):
        """Start the command in the workspace and return (process, log path)."""
        log = tempfile.NamedTemporaryFile(prefix="code-factory-ui-", suffix=".log", delete=False)
        # The prompt goes in as a file on stdin so its content is never read as a CLI flag.
        with log, tempfile.TemporaryFile() as stdin:
            stdin.write(prompt.encode("utf-8"))
            stdin.seek(0)
            try:
                process = subprocess.Popen(
                    command,
                    cwd=self.workspace,
                    stdin=stdin,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as error:
                raise RunError(f"Could not start Claude Code: {error.strerror}")
        return process, log.name

    def _active(self):
        return self._process is not None and self._process.poll() is None

    def _list_runs(self):
        try:
            return set(os.listdir(os.path.join(self.workspace, RUNS_DIR)))
        except FileNotFoundError:
            return set()

    def _find_run_dir(self):
        """The skill picks the run id, so look for the new folder holding our request."""
        new_runs = sorted(self._list_runs() - self._previous_runs)
        paths = [os.path.join(self.workspace, RUNS_DIR, name) for name in new_runs]
        paths = [path for path in paths if os.path.isdir(path)]
        wanted = self._request.split()
        for path in paths:
            if _read(os.path.join(path, "request.md")).split()[-len(wanted):] == wanted:
                return path
        # The request may have been reworded slightly; a single new run is still ours.
        if len(paths) == 1 and os.path.isfile(os.path.join(paths[0], "status.md")):
            return paths[0]
        return None

    def _current_run_dir(self):
        """The folder of the run started here, or None if there isn't one yet."""
        if self._process is not None:
            self._run_dir = self._run_dir or self._find_run_dir()
        return self._run_dir

    def _read_status(self):
        run_dir = self._current_run_dir()
        if run_dir is None:
            return status.parse("")
        return status.read(
            _read(os.path.join(run_dir, "status.json")),
            _read(os.path.join(run_dir, "status.md")),
        )


def _check_models(models, known_agents):
    """Require a model for every agent, and refuse unknown names.

    Refusing unknown names also keeps free text out of the system prompt.
    """
    known_ids = {agent["id"] for agent in known_agents}
    for agent_id, model in models.items():
        if agent_id not in known_ids:
            raise RunError(f"Unknown agent: {agent_id}")
        if model not in agents.MODELS:
            raise RunError(f"Unknown model: {model}")
    missing = sorted(known_ids - set(models))
    if missing:
        raise RunError(f"Choose a model for every agent. Missing: {', '.join(missing)}")


def _command(claude, skill_dir, models):
    """Build the Claude Code command line, with the skill folder protected from edits."""
    real_skill_dir = os.path.realpath(skill_dir)
    # A leading "//" marks an absolute path in Claude Code permission rules.
    protected = [f"Edit(/{path}/**)" for path in sorted({skill_dir, real_skill_dir})]
    command = [
        claude, "-p",
        "--permission-mode", "acceptEdits",
        "--allowedTools", *ALLOWED_TOOLS,
        "--disallowedTools", *BLOCKED_TOOLS, *protected,
        "--add-dir", real_skill_dir,
    ]
    if models:
        overrides = ", ".join(f"{agent_id}={model}" for agent_id, model in sorted(models.items()))
        command += ["--append-system-prompt", f"Code Factory model overrides: {overrides}"]
    return command


def _with_parents(path):
    """Yield the absolute path, then each parent up to the root."""
    folder = os.path.abspath(path)
    while True:
        yield folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return
        folder = parent


def _tail(text, limit=MAX_DETAILS):
    """The end of Claude Code's own output, where the underlying error usually is."""
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def _read(path):
    """Return the file's text, or "" if it doesn't exist yet."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except (FileNotFoundError, NotADirectoryError):
        return ""
