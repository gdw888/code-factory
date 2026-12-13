#!/usr/bin/env python3
"""Local web UI for code-factory. Start it when needed; stop it with Ctrl+C."""
import argparse
import html
import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agents import MODELS, UI_DEFAULT_MODEL
from runner import RunError, Runner

HOST = "127.0.0.1"
MAX_BODY = 100_000
FILES_ROUTE = "/runs/current/files"
INDEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")


class Rejected(Exception):
    """A request the server refuses, with the HTTP status to answer with."""

    def __init__(self, http_status, message):
        super().__init__(message)
        self.http_status = http_status


def render_index(workspace):
    """Return the page with the active workspace filled into its header."""
    with open(INDEX, encoding="utf-8") as handle:
        page = handle.read()
    name = os.path.basename(workspace.rstrip(os.sep)) or workspace
    page = page.replace("{{WORKSPACE_NAME}}", html.escape(name))
    page = page.replace("{{WORKSPACE_PATH}}", html.escape(workspace))
    return page.encode("utf-8")


def make_server(runner, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._handle(self._get)

        def do_POST(self):
            self._handle(self._post)

        def log_message(self, *args):
            pass  # The page polls every 2 seconds; logging each hit is just noise.

        def _handle(self, route):
            """Run a route, turning any refusal into a JSON error."""
            try:
                route()
            except (Rejected, RunError) as error:
                self._send_json(error.http_status, {"error": str(error)})

        def _get(self):
            if not self._is_local_host():
                raise Rejected(403, "Forbidden")
            if self.path == "/":
                self._send(200, "text/html; charset=utf-8", render_index(runner.workspace))
            elif self.path == "/agents":
                options = {"models": MODELS, "default": UI_DEFAULT_MODEL}
                self._send_json(200, {"agents": runner.agents(), **options})
            elif self.path == "/status":
                self._send_json(200, runner.state())
            elif self.path == FILES_ROUTE:
                self._send_json(200, runner.files())
            elif self.path.startswith(FILES_ROUTE + "/"):
                # Sent as JSON, so file content is never rendered as a page.
                found = runner.read_file(self.path[len(FILES_ROUTE) + 1 :])
                if found is None:
                    raise Rejected(404, "Not found")
                self._send_json(200, found)
            else:
                raise Rejected(404, "Not found")

        def _post(self):
            # A run executes code, so refuse anything another website could send.
            # Requiring JSON makes a cross-origin browser request need a preflight,
            # which this server never grants.
            if not self._is_local_host() or not self._is_same_origin():
                raise Rejected(403, "Forbidden")
            if self.path not in ("/runs", "/runs/stop"):
                raise Rejected(404, "Not found")
            if self.headers.get_content_type() != "application/json":
                raise Rejected(415, "Expected JSON")
            if self.path == "/runs/stop":
                runner.stop()  # does nothing if no run is active
                self._send_json(200, runner.state())
            else:
                runner.start(*self._read_run())
                self._send_json(202, runner.state())

        def _is_local_host(self):
            port = self.server.server_address[1]
            return self.headers.get("Host") in (f"{HOST}:{port}", f"localhost:{port}")

        def _is_same_origin(self):
            origin = self.headers.get("Origin")
            return not origin or origin == f"http://{self.headers['Host']}"

        def _read_run(self):
            """Return the "request" string and "models" object from the JSON body."""
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 <= length <= MAX_BODY:
                    raise Rejected(413, "That request is too long.")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                text = body["request"]
                models = body.get("models", {})
            except (ValueError, KeyError, TypeError):
                raise Rejected(400, "Bad request")
            if not isinstance(text, str) or not isinstance(models, dict):
                raise Rejected(400, "Bad request")
            if not all(isinstance(model, str) for model in models.values()):
                raise Rejected(400, "Bad request")
            return text, models

        def _send_json(self, code, payload):
            self._send(code, "application/json", json.dumps(payload).encode("utf-8"))

        def _send(self, code, content_type, body):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer((HOST, port), Handler)


def main(argv=None):
    parser = _make_parser()
    args = parser.parse_args(argv)
    workspace = os.path.abspath(os.path.expanduser(args.workspace))
    if not os.path.isdir(workspace):
        parser.error(f"workspace is not a folder: {workspace}")
    runner = Runner(workspace, claude_bin=args.claude_bin)
    try:
        server = make_server(runner, args.port)
    except OSError as error:
        parser.error(f"cannot listen on port {args.port}: {error.strerror}")
    _serve(server, runner)


def _make_parser():
    parser = argparse.ArgumentParser(description="Local web UI for code-factory.")
    parser.add_argument("--workspace", default=".", help="project the code is written into")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--claude-bin", default="claude", help="Claude Code command")
    return parser


def _serve(server, runner):
    """Serve until interrupted, then stop any run and clean up."""
    # Treat `kill` like Ctrl+C so a running build is not left behind.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"Code Factory UI: http://{HOST}:{server.server_address[1]}")
    print(f"Workspace: {runner.workspace}")
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        server.server_close()
        if runner.log_path:
            print(f"Claude Code output from the last run: {runner.log_path}")


if __name__ == "__main__":
    main()
