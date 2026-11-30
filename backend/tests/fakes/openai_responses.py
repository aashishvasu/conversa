import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "fakes"

from .fake_server import Handler, serve


def response(scenario, model):
    item = {
        "id": "msg_fake",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": "Alpha\nBeta", "annotations": []}],
    }
    if scenario == "refusal":
        item["content"] = [{"type": "refusal", "refusal": "scripted refusal"}]
    elif scenario == "tool_call":
        item = {
            "id": "fc_fake",
            "type": "function_call",
            "call_id": "call_fake",
            "name": "calculator",
            "arguments": '{"expression":"1+1"}',
            "status": "completed",
        }
    status = "incomplete" if scenario in ("output_limit", "content_filter") else "completed"
    result = {
        "id": "resp_fake",
        "object": "response",
        "created_at": 0,
        "model": model,
        "status": status,
        "output": [item],
        "usage": {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
    }
    if scenario == "no_usage":
        result["usage"] = None
    if status == "incomplete":
        result["incomplete_details"] = {
            "reason": "max_output_tokens" if scenario == "output_limit" else "content_filter"
        }
    return result


class Responses(Handler):
    def do_POST(self):
        body = self.body()
        scenario = self.scenario(body)
        result = response(scenario, body.get("model", "fake"))
        if not body.get("stream"):
            self.reply(result)
            return
        events = (
            [
                {
                    "type": "response.output_text.delta",
                    "item_id": "msg_fake",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": text,
                    "sequence_number": i,
                }
                for i, text in enumerate(
                    (" \nTitle ", "sentinel \n") if scenario == "utility_title" else ("Alpha\n", "Beta")
                )
            ]
            if scenario != "tool_call"
            else []
        )
        if scenario == "events":
            events.insert(
                0,
                {
                    "type": "response.reasoning_summary_text.delta",
                    "item_id": "reason_fake",
                    "output_index": 0,
                    "summary_index": 0,
                    "delta": "reasoning sentinel",
                    "sequence_number": 0,
                },
            )
            events.insert(
                2,
                {
                    "type": "response.output_text.annotation.added",
                    "item_id": "msg_fake",
                    "output_index": 0,
                    "content_index": 0,
                    "annotation_index": 0,
                    "annotation": {
                        "type": "url_citation",
                        "url": "https://example.org/source",
                        "title": "citation sentinel",
                        "start_index": 0,
                        "end_index": 5,
                    },
                    "sequence_number": 2,
                },
            )
        if scenario == "refusal":
            events = [
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": result["output"][0],
                    "sequence_number": 0,
                }
            ]
        if scenario == "mid_stream_error":
            events.append(
                {
                    "type": "error",
                    "code": "server_error",
                    "message": "scripted error",
                    "param": None,
                    "sequence_number": 2,
                }
            )
        elif scenario != "no_terminal":
            kind = "response.incomplete" if result["status"] == "incomplete" else "response.completed"
            events.append({"type": kind, "response": result, "sequence_number": 3})
        self.events(events)


if __name__ == "__main__":
    serve(Responses)
