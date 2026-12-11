import os

from agents import MODELS, list_agents

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def write_agent(skill, name, text):
    (skill / "agents").mkdir(exist_ok=True)
    (skill / "agents" / (name + ".md")).write_text(text)


def test_reads_name_and_model(tmp_path):
    write_agent(tmp_path, "plan-creative", "---\nmodel: opus\n---\n\n# Creative Planner agent\n")
    assert list_agents(str(tmp_path)) == [
        {"id": "plan-creative", "name": "Creative Planner", "model": "opus"}
    ]


def test_front_matter_and_heading_are_optional(tmp_path):
    write_agent(tmp_path, "docs", "Write docs.\nmodel: opus\n")
    assert list_agents(str(tmp_path)) == [{"id": "docs", "name": "docs", "model": None}]


def test_new_file_is_listed(tmp_path):
    write_agent(tmp_path, "build", "# Build agent\n")
    write_agent(tmp_path, "docs", "# Docs agent\n")
    assert [agent["id"] for agent in list_agents(str(tmp_path))] == ["build", "docs"]


def test_every_shipped_agent_declares_a_known_model():
    shipped = list_agents(REPO)
    assert len(shipped) >= 6
    assert all(agent["model"] in MODELS for agent in shipped)
