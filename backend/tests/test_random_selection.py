# isort: skip_file
import app  # noqa: F401

import asyncio
import json
from collections import Counter

from tools.conversa_tool import ToolCall, execute_tool
from tools.random_tool import MAX_COUNT, MAX_ITEMS, RANDOM_TOOL


def random_call(arguments):
    result = asyncio.run(execute_tool(RANDOM_TOOL, ToolCall("test", "random", arguments)))
    return result, json.loads(result.content)


# TOOL-2
def test_random_selection_and_refusals():
    items = ["red", "green", "blue", "gold"]
    original = items.copy()
    for case, arguments in [
        ("integers", {"action": "integers", "start": 1, "end": 6, "count": 5, "seed": 13}),
        ("equal inclusive bounds", {"action": "integers", "start": 4, "end": 4, "count": 2, "seed": 13}),
        ("sample distinct", {"action": "sample", "items": items, "count": 4, "seed": 13}),
        ("sample replacement", {"action": "sample", "items": ["only"], "count": 3, "replacement": True, "seed": 13}),
        ("shuffle", {"action": "shuffle", "items": items, "seed": 13}),
    ]:
        try:
            result, data = random_call(arguments)
            again, repeated = random_call(arguments)
        except ValueError as error:
            assert False, f"case {case}: {error}"
        assert result.error is None and again.error is None, f"case {case}: {data}"
        assert data["seeded"] and repeated["seeded"], f"case {case} seeded marker: {data}"
        key = "shuffled" if case == "shuffle" else "results"
        assert data[key] == repeated[key], f"case {case} repeatability: {data}, {repeated}"
        if case in ("integers", "equal inclusive bounds"):
            assert len(data[key]) == arguments["count"], f"case {case} count: {data}"
            assert all(arguments["start"] <= value <= arguments["end"] for value in data[key]), (
                f"case {case} bounds: {data}"
            )
        elif case == "sample distinct":
            assert len(data[key]) == len(items) and set(data[key]) == set(items), f"case {case}: {data}"
        elif case == "sample replacement":
            assert len(data[key]) == 3 and len(set(data[key])) == 1, f"case {case}: {data}"
        else:
            assert Counter(data[key]) == Counter(items), f"case {case}: {data}"
        assert items == original, f"case {case} input changed: {items}"
    for case, arguments in [
        ("oversized sample", {"action": "sample", "items": [1], "count": 2}),
        ("reversed bounds", {"action": "integers", "start": 2, "end": 1}),
        ("zero count", {"action": "integers", "end": 1, "count": 0}),
        ("oversized count", {"action": "integers", "end": 1, "count": MAX_COUNT + 1}),
        ("oversized list", {"action": "shuffle", "items": [1] * (MAX_ITEMS + 1)}),
        ("nested item", {"action": "shuffle", "items": [[1]]}),
        ("boolean item", {"action": "shuffle", "items": [True]}),
        ("foreign field", {"action": "integers", "end": 3, "items": [1]}),
    ]:
        result, data = random_call(arguments)
        assert result.error and "error" in data, f"case {case}: {data}"
