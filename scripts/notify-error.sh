#!/bin/sh
# Notification script called by tiredofit/db-backup on backup FAILURE.
# Args: $1=timestamp $2=logfile $3=error_code $4=subject $5=body

TIMESTAMP="$1"
LOGFILE="$2"
ERROR_CODE="$3"
SUBJECT="$4"
BODY="$5"

[ -z "$TELEGRAM_BOT_TOKEN" ] || [ -z "$TELEGRAM_CHAT_ID" ] && exit 0

TEXT="BACKUP FAILED

${SUBJECT}
Error code: ${ERROR_CODE}
Time: ${TIMESTAMP}

${BODY}"

umask 077
RESPONSE=$(mktemp)
trap 'rm -f "$RESPONSE"' EXIT HUP INT TERM
if ! curl -fs --connect-timeout 10 --max-time 30 \
    "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
    --data-urlencode "text=${TEXT}" > "$RESPONSE" \
    || ! jq -e '.ok == true' "$RESPONSE" > /dev/null 2>&1; then
    echo '[telegram] failure notification could not be delivered' >&2
fi
