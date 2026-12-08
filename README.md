# tokenledger

Central tracking of [ccusage](https://github.com/ryoppippi/ccusage) token usage and cost across machines.

Every host runs `ccusage daily --json` on a schedule and POSTs the output to a small serverless ingest
function. The function upserts the data into one SQLite file, `usage.db`. That file can be read publicly,
so any UI can be built separately and only needs to read it. The ingest function can run on AWS,
Cloudflare or GCP. All three follow the same contract, so you can switch a host to another backend by
changing one URL.

```
Linux host ─ cron ──────────┐  bun x ccusage daily --json
Win11 host ─ Task Scheduler ┤  curl POST + per-host bearer token
                            ▼
        ┌──────────── ingest backend (pick one) ────────────┐
        │ aws/         Lambda Function URL  → S3            │
        │ cloudflare/  Worker               → R2            │
        │ gcp/         Cloud Run function   → GCS           │
        └───────────────────────────────────────────────────┘
          token → host;  read usage.db (+version) → upsert → conditional write (retry on conflict)
                            ▼
                  usage.db   (public read-only)
                            ▲
           any UI (sql.js / sql.js-httpvfs, sqlite3 CLI, Grafana, …)
```

## Repo layout

```
schema.sql                  shared: the one schema every backend writes
host_tokens.json            shared: {"<sha256(token)>": "<host>"}; hashes only, safe to commit
core/python/ledger.py       shared by aws + gcp: auth, validation, upsert
client/linux/               cron push script
client/macos/               push script + launchd installer
client/windows/             push script (.cmd) + Task Scheduler installer
scripts/new-host-token.sh   generates a host token and registers its hash
tests/                      unit tests, sample payload, end-to-end smoke test
backends/aws/               Lambda + S3 (SAM)                  ← primary, tested
backends/cloudflare/        Worker + R2 + sql.js (wrangler)    ← tested locally, not deployed
backends/gcp/               Cloud Run function + GCS (gcloud)  ← untested sketch
```

The Python backends' build steps copy `schema.sql`, `host_tokens.json` and `ledger.py` into the deploy
package; those copies are gitignored. The Cloudflare Worker imports the shared files directly.

## The contract (every backend implements this)

```
POST <ingest-url>
Authorization: Bearer <host-token>
Content-Type: application/json

<the unmodified output of `ccusage daily --json`>
```

| Status | Meaning | Client action |
|---|---|---|
| `200 {"host","days","modelRows"}` | stored | — |
| `400` | body isn't ccusage daily JSON | fix the client |
| `401` | unknown token | fix the token |
| `405` | not a POST | — |
| `429` / `503` | busy, or retries ran out | retry (`curl --retry`) |

- **The host's identity comes from its token.** The client never sends a host name. A host can only write its own rows.
- **Upsert only, never delete.** Each host posts its full history once a day. Claude Code deletes transcripts
  after `cleanupPeriodDays` (default 30), so old days eventually stop appearing in a host's output. The
  server keeps them anyway.
- **Conditional write:** read `usage.db` along with its version (ETag or generation), apply the upsert, and
  write back only if the version hasn't changed. On a conflict, reload and redo, up to 5 times.
- **Storage:** one SQLite file, `usage.db`, using [`schema.sql`](schema.sql). It can be read publicly, with
  `Cache-Control: max-age=60` and CORS `GET, HEAD` allowing the `Range` header. No versioning or backups.

The schema mirrors the JSON: one `daily` row per `daily[]` entry, and one `modelBreakdown` row per
`modelBreakdowns[]` entry. Column names are the same as the JSON field names, and `host` is the only
addition. The `raw` column keeps each original day object verbatim, so a ccusage format change never loses data.

## Setup

### 1. Register hosts
```bash
scripts/new-host-token.sh desk-linux      # prints the token; adds its hash to host_tokens.json
scripts/new-host-token.sh laptop-win11
```
Commit `host_tokens.json`, deploy (or redeploy) the backend, and put each token in the `auth-header` file
of that host's clone (see [Install the client](#4-install-the-client)). To revoke a
host, delete its line and redeploy. Host names are visible in the public `usage.db`, so pick neutral ones if that matters.

### 2. Deploy a backend

**AWS** (needs the [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)):
```bash
cd backends/aws
make build && sam deploy --guided --stack-name tokenledger   # first time
make deploy                                                  # afterwards
```
The `IngestUrl` and `DbUrl` outputs are the ingest URL and the public URL of `usage.db`.

**Cloudflare**:
```bash
cd backends/cloudflare && npm install
npx wrangler r2 bucket create tokenledger
sqlite3 /tmp/usage.db < ../../schema.sql                                  # bootstrap an empty db
npx wrangler r2 object put tokenledger/usage.db --file /tmp/usage.db --remote
npx wrangler deploy
```
Make the bucket public through a custom domain; the `r2.dev` URL is rate-limited and only meant for
development. Add a CORS rule allowing `GET, HEAD` from `*` with the `Range` header.

**GCP**:
```bash
cd backends/gcp
make bucket     # one time: bucket, public read, CORS
make deploy
```
Give the function's service account `roles/storage.objectUser` on the bucket.

### 3. Smoke test
```bash
tests/smoke.sh <ingest-url> <token> <db-url>
```
This posts `tests/ccusage-sample.json` and prints the per-host totals from the public `usage.db`. Every
backend must print the same result. Note that it writes the sample data under that token's host, so use a
throwaway token, or delete those rows afterwards.

### 4. Install the client

Each host runs the client straight from its own clone of this repo. The scripts find the repo root from
their own location and read two gitignored files there:

| File | Contents |
|---|---|
| `url` | the ingest URL. To move a host to another backend, change this file. |
| `auth-header` | `Authorization: Bearer <token>`, this host's token |

Don't move or copy the scripts out of the repo; the scheduled job points at the clone.

**Linux (cron)**:
```bash
cd ~/git/tokenledger                         # your clone
echo "https://<ingest-url>/" > url
printf 'Authorization: Bearer %s\n' "<token>" > auth-header
chmod 600 auth-header
client/linux/tokenledger-push.sh             # run once by hand
mkdir -p ~/.cache
( crontab -l 2>/dev/null; echo "$((RANDOM % 60)) 23 * * * $PWD/client/linux/tokenledger-push.sh >> $HOME/.cache/tokenledger-push.log 2>&1" ) | crontab -
```
This runs once a day at 23:xx, a random minute per host. Once a day is enough: every push carries the
host's full history, so a missed run loses nothing and the next one fills the gap. The data lags by up to
a day.

Plain cron doesn't catch up on runs missed while the machine was off. On a machine that's often off at
23:xx, also add a run at boot:
```bash
( crontab -l; echo "@reboot sleep 300 && $PWD/client/linux/tokenledger-push.sh >> $HOME/.cache/tokenledger-push.log 2>&1" ) | crontab -
```

**macOS (launchd)**: needs bun (`curl -fsSL https://bun.sh/install | bash`). `curl` is built in.
```bash
cd ~/git/tokenledger                         # your clone
echo "https://<ingest-url>/" > url
printf 'Authorization: Bearer %s\n' "<token>" > auth-header
chmod 600 auth-header
client/macos/tokenledger-push.sh             # run once by hand
client/macos/install-launchd.sh
```
This runs once a day at 23:xx, a random minute per host, and logs to `~/.cache/tokenledger-push.log`. If the Mac is asleep at that time, launchd runs the job once when it wakes up (missed runs coalesce). A day skipped entirely loses nothing: the next push carries the full history. To force a run, `launchctl kickstart -k "gui/$(id -u)/local.fbjarkes.tokenledger-push"`.

**Windows 11 (Task Scheduler)**: needs bun (`powershell -c "irm bun.sh/install.ps1 | iex"`). `curl.exe` is built in.
```powershell
cd $env:USERPROFILE\git\tokenledger           # your clone
# ASCII, so there's no BOM: a BOM would corrupt the URL and the header
Set-Content url         "https://<ingest-url>/"         -Encoding ascii
Set-Content auth-header "Authorization: Bearer <token>" -Encoding ascii
powershell -ExecutionPolicy Bypass -File client\windows\install-task.ps1
Start-ScheduledTask tokenledger-push      # then check %LOCALAPPDATA%\tokenledger\push.log
```
Keep the clone inside your user profile: its default permissions mean only you (and admins) can read `auth-header`.
- The push script is a `.cmd` file on purpose: PowerShell 5.1 re-encodes a native program's output, which
  would corrupt the JSON.
- The task runs once a day at 23:xx (a random minute per host), without a console window. If the PC was off
  or asleep at that time, it runs as soon as the PC is back.

All three clients pin the ccusage version (`VER`, currently 20.1.2). To upgrade, change it in all three scripts; check the latest with
`bun x ccusage@latest --version`.

## Reading the data

The public `usage.db` URL depends on the backend:
- AWS: `https://tokenledger-<account>-<region>.s3.<region>.amazonaws.com/usage.db`
- Cloudflare: `https://<r2-custom-domain>/usage.db`
- GCP: `https://storage.googleapis.com/tokenledger-<project>/usage.db`

```sql
-- daily cost per host
SELECT period, host, SUM(totalCost) AS cost FROM daily GROUP BY period, host ORDER BY period;

-- cost by model
SELECT modelName, ROUND(SUM(cost), 2) AS cost FROM modelBreakdown GROUP BY modelName ORDER BY cost DESC;

-- this month per host
SELECT host, ROUND(SUM(totalCost), 2) FROM daily WHERE period >= strftime('%Y-%m-01', 'now') GROUP BY host;
```

## Development

```bash
python3 tests/test_ledger.py      # or: pytest tests/
```

## Things to know

- **Cost is an API-price estimate.** On a subscription, it is not what you are billed.
- **Timezones:** each host groups usage into days by its own local timezone. If your hosts are in different
  timezones, check whether ccusage has a `--timezone` option and set it to `UTC` everywhere.
- **Schema changes:** `CREATE TABLE IF NOT EXISTS` won't change an existing table, so a change to
  `schema.sql` also needs an `ALTER TABLE` on each deployed `usage.db`.
- **More local history** (optional): set `"cleanupPeriodDays": 365` in `~/.claude/settings.json` on each
  host. This only matters if you ever need to rebuild the database from the hosts.
- **AWS:**
  - Accounts with the default concurrency quota of 10 can't reserve concurrency, so the deploy fails.
    Remove `ReservedConcurrentExecutions` from the template; the `If-Match` retry still keeps writes correct.
  - If `put_object` rejects `IfMatch`, the boto3 bundled with the Lambda runtime is too old. Add `boto3`
    to `backends/aws/ingest/requirements.txt`.
  - If the Function URL returns 403 even with a valid token, check that the function's resource policy
    allows `lambda:InvokeFunctionUrl` (and `lambda:InvokeFunction`).
- **Cloudflare:** on the free plan a Worker gets about 10 ms of CPU per request, and sql.js may exceed it.
  If you see `exceeded CPU` errors, you need Workers Paid.
- **Running two backends at once** gives two separate databases. Point each host at exactly one `url`.

## License

MIT
