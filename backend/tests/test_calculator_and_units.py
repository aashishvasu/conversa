"""tools: what the calculator tool answers and what it refuses."""

import asyncio
import json
import math

from tools.calculator import CALCULATOR_TOOL, MAX_EXPRESSION_LENGTH
from tools.conversa_tool import ToolCall, execute_tool


def calculate(arguments: dict) -> tuple[dict, str | None]:
    """Run one calculator call the way the tool loop does; return its content and its error code."""
    result = asyncio.run(execute_tool(CALCULATOR_TOOL, ToolCall("call-1", "calculator", arguments)))
    return json.loads(result.content), result.error


def convert(value: float, from_unit: str, to_unit: str) -> dict:
    return {"value": value, "from_unit": from_unit, "to_unit": to_unit}


# TOOL-1
def test_calculator_answers_math_and_conversions_and_refuses_the_rest():
    answered = {
        "operators": ({"expression": "(2 + 3) * 4 - 10 / 4"}, "result", 17.5),
        "power and modulo": ({"expression": "2 ** 10 % 1000"}, "result", 24),
        "constant": ({"expression": "pi"}, "result", math.pi),
        "function": ({"expression": "sqrt(16)"}, "result", 4.0),
        "length": (convert(1.0, "km", "m"), "value", 1000.0),
        "mass": (convert(1.0, "kg", "g"), "value", 1000.0),
        "duration": (convert(2.0, "h", "min"), "value", 120.0),
        "speed": (convert(36.0, "km/h", "m/s"), "value", 10.0),
        "area": (convert(1.0, "km2", "m2"), "value", 1e6),
        "volume": (convert(1.0, "L", "ml"), "value", 1000.0),
        "pressure": (convert(1.0, "bar", "kPa"), "value", 100.0),
        "energy": (convert(1.0, "kWh", "kJ"), "value", 3600.0),
        "temperature": (convert(100.0, "C", "F"), "value", 212.0),
        "byte to bit": (convert(1.0, "GB", "Gb"), "value", 8.0),
        "IEC to SI prefix": (convert(1.0, "KiB", "kB"), "value", 1.024),
    }
    for case, (arguments, field, expected) in answered.items():
        content, error = calculate(arguments)
        assert error is None, f"case {case}: {arguments} was refused: {content}"
        assert math.isclose(content[field], expected), (
            f"case {case}: {arguments} gave {content[field]}, expected {expected}"
        )

    refused = {
        "overflow": {"expression": "99 ** 1000"},
        "division by zero": {"expression": "1 / 0"},
        "factorial past the bound": {"expression": "factorial(100000)"},
        "boolean operand": {"expression": "True + 1"},
        "code-execution attempt": {"expression": "__import__('os').system('echo hi')"},
        "over-complex expression": {"expression": "+".join(["1"] * 400)},
        "over-long expression": {"expression": "1" * (MAX_EXPRESSION_LENGTH + 1)},
        "empty expression": {"expression": ""},
        "expression mixed with a conversion": {"expression": "1 + 1", **convert(1.0, "m", "km")},
        "ambiguous unit": convert(1.0, "gal", "L"),
        "incompatible categories": convert(1.0, "m", "kg"),
        "non-finite value": convert(float("inf"), "m", "km"),
        "overflowing result": convert(1e300, "km", "nm"),
    }
    for case, arguments in refused.items():
        content, error = calculate(arguments)
        assert error and "error" in content, f"case {case}: {arguments} should have been refused, gave {content}"
