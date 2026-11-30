import sys
import time
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "fakes"

from .fake_server import Handler, Server, serve


def pdf_page():
    stream = b"BT /F1 12 Tf 72 720 Td (pdf-page sentinel) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    data = b"%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return data + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


class Web(Handler):
    def do_CONNECT(self):
        server = cast(Server, self.server)
        with server.counts_lock:
            server.requests.append(self.path)
        self.reply(b"no tunnel", "text/plain", 503)
        self.close_connection = True

    def do_GET(self):
        path = urlsplit(self.path).path
        server = cast(Server, self.server)
        if path == "/__counts":
            with server.counts_lock:
                self.reply(dict(server.counts))
            return
        if path == "/__requests":
            with server.counts_lock:
                self.reply(list(server.requests))
            return
        with server.counts_lock:
            server.counts[path] = server.counts.get(path, 0) + 1
        if path in ("/slow", "/failure"):
            time.sleep(0.5)
        redirects = {
            "/redirect": "http://127.0.0.1:9/",
            "/redirect/private": "http://10.0.0.1/",
            "/redirect/linklocal": "http://169.254.1.1/",
            "/redirect/metadata": "http://169.254.169.254/",
            "/redirect/ipv6": "http://[::1]:9/",
            "/redirect/mapped": "http://[::ffff:127.0.0.1]:9/",
            "/redirect/localhost": "http://localhost:9/",
            "/redirect/file": "file:///etc/passwd",
        }
        if path in redirects:
            self.reply(b"", "text/plain", 302, {"Location": redirects[path]})
        elif path == "/json":
            self.reply({"sentinel": "json-page"})
        elif path == "/pdf":
            self.reply(pdf_page(), "application/pdf")
        elif path == "/html":
            self.reply(
                b"<html><head><title>Page</title></head><body><article><h1>Other</h1><p>other-page sentinel content.</p><h2>Targetneedle</h2><p>html-page sentinel content for extraction.</p></article></body></html>",
                "text/html",
            )
        elif path == "/long":
            self.reply(("page-sentinel-" * 15000).encode(), "text/plain")
        elif path == "/topic":
            self.reply(
                ("# Topicneedle\n" + "section-sentinel " * 4000 + "\n# Other\nother-sentinel").encode(), "text/plain"
            )
        elif path == "/headingless":
            self.reply(
                ("intro-sentinel\n\n" + "x" * 2000 + "\n\nquartzneedle headingless-sentinel").encode(), "text/plain"
            )
        elif path.startswith("/huge"):
            self.reply((path + "-" + "x" * 499000).encode(), "text/plain")
        elif path == "/failure":
            self.reply(b"failure", "text/plain", 503)
        else:
            self.reply(b"text-page sentinel", "text/plain")


if __name__ == "__main__":
    serve(Web)
