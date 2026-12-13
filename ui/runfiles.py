"""Read-only access to the files of one run folder.

Only the names the skill writes can be listed or read, so a path from the
browser is never joined to the folder unless it is one of them.
"""
import os
import re

from status import MAX_ROUNDS

MAX_FILE = 200_000  # bytes of one file shown in the UI

_ROUNDS = range(1, MAX_ROUNDS + 1)
# (stage, path inside the run folder), in the order the UI lists them.
FILES = (
    ("request", "request.md"),
    ("spec", "spec.md"),
    ("plan", "plan/creative.md"),
    ("plan", "plan/conservative.md"),
    ("plan", "plan/decision.md"),
    *(("build", f"build/round-{n}.md") for n in _ROUNDS),
    *(("review", f"review/round-{n}.md") for n in _ROUNDS),
    ("log", "status.md"),
)
_PATHS = frozenset(path for _, path in FILES)

_WINNER = re.compile(r"^\W*Winner:\W*(creative|conservative)\W*$", re.M | re.I)


def list_files(run_dir):
    """Return the files that exist so far, as dicts with "stage" and "path"."""
    return [{"stage": stage, "path": path} for stage, path in FILES if _locate(run_dir, path)]


def read_file(run_dir, path):
    """Return {"path", "content", "truncated"}, or None if the file can't be served."""
    full_path = _locate(run_dir, path)
    if not full_path:
        return None
    try:
        with open(full_path, "rb") as handle:
            data = handle.read(MAX_FILE + 1)
    except OSError:
        return None
    content = data[:MAX_FILE].decode("utf-8", errors="replace")
    return {"path": path, "content": content, "truncated": len(data) > MAX_FILE}


def winner(run_dir):
    """Return the winning plan named in the decision file, or None if it isn't clear."""
    decision = read_file(run_dir, "plan/decision.md")
    names = _WINNER.findall(decision["content"]) if decision else []
    return names[0].lower() if len(names) == 1 else None


def _locate(run_dir, path):
    """Return the real path of a run file, or None.

    None for a name the skill doesn't write, a file that isn't there, and a
    symlink that leads out of the run folder.
    """
    if path not in _PATHS:
        return None
    root = os.path.realpath(run_dir)
    full_path = os.path.realpath(os.path.join(root, path))
    if not full_path.startswith(root + os.sep) or not os.path.isfile(full_path):
        return None
    return full_path
