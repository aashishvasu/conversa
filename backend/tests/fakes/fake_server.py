import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast


class Script:
    def __init__(self, sequence):
        self.sequence = sequence.split(",") if sequence else []
        self.index = 0
        self.lock = threading.Lock()

    def select(self, body):
        content = body.get("messages", body.get("input", []))
        match = re.search(r"\[\[scenario:([a-z_]+)\]\]", json.dumps(content))
        if match:
            return match.group(1)
        with self.lock:
            index = self.index
            self.index += 1
        return self.sequence[index] if index < len(self.sequence) else "success"


class Server(ThreadingHTTPServer):
    script: Script
    counts: dict[str, int]
    requests: list[str]
    counts_lock: threading.Lock


def serve(handler):
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--sequence", default="")
    args = parser.parse_args()
    server = Server(("127.0.0.1", args.port), handler)
    server.script = Script(args.sequence)
    server.counts = {}
    server.requests = []
    server.counts_lock = threading.Lock()
    print(server.server_address[1], flush=True)
    server.serve_forever()


class Handler(BaseHTTPRequestHandler):
    def scenario(self, body):
        return cast(Server, self.server).script.select(body)

    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def body(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        server = cast(Server, self.server)
        with server.counts_lock:
            server.requests.append(body)
        return body

    def do_GET(self):
        if self.path == "/__requests":
            server = cast(Server, self.server)
            with server.counts_lock:
                self.reply(list(server.requests))
        else:
            self.reply({"error": "unknown endpoint"}, status=404)

    def reply(self, body, content_type="application/json", status=200, headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def events(self, events, named=False, pause_after=None):
        parts = [(f"event: {item['type']}\n" if named else "") + f"data: {json.dumps(item)}\n\n" for item in events]
        if pause_after is None:
            self.reply("".join(parts).encode(), "text/event-stream")
            return
        data = [part.encode() for part in parts]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(sum(len(part) for part in data)))
        self.end_headers()
        for index, part in enumerate(data):
            self.wfile.write(part)
            self.wfile.flush()
            if index + 1 == pause_after:
                time.sleep(17)
