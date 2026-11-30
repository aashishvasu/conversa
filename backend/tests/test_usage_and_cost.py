# isort: skip_file
import app  # noqa: F401

import math

from providers import Spend, cost


# USE-3
def test_spend_accumulates_by_model_and_marks_unpriced():
    spend = Spend()
    calls = [
        ("claude-sonnet-5", 120000, 30000, 5000, 3000),
        ("claude-sonnet-5", 60000, 10000, 2000, 1000),
        ("anthropic/unpublished-test-model", 90000, 15000, 0, 0),
    ]
    for model, input_tokens, output_tokens, read, write in calls:
        spend.add(model, input_tokens, output_tokens, read, write)
    report = spend.as_dict()
    for model in {call[0] for call in calls}:
        entries = [call for call in calls if call[0] == model]
        row = report["models"][model]
        for index, field in enumerate(("input", "output", "cache_read", "cache_write"), start=1):
            assert row[field] == sum(int(call[index]) for call in entries), f"case {model} {field}: {row}"
        assert row["calls"] == len(entries), f"case {model} calls: {row}"
        expected = sum(cost("anthropic", model.rpartition("/")[2], *call[1:])[0] for call in entries)
        assert math.isclose(row["usd"], round(expected, 4), abs_tol=0.00001), f"case {model} cost: {row}"
        assert row["unpriced"] == (len(entries) if "unpublished" in model else 0), f"case {model} unpriced: {row}"
    for field in ("calls", "input", "output", "cache_read", "cache_write", "unpriced"):
        assert report[field] == sum(row[field] for row in report["models"].values()), f"case total {field}: {report}"
    assert math.isclose(report["usd"], sum(row["usd"] for row in report["models"].values()), abs_tol=0.0001), (
        f"case total cost: {report}"
    )
