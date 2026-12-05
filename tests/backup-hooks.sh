#!/bin/sh
# Run inside the backup image with --network none and /infra-scripts mounted.
set -eu
mkdir -p /tmp/fake-bin /backup
cat > /tmp/fake-bin/curl <<'MOCK'
#!/bin/sh
printf '%s\n' "$@" > /tmp/curl-arguments
[ "${TEST_CURL_FAIL:-0}" = 0 ] || exit 22
printf '{"ok":%s}\n' "${TEST_CURL_OK:-true}"
MOCK
chmod +x /tmp/fake-bin/curl
export PATH=/tmp/fake-bin:$PATH TELEGRAM_BOT_TOKEN=test-token TELEGRAM_CHAT_ID=test-chat
printf first | zstd -q -o /backup/first.zst
printf newer | zstd -q -o /backup/newer.zst
hook=/infra-scripts/post/10-complete.sh
"$hook" 0 pgsql postgres db 1 2 1 first.zst 5 checksum 0
grep -Fx 'document=@/backup/first.zst' /tmp/curl-arguments
grep -q ' first.zst$' /backup/.last-success
receipt=$(cat /backup/.last-success)
rm /tmp/curl-arguments
if "$hook" 1 pgsql postgres db 1 2 1 newer.zst 5 checksum 0; then exit 1; fi
[ ! -e /tmp/curl-arguments ]
[ "$(cat /backup/.last-success)" = "$receipt" ]
if "$hook" 0 pgsql postgres db 1 2 1 newer.zst 5 checksum 1; then exit 1; fi
if "$hook" 0 pgsql postgres db 1 2 1 ../escape.zst 5 checksum 0; then exit 1; fi
if "$hook" 0 pgsql postgres db 1 2 1 missing.zst 5 checksum 0; then exit 1; fi
printf broken > /backup/broken.zst
if "$hook" 0 pgsql postgres db 1 2 1 broken.zst 5 checksum 0; then exit 1; fi
TEST_CURL_FAIL=1 "$hook" 0 pgsql postgres db 1 2 1 first.zst 5 checksum 0
[ -s /backup/.telegram-failed ]
TEST_CURL_OK=false "$hook" 0 pgsql postgres db 1 2 1 first.zst 5 checksum 0
[ -s /backup/.telegram-failed ]
truncate -s 52428801 /backup/large.sql
/infra-scripts/send-to-telegram.sh 0 pgsql postgres db 1 2 1 large.sql 52428801 checksum 0
grep -q /sendMessage /tmp/curl-arguments
! grep -q 'document=@' /tmp/curl-arguments
[ ! -e /backup/.telegram-failed ]
echo 'Backup hook regressions passed'
