#!/bin/sh
set -eu
umask 077
[ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ] || exit 0
[ "${1:-1}" = 0 ] && [ "${11:-1}" = 0 ] || exit 0
filename=${8:-}
case "$filename" in ''|*/*|.*) echo '[telegram] invalid archive filename' >&2; exit 1 ;; esac
archive=/backup/$filename
[ -s "$archive" ] || { echo '[telegram] archive missing' >&2; exit 1; }
size=$(wc -c < "$archive")
response=$(mktemp)
trap 'rm -f "$response"' EXIT HUP INT TERM
sent=false
if [ "$size" -gt 52428800 ]; then
    if curl -fs --connect-timeout 10 --max-time 120 \
        "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
        --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
        --data-urlencode "text=Backup local only: ${filename} (${size} bytes), exceeds Telegram limit" > "$response"; then
        sent=true
    fi
else
    if curl -fs --connect-timeout 10 --max-time 120 \
        "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendDocument" \
        --form-string "chat_id=${TELEGRAM_CHAT_ID}" \
        -F "document=@${archive}" \
        --form-string "caption=Backup OK: ${filename} (${size} bytes)" > "$response"; then
        sent=true
    fi
fi
if [ "$sent" = true ] && jq -e '.ok == true' "$response" > /dev/null 2>&1; then
    rm -f /backup/.telegram-failed
    if [ "$size" -gt 52428800 ]; then
        echo '[telegram] size limit: archive remains local' >&2
    fi
else
    date -u +%Y-%m-%dT%H:%M:%SZ > /backup/.telegram-failed
    echo '[telegram] delivery failed; local backup is retained' >&2
fi
# Delivery status is separate from the successful database backup.
exit 0
