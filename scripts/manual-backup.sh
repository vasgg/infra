#!/bin/sh
set -eu
# Require a fresh verified receipt even when an engine ignores a hook failure.
exec 9>/tmp/infra-manual-backup.lock
flock -n 9 || { echo 'Another manual backup is running' >&2; exit 1; }
before=$(cat /backup/.last-success 2>/dev/null || true)
if [ "${DB01_TYPE:-}" = redis ]; then
    timeout 600 python3 /infra-scripts/redis-backup.py once
else
    timeout 600 backup-now
fi
after=$(cat /backup/.last-success 2>/dev/null || true)
if [ -z "$after" ] || [ "$before" = "$after" ] || [ -e /backup/.backup-failed ]; then
    echo 'No new verified archive; inspect job logs' >&2
    exit 1
fi
echo "Verified backup: $after"
