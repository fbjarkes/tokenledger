import base64
import json
import os
import time

import boto3
from botocore.exceptions import ClientError

import ledger

BUCKET = os.environ["BUCKET"]
DB_KEY = os.environ.get("DB_KEY", "usage.db")
LOCAL = "/tmp/usage.db"
s3 = boto3.client("s3")


def resp(code, body):
    return {"statusCode": code, "headers": {"content-type": "application/json"},
            "body": json.dumps(body)}


def download():
    """Fetch usage.db into /tmp. Returns its ETag, or None if it doesn't exist yet."""
    try:
        obj = s3.get_object(Bucket=BUCKET, Key=DB_KEY)
    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchKey":
            if os.path.exists(LOCAL):
                os.remove(LOCAL)
            return None
        raise
    with open(LOCAL, "wb") as f:
        f.write(obj["Body"].read())
    return obj["ETag"]


def upload(etag):
    cond = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
    with open(LOCAL, "rb") as f:
        s3.put_object(Bucket=BUCKET, Key=DB_KEY, Body=f,
                      ContentType="application/vnd.sqlite3",
                      CacheControl="max-age=60", **cond)


def handler(event, context):
    if event.get("requestContext", {}).get("http", {}).get("method") != "POST":
        return resp(405, {"error": "POST only"})
    # Function URL lower-cases header names
    host = ledger.host_for_auth((event.get("headers") or {}).get("authorization", ""))
    if not host:
        return resp(401, {"error": "unauthorized"})

    body = event.get("body") or ""
    if len(body) > ledger.MAX_BODY_BYTES * 4 // 3 + 4:   # base64 upper bound; checked again after decoding
        return resp(413, {"error": "payload too large"})
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body)
    days = ledger.parse_payload(body)
    if days is None:
        return resp(400, {"error": "expected `ccusage daily --json` output"})

    for attempt in range(5):
        etag = download()
        result = {"host": host, **ledger.apply(LOCAL, host, days)}
        try:
            upload(etag)
            print(json.dumps({**result, "attempt": attempt}))
            return resp(200, result)
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("PreconditionFailed", "ConditionalRequestConflict"):
                raise
            time.sleep(0.2 * 2 ** attempt)  # someone else wrote first; reload and redo
    return resp(503, {"error": "write contention, retry later"})
