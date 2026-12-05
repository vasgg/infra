# Infra

Shared Postgres + Redis for all projects on the server.

Operational records: [OS maintenance](docs/operations/contabo-os-maintenance.md)
and [server repository cleanup](docs/operations/repository-cleanup-20261205.md).

## Setup

```bash
cp .env.example .env
# Fill in passwords in .env
# Fresh installation only; see the existing-installation note below.
docker volume create infra_pg_data
docker compose up -d
```

PostgreSQL 18 stores its cluster at `/var/lib/postgresql/18/docker`, so the
volume is mounted at `/var/lib/postgresql`. `PG_DATA_VOLUME` is required and
refers to an external volume; Compose will not create or delete it.

For an existing installation, inspect the running container's mounts and
`SHOW data_directory` before editing `PG_DATA_VOLUME`. Use the volume that
actually contains the running cluster, even if its name is a long Docker ID.
Do not create an empty replacement volume or copy live database files. Verify
a logical backup in an isolated PostgreSQL instance before recreating the
production container. Updating this configuration alone does not restart it.

## Add a new project

```bash
docker exec -it infra-postgres-1 psql -U postgres
```

```sql
CREATE USER mybot WITH PASSWORD 'strong-password';
CREATE DATABASE mybot_db OWNER mybot;
```

## Connect from a bot's docker-compose.yml

```yaml
services:
  bot:
    # ...
    environment:
      DATABASE_URL: postgresql://mybot:password@postgres:5432/mybot_db
      REDIS_URL: redis://:redis-password@redis:6379/0
    networks:
      - infra

networks:
  infra:
    external: true
```

Use different Redis DB numbers (`/0`, `/1`, `/2`...) per project.

## Connect from TablePlus / DBeaver

Use SSH tunnel to the server, then connect to `127.0.0.1:5432`.

## Backups (independent Compose project)

Backup freshness and log health are monitored on Contabo every five minutes by
the user `infra-health.timer`. See [monitoring commands and thresholds](docs/monitoring.md).
It sends incident/recovery notifications to the existing backup Telegram chat;
it does not restart services or initiate backups.

Requires Docker Compose 2.30+ for raw `env_file` support. `compose.yml` owns
Postgres/Redis; `compose.backups.yml` owns only the `infra-backups` project.
Both use the existing `infra` network. Backup jobs do not start or restart database
services. Redis transfers have a bounded timeout; other jobs retain the upstream
connection retry behavior.

First-time configuration:

```bash
cp config/backups/.env.example config/backups/.env
cp config/backups/common.env.example config/backups/common.env
for f in config/backups/projects/*.env.example; do cp "$f" "${f%.example}"; done
# Fill credentials in the project files and Telegram settings in common.env.
chmod 600 config/backups/.env config/backups/common.env config/backups/projects/*.env
./scripts/backups validate
./scripts/backups build
./scripts/backups up
```

`config/backups/.env` contains host paths. `common.env` and project env files
use raw values: do not add surrounding quotes; dollar signs remain literal.
These files are ignored by Git. The main `.env` needs only Postgres/Redis settings.
Do not print the expanded Compose configuration: it contains credentials.

```bash
./scripts/backups list
./scripts/backups status
./scripts/backups run nephrobot
./scripts/backups logs nephrobot
./scripts/backups stop nephrobot
./scripts/backups up nephrobot
```

`run` requires the service to be running. It verifies a fresh success receipt
instead of trusting the legacy engine's exit code alone. It sends the usual
Telegram notification if configured. Schedules use Asia/Tbilisi time; each
project's `DB01_BACKUP_BEGIN` overrides the common daily interval. Retention is
14 days (`DEFAULT_CLEANUP_TIME=20160`, in minutes); override `DB01_CLEANUP_TIME`
per project if required. Keep one database per service. Redis uses one full
instance snapshot, covering all logical database numbers. Its job name is
`redis-backup`: use `./scripts/backups run redis-backup` or `logs redis-backup`.
Its env file and archive directory remain `projects/redis.env` and `backups/redis`.

To add a project, copy the matching project env example, add a service using
`<<: *backup`, and give it its own env file and `./backups/PROJECT:/backup` mount.
Choose a service name unique across the shared network: naming a backup job `redis`
would register a second DNS alias for the database and misroute connections.
For SQLite, also add a read-only source directory mount with
`create_host_path: false`; put the container file path in `DB01_HOST`.
Run `validate` and `up PROJECT`, then `run PROJECT` and verify a restore.
Existing backup services and databases do not need restarting.

The backup images derive from the exact previously deployed digest. Six jobs use
`retention-1`; Redis uses `redis-2` with verified RDB transfer/compression, correct
failure status and per-cycle error reset, and retention only after a confirmed
archive. `REDIS_BACKUP_TIMEOUT_SECONDS` defaults to 300 seconds. Build checks pin
the relevant upstream source. The upstream image is EOL; replacing the engine
is deferred by the user as of November 4, 2026. See the [Redis fix report](docs/reports/2026-11-01-redis-fix.md).

Each project writes to `backups/PROJECT/`. The post hook checks the exact archive
reported by the engine and records `.last-success` only after successful dump,
placement and ZSTD validation. Telegram failures are logged and recorded in
`.telegram-failed`, independently of local backup success. Files over 50 MiB
remain local and trigger an explicit local-only notification. Archives are not
encrypted by this setup; Telegram does not replace independent encrypted storage.

Legacy archives in the root `backups/` were removed on Contabo after verifying
the replacement backups and isolated restores. New retention applies inside
project directories; recovery snapshots and rollback files are retained. Restore backups in an isolated
instance first: use `psql -v ON_ERROR_STOP=1` for PostgreSQL SQL dumps, Redis's
`redis-check-rdb` for RDB integrity followed by an isolated Redis load, and
`PRAGMA integrity_check` plus schema/row counts for SQLite. Per-database dumps
do not include PostgreSQL global roles; retain the verified globals snapshot
from step 1. As of November 4, 2026, the user accepts manual role reconstruction
and does not plan recurring globals backups. Independent encrypted off-VPS
storage is deferred as well.

For migration, validate and test the new jobs, stop `infra-db-backup-1`, then
start `./scripts/backups up`. Do not run both schedules concurrently. To roll
back, stop the new jobs, restore the saved pre-split Compose and env files,
and start only `db-backup` with `--no-deps --pull never`. Never use a general
`docker compose up` for this cutover: the pending PostgreSQL mount correction
would recreate that container.

## Migrate existing bot database

```bash
# Dump from old container
docker exec old-postgres-container pg_dump -U postgres -d old_db > ~/backup.sql

# Create user and database
docker exec -it infra-postgres-1 psql -U postgres
# CREATE USER ... ; CREATE DATABASE ... ;

# Restore
cat ~/backup.sql | docker exec -i infra-postgres-1 psql -U postgres -d new_db
```

## Operations guides

- [Backups: scripts, settings and adding projects (Russian)](docs/backups.md)
- [VictoriaLogs and native Vector (Russian)](docs/logs.md)
