"""Unit tests for core/python/ledger.py. Run: uv run --no-project --python 3.13 tests/test_ledger.py."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "core", "python"))
import ledger  # noqa: E402

SAMPLE = os.path.join(HERE, "ccusage-sample.json")


def _db():
    return os.path.join(tempfile.mkdtemp(), "usage.db")


def _days():
    return ledger.parse_payload(open(SAMPLE, "rb").read())


def test_upsert_is_idempotent_and_totals_match():
    days, db = _days(), _db()
    first = ledger.apply(db, "h", days)["modelRows"]
    assert ledger.apply(db, "h", days) == {"days": len(days), "modelRows": first, "stale": []}
    con = sqlite3.connect(db)
    total = json.load(open(SAMPLE))["totals"]["totalCost"]
    assert con.execute("SELECT COUNT(*) FROM daily").fetchone()[0] == len(days)
    assert con.execute("SELECT COUNT(*) FROM modelBreakdown").fetchone()[0] == first
    assert abs(con.execute("SELECT SUM(totalCost) FROM daily").fetchone()[0] - total) < 1e-6


def test_days_missing_from_later_post_are_kept():
    days, db = _days(), _db()
    ledger.apply(db, "h", days)
    ledger.apply(db, "h", days[-3:])  # e.g. old transcripts were cleaned up on the host
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM daily").fetchone()[0] == len(days)


def test_hosts_are_separate():
    days, db = _days(), _db()
    ledger.apply(db, "a", days)
    ledger.apply(db, "b", days[:1])
    rows = dict(sqlite3.connect(db).execute("SELECT host, COUNT(*) FROM daily GROUP BY host"))
    assert rows == {"a": len(days), "b": 1}


def test_parse_payload_rejects_garbage():
    for body in (b"", b"not json", b"[]", b'{"daily": 1}', b'{"daily": [{"nope": 1}]}', b'{"x": []}'):
        assert ledger.parse_payload(body) is None, body
    assert ledger.parse_payload(b'{"daily": []}') == []


def test_stale_day_does_not_overwrite_newer_totals():
    days, db = _days(), _db()
    ledger.apply(db, "h", days)
    old = json.loads(json.dumps(days[1]))
    old["totalTokens"] -= 1                     # an earlier snapshot of the same day
    old["modelBreakdowns"] = []
    assert ledger.apply(db, "h", [old]) == {"days": 0, "modelRows": 0, "stale": [old["period"]]}
    cheaper = dict(days[1], totalCost=0)        # same tokens, cost zeroed
    assert ledger.apply(db, "h", [cheaper])["stale"] == [old["period"]]
    con = sqlite3.connect(db)
    assert con.execute("SELECT totalTokens, totalCost FROM daily WHERE period=?",
                       (old["period"],)).fetchone() == (days[1]["totalTokens"], days[1]["totalCost"])
    assert con.execute("SELECT COUNT(*) FROM modelBreakdown WHERE period=?", (old["period"],)).fetchone()[0] > 0
    grown = dict(days[1], totalTokens=days[1]["totalTokens"] + 5)
    assert ledger.apply(db, "h", [grown])["days"] == 1


def test_parse_payload_limits():
    good = json.loads(open(SAMPLE).read())["daily"][1]

    def body(**changes):
        return json.dumps({"daily": [dict(good, **changes)]})

    assert ledger.parse_payload(body()) is not None
    bad = [
        dict(period="yesterday"),
        dict(period="2026-11-05; DROP"),
        dict(agent=""),
        dict(agent="x" * (ledger.MAX_STR + 1)),
        dict(totalTokens="100"),
        dict(totalTokens=-1),
        dict(totalTokens=True),
        dict(totalCost=float("inf")),
        dict(totalTokens=10 ** 16),
        dict(modelsUsed="claude"),
        dict(modelsUsed=[1]),
        dict(metadata=[1, 2]),
        dict(modelBreakdowns={"a": 1}),
        dict(modelBreakdowns=[{"modelName": "m"}] * (ledger.MAX_BREAKDOWNS + 1)),
        dict(modelBreakdowns=[{"modelName": "m", "cost": "1"}]),
        dict(modelBreakdowns=[{"modelName": 5}]),
        dict(modelBreakdowns=["m"]),
        dict(padding="x" * ledger.MAX_DAY_JSON),
    ]
    for changes in bad:
        assert ledger.parse_payload(body(**changes)) is None, changes
    too_many = json.dumps({"daily": [dict(good, period=f"2026-01-{i:02d}") for i in range(ledger.MAX_DAYS + 1)]})
    assert ledger.parse_payload(too_many) is None
    assert ledger.parse_payload(b" " * (ledger.MAX_BODY_BYTES + 1)) is None
    assert ledger.parse_payload("[" * 100000) is None


def test_host_for_auth():
    token = "s3cret"
    digest = hashlib.sha256(token.encode()).hexdigest()
    ledger.HOST_TOKENS[digest] = "desk"
    try:
        assert ledger.host_for_auth(f"Bearer {token}") == "desk"
        assert ledger.host_for_auth(f"Bearer {token}x") is None
        assert ledger.host_for_auth(token) is None
        assert ledger.host_for_auth("") is None
    finally:
        ledger.HOST_TOKENS.pop(digest)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
