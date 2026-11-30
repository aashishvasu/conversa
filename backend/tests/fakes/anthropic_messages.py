import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "fakes"

from .fake_server import Handler, serve


def research_text(scenario, body):
    system = str(body.get("system", ""))
    if "query reformulation specialist" in system:
        return "[]"
    if "extract factual research notes" in system:
        return json.dumps({"relevant": True, "gist": "Research sentinel evidence", "claims": []})
    if "coordinate an iterative research frontier" in system:
        return json.dumps({"action": "finish", "resolve": [], "prune": [], "add": [], "merge": [], "gaps": []})
    if "Check citations" in system:
        return json.dumps({"valid": True, "corrections": "", "gaps": []})
    if "report sections" in system or "research brief from the evidence" in system:
        prompt = json.dumps(body.get("messages", []))
        if "Gaps" in prompt and "[E1]" not in prompt:
            return "### Gaps\n\nResearch sentinel gap"
        citation = "E999" if scenario == "research_bad_citation" else "E1"
        return f"## Summary\n\nResearch sentinel [{citation}]"
    return "[]"


class Anthropic(Handler):
    def do_POST(self):
        body = self.body()
        scenario = self.scenario(body)
        if scenario == "hosted_search" and not body.get("stream"):
            self.reply(
                {
                    "id": "msg_hosted",
                    "type": "message",
                    "role": "assistant",
                    "model": body.get("model", "fake"),
                    "content": [
                        {
                            "type": "web_search_tool_result",
                            "tool_use_id": "hosted_fake",
                            "content": [
                                {
                                    "type": "web_search_result",
                                    "title": "hosted title sentinel",
                                    "url": "http://8.8.8.8/hosted",
                                    "encrypted_content": "raw-page-sentinel",
                                    "page_age": None,
                                }
                            ],
                        }
                    ],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {
                        "input_tokens": 11,
                        "output_tokens": 7,
                        "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0},
                    },
                }
            )
            return
        if scenario in ("billing", "unavailable", "credit", "invalid_model"):
            status = {"billing": 402, "unavailable": 503, "credit": 402, "invalid_model": 404}[scenario]
            message = "invalid model sentinel" if scenario == "invalid_model" else f"{scenario} sentinel"
            self.reply(
                {"type": "error", "error": {"type": "api_error", "message": message}},
                status=status,
                headers={"x-should-retry": "false", "request-id": "request-id-sentinel"},
            )
            return
        if scenario in ("rate_limit", "authorization"):
            status = 429 if scenario == "rate_limit" else 401
            error_type = "rate_limit_error" if status == 429 else "authentication_error"
            self.reply(
                {"type": "error", "error": {"type": error_type, "message": error_type}},
                status=status,
                headers={"x-should-retry": "false"},
            )
            return
        message = {
            "id": "msg_fake",
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": body.get("model", "fake"),
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 11, "output_tokens": 0},
        }
        events = [{"type": "message_start", "message": message}]
        calls = {
            "tool_call": ("calculator", {"expression": "1+1"}),
            "tool_reasoning": ("calculator", {"expression": "1+1"}),
            "tool_invalid": ("calculator", {"expression": True}),
            "tool_failure": ("calculator", {"expression": "1/0"}),
            "tool_search": ("search_web", {"query": "search sentinel"}),
            "tool_fetch": ("fetch_url", {"url": "http://8.8.8.8/html"}),
            "tool_rejected": ("fetch_url", {"url": "http://127.0.0.1/"}),
        }
        if scenario in calls:
            name, arguments = calls[scenario]
            encoded = json.dumps(arguments)
            index = 1 if scenario == "tool_reasoning" else 0
            if index:
                events.extend(
                    [
                        {
                            "type": "content_block_start",
                            "index": 0,
                            "content_block": {"type": "thinking", "thinking": "", "signature": ""},
                        },
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "thinking_delta", "thinking": "earlier reasoning sentinel"},
                        },
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "signature_delta", "signature": "signature"},
                        },
                        {"type": "content_block_stop", "index": 0},
                    ]
                )
            events.append(
                {
                    "type": "content_block_start",
                    "index": index,
                    "content_block": {"type": "tool_use", "id": "tool_fake", "name": name, "input": {}},
                }
            )
            for part in (encoded[: len(encoded) // 2], encoded[len(encoded) // 2 :]):
                events.append(
                    {
                        "type": "content_block_delta",
                        "index": index,
                        "delta": {"type": "input_json_delta", "partial_json": part},
                    }
                )
        else:
            index = 2 if scenario == "hosted_search" else 1 if scenario == "events" else 0
            if scenario == "hosted_search":
                events.extend(
                    [
                        {
                            "type": "content_block_start",
                            "index": 0,
                            "content_block": {
                                "type": "server_tool_use",
                                "id": "hosted_fake",
                                "name": "web_search",
                                "input": {"query": "hosted query sentinel"},
                            },
                        },
                        {"type": "content_block_stop", "index": 0},
                        {
                            "type": "content_block_start",
                            "index": 1,
                            "content_block": {
                                "type": "web_search_tool_result",
                                "tool_use_id": "hosted_fake",
                                "content": [
                                    {
                                        "type": "web_search_result",
                                        "title": "hosted title sentinel",
                                        "url": "https://example.org/hosted",
                                        "encrypted_content": "raw-page-sentinel",
                                        "page_age": None,
                                    }
                                ],
                            },
                        },
                        {"type": "content_block_stop", "index": 1},
                    ]
                )
            if scenario == "events":
                events.extend(
                    [
                        {
                            "type": "content_block_start",
                            "index": 0,
                            "content_block": {"type": "thinking", "thinking": "", "signature": ""},
                        },
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "thinking_delta", "thinking": "reasoning sentinel"},
                        },
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "signature_delta", "signature": "signature"},
                        },
                        {"type": "content_block_stop", "index": 0},
                    ]
                )
            events.append(
                {"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}}
            )
            brief = {
                "objective": "Research sentinel",
                "deliverable": "Report sentinel",
                "scope": ["Scope sentinel"],
                "constraints": ["Constraint sentinel"],
                "questions": [],
            }
            preparations = {
                "prepare_answer": {"action": "answer", "brief": None},
                "prepare_brief": {"action": "research", "brief": brief},
                "prepare_missing": {
                    "action": "research",
                    "brief": {"objective": "Research sentinel", "deliverable": "Report sentinel"},
                },
                "prepare_many": {
                    "action": "research",
                    "brief": {**brief, "questions": [{"question": "Q", "reason": "R", "default": "D"}] * 4},
                },
                "prepare_stray": {"action": "answer", "brief": None, "stray": True},
            }
            if scenario in ("research_run", "research_live", "research_bad_citation", "research_failure"):
                texts = (research_text(scenario, body),)
            elif scenario in preparations:
                texts = (json.dumps(preparations[scenario]),)
            elif scenario in ("refusal", "content_filter"):
                texts = ("scripted refusal",)
            elif scenario == "utility_title":
                texts = (" \nTitle ", "sentinel \n")
            else:
                texts = ("Alpha\n", "Beta")
            for text in texts:
                events.append(
                    {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": text}}
                )
        if scenario == "mid_stream_error":
            events.append({"type": "error", "error": {"type": "overloaded_error", "message": "scripted error"}})
        elif scenario != "no_terminal":
            reason = {
                "tool_call": "tool_use",
                "output_limit": "max_tokens",
                "refusal": "refusal",
                "content_filter": "refusal",
            }.get(scenario, "tool_use" if scenario in calls else "end_turn")
            events += [
                {
                    "type": "content_block_stop",
                    "index": 2 if scenario == "hosted_search" else 1 if scenario in ("events", "tool_reasoning") else 0,
                },
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": reason, "stop_sequence": None},
                    "usage": {"output_tokens": 7},
                },
                {"type": "message_stop"},
            ]
        pause_after = (
            3
            if scenario == "slow"
            or (scenario == "research_live" and "query reformulation specialist" in str(body.get("system", "")))
            else None
        )
        self.events(events, named=True, pause_after=pause_after)


if __name__ == "__main__":
    serve(Anthropic)
