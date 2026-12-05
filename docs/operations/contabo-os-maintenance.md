# Contabo OS maintenance

`scripts/maintain-contabo-os` updates the existing Ubuntu 24.04 installation,
including Docker packages, and schedules a reboot after successful checks.
It does not upgrade the Ubuntu release, pull container images, remove packages,
change networking, or force phased updates.

Run a reviewed copy as root via `systemd-run`; keep the SSH session independent
of the upgrade process. The script is specific to host `contabo` and user `vasg`.
It records progress in `/home/vasg/os-maintenance-20261205/status`.

## Backups and interruption

Packages are downloaded before application downtime. The script records running
containers and bot services, stops application writers, creates a PostgreSQL
logical dump, then stops PostgreSQL and Redis for a filesystem archive.
The archive preserves `/etc`, `/opt`, project repositories including uncommitted
changes, Hermes data, user configuration, and Docker volumes. Virtualenvs,
caches, and existing infrastructure backup archives are excluded.

Backups, package inventories and the full upgrade log are root-only under
`/var/backups/contabo-os-20261205-*`. Archives are checked before installing
packages. This is a data/configuration backup, not a provider VM snapshot or
an automatic rollback of installed OS packages.

If a command fails, the script attempts to restart the originally running
containers and services and does not schedule a reboot. Inspect the root-only
log before retrying; do not blindly rerun a partially completed upgrade.
No automatic package removal is performed, retaining previous kernels.

## Post-reboot verification

- Confirm a new boot and the expected kernel; inspect pending reboot markers.
- Check `dpkg --audit`, remaining package updates, and system/user failed units.
- Compare container and bot-service inventories against the saved baseline.
- Check PostgreSQL and Redis health, Caddy, monitoring, and backup containers.
- Check English Buddy HTTP on port **8881**, bot polling, and restart counts.
- Inspect `networkctl status eth0` and `systemd-networkd-wait-online`; do not hide
  a network configuration problem by disabling the wait-online service.
- Keep application repositories and any existing uncommitted changes intact.

The maintenance script does not grant persistent sudo access or disclose
application secrets in its operator-readable progress files.

## Verified run: 2026-12-05

- Installed 75 upgrades and 8 new packages with no removals. After refreshing
  package indexes, the initially phased nftables updates were also eligible;
  no phasing override was used. No package updates remain pending.
- Rebooted into `6.8.0-155-generic`, from `6.8.0-147-generic`.
- Docker Engine is `29.10.1`, containerd `2.4.2`, Compose `5.8.1`.
- All 13 pre-existing running containers returned automatically. PostgreSQL,
  Redis and Uptime Kuma are healthy; container restart counters are zero.
- All 12 bot/application services are active with zero restart counters.
  All nine polling bots reported starting polling; startup logs had no checked
  error markers. English Buddy on port 8881 and VictoriaLogs health returned 200.
- PostgreSQL `SELECT 1`, Caddy configuration validation, and Kuma's upstream
  connectivity passed. Origin HTTPS passed certificate validation and returned
  its normal redirect. Cloudflare rejected the automated public-hostname request
  with 403/1010, so that request is not recorded as an end-to-end browser pass.
- All seven backup containers retained a nonempty success receipt. This check
  did not trigger additional backup notifications or test database restores.
- `eth0` became `routable (configured)` and wait-online completed successfully
  after the update/reboot. No network configuration or service masking was needed;
  the previous failure's exact cause was not independently established.
- No failed system/user units, package consistency errors, or pending reboot.
- Root-only backup: `/var/backups/contabo-os-20261205-O78PCP`.

These checks establish service startup and selected health paths, not a manual
exercise of every bot interaction or a test restoration of the complete archive.
