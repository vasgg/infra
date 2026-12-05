#!/bin/sh
set -eu
# The legacy engine may exit zero after a failed dump. Require a fresh receipt.
exec 9>/tmp/infra-manual-backup.lock
flock -n 9 || { echo 'Another manual backup is running' >&2; exit 1; }
before=$(cat /backup/.last-success 2>/dev/null || true)
timeout 600 backup01-now
after=$(cat /backup/.last-success 2>/dev/null || true)
if [ -z "$after" ] || [ "$before" = "$after" ]; then
    echo 'No new verified archive; inspect job logs' >&2
    exit 1
fi
echo "Verified backup: $after"
