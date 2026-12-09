import json
import os
import time

import functions_framework
from google.api_core.exceptions import PreconditionFailed
from google.cloud import storage

import ledger

DB_KEY = os.environ.get("DB_KEY", "usage.db")
LOCAL = "/tmp/usage.db"
bucket = storage.Client().bucket(os.environ["BUCKET"])


def download():
    """Fetch usage.db into /tmp. Returns its generation, or 0 if it doesn't exist yet."""
    blob = bucket.get_blob(DB_KEY)
    if blob is None:
        if os.path.exists(LOCAL):
            os.remove(LOCAL)
        return 0
    blob.download_to_filename(LOCAL, if_generation_match=blob.generation)
    return blob.generation


def upload(generation):
    blob = bucket.blob(DB_KEY)
    blob.cache_control = "max-age=60"           # GCS defaults public objects to max-age=3600
    blob.upload_from_filename(LOCAL, content_type="application/vnd.sqlite3",
                              if_generation_match=generation)


def reply(code, body):
    return json.dumps(body), code, {"content-type": "application/json"}


@functions_framework.http
def handler(request):
    if request.method != "POST":
        return reply(405, {"error": "POST only"})
    host = ledger.host_for_auth(request.headers.get("Authorization", ""))
    if not host:
        return reply(401, {"error": "unauthorized"})
    if (request.content_length or 0) > ledger.MAX_BODY_BYTES:
        return reply(413, {"error": "payload too large"})
    days = ledger.parse_payload(request.get_data())
    if days is None:
        return reply(400, {"error": "expected `ccusage daily --json` output"})

    for attempt in range(5):
        try:
            gen = download()
            result = {"host": host, **ledger.apply(LOCAL, host, days)}
            upload(gen)
            return reply(200, result)
        except PreconditionFailed:
            time.sleep(0.2 * 2 ** attempt)       # someone else wrote first; reload and redo
    return reply(503, {"error": "write contention, retry later"})
