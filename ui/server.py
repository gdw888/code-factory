#!/usr/bin/env python3
"""Local web UI for code-factory. Start it when needed; stop it with Ctrl+C."""
import argparse
import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from runner import Busy, RunError, Runner

HOST = "127.0.0.1"
MAX_BODY = 100_000
INDEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")


def make_server(runner, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not self._local_host():
                return self._json(403, {"error": "Forbidden"})
            if self.path == "/":
                with open(INDEX, "rb") as handle:
                    return self._send(200, "text/html; charset=utf-8", handle.read())
            if self.path == "/status":
                return self._json(200, runner.state())
            self._json(404, {"error": "Not found"})

        def do_POST(self):
            # A run executes code, so refuse anything another website could send.
            # Requiring JSON makes a cross-origin browser request need a preflight,
            # which this server never grants.
            origin = self.headers.get("Origin")
            if not self._local_host() or (origin and origin != "http://" + self.headers["Host"]):
                return self._json(403, {"error": "Forbidden"})
            if self.path != "/runs":
                return self._json(404, {"error": "Not found"})
            if self.headers.get_content_type() != "application/json":
                return self._json(415, {"error": "Expected JSON"})
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 <= length <= MAX_BODY:
                    return self._json(413, {"error": "That request is too long."})
                text = json.loads(self.rfile.read(length).decode("utf-8"))["request"]
                if not isinstance(text, str):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                return self._json(400, {"error": "Bad request"})
            try:
                runner.start(text)
            except Busy as error:
                return self._json(409, {"error": str(error)})
            except RunError as error:
                return self._json(400, {"error": str(error)})
            self._json(202, runner.state())

        def _local_host(self):
            actual_port = self.server.server_address[1]
            allowed = ("%s:%d" % (HOST, actual_port), "localhost:%d" % actual_port)
            return self.headers.get("Host") in allowed

        def _json(self, code, payload):
            self._send(code, "application/json", json.dumps(payload).encode("utf-8"))

        def _send(self, code, content_type, body):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass  # The page polls every 2 seconds; logging each hit is just noise.

    return ThreadingHTTPServer((HOST, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local web UI for code-factory.")
    parser.add_argument("--workspace", default=".", help="project the code is written into")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--claude-bin", default="claude", help="Claude Code command")
    args = parser.parse_args(argv)

    workspace = os.path.abspath(os.path.expanduser(args.workspace))
    if not os.path.isdir(workspace):
        parser.error("workspace is not a folder: %s" % workspace)
    runner = Runner(workspace, claude_bin=args.claude_bin)
    try:
        server = make_server(runner, args.port)
    except OSError as error:
        parser.error("cannot listen on port %d: %s" % (args.port, error.strerror))

    # Treat `kill` like Ctrl+C so a running build is not left behind.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print("Code Factory UI: http://%s:%d" % (HOST, server.server_address[1]))
    print("Workspace: %s" % workspace)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        server.server_close()
        if runner.log_path:
            print("Claude Code output from the last run: %s" % runner.log_path)


if __name__ == "__main__":
    main()
