# Proposed AWS fixes (from the adversarial review of `02c3e47`)

These are proposals only. Nothing here has been applied, deployed or validated against AWS (no `sam validate`,
no `aws` calls). The code-side fixes from the same review are on branch `review-hardening`:

| Finding | In code (done on the branch) | AWS side (this doc) |
|---|---|---|
| 1. Public DB exposes more than totals | — | §5 sanitized export |
| 2. Stale client overwrites history | totals-never-decrease check in `ledger.apply` + Worker | §1 versioned backups |
| 3. One token degrades everyone | full payload validation + 2 MiB cap before any S3 I/O | §4 per-host quota |
| 4. Invalid tokens still invoke Lambda | — | §2 budget + kill switch, §3 rate limit before Lambda |
| 5. Smoke test token in argv | `smoke.sh` reads a header file | — |

Already done on `main` (`19c6ffa`): `usage.db` is served through CloudFront + OAC, and the bucket is fully
private. That closed the unbounded S3-egress cost and is the groundwork for §5.

---

## 1. Versioned backups of `usage.db` (finding 2)

Every push writes a new full copy, so S3 versioning gives a free point-in-time history. Expire noncurrent
versions so storage doesn't grow forever. In `backends/aws/template.yaml`, under `DataBucket.Properties`:

```yaml
      VersioningConfiguration:          # every push is a full copy: old versions are the backup
        Status: Enabled
      LifecycleConfiguration:
        Rules:
          - Id: expire-old-db-versions
            Status: Enabled
            NoncurrentVersionExpiration:
              NoncurrentDays: 30
            AbortIncompleteMultipartUpload:
              DaysAfterInitiation: 1
```

Notes:
- `If-Match` conditional writes work with versioning on; no code change is needed.
- Cost: about (pushes per day × DB size × 30) of storage. At 5 hosts × 1 push a day × 1 MB that's 150 MB,
  which costs cents.
- Restore: `aws s3api list-object-versions --bucket … --prefix usage.db`, then `copy-object` the chosen
  `VersionId` back over `usage.db`.
- The Lambda role only has `s3:GetObject`/`PutObject` (no `s3:DeleteObjectVersion`, no
  `s3:PutLifecycleConfiguration`), so a leaked host token can't erase the history. Keep it that way.
- Optional: put a CloudFront invalidation, or a short `MinTTL`, on the restore runbook so a restored file shows up quickly.

## 2. Budget alerts and a kill switch (finding 4)

`AWS::Budgets::Budget` isn't available as a CloudFormation resource in every region (cfn-lint flags it for
eu-north-1), so create the budget once with the CLI rather than in the template:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
EMAIL=you@example.com
n() { printf '{"Notification":{"NotificationType":"%s","ComparisonOperator":"GREATER_THAN","Threshold":%s},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"%s"}]}' "$1" "$2" "$EMAIL"; }
aws budgets create-budget --account-id "$ACCOUNT" \
  --budget '{"BudgetName":"tokenledger","BudgetType":"COST","TimeUnit":"MONTHLY","BudgetLimit":{"Amount":"5","Unit":"USD"}}' \
  --notifications-with-subscribers "[$(n ACTUAL 50),$(n ACTUAL 80),$(n ACTUAL 100),$(n FORECASTED 100)]"
```

Also turn on **Cost Anomaly Detection** (console → Billing → Cost Anomaly Detection) with an email subscription.

Budget data lags by hours, so alerts tell you about spend but don't stop it. Proposed
`scripts/aws-kill-switch.sh`:

```bash
#!/usr/bin/env bash
# Usage: scripts/aws-kill-switch.sh off|on
# off: every ingest call is throttled (throttled calls aren't billed) and CloudFront stops serving usage.db.
# on:  restore the concurrency reservation of 1 and re-enable the distribution (or just `make deploy`).
set -euo pipefail
FN=tokenledger-ingest
STACK=${STACK:-tokenledger}
dist=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='DistributionId'].OutputValue" --output text)
set_enabled() {
  etag=$(aws cloudfront get-distribution-config --id "$dist" --query ETag --output text)
  aws cloudfront get-distribution-config --id "$dist" --query DistributionConfig \
    | python3 -c "import json,sys; c=json.load(sys.stdin); c['Enabled']=$1; print(json.dumps(c))" > /tmp/dist.json
  aws cloudfront update-distribution --id "$dist" --if-match "$etag" --distribution-config file:///tmp/dist.json >/dev/null
}
case ${1:-} in
  off) aws lambda put-function-concurrency --function-name "$FN" --reserved-concurrent-executions 0
       set_enabled False ;;
  on)  aws lambda put-function-concurrency --function-name "$FN" --reserved-concurrent-executions 1
       set_enabled True ;;
  *)   echo "usage: $0 off|on" >&2; exit 1 ;;
esac
```

Later: wire `off` to a budget action (Budget → SNS → small Lambda) so it trips by itself.

## 3. Keep junk traffic away from Lambda (finding 4)

Today the Function URL is `AuthType: NONE`, and the bearer check runs inside the handler, so every 401 is a
billed invocation. `ReservedConcurrentExecutions: 1` bounds the spend (at most about one instance's worth,
roughly $2–4 a day under a nonstop flood), but only if the reservation is actually there.

**3a. Fix the README operator note (do this first).** It currently says to *remove*
`ReservedConcurrentExecutions` on accounts with the default concurrency quota of 10. That removes the cost
cap. Replace it with:

> Accounts with the default concurrency quota of 10 can't reserve concurrency, so the deploy fails. Request
> a Lambda concurrent-executions increase in Service Quotas (it's free and usually approved within a day)
> rather than deleting the line: the reservation of 1 is the Lambda cost cap.

**3b. Rate-limit before Lambda.** Choose one:

| Option | Cost | Client change | Notes |
|---|---|---|---|
| API Gateway HTTP API in front, stage throttling (e.g. rate 1/s, burst 5) | ~$1 per million requests; throttled requests aren't billed | URL only | Simplest. Throttling is per stage, not per IP, so a flood also blocks real pushes during the attack, but pushes retry later |
| CloudFront + WAF rate-based rule (per IP) → Lambda URL with OAC, `AuthType: AWS_IAM` | WAF ~$5–6 a month + per request | URL; POST callers must send `x-amz-content-sha256` | Per-IP limits; reuses the existing distribution. Client change is the catch |
| Keep the Function URL, rely on reserved concurrency 1 + budget + kill switch | $0 | none | Acceptable at this scale if 3a holds and §2 is in place |

Recommendation: the third option now (it's already mostly true), plus §2 and an alarm (below). Move to an
HTTP API if alarms ever fire.

**3c. Alarms (CloudWatch → SNS email):**
- `AWS/Lambda Throttles` for `tokenledger-ingest` > 0 over 5 min
- `AWS/Lambda Invocations` > ~100 per hour (normal is a handful of pushes a day per host)
- `AWS/CloudFront Requests` and `BytesDownloaded` (metrics are in us-east-1) above a few × normal

## 4. Per-host quota (finding 3)

The code now refuses oversized or malformed payloads before downloading `usage.db`, so a bad body costs
one short invocation. A *valid* token can still push valid payloads in a loop, and each one costs a full DB
GET + PUT. Options:

- **Cheap:** a minimum interval per host, e.g. reject with `429` if this host's last accepted push was under
  10 minutes ago. Store `host → lastAccepted` in a tiny separate S3 object (or DynamoDB on-demand item)
  and check it before downloading `usage.db`.
- **Fine as is** at reserved concurrency 1: one host's loop can't use more than one instance, and the
  Throttles/Invocations alarm catches it. The token can then be revoked by removing it from
  `host_tokens.json` and redeploying.

## 5. Sanitized public export (finding 1)

The canonical `usage.db` includes `raw` (the whole submitted day), `metadata` and exact per-day activity
per host. Proposal:

1. Keep `usage.db` private: restrict the CloudFront OAC bucket-policy statement to a new key, `public.db`, instead.
2. After each successful write, the Lambda also writes `public.db`, built from an allowlist:
   `daily(host, period, agent, inputTokens, outputTokens, cacheCreationTokens, cacheReadTokens, totalTokens,
   totalCost, modelsUsed)` and `modelBreakdown` as is. No `raw`, `metadata` or `receivedAt`. Build it in
   `ledger.py` (e.g. `ledger.export_public(src, dst)` with `ATTACH` + `INSERT … SELECT <allowed cols>`) so
   GCP and Cloudflare can reuse it.
3. Grant the Lambda `s3:PutObject` on `public.db`. Change the `DbUrl` output to `/public.db`.
4. Update the viewer (`fbjarkes/tools`, `tokenledger/index.html`): change `DEFAULT_DB_URL`, and check it
   doesn't read `raw`/`metadata` (the viewer doc lists `raw` in its `daily` schema).
5. Optionally pseudonymize host names in the export if they're sensitive.

This is a breaking change for the viewer, so it's left for a coordinated follow-up.
