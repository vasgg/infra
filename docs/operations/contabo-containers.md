# Contabo container maintenance

Caddy and Uptime Kuma run as separate Compose projects. Their source manifests
are `config/services/contabo-caddy.compose.yaml` and
`config/services/contabo-uptime-kuma.compose.yaml`. Deploy them to
`/opt/caddy/compose.yaml` and `/opt/uptime-kuma/compose.yaml`, respectively.
Use project names `caddy` and `uptime-kuma` to preserve existing networks and
volumes. Keep live manifests synchronized with these files.

Before updating, pull the reviewed version and pin its registry digest. Validate
the candidate with `docker compose config` and compare it with the live manifest;
only the intended image or settings should change. For Caddy, validate the new
image against the existing read-only mounts before interrupting the service.

Retain the old image with a local rollback tag. Stop only the service being
updated, then archive its complete data: Caddy `/data`, `/config`, `/etc/caddy`;
Uptime Kuma `/app/data`. Save the original manifest and runtime inspection in a
private recovery directory under `~/container-maintenance-*`. These archives
contain credentials and certificates and must not enter Git. Validate SQLite
copies in a private writable directory; do not change production permissions to
read a stopped application's database.

Start the single service using its original project name and `--no-deps --pull
never`. Check image identity, mounts, restart count and health. Check Caddy's
configuration API and backend connectivity. For Kuma, check database integrity,
monitor and history preservation, and a fresh successful scheduled heartbeat.

Rollback requires stopping the new service, preserving the failed state, restoring
its complete saved data and original manifest, and starting the retained image.
Do not downgrade an image against data already migrated by the newer application.

## PostgreSQL and Redis

`compose.yml` pins the reviewed patch releases and registry digests.
Run `scripts/upgrade-contabo-datastores` as the application owner on Contabo
only after pulling those exact images. The script checks source versions,
active PostgreSQL volume, runtime commands and environment before stopping
application writers. It pauses the bot/health monitoring timers during the
maintenance window and restores them afterwards.

Recovery artifacts are private under `~/container-maintenance-*/datastores-*`:
PostgreSQL globals and database dump, cold data archives with checksums,
runtime inspections, service inventory and a resolved rollback manifest.
The manifest and dump contain credentials; never commit them. Old images and
the unused legacy PostgreSQL volume are retained.

Before switching production images, the script restores PostgreSQL and Redis
into isolated containers without network access and compares table row counts
and persistent Redis key counts. Expiring Redis keys retain their original
expiry times. It rebuilds PostgreSQL indexes for the 18.7 fixes, checks the same
counts in production, and resumes the twelve application services only after
database readiness and container health checks pass.

If validation fails before switching images, the old services are restarted.
After switching, a failure leaves application writers stopped for investigation;
inspect the private log before deciding on recovery. Rollback requires preserving
the failed state, restoring the cold data archives to the original volumes, and
using the saved manifest with project name `infra` and its retained old images.
Do not remove volumes or restore an archive over a running database.
