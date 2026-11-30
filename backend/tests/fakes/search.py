import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "fakes"

from .fake_server import Handler, serve


class Search(Handler):
    def do_GET(self):
        query = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
        if "[[scenario:no_results]]" in query:
            self.reply({"results": []})
            return
        if any(f"[[scenario:{name}]]" in query for name in ("authorization", "credit", "invalid_model")):
            self.reply({"results": [{"title": "Research sentinel", "url": "http://8.8.8.8/html"}]})
            return
        if "[[scenario:research_failure]]" in query:
            self.reply(
                {
                    "results": [
                        {"title": "Failed source", "url": "http://8.8.8.8/failure"},
                        *[
                            {"title": f"Research sentinel {index}", "url": f"http://8.8.8.8/source-{index}"}
                            for index in range(7)
                        ],
                    ]
                }
            )
            return
        if "[[scenario:research_" in query:
            self.reply(
                {
                    "results": [
                        {"title": f"Research sentinel {index}", "url": f"http://8.8.8.8/source-{index}"}
                        for index in range(8)
                    ]
                }
            )
            return
        if query in ("retry-server", "retry-policy"):
            path = "/failure" if query == "retry-server" else "/redirect"
            self.reply({"results": [{"title": "Retry source", "url": "http://8.8.8.8" + path}]})
            return
        if "[[scenario:failure]]" in query:
            self.reply({"error": "scripted failure"}, status=503)
            return
        self.reply(
            {
                "results": [
                    {"title": "First", "url": "http://example.org/article?utm_source=test"},
                    {"title": "Duplicate", "url": "http://example.org/article"},
                    {"title": "Missing"},
                    {"title": "Blocked", "url": "https://medium.com/article"},
                    {"title": "Lookalike", "url": "https://notmedium.com/article"},
                ]
            }
        )


if __name__ == "__main__":
    serve(Search)
