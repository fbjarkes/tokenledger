"""Backend-independent part of tokenledger ingest: auth, payload validation, SQLite upsert."""
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))


def _shared(name):
    """Deployed: the build copies shared files next to this module. In the repo: they live at the root."""
    for path in (os.path.join(_HERE, name), os.path.join(_HERE, "..", "..", name)):
        if os.path.exists(path):
            return path
    raise FileNotFoundError(name)


with open(_shared("schema.sql")) as f:
    SCHEMA = f.read()
with open(_shared("host_tokens.json")) as f:
    HOST_TOKENS = json.load(f)

DAILY_NUM = ("inputTokens", "outputTokens", "cacheCreationTokens", "cacheReadTokens",
             "totalTokens", "totalCost")
BREAKDOWN_NUM = ("inputTokens", "outputTokens", "cacheCreationTokens", "cacheCreation1hTokens",
                 "cacheReadTokens", "cost", "storedCost")
DAILY_COLS = ("host", "period", "agent", *DAILY_NUM, "modelsUsed", "metadata", "raw", "receivedAt")
BREAKDOWN_COLS = ("host", "period", "agent", "modelName", *BREAKDOWN_NUM)


def _sql_insert(table, cols):
    return f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"


INSERT_DAILY = _sql_insert("daily", DAILY_COLS)
INSERT_BREAKDOWN = _sql_insert("modelBreakdown", BREAKDOWN_COLS)


def host_for_auth(authorization: str):
    """Map an Authorization header to a host name, or None if the token is unknown."""
    if not authorization.startswith("Bearer "):
        return None
    # The lookup is by hash, so its timing reveals nothing useful about the token.
    return HOST_TOKENS.get(hashlib.sha256(authorization[7:].strip().encode()).hexdigest())


def parse_payload(body):
    """Return the `daily` list from ccusage JSON (str or bytes), or None if the body is invalid."""
    try:
        days = json.loads(body)["daily"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(days, list) or not all(
            isinstance(d, dict) and isinstance(d.get("period"), str) for d in days):
        return None
    return days


def _json(v):
    return None if v is None else json.dumps(v)


def apply(db_path: str, host: str, days: list) -> int:
    """Upsert days into the SQLite file at db_path (created if missing). Returns the number of breakdown rows written."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    con = sqlite3.connect(db_path)
    try:
        con.executescript(SCHEMA)
        rows = 0
        with con:  # one transaction
            for day in days:
                key = (host, day["period"], day.get("agent", "all"))
                con.execute(INSERT_DAILY, (*key, *(day.get(c) for c in DAILY_NUM),
                                           _json(day.get("modelsUsed")), _json(day.get("metadata")),
                                           json.dumps(day), now))
                con.execute("DELETE FROM modelBreakdown WHERE host=? AND period=? AND agent=?", key)
                for m in day.get("modelBreakdowns") or []:
                    con.execute(INSERT_BREAKDOWN, (*key, m.get("modelName", "unknown"),
                                                   *(m.get(c) for c in BREAKDOWN_NUM)))
                    rows += 1
    finally:
        con.close()  # default rollback journal: the file holds everything once closed
    return rows
