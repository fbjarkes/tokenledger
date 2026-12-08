---
name: personal-ops
description: Look up, operate, create, or change the user's personal services, scripts, and scheduled jobs (systemd/launchd units, cron or Hermes jobs, helper scripts in ~/.local/bin or /usr/local/bin, local daemons, MCP servers) on their own machines, all of which are cataloged in OPERATIONS.md of the personal-ops repo. Use when asked how something on their machine starts or is checked, to troubleshoot one of their services, or to add, change, move, or remove a personal script, service, or job, so the catalog stays in sync.
---

# Personal ops

The user's machines, services, scripts, and scheduled jobs are documented in `OPERATIONS.md` in the private repo https://github.com/fbjarkes/personal-ops. That catalog is the source of truth for what runs where, how it starts, and how to check it.

## Prerequisite: the repo

Expect the checkout at `~/git/personal-ops`. If it isn't there, look for another checkout (`find ~ -maxdepth 4 -type d -name personal-ops -path '*/git/*'`). If none exists, stop and tell the user: this skill is useless without it. Offer to clone it (`gh repo clone fbjarkes/personal-ops ~/git/personal-ops`); don't clone without asking.

Before reading or editing, run `git -C ~/git/personal-ops pull --ff-only` so you work from the latest catalog. If the pull fails or the tree is dirty, tell the user rather than resolving it yourself.

## Every time

1. Run `hostname` to identify the current machine, then read `OPERATIONS.md` in full. It is short. Read its **Maintaining this catalog** section too; those rules override anything here.
2. Find the machine's section and the relevant entry: the summary table row plus its `###` runbook subsection.
3. Act on what the catalog says, using its "How to check" commands to verify the actual state. The catalog documents intended setup, not live status: if reality differs, report the drift and ask whether to fix the machine or the catalog.

## Creating or changing a script, service, or job

1. Check the catalog first for an existing item that already does the job, and follow the conventions already used on that machine: user units under `systemd --user` on Linux, `launchd` or Hermes cron on the Mac, scripts in `~/.local/bin` unless they need root.
2. Make the change on the machine.
3. Update `OPERATIONS.md` in the same piece of work. Add or edit the table row (match its columns exactly) and a `###` subsection with purpose, source and installed paths, what starts it, dependencies, network exposure, and how to verify it, plus any runbook steps (restart, recovery). When an item is removed, delete its row and subsection. Update the machine's intro list at the top if its summary changes.
4. Run the "How to check" command you documented and confirm it works.
5. Commit in `~/git/personal-ops` only when the user asks, with a message like `Document <item> on <machine>`. Commit any script source that belongs to the repo together with the catalog change.

## Secrets

Never write credentials, tokens, passwords or hashes, chat IDs, private message contents, logs, or live databases into the catalog or the repo. Name the file or location that holds a secret, and say "never commit". Replace real identifiers such as bucket names with placeholders like `<BUCKET>` in committed sources.
