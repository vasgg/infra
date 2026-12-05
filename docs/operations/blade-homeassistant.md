# Home Assistant maintenance on Blade

Home Assistant is managed by CasaOS Compose on ZimaOS. Use the existing project
and service, preserving its networking, device access and mounts. Avoid changing
ZimaOS system packages to update this container.

`scripts/upgrade-blade-homeassistant` is a root-only coordinated update for the
reviewed source and target versions. It validates the current image, project,
config mount and supported integrations, downloads the new image, then stops
the service to back up the entire configuration and database. It checks a private
copy with the new image without network access before changing the production
Compose image, pinned to its downloaded digest. CasaOS metadata and other Compose
settings are preserved. Compose interpolation uses the running container’s
`PUID`, `PGID`, `TZ` and its project name as `AppID`; the resolved mounts must match
the running container before any interruption.

Recovery data lives in a root-only `/DATA/Backup/homeassistant-upgrade-*`
directory: original Compose, a rollback Compose targeting the actual previous image,
runtime configuration, full config archive, checksum,
a retained local image tag and detailed logs. These files contain credentials;
keep them out of Git and chat. After startup, check the UI, authentication,
integrations, Repairs and logs. HTTP availability alone does not verify devices.

The container runs as root. The script preserves ownership and sets the config
directory to 750, `.storage` to 700 and `secrets.yaml` to 600. Reassess these modes
if changing the container UID or granting another operator configuration access.

Before the Compose change, failures restart the original container. After the
change, investigate migration/container state before recovery. To roll back,
stop Home Assistant, preserve the failed config separately, restore the complete
saved config and `rollback-compose.yml`, and recreate the original service with
its original project name and `--env-file <backup>/compose.env` using the saved image. CasaOS may declare a different
image than the one actually running, so the original Compose alone is not enough. Downgrading only the image does not undo database or settings
migrations. Keep all recovery files until functional checks succeed.

See the [official container maintenance guide](https://www.home-assistant.io/common-tasks/container/).
