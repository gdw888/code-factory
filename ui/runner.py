"""Start a code-factory run through the Claude Code CLI and report on it."""
import os
import shutil
import signal
import subprocess
import tempfile
import threading

import status

RUNS_DIR = "code-factory-runs"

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


class Busy(RunError):
    pass


def find_skill_dir(workspace, home=None):
    """Look where Claude Code does: the project, its parents, then the user folder."""
    home = home or os.path.expanduser("~")
    folders = []
    folder = os.path.abspath(workspace)
    while True:
        folders.append(folder)
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    folders.append(home)
    for folder in folders:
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

    def start(self, request):
        request = request.strip()
        if not request:
            raise RunError("Type a feature request first.")
        with self._lock:
            if self._active():
                raise Busy("A run is already in progress.")
            claude = shutil.which(self.claude_bin)
            if not claude:
                raise RunError("The `claude` command was not found.")
            skill_dir = find_skill_dir(self.workspace, self.home)
            if not skill_dir:
                raise RunError("The code-factory skill is not installed for this workspace.")

            previous = self._list_runs()
            log = tempfile.NamedTemporaryFile(prefix="code-factory-ui-", suffix=".log", delete=False)
            # The prompt goes in as a file on stdin so its content is never read as a CLI flag.
            with log, tempfile.TemporaryFile() as prompt:
                prompt.write(("/code-factory " + request).encode("utf-8"))
                prompt.seek(0)
                try:
                    self._process = subprocess.Popen(
                        self._command(claude, skill_dir),
                        cwd=self.workspace,
                        stdin=prompt,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                except OSError as error:
                    raise RunError("Could not start Claude Code: %s" % error.strerror)
            self.log_path = log.name
            self._request = request
            self._previous_runs = previous
            self._run_dir = None

    def state(self):
        """Describe the current or most recent run for the UI."""
        with self._lock:
            if self._process is None:
                return {"state": "idle", "active": False}
            # Check the process before reading the log, so that a run that finishes
            # between the two steps is not reported as ended unexpectedly.
            active = self._active()
            run = status.parse(self._read_status())
        if run["outcome"] == "PASS":
            run["state"] = "passed"
        elif run["outcome"] == "FAIL":
            run["state"] = "failed"
        elif active:
            run["state"] = "running"
        else:
            run["state"] = "failed"
            run["reason"] = "Run ended unexpectedly"
        del run["outcome"]
        run["active"] = active
        return run

    def stop(self):
        """Kill a run that is still going, including anything it started."""
        with self._lock:
            if not self._active():
                return
            try:
                os.killpg(self._process.pid, signal.SIGTERM)
                self._process.wait(timeout=10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                os.killpg(self._process.pid, signal.SIGKILL)

    def _command(self, claude, skill_dir):
        real_skill_dir = os.path.realpath(skill_dir)
        # A leading "//" marks an absolute path in Claude Code permission rules.
        protect = ["Edit(/%s/**)" % path for path in sorted({skill_dir, real_skill_dir})]
        return (
            [claude, "-p", "--permission-mode", "acceptEdits"]
            + ["--allowedTools"] + ALLOWED_TOOLS
            + ["--disallowedTools"] + BLOCKED_TOOLS + protect
            + ["--add-dir", real_skill_dir]
        )

    def _active(self):
        return self._process is not None and self._process.poll() is None

    def _list_runs(self):
        try:
            return set(os.listdir(os.path.join(self.workspace, RUNS_DIR)))
        except FileNotFoundError:
            return set()

    def _find_run_dir(self):
        """The skill picks the run id, so look for the new folder holding our request."""
        new = sorted(self._list_runs() - self._previous_runs)
        paths = [os.path.join(self.workspace, RUNS_DIR, name) for name in new]
        paths = [p for p in paths if os.path.isdir(p)]
        wanted = self._request.split()
        for path in paths:
            if _read(os.path.join(path, "request.md")).split()[-len(wanted):] == wanted:
                return path
        # The request may have been reworded slightly; a single new run is still ours.
        if len(paths) == 1 and os.path.isfile(os.path.join(paths[0], "status.md")):
            return paths[0]
        return None

    def _read_status(self):
        if self._run_dir is None:
            self._run_dir = self._find_run_dir()
        if self._run_dir is None:
            return ""
        return _read(os.path.join(self._run_dir, "status.md"))


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except (FileNotFoundError, NotADirectoryError):
        return ""
