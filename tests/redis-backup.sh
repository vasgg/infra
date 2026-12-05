#!/bin/bash
# Run in an INITIALIZED redis-2 container with --network none, fixture env,
# /infra-scripts and this file mounted read-only. Never mount production archives.
source /assets/functions/00-container
source /assets/functions/10-db-backup
source /assets/defaults/10-db-backup
bootstrap_variables backup_init 01
bootstrap_variables parse_variables 01
bootstrap_filesystem

fail() { echo "FAIL: $*" >&2; exit 1; }
must() { "$@" || fail "$*"; }
fixture_port=16379
must mkdir -p /tmp/redis-fixture /tmp/empty-hooks
must redis-server --daemonize yes --port "$fixture_port" --dir /tmp/redis-fixture \
    --save '' --appendonly no --repl-diskless-sync-delay 0
must redis-cli -p "$fixture_port" SET fixture first
must redis-cli -p "$fixture_port" -n 4 SET other second

old=/backup/redis_all_127.0.0.1_20000101-000000.rdb.zst
other=/backup/unrelated-keep.zst
seed_old() {
    printf old > "$old"
    printf checksum > "$old.md5"
    printf keep > "$other"
    must touch -d '21 days ago' "$old" "$old.md5" "$other"
}
run_job() {
    timer job start
    backup_redis > /tmp/redis-fixture-last.log 2>&1
    job_rc=$?
}
expect_failure() {
    local before
    before=$(cat /backup/.last-success 2>/dev/null)
    run_job
    [ "$job_rc" != 0 ] && [ "$exitcode_backup" = 1 ] || fail 'false success'
    [ "$(cat /backup/.last-success 2>/dev/null)" = "$before" ] || fail 'failure changed receipt'
    must test -f "$old"
    if grep -q 'completed successfully' /tmp/redis-fixture-last.log; then fail 'false success log'; fi
}
expect_success() {
    # Filenames have second resolution, as in upstream; avoid manual collision.
    sleep 1
    run_job
    [ "$job_rc" = 0 ] && [ "$exitcode_backup" = 0 ] && [ "$master_exit_code" = 0 ] || {
        cat /tmp/redis-fixture-last.log; fail 'success expected';
    }
    local filename
    filename=$(awk '{print $2}' /backup/.last-success)
    must zstd -qt "/backup/$filename"
    must bash -c 'cd /backup && md5sum -c "$1.md5"' _ "$filename"
    must test ! -e "$old"
    must test ! -e "$old.md5"
    must test -f "$other"
}

# Real network refusal, then success in the SAME shell: regression for sticky errors.
seed_old
backup_job_db_port=16380
expect_failure
backup_job_db_port=$fixture_port
expect_success
echo 'PASS refusal -> success and retention in one scheduler shell'

seed_old
backup_job_db_pass=incorrect-fixture-password
expect_failure
backup_job_db_pass=
expect_success
echo 'PASS authentication failure -> recovery'

must redis-cli -p "$fixture_port" CONFIG SET requirepass 'fixture-only-$-password'
backup_job_db_pass='fixture-only-$-password'
seed_old
expect_success
must env REDISCLI_AUTH="$backup_job_db_pass" redis-cli -p "$fixture_port" CONFIG SET requirepass ''
backup_job_db_pass=
echo 'PASS authenticated RDB transfer, including a literal dollar sign'

seed_old
REDIS_BACKUP_TIMEOUT_SECONDS=1
must redis-cli -p "$fixture_port" CLIENT PAUSE 10000 ALL
expect_failure
must redis-cli -p "$fixture_port" CLIENT UNPAUSE
unset REDIS_BACKUP_TIMEOUT_SECONDS
expect_success
echo 'PASS bounded transfer timeout -> recovery'

seed_old
backup_job_compression_level=invalid
expect_failure
backup_job_compression_level=3
expect_success
echo 'PASS compression failure -> recovery'

# Faults at external command boundaries; actual validation and hooks remain intact.
eval "$(declare -f run_as_user | sed '1s/run_as_user/real_run_as_user/')"
run_as_user() {
    if [ "${fault:-}" = corrupt-transfer ] && [ "$1" = timeout ]; then
        printf broken > "${@: -1}"
        return 0
    fi
    if [ "${fault:-}" = placement ] && [ "$1" = mv ] && [[ "$2" = *.rdb.zst ]]; then
        return 1
    fi
    real_run_as_user "$@"
}
for fault in corrupt-transfer placement; do
    seed_old
    expect_failure
    fault=
    expect_success
done
echo 'PASS corrupt RDB and placement failure -> recovery'

seed_old
backup_job_script_location_post=/tmp/empty-hooks
expect_failure
backup_job_script_location_post=/infra-scripts/post
expect_success
echo 'PASS missing callback cannot trigger retention'

must zstd -dc "/backup/$(awk '{print $2}' /backup/.last-success)" -o /tmp/redis-fixture/dump.rdb
must redis-check-rdb /tmp/redis-fixture/dump.rdb
must redis-server --daemonize yes --port 16381 --dir /tmp/redis-fixture --save '' --appendonly no
[ "$(redis-cli -p 16381 GET fixture)" = first ] || fail 'restored db0 differs'
[ "$(redis-cli -p 16381 -n 4 GET other)" = second ] || fail 'restored db4 differs'
echo 'PASS RDB restore across logical databases'
