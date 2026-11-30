# isort: skip_file
from app import client, login

import asyncio
import json

from api.transfers import _ENVELOPE_LIMIT
from transfers.store import CapacityFull, EntryTooLarge, Store, TRANSFER_MAX_ENTRY_BYTES


# TRF-1
def test_transfers_lifetime_limits_and_lookup():
    headers = {"Authorization": "Bearer " + login()}
    data = {"sentinel": "transfer content"}
    created = client.post("/api/transfers", headers=headers, json={"scope": "conversation", "data": data})
    assert created.status_code == 200, f"case create: {created.status_code}"
    phrase = created.json()["phrase"]
    words = phrase.split("-")
    assert len(words) == 5 and all(words), f"case phrase: {phrase}"
    for case, text in [
        ("original", phrase),
        ("repeat", phrase),
        ("capitalized", phrase.upper()),
        ("spaces", "  ".join(words)),
        ("separator", " / ".join(words)),
    ]:
        response = client.post("/api/transfers/retrieve", headers=headers, json={"phrase": text})
        assert response.status_code == 200, f"case {case}: {response.status_code}"
        body = response.json()
        assert body["scope"] == "conversation" and body["data"]["sentinel"] == data["sentinel"], f"case {case}: {body}"
    errors = []
    for case, request in [
        ("unknown", {"phrase": "unknown unknown unknown unknown unknown"}),
        ("mistyped", {"phrase": "-".join([*words[:-1], words[-1] + "z"])}),
        ("malformed", {"phrase": 5}),
    ]:
        response = client.post("/api/transfers/retrieve", headers=headers, json=request)
        assert response.status_code == 404, f"case {case}: {response.status_code}"
        errors.append(response.json()["detail"]["code"])
    assert len(set(errors)) == 1, f"case lookup errors: {errors}"
    oversized = client.post(
        "/api/transfers", headers=headers, json={"scope": "conversation", "data": {"x": "x" * TRANSFER_MAX_ENTRY_BYTES}}
    )
    assert oversized.status_code == 413, f"case entry limit: {oversized.status_code}"
    declared = client.post(
        "/api/transfers", headers={**headers, "content-length": str(_ENVELOPE_LIMIT + 1)}, content=b"{}"
    )
    assert declared.status_code == 413, f"case declared body: {declared.status_code}"
    raw = json.dumps({"scope": "conversation", "data": {}, "padding": "x" * (_ENVELOPE_LIMIT + 1)}).encode()
    streamed = client.post("/api/transfers", headers=headers, content=iter([raw]))
    assert streamed.status_code == 413, f"case streamed body: {streamed.status_code}"

    async def limits():
        clock = [1000.0]
        store = Store(ttl=10, max_entries=2, max_entry_bytes=20, max_total_bytes=20, now=lambda: clock[0])
        first = await store.create("conversation", {"a": "one"})
        assert await store.retrieve(first["phrase"]), "case live entry"
        clock[0] += 10
        assert await store.retrieve(first["phrase"]) is None, "case expired entry"
        first = await store.create("conversation", {"a": "1"})
        second = await store.create("conversation", {"a": "2"})
        try:
            await store.create("conversation", {})
        except CapacityFull:
            pass
        else:
            assert False, "case count limit"
        clock[0] += 10
        await store.create("conversation", {})
        assert await store.retrieve(first["phrase"]) is None and await store.retrieve(second["phrase"]) is None, (
            "case freed slots"
        )
        try:
            await store.create("conversation", {"x": "a" * 20})
        except EntryTooLarge:
            pass
        else:
            assert False, "case store entry limit"
        budget = Store(max_entries=3, max_entry_bytes=20, max_total_bytes=20)
        await budget.create("conversation", {"x": "a" * 5})
        try:
            await budget.create("conversation", {"x": "b" * 5})
        except CapacityFull:
            pass
        else:
            assert False, "case total budget"
        concurrent = Store(max_entries=2)
        outcomes = await asyncio.gather(
            *(concurrent.create("conversation", {"i": i}) for i in range(4)), return_exceptions=True
        )
        assert sum(isinstance(outcome, dict) for outcome in outcomes) == 2, f"case concurrent capacity: {outcomes}"
        assert sum(isinstance(outcome, CapacityFull) for outcome in outcomes) == 2, (
            f"case concurrent refusals: {outcomes}"
        )

    asyncio.run(limits())
