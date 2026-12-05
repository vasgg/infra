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
