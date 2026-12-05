#!/bin/sh
set -eu
umask 077
if [ "${1:-1}" != 0 ] || [ "${11:-1}" != 0 ]; then
    echo '[backup] dump or archive placement failed' >&2
    exit 1
fi
filename=${8:-}
case "$filename" in ''|*/*|.*) echo '[backup] invalid archive filename' >&2; exit 1 ;; esac
archive=/backup/$filename
[ -s "$archive" ] || { echo '[backup] archive missing or empty' >&2; exit 1; }
case "$archive" in *.zst) zstd -qt "$archive" || exit 1 ;; esac
receipt=$(mktemp /backup/.success.XXXXXX)
printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$filename" > "$receipt"
mv "$receipt" /backup/.last-success
/infra-scripts/send-to-telegram.sh "$@"
