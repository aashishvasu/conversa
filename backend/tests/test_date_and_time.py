# isort: skip_file
import app  # noqa: F401

import asyncio
import json

from tools.conversa_tool import ToolCall, execute_tool
from tools.temporal import DATETIME_TOOL


def datetime_call(arguments):
    result = asyncio.run(execute_tool(DATETIME_TOOL, ToolCall("test", "datetime", arguments)))
    return result, json.loads(result.content)


# TOOL-3
def test_date_and_time_operations_and_refusals():
    for case, arguments, field, expected in [
        (
            "named zone",
            {"action": "add", "timezone": "Asia/Kolkata", "datetime": "2025-01-01T00:00:00Z", "hours": 0},
            "utc_offset",
            "+05:30",
        ),
        (
            "local time",
            {
                "action": "difference",
                "timezone": "Asia/Kolkata",
                "datetime": "2025-01-01T00:00:00",
                "target": "2024-12-31T18:30:00Z",
            },
            "seconds",
            0,
        ),
        (
            "signed difference",
            {"action": "difference", "datetime": "2025-01-02T02:03:04Z", "target": "2025-01-01T00:00:00Z"},
            "seconds",
            -93784,
        ),
        (
            "elapsed DST",
            {
                "action": "add",
                "timezone": "America/New_York",
                "datetime": "2025-03-08T12:00:00",
                "mode": "elapsed",
                "days": 1,
            },
            "time",
            "13:00:00",
        ),
        (
            "calendar DST",
            {
                "action": "add",
                "timezone": "America/New_York",
                "datetime": "2025-03-08T12:00:00",
                "mode": "calendar",
                "days": 1,
            },
            "time",
            "12:00:00",
        ),
        ("month clamp leap", {"action": "add", "datetime": "2024-01-31T10:00:00", "months": 1}, "date", "2024-02-29"),
        (
            "month clamp ordinary",
            {"action": "add", "datetime": "2025-01-31T10:00:00", "months": 1},
            "date",
            "2025-02-28",
        ),
        ("year clamp", {"action": "add", "datetime": "2024-02-29T10:00:00", "years": 1}, "date", "2025-02-28"),
        (
            "DST repeated",
            {"action": "add", "timezone": "America/New_York", "datetime": "2025-11-02T01:30:00", "hours": 0},
            "utc_offset",
            "-04:00",
        ),
        (
            "DST gap",
            {
                "action": "add",
                "timezone": "America/New_York",
                "datetime": "2025-03-08T02:30:00",
                "mode": "calendar",
                "days": 1,
            },
            "time",
            "03:30:00",
        ),
    ]:
        result, data = datetime_call(arguments)
        assert not result.error, f"case {case}: {data}"
        assert data[field] == expected, f"case {case}: {data}"
        if case == "signed difference":
            for field, expected in [("sign", -1), ("days", 1), ("hours", 2), ("minutes", 3), ("remaining_seconds", 4)]:
                assert data[field] == expected, f"case {case} {field}: {data}"
    for case, arguments in [
        ("unknown zone", {"timezone": "No/Such_Zone"}),
        ("empty zone", {"timezone": ""}),
        ("overlong zone", {"timezone": "A" * 300}),
        ("mixed units", {"action": "add", "datetime": "2025-01-01", "months": 1, "hours": 1}),
        ("fractional calendar", {"action": "add", "datetime": "2025-01-01", "mode": "calendar", "days": 0.5}),
        ("out of range", {"action": "add", "datetime": "9999-12-31", "years": 1}),
        ("invalid date", {"action": "add", "datetime": "not-a-date", "days": 1}),
    ]:
        result, data = datetime_call(arguments)
        assert result.error and "error" in data, f"case {case}: {data}"
