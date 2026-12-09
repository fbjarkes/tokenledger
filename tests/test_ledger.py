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
    first = ledger.apply(db, "h", days)
    assert ledger.apply(db, "h", days) == first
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
