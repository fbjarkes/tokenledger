"""Backend-independent part of tokenledger ingest: auth, payload validation, SQLite upsert."""
import hashlib
import json
import math
import os
import re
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


# Limits on one upload, checked before any storage I/O. ccusage sends one entry per day with history,
# so a few years of daily use is well under these; anything bigger is a broken or hostile client.
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_DAYS = 1500
MAX_BREAKDOWNS = 50          # models per day
MAX_STR = 200                # agent, modelName, each modelsUsed entry
MAX_DAY_JSON = 16 * 1024     # one day object, as stored in `raw`
MAX_NUM = 1e15               # tokens or dollars; far above any real day
PERIOD_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _num_ok(v):
    """Missing, or a finite non-negative number (bool is not a number here)."""
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)
                         and math.isfinite(v) and 0 <= v <= MAX_NUM)


def _str_ok(v):
    return isinstance(v, str) and 0 < len(v) <= MAX_STR


def _day_ok(d):
    if not isinstance(d, dict) or not isinstance(d.get("period"), str) or not PERIOD_RE.fullmatch(d["period"]):
        return False
    if "agent" in d and not _str_ok(d["agent"]):
        return False
    if not all(_num_ok(d.get(c)) for c in DAILY_NUM):
        return False
    models = d.get("modelsUsed")
    if models is not None and not (isinstance(models, list) and len(models) <= MAX_BREAKDOWNS
                                   and all(_str_ok(m) for m in models)):
        return False
    if d.get("metadata") is not None and not isinstance(d["metadata"], dict):
        return False
    bds = d.get("modelBreakdowns")
    if bds is not None:
        if not isinstance(bds, list) or len(bds) > MAX_BREAKDOWNS:
            return False
        for m in bds:
            if not isinstance(m, dict) or ("modelName" in m and not _str_ok(m["modelName"])):
                return False
            if not all(_num_ok(m.get(c)) for c in BREAKDOWN_NUM):
                return False
    return len(json.dumps(d)) <= MAX_DAY_JSON


def parse_payload(body):
    """Return the `daily` list from ccusage JSON (str or bytes), or None if the body is invalid.

    Validates everything `apply` stores, so a bad payload is refused before the database is fetched.
    """
    if len(body) > MAX_BODY_BYTES:
        return None
    try:
        days = json.loads(body)["daily"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(days, list) or len(days) > MAX_DAYS or not all(_day_ok(d) for d in days):
        return None
    return days


def _json(v):
    return None if v is None else json.dumps(v)


def _less(new, old):
    return (new or 0) < (old or 0)


def apply(db_path: str, host: str, days: list) -> dict:
    """Upsert days into the SQLite file at db_path (created if missing).

    A day whose totalTokens or totalCost would go down is skipped: ccusage totals for a past day only grow,
    so a decrease means a stale or tampered snapshot. Returns {"days", "modelRows", "stale"} written/skipped.
    """
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    con = sqlite3.connect(db_path)
    try:
        con.executescript(SCHEMA)
        written = rows = 0
        stale = []
        with con:  # one transaction
            for day in days:
                key = (host, day["period"], day.get("agent", "all"))
                old = con.execute("SELECT totalTokens, totalCost FROM daily WHERE host=? AND period=? AND agent=?",
                                  key).fetchone()
                if old and (_less(day.get("totalTokens"), old[0]) or _less(day.get("totalCost"), old[1])):
                    stale.append(day["period"])
                    continue
                con.execute(INSERT_DAILY, (*key, *(day.get(c) for c in DAILY_NUM),
                                           _json(day.get("modelsUsed")), _json(day.get("metadata")),
                                           json.dumps(day), now))
                con.execute("DELETE FROM modelBreakdown WHERE host=? AND period=? AND agent=?", key)
                for m in day.get("modelBreakdowns") or []:
                    con.execute(INSERT_BREAKDOWN, (*key, m.get("modelName", "unknown"),
                                                   *(m.get(c) for c in BREAKDOWN_NUM)))
                    rows += 1
                written += 1
    finally:
        con.close()  # default rollback journal: the file holds everything once closed
    return {"days": written, "modelRows": rows, "stale": stale}
