import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "fakes"

from .fake_server import Handler, serve


def chunk(model, delta, reason=None, usage=None):
    return {
        "id": "chatcmpl_fake",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        "usage": usage,
    }


class ChatCompletions(Handler):
    def do_POST(self):
        body = self.body()
        scenario = self.scenario(body)
        model = body.get("model", "fake")
        usage = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        if not body.get("stream"):
            self.reply(
                {
                    "id": "chatcmpl_fake",
                    "object": "chat.completion",
                    "created": 0,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "Alpha\nBeta"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": usage,
                }
            )
            return
        if scenario in ("tool_call", "tool_search"):
            name = "search_web" if scenario == "tool_search" else "calculator"
            arguments = '{"query":"search sentinel"}' if scenario == "tool_search" else '{"expression":"1+1"}'
            events = [
                chunk(
                    model,
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_fake",
                                "type": "function",
                                "function": {"name": name, "arguments": arguments[: len(arguments) // 2]},
                            }
                        ]
                    },
                ),
                chunk(
                    model, {"tool_calls": [{"index": 0, "function": {"arguments": arguments[len(arguments) // 2 :]}}]}
                ),
            ]
        elif scenario == "refusal":
            events = [chunk(model, {"refusal": "scripted refusal"})]
        else:
            texts = (" \nTitle ", "sentinel \n") if scenario == "utility_title" else ("Alpha\n", "Beta")
            events = [chunk(model, {"content": text}) for text in texts]
        if scenario == "events":
            events.insert(0, chunk(model, {"reasoning_content": "reasoning sentinel"}))
        if scenario == "mid_stream_error":
            events.append({"error": {"message": "scripted error", "type": "server_error", "code": "server_error"}})
        elif scenario != "no_terminal":
            reason = {
                "tool_call": "tool_calls",
                "output_limit": "length",
                "refusal": "stop",
                "content_filter": "content_filter",
            }.get(scenario, "tool_calls" if scenario == "tool_search" else "stop")
            events.append(chunk(model, {}, reason))
            events.append(
                {
                    "id": "chatcmpl_fake",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": model,
                    "choices": [],
                    "usage": usage,
                }
            )
        self.events(events)


if __name__ == "__main__":
    serve(ChatCompletions)
