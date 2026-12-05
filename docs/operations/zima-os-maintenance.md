# Zima system maintenance

The SSH alias `zima` points to host `foundation`, running Ubuntu 24.04 with
HWE kernel `7.0.0-44-generic`. Intel N150 QSV requires the supported HWE kernel;
the older GA kernel did not create `/dev/dri` on this hardware.

`scripts/maintain-zima-os` updates Ubuntu and Docker packages after downloading
them and preserving application state. It checks RAID availability, application
startup, the default GRUB kernel, Intel device support and the initramfs before
scheduling a reboot. Old kernels and container images are retained.

## Jellyfin is a separate upgrade

Preflight on 2026-12-05 found server/web 10.11.6 with candidate 12.4. A normal
APT upgrade would update only jellyfin-web, leaving the server and FFmpeg back.
The complete upgrade also replaces jellyfin-ffmpeg7 with jellyfin-ffmpeg8.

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

## Blade check on 2026-12-05

Blade was updated separately by the user to ZimaOS 1.8.1, the current stable
release at inspection. There were no failed systemd units; Docker was active
and the ZimaOS and Home Assistant HTTP interfaces returned 200. The 100% full
root filesystem is a read-only SquashFS image; writable data disks have space.

Home Assistant's version marker remains 2026.5.4; upstream has released
2026.12.0. Review integration compatibility and make a restorable backup before
that separate application upgrade. No backup directory was found under the HA
configuration, and `/DATA/Backup` was empty; this does not exclude backups stored
elsewhere. The configuration directory is mode 777 and secrets.yaml mode 644;
restricting local access should be considered with the application's ownership.
Docker inspection and root-only diagnostics require sudo authentication, so
container-version/health inspection was not completed on Blade.

## Completed Zima update: 2026-12-05

- Installed 90 updates and 27 new packages, with no package removals.
- Rebooted successfully into the retained HWE kernel `7.0.0-44-generic`.
  Docker Engine is `29.10.1`, containerd `2.4.2`, Compose `5.8.1`.
- RAID1 `md127` is `[UU]`; the foundation filesystem and Jellyfin metadata
  bind mount are present. `/dev/dri/renderD128` returned after reboot.
- Jellyfin, qBittorrent, Samba and Docker are active without restart loops.
  All three containers returned automatically; torrent_bot started polling.
  No checked startup error markers were found in their inspected logs.
- Jellyfin health, qBittorrent UI and Blink `/healthz` returned HTTP 200.
- The original Shield S04E12 MPEG-4/Xvid source (720x400) was transcoded through
  the Jellyfin API. ffprobe confirmed H.264 video and AC3 audio in the returned
  MPEG-TS sample. The matching Jellyfin FFmpeg log confirmed `h264_qsv`.
  The test encoding was stopped afterwards; no ffmpeg process remained.
- No failed system/user units, dpkg audit errors or pending reboot marker.
  Project working trees remain clean. Temporary package holds were removed.
- Four Jellyfin packages remain available for the separate coordinated update:
  server/web/metapackage remain at 10.11.6, FFmpeg at 7.1.3-1.
- Root-only state/configuration archive and upgrade log:
  `/var/backups/zima-os-20261205-vgBgJB`.

The check verifies server-side transcoding; it does not replace playback on the
physical TCL TV or a complete restore exercise of the maintenance archive.
