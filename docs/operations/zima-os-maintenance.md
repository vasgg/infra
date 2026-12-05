# Zima system maintenance

The SSH alias `zima` points to host `foundation`, running Ubuntu 24.04 with
HWE kernel `7.0.0-44-generic`. Intel N150 QSV requires the supported HWE kernel;
the older GA kernel did not create `/dev/dri` on this hardware.

`scripts/maintain-zima-os` updates Ubuntu and Docker packages after downloading
them and preserving application state. It checks RAID availability, application
startup, the default GRUB kernel, Intel device support and the initramfs before
scheduling a reboot. Old kernels and container images are retained.

## Jellyfin is a separate upgrade

When upgrading Jellyfin across major versions, APT may update only jellyfin-web
and keep the server or FFmpeg back. Upgrade the components together; moving from
10.11 to 12 also replaces jellyfin-ffmpeg7 with jellyfin-ffmpeg8.

The script temporarily holds all four installed Jellyfin components during
the system update, restores the original hold state afterwards, and verifies
that their versions are unchanged. A coordinated Jellyfin upgrade requires its
own migration/backup review and a TCL playback/QSV check.

## Backups and interruption

Jellyfin, qBittorrent, Samba and the running containers are stopped for backup.
The root-only archive under `/var/backups/zima-os-20261205-*` includes host
configuration, projects, Docker volumes, Jellyfin database/plugins and torrent
resume/configuration directories. It excludes virtualenvs/caches, the separately
mounted Jellyfin metadata and bulk media/downloads on the RAID. It is not a full
media backup or an automatic rollback of OS packages.

Operator-readable progress is written to `~/os-maintenance-20261205/status`.
On failure the script attempts to restart the original applications and does
not schedule a reboot. The complete log remains in the root-only backup folder.

After reboot, verify RAID/mounts, GPU device nodes, Jellyfin health and actual
QSV encoding, qBittorrent, Samba, container startup and bot polling.

## Coordinated Jellyfin update

Run `scripts/upgrade-zima-jellyfin` as root on foundation. The script pins the
reviewed versions, rejects unexpected package removals or installed plugins,
and downloads both new packages and the exact old packages before interruption.
It stops Jellyfin and archives `/etc/jellyfin` and all of `/var/lib/jellyfin`,
including the metadata bind mount. Media symlinks are not followed. The private
`/var/backups/zima-jellyfin-*` directory contains the archive, checksum, package
versions and command log. Keep this directory until playback has been verified.

API requests use `Authorization: MediaBrowser`, supported by Jellyfin 12. If the
maintenance unit is restarted after the target packages are installed, it resumes
verification using the original backup without reinstalling or stopping Jellyfin.

An existing administrator session is required to check startup and trigger the
mandatory full library scan. Tokens are never printed or saved separately.
A migration/scan timeout leaves the server running for investigation. Before
package installation, a failure restarts the unchanged server. After installation
begins, inspect package and migration state before any restart or rollback.

Rollback across the database migration requires restoring the saved configuration
and complete data, as well as reinstalling the old packages. Stop Jellyfin first,
preserve the failed state separately, and keep the metadata bind mount intact.
Do not simply downgrade packages against an already migrated database. After any
update or recovery, verify library contents, account access and actual playback
with QSV, including the Shield MPEG-4 episode used for compatibility checks.

## Portainer

The source manifest is `config/services/zima-portainer.compose.yaml`; its deployed
copy is `/home/vasg/portainer-maintenance/compose.yaml`. It uses the existing external
`portainer_data` volume, Docker socket, bridge network and ports 8000/9443.
Manage it with `docker compose -f <manifest> ...`, preserving the project name.

Before updating, retain the old image and stop Portainer to archive all of `/data`.
Keep the archive, checksum and runtime configuration in a private recovery directory
outside Git. After an update check the API version, existing administrator, TLS
certificate, data mount, port bindings and restart count. Restore the saved data
as well as the image when rolling back a database migration.
