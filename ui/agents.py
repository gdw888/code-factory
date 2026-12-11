"""Read the agents the skill defines, and the default model each one declares."""
import glob
import os
import re

MODELS = ("opus", "sonnet", "haiku")
UI_DEFAULT_MODEL = "haiku"  # preselected for every agent in the web UI

_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*$", re.M | re.S)
_MODEL = re.compile(r"^model:[ \t]*(\S+)[ \t]*$", re.M)
_HEADING = re.compile(r"^#[ \t]+(.+?)(?:[ \t]+agent)?[ \t]*$", re.M | re.I)


def list_agents(skill_dir):
    """Return {id, name, model} for every file in the skill's agents folder."""
    pattern = os.path.join(glob.escape(skill_dir), "agents", "*.md")
    return [_read_agent(path) for path in sorted(glob.glob(pattern))]


def _read_agent(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    agent_id = os.path.splitext(os.path.basename(path))[0]
    front = _FRONT_MATTER.match(text)
    model = _MODEL.search(front.group(1)) if front else None
    heading = _HEADING.search(text[front.end():] if front else text)
    return {
        "id": agent_id,
        "name": heading.group(1) if heading else agent_id,
        "model": model.group(1) if model else None,
    }
