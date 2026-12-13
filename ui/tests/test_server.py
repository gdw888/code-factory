import json
import threading
from http.client import HTTPConnection

import pytest

from runner import Busy
from server import make_server


class StubRunner:
    def __init__(self):
        self.started = []
        self.models = None
        self.busy = False
        self.stops = 0
        self.workspace = "/work/<my project>"

    def agents(self):
        return [{"id": "build", "name": "Build", "model": "sonnet"}]

    def start(self, text, models=None):
        if self.busy:
            raise Busy("A run is already in progress.")
        self.started.append(text)
        self.models = models

    def stop(self):
        self.stops += 1

    def files(self):
        return {"run": "demo", "winner": None, "files": [{"stage": "spec", "path": "spec.md"}]}

    def read_file(self, path):
        if path != "spec.md":
            return None
        return {"path": path, "content": "<script>", "truncated": False}

    def state(self):
        return {"state": "idle", "active": False}


@pytest.fixture
def app():
    runner = StubRunner()
    server = make_server(runner, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield runner, server.server_address[1]
    server.shutdown()
    server.server_close()


def call(port, method, path, body=None, headers=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request(method, path, body=body, headers=headers or {})
    response = connection.getresponse()
    return response.status, response.read()


def submit(port, body=json.dumps({"request": "add a thing"}), **headers):
    """POST a run and return the HTTP status."""
    headers = {"Content-Type": "application/json", **headers}
    return call(port, "POST", "/runs", body, headers)[0]


def test_page_and_status(app):
    _, port = app
    status, body = call(port, "GET", "/")
    assert status == 200 and b"Feature request" in body
    assert call(port, "GET", "/status")[0] == 200


def test_submit(app):
    runner, port = app
    assert submit(port, Origin="http://127.0.0.1:%d" % port) == 202
    assert runner.started == ["add a thing"]


def test_agents(app):
    _, port = app
    status, body = call(port, "GET", "/agents")
    payload = json.loads(body)
    assert status == 200
    assert payload["agents"][0]["id"] == "build"
    assert payload["models"] == ["opus", "sonnet", "haiku"]
    assert payload["default"] == "haiku"


def test_submit_with_models(app):
    runner, port = app
    assert submit(port, json.dumps({"request": "x", "models": {"build": "opus"}})) == 202
    assert runner.models == {"build": "opus"}


def test_duplicate_submission(app):
    runner, port = app
    runner.busy = True
    assert submit(port) == 409


@pytest.mark.parametrize(
    "headers, expected",
    [
        ({"Origin": "https://evil.example"}, 403),
        ({"Host": "evil.example"}, 403),
        ({"Content-Type": "text/plain"}, 415),
    ],
)
def test_cross_site_requests_are_refused(app, headers, expected):
    runner, port = app
    assert submit(port, **headers) == expected
    assert runner.started == []


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        "{}",
        '{"request": 5}',
        '{"request": "x", "models": []}',
        '{"request": "x", "models": {"build": 5}}',
    ],
)
def test_bad_body(app, body):
    runner, port = app
    assert submit(port, body) == 400
    assert runner.started == []


def test_page_shows_workspace(app):
    _, port = app
    _, body = call(port, "GET", "/")
    assert b"{{WORKSPACE" not in body
    assert b"/work/&lt;my project&gt;" in body  # full path, escaped
    assert b'class="ws-name">&lt;my project&gt;<' in body  # folder name


def stop(port, **headers):
    headers = {"Content-Type": "application/json", **headers}
    return call(port, "POST", "/runs/stop", "{}", headers)[0]


def test_stop(app):
    runner, port = app
    assert stop(port, Origin="http://127.0.0.1:%d" % port) == 200
    assert runner.stops == 1


@pytest.mark.parametrize(
    "headers, expected",
    [
        ({"Origin": "https://evil.example"}, 403),
        ({"Host": "evil.example"}, 403),
        ({"Content-Type": "text/plain"}, 415),
    ],
)
def test_cross_site_stops_are_refused(app, headers, expected):
    runner, port = app
    assert stop(port, **headers) == expected
    assert runner.stops == 0


def test_file_list_and_read(app):
    _, port = app
    status, body = call(port, "GET", "/runs/current/files")
    assert status == 200 and json.loads(body)["files"][0]["path"] == "spec.md"
    status, body = call(port, "GET", "/runs/current/files/spec.md")
    assert status == 200 and json.loads(body)["content"] == "<script>"


@pytest.mark.parametrize("path", ["nope.md", "../server.py", "%2e%2e/server.py", "/etc/passwd", ""])
def test_unknown_files_are_not_found(app, path):
    _, port = app
    assert call(port, "GET", "/runs/current/files/" + path)[0] == 404


@pytest.mark.parametrize("path", ["/runs/current/files", "/runs/current/files/spec.md"])
def test_files_need_a_local_host(app, path):
    _, port = app
    assert call(port, "GET", path, headers={"Host": "evil.example"})[0] == 403
