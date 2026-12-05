# Server repository cleanup — 2026-12-05

The previously uncommitted Contabo infrastructure changes are deployed work,
not disposable experiments. They cover independent per-project backup jobs,
Redis backup correctness and retention, Vector/VictoriaLogs, systemd bot services,
health monitoring, regression tests, environment templates and operational docs.
They were reviewed and versioned without recreating production containers or
changing runtime credentials, schedules, database volumes or service settings.

## Validation

- 15 Python monitoring tests and 8 Vector transformation tests passed.
- All three Compose configurations validated without exposing expanded secrets.
- The declared PostgreSQL data volume matches the active container mount.
- Vector configuration, redaction rules and unit match the installed files.
- Backup-hook regressions passed in a disposable network-isolated container,
  with a fake Telegram client and temporary storage.
- Redis regressions passed in a separate network-isolated container: refusal,
  authentication, timeout, compression, corrupt transfer, placement, missing
  callback, recovery, retention and real RDB restoration across DB 0 and DB 4.
- All 34 read-only infrastructure health checks passed. No test notifications
  were sent; no production backup or restore was triggered by these tests.
- Potential credential matches in publishable files were reviewed: the detected
  URL credential is a deliberate dummy fixture in the redaction tests. Actual
  env files, backups and runtime state remain outside Git.

## Other repositories and files

- Contabo `today_is/backup.sql`: old untracked dump moved to the private archive.
- Zima `blink_api`: preserve and version the explicitly paused Cloudflare tunnel
  configuration (pinned image, manual profile, no automatic restart); README
  updated to match. Both older Compose copies moved to the private archive.
- Zima `blink1-tool`: restore upstream `.gitignore`, README and license. Keep
  built binaries and object files; the restored ignore rules cover them. Archive
  the unrelated untracked `.python-version`. Installed binary unchanged.
- Thirteen temporary Git worktrees from dependency/Sentry updates were archived
  and removed with `git worktree remove`; their virtualenvs were discarded.
  Archives contain source snapshots, original HEAD metadata and Git patches.
  Active service paths, bind mounts and process working directories were checked
  before removal. Observed free-space increase was approximately 257 MiB.

Private archives are under `~/maintenance-archive/2026-12-05/` on each host.
The original infrastructure patch/file snapshot is additionally retained under
`~/cleanup-snapshot-20261205/` on Contabo. File moves were verified by SHA-256.
Old dependency environments, database backups and OS recovery archives remain
available for rollback; they were not treated as disposable build artifacts.

The audit covered accessible project repositories and additional checkouts under
home, `/opt` and `/srv`. Oh My Zsh checkouts and the `blink1-tool` hidapi checkout
were clean. No Git checkout was found in the accessible Blade application/document
directories; root-only paths and Home Assistant internals were not audited.

The current backup-engine and off-site-storage limitations documented in the
existing backup guide remain separate maintenance decisions, not cleanup actions.
