# tokenledger

Central tracking of [ccusage](https://github.com/ryoppippi/ccusage) token usage and cost across machines.

Every host runs `ccusage daily --json` once a day and POSTs the output to a small serverless ingest
function. The function upserts the data into one SQLite file, `usage.db`. That file can be read publicly,
so any UI can be built separately and only needs to read it.

## Two parts: which one do you need?

| | **Part 1: Push usage from a host** | **Part 2: Run the ingest service** |
|---|---|---|
| What | A daily cron job (Linux), launchd agent (macOS) or scheduled task (Windows) that sends this machine's usage | The serverless backend (AWS Lambda + S3) that receives the pushes and stores `usage.db` |
| How often | Once per machine. **This is the common case.** | Once to deploy. After that, only to register or revoke hosts, or to change the backend |
| Needs | A clone of this repo, `bun`, `curl`, the ingest URL, and a token for this host | Cloud credentials (AWS `dev` profile), SAM CLI, [uv](https://docs.astral.sh/uv/), `openssl` |
| Touches | Two gitignored files in the clone (`url`, `auth-header`), plus the crontab, launchd or Task Scheduler | `host_tokens.json`, `backends/`, the cloud account |

> **For coding agents:** if you were asked to "set up tokenledger" or "start pushing usage" on a machine,
> you want **Part 1** only. Do not deploy or modify `backends/` unless explicitly asked. Part 1 can't
> create a token on its own: the token comes from whoever runs Part 2
> ([Register a new host](#register-a-new-host)). If you don't have one, stop and ask for it.

---

# Part 1: Push usage from a host

### Before you start

You need three things:

| Item | Where it comes from |
|---|---|
| **Host name** | Your choice, e.g. `laptop-debian`. It is stored in the public `usage.db`. |
| **Ingest URL** | The same for every host. Copy the `url` file from a host that already pushes, or ask the operator (it is the `IngestUrl` output of the stack). |
| **Token** | Made for this host by the operator with `scripts/new-host-token.sh <host-name>`, followed by a redeploy (see [Part 2](#register-a-new-host)). Move it privately, e.g. over `ssh`/`scp` or with a password manager; never commit it or paste it into chat. |

The push script runs straight from the clone and reads two gitignored files at its root:

| File | Contents |
|---|---|
| `url` | the ingest URL, on one line |
| `auth-header` | `Authorization: Bearer <token>`, this host's token |

Don't move or copy the scripts out of the clone, because the scheduled job points at it.

## Linux (cron)

**1. Install the prerequisites:**
```bash
sudo apt install -y git curl unzip
curl -fsSL https://bun.sh/install | bash    # installs to ~/.bun/bin; the push script adds that to PATH
```

**2. Clone the repo:**
```bash
git clone https://github.com/fbjarkes/tokenledger.git ~/git/tokenledger
cd ~/git/tokenledger
```

**3. Write the two config files:**
```bash
echo "<ingest-url>" > url
read -rsp 'token: ' t && (umask 077; printf 'Authorization: Bearer %s\n' "$t" > auth-header); unset t; echo
```
`read -s` keeps the token out of your shell history, and `umask 077` creates the file readable only by you.

**4. Push once by hand:**
```bash
client/linux/tokenledger-push.sh
```
Expect `{"host": "<host-name>", "days": …, "modelRows": …}`. If you get anything else, see
[Troubleshooting](#troubleshooting).

**5. Install the daily cron job,** at 23:xx with a random minute per host:
```bash
mkdir -p ~/.cache
( crontab -l 2>/dev/null; echo "$((RANDOM % 60)) 23 * * * $HOME/git/tokenledger/client/linux/tokenledger-push.sh >> $HOME/.cache/tokenledger-push.log 2>&1" ) | crontab -
crontab -l | grep tokenledger               # check: exactly one line
```

**6. (Optional) Add a run at boot** for machines that are often off in the evening, because plain cron doesn't
catch up on missed runs:
```bash
( crontab -l; echo "@reboot sleep 300 && $HOME/git/tokenledger/client/linux/tokenledger-push.sh >> $HOME/.cache/tokenledger-push.log 2>&1" ) | crontab -
```

**7. Check it the day after:**
```bash
tail ~/.cache/tokenledger-push.log
```

## macOS (launchd)

`curl` is built into macOS.

**1. Install bun:**
```bash
curl -fsSL https://bun.sh/install | bash
```

**2. Clone the repo:**
```bash
git clone https://github.com/fbjarkes/tokenledger.git ~/git/tokenledger
cd ~/git/tokenledger
```

**3. Write the two config files:**
```bash
echo "<ingest-url>" > url
read -rsp 'token: ' t && (umask 077; printf 'Authorization: Bearer %s\n' "$t" > auth-header); unset t; echo
```
`read -s` keeps the token out of your shell history, and `umask 077` creates the file readable only by you.

**4. Push once by hand:**
```bash
client/macos/tokenledger-push.sh
```

**5. Install the daily launchd job:**
```bash
client/macos/install-launchd.sh
```
This runs once a day at 23:xx, a random minute per host, and logs to `~/.cache/tokenledger-push.log`. If the
Mac is asleep at that time, launchd runs the job once when it wakes up (missed runs coalesce). To force a run:
`launchctl kickstart -k "gui/$(id -u)/local.fbjarkes.tokenledger-push"`.

## Windows 11 (Task Scheduler)

`curl.exe` is built into Windows 11. In PowerShell:

**1. Install bun and git:**
```powershell
powershell -c "irm bun.sh/install.ps1 | iex"
winget install --id Git.Git -e
```

**2. Clone the repo inside your user profile.** Its default permissions mean only you (and admins) can
read `auth-header`.
```powershell
git clone https://github.com/fbjarkes/tokenledger.git $env:USERPROFILE\git\tokenledger
cd $env:USERPROFILE\git\tokenledger
```

**3. Write the two config files as ASCII.** A BOM would corrupt the URL and the header.
```powershell
Set-Content url         "<ingest-url>"                  -Encoding ascii
Set-Content auth-header "Authorization: Bearer <token>" -Encoding ascii
```

**4. Push once by hand:**
```powershell
cmd /c client\windows\tokenledger-push.cmd
Get-Content $env:LOCALAPPDATA\tokenledger\push.log -Tail 5
```
Expect `{"host": "<host-name>", "days": …}` in the log.

**5. Install the daily scheduled task:**
```powershell
powershell -ExecutionPolicy Bypass -File client\windows\install-task.ps1
Get-ScheduledTask tokenledger-push           # check: State = Ready
```
The task runs once a day at 23:xx (a random minute per host), without a console window. If the PC was off
or asleep at that time, it runs as soon as the PC is back.

The push script is a `.cmd` file on purpose: PowerShell 5.1 re-encodes a native program's output, which
would corrupt the JSON.

## Troubleshooting

| You see | Cause | Fix |
|---|---|---|
| `curl: (22) … 401` | The token is unknown to the backend | Check `auth-header` for typos. Ask the operator whether the host was registered **and redeployed** |
| `curl: (22) … 400` | ccusage output isn't the expected JSON | Run `bun x ccusage@<VER> daily --json` by hand and look at the output |
| `bun: command not found` | bun isn't installed, or not in `~/.bun/bin` | Redo step 1 |
| `cat: …/url: No such file` | Config files are missing | Redo step 3 in the clone's root |
| `curl: (22) … 429` / `503` | Backend busy | Nothing to do: curl already retried, and the next daily run resends everything |
| Log is empty the next day | Cron didn't run, or the machine was off at 23:xx | `crontab -l`; add the `@reboot` line (Linux step 6) |

## Updating, moving, removing

- **Update the scripts:** `git -C ~/git/tokenledger pull`. Your `url` and `auth-header` files are untouched, because they're gitignored.
- **Point the host at another backend:** change `url`. The host also needs a token for that backend.
- **Stop pushing (Linux):** `crontab -l | grep -v tokenledger-push | crontab -`.
- **Stop pushing (macOS):** `launchctl bootout "gui/$(id -u)/local.fbjarkes.tokenledger-push"`, then delete `~/Library/LaunchAgents/local.fbjarkes.tokenledger-push.plist`.
- **Stop pushing (Windows):** `Unregister-ScheduledTask tokenledger-push -Confirm:$false`.
- **Revoke the host:** the operator does this in Part 2. Data already stored stays in `usage.db`.

## Why once a day is enough

Every push carries the host's full local history, and the server only upserts. A missed run therefore loses
nothing: the next run fills the gap. The only cost is that the data lags by up to a day.

One limit: Claude Code deletes transcripts after `cleanupPeriodDays` (default 30). A host that stays offline
longer than that can no longer resend those days. To keep more local history, set
`"cleanupPeriodDays": 365` in `~/.claude/settings.json`.

All three client scripts pin the ccusage version (`VER`, currently 20.1.2). To upgrade, change it in all
three scripts; check the latest with `bun x ccusage@latest --version`.

---

# Part 2: Run the ingest service

The operator's side. You need cloud credentials (for AWS: the `dev` profile), the SAM CLI, and
[uv](https://docs.astral.sh/uv/) (`scripts/new-host-token.sh` runs its Python through `uv run`; uv picks or downloads
an interpreter itself).

```
Linux host ─ cron ──────────┐
macOS host ─ launchd ───────┤  bun x ccusage daily --json
Win11 host ─ Task Scheduler ┤  curl POST + per-host bearer token
                            ▼
        ┌──────────── ingest backend (pick one) ────────────┐
        │ aws/         Lambda Function URL  → S3            │
        │ cloudflare/  Worker               → R2            │
        │ gcp/         Cloud Run function   → GCS           │
        └───────────────────────────────────────────────────┘
          token → host;  read usage.db (+version) → upsert → conditional write (retry on conflict)
                            ▼
                  usage.db   (public read-only; AWS: via CloudFront)
                            ▲
           any UI (sql.js / sql.js-httpvfs, sqlite3 CLI, Grafana, …)
```

The ingest function can run on AWS, Cloudflare or GCP. All three follow the same [contract](#the-contract),
so a host can be moved to another backend by changing its `url`. **AWS is the deployed, tested one.**

## Register a new host

This is the most common operator task. Run it on a machine that can deploy the backend:

```bash
cd ~/git/tokenledger
scripts/new-host-token.sh <host-name>       # prints the token; adds its hash to host_tokens.json
cd backends/aws && make deploy && cd ../..  # the Lambda only accepts tokens present at deploy time
git commit -am "Register <host-name> host" && git push
```

Then give the printed token to the new host privately, along with the ingest URL. It goes into the host's
`auth-header` file ([Part 1](#before-you-start)). The token isn't stored anywhere else; if it's lost, rotate it.

- **Revoke a host:** delete its line from `host_tokens.json`, then `make deploy` and commit.
- **Rotate a token:** delete the line, run `scripts/new-host-token.sh <host-name>` again, then redeploy and
  update the host's `auth-header`.
- **Host names are public** in `usage.db`. Pick neutral ones if that matters.
- **Committing `host_tokens.json` is safe:** it holds only SHA-256 hashes of 256-bit random tokens.

## First-time deploy

### AWS (primary)

Needs the [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
and an identity that can create IAM roles named `tokenledger-*`.
```bash
cd backends/aws
make build && sam deploy --guided --stack-name tokenledger   # first time
make deploy                                                  # afterwards
```
- In the guided deploy, answer **y** to "Function Url has no authentication. Is this okay?". The bearer token is
  checked in code. The default **N** aborts with "Security Constraints Not Satisfied".
- The `IngestUrl` output is what hosts put in `url`. `DbUrl` is the public `usage.db`.
- `usage.db` is served only through CloudFront (Origin Access Control); the bucket itself is private. The edge
  caches it for 5 minutes. CloudFront's own spend is not capped by the stack: subscribe the distribution to a
  CloudFront **flat-rate plan** (Free tier: no overage, traffic past the allowance is throttled) in the console,
  or attach a WAF rate-based rule (the web ACL must be created in `us-east-1`).
- To look the URL up later:
  ```bash
  aws cloudformation describe-stacks --stack-name tokenledger --region eu-north-1 \
    --query "Stacks[0].Outputs[?OutputKey=='IngestUrl'].OutputValue" --output text
  ```

### Cloudflare (tested locally, not deployed)
```bash
cd backends/cloudflare && npm install
npx wrangler r2 bucket create tokenledger
sqlite3 /tmp/usage.db < ../../schema.sql                                  # bootstrap an empty db
npx wrangler r2 object put tokenledger/usage.db --file /tmp/usage.db --remote
npx wrangler deploy
```
Make the bucket public through a custom domain; the `r2.dev` URL is rate-limited and only meant for
development. Add a CORS rule allowing `GET, HEAD` from `*` with the `Range` header.

### GCP (untested sketch)
```bash
cd backends/gcp
make bucket     # one time: bucket, public read, CORS
make deploy
```
Give the function's service account `roles/storage.objectUser` on the bucket.

### Smoke test (any backend)
```bash
(umask 077; printf 'Authorization: Bearer %s\n' "<token>" > /tmp/smoke-header)   # or: read -rs, as above
tests/smoke.sh <ingest-url> /tmp/smoke-header <db-url>
```
The token is read from a header file, so it never appears in `ps` output.
This posts `tests/ccusage-sample.json` (made-up numbers) and prints the per-host totals from the public
`usage.db`. Every backend must print the same result. It stores the sample under that token's host, so use
a throwaway host.

## The contract

Every backend implements this.

```
POST <ingest-url>
Authorization: Bearer <host-token>
Content-Type: application/json

<the unmodified output of `ccusage daily --json`>
```

| Status | Meaning | Client action |
|---|---|---|
| `200 {"host","days","modelRows","stale"}` | stored; `days` counts the days written, `stale` lists the days skipped (see below) | — |
| `400` | body isn't ccusage daily JSON, or breaks a limit below | fix the client |
| `413` | body over 2 MiB | fix the client |
| `401` | unknown token | fix the token |
| `405` | not a POST | — |
| `429` / `503` | busy, or retries ran out | retry (`curl --retry`) |

- **The host's identity comes from its token.** The client never sends a host name. A host can only write its own rows.
- **Upsert only, never delete.** Days that disappear from a host's later pushes are kept.
- **Totals never go down.** If a pushed day's `totalTokens` or `totalCost` is lower than the stored row, the
  day is skipped and listed in `stale`. ccusage totals for a past day only grow, so a decrease means a stale
  snapshot or a tampered client. To accept a real correction, delete the row by hand.
- **Validated before any storage I/O:** `period` is `YYYY-MM-DD`; token and cost fields are missing, or
  finite numbers in 0–1e15; `agent`, `modelName` and `modelsUsed[]` are strings of 1–200 characters;
  `metadata` is an object. There are at most 1500 days, at most 50 breakdowns per day, at most 16 KiB of
  JSON per day, and at most 2 MiB per body. The limits live in `core/python/ledger.py`, mirrored in the
  Cloudflare Worker.
- **Conditional write:** read `usage.db` along with its version (ETag or generation), apply the upsert, and
  write back only if the version hasn't changed. On a conflict, reload and redo, up to 5 times.
- **Storage:** one SQLite file, `usage.db`, using [`schema.sql`](schema.sql). It can be read publicly, with
  `Cache-Control: max-age=60` and CORS `GET, HEAD` allowing the `Range` header. No versioning or backups.

The schema mirrors the JSON: one `daily` row per `daily[]` entry, and one `modelBreakdown` row per
`modelBreakdowns[]` entry. Column names are the same as the JSON field names, and `host` is the only
addition. The `raw` column keeps each original day object verbatim, so a ccusage format change never loses data.

## Repo layout

```
schema.sql                  shared: the one schema every backend writes
host_tokens.json            shared: {"<sha256(token)>": "<host>"}; hashes only, safe to commit
core/python/ledger.py       shared by aws + gcp: auth, validation, upsert
client/linux/               Part 1: cron push script
client/macos/               Part 1: push script + launchd installer
client/windows/             Part 1: push script (.cmd) + Task Scheduler installer
scripts/new-host-token.sh   Part 2: generates a host token and registers its hash
tests/                      unit tests, sample payload, end-to-end smoke test
backends/aws/               Lambda + S3 (SAM)                  ← primary, deployed
backends/cloudflare/        Worker + R2 + sql.js (wrangler)    ← tested locally, not deployed
backends/gcp/               Cloud Run function + GCS (gcloud)  ← untested sketch
```

The Python backends' build steps copy `schema.sql`, `host_tokens.json` and `ledger.py` into the deploy
package; those copies are gitignored. The Cloudflare Worker imports the shared files directly.

## Operator notes

- **Schema changes:** `CREATE TABLE IF NOT EXISTS` won't change an existing table, so a change to
  `schema.sql` also needs an `ALTER TABLE` on each deployed `usage.db`.
- **AWS:**
  - IAM: the deploying identity must be allowed to create and manage roles named `tokenledger-*` (and
    `iam:PassRole` on them). Without that, the deploy fails on `iam:CreateRole`.
  - Accounts with the default concurrency quota of 10 can't reserve concurrency, so the deploy fails.
    Remove `ReservedConcurrentExecutions` from the template; the `If-Match` retry still keeps writes correct.
  - If `put_object` rejects `IfMatch`, the boto3 bundled with the Lambda runtime is too old. Add `boto3`
    to `backends/aws/ingest/requirements.txt`.
  - If the Function URL returns 403 even with a valid token, check that the function's resource policy
    allows `lambda:InvokeFunctionUrl` (and `lambda:InvokeFunction`).
- **Cloudflare:** on the free plan a Worker gets about 10 ms of CPU per request, and sql.js may exceed it.
  If you see `exceeded CPU` errors, you need Workers Paid.
- **Running two backends at once** gives two separate databases. Point each host at exactly one `url`.

---

# Reading the data

The UI is a separate project; it only needs the public `usage.db`. The URL depends on the backend:
- AWS: `https://<distribution>.cloudfront.net/usage.db` (the stack's `DbUrl` output)
- Cloudflare: `https://<r2-custom-domain>/usage.db`
- GCP: `https://storage.googleapis.com/tokenledger-<project>/usage.db`

In a browser, use sql.js (downloads the whole file, which is small) or sql.js-httpvfs (HTTP range
requests). From a shell: `curl -so usage.db <url> && sqlite3 usage.db`.

```sql
-- daily cost per host
SELECT period, host, SUM(totalCost) AS cost FROM daily GROUP BY period, host ORDER BY period;

-- cost by model
SELECT modelName, ROUND(SUM(cost), 2) AS cost FROM modelBreakdown GROUP BY modelName ORDER BY cost DESC;

-- this month per host
SELECT host, ROUND(SUM(totalCost), 2) FROM daily WHERE period >= strftime('%Y-%m-01', 'now') GROUP BY host;
```

- **Cost is an API-price estimate.** On a subscription, it is not what you are billed.
- **Timezones:** each host groups usage into days by its own local timezone. If your hosts are in different
  timezones, check whether ccusage has a `--timezone` option and set it to `UTC` everywhere.

# Development

```bash
uv run --no-project --python 3.13 tests/test_ledger.py   # 3.13 matches the Lambda runtime
```

# License

MIT
