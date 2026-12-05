# Sourced after the pinned upstream functions. Redis uses the existing scheduler,
# hooks and storage layout, but must fail before publishing an incomplete dump.

infra_redis_failed() {
    exit_code=1
    exitcode_backup=1
    master_exit_code=1
    write_log error "Redis backup failed during ${1}"
    timer backup stop
    check_exit_code backup "${backup_job_filename}"
    post_dbbackup all
    return 1
}

backup_redis() {
    # The scheduler reuses this shell across nights. A previous failure must not
    # disable retention forever, nor may a previous success mask today's failure.
    master_exit_code=0
    exitcode_backup=0
    exit_code=1
    move_exit_code=1
    filesize=0
    checksum_value=
    prepare_dbbackup
    # Separate rapid manual invocations, including their receipts and latest link.
    backup_job_filename=redis_all_${backup_job_db_host,,}_${now}-$(date +%N).rdb
    backup_job_filename_base=redis_all_${backup_job_db_host,,}
    pre_dbbackup all

    local transfer_timeout=${REDIS_BACKUP_TIMEOUT_SECONDS:-300}
    if [[ ! "$transfer_timeout" =~ ^[1-9][0-9]*$ ]]; then
        infra_redis_failed invalid-timeout; return 1
    fi

    # --rdb performs a complete replication transfer itself. Polling server-side
    # persistence cannot establish that the client actually received a dump.
    # Pass credentials through the environment, never the command line.
    local REDISCLI_AUTH
    if [ -n "${backup_job_db_pass}" ]; then
        REDISCLI_AUTH=${backup_job_db_pass}
        export REDISCLI_AUTH
    else
        unset REDISCLI_AUTH
    fi
    if ! run_as_user timeout --signal=TERM --kill-after=10 "$transfer_timeout" \
        redis-cli -h "${backup_job_db_host}" -p "${backup_job_db_port}" \
        ${backup_job_extra_opts} ${backup_job_extra_backup_opts} \
        --rdb "${temporary_directory}/${backup_job_filename}" >/dev/null 2>&1; then
        infra_redis_failed transfer; return 1
    fi
    unset REDISCLI_AUTH
    if [ ! -s "${temporary_directory}/${backup_job_filename}" ] || \
        ! run_as_user redis-check-rdb "${temporary_directory}/${backup_job_filename}" >/dev/null 2>&1; then
        infra_redis_failed rdb-validation; return 1
    fi

    backup_job_filename_original=${backup_job_filename}
    compression
    # Upstream's 'none' command is cat; do not send a raw RDB to container logs.
    if [ "${compression_type}" != none ]; then
        if ! run_as_user ${compress_cmd} "${temporary_directory}/${backup_job_filename_original}"; then
            infra_redis_failed compression; return 1
        fi
    fi
    if [ ! -s "${temporary_directory}/${backup_job_filename}" ]; then
        infra_redis_failed compressed-file; return 1
    fi
    if [ "${compression_type}" = zstd ] && \
        ! run_as_user zstd -qt "${temporary_directory}/${backup_job_filename}"; then
        infra_redis_failed compression-validation; return 1
    fi

    exit_code=0
    if ! file_encryption; then
        infra_redis_failed encryption; return 1
    fi
    generate_checksum
    case "${backup_job_checksum,,}" in
        md5|sha1)
            if ! (cd "${temporary_directory}" && run_as_user "${backup_job_checksum,,}sum" \
                -c "${backup_job_filename}.${checksum_extension}" >/dev/null 2>&1); then
                infra_redis_failed checksum; return 1
            fi
            ;;
        none) ;;
        *) infra_redis_failed unsupported-checksum; return 1 ;;
    esac
    move_dbbackup
    if [ "${move_exit_code}" != 0 ]; then
        infra_redis_failed placement; return 1
    fi
    timer backup stop
    post_dbbackup all
    # The project callback verifies the destination and writes this receipt.
    # Upstream ignores callback exit status; don't clear old copies if it failed.
    local receipt
    receipt=$(cat "${backup_job_filesystem_path}/.last-success" 2>/dev/null) || receipt=
    if [ "${receipt#* }" != "${backup_job_filename}" ]; then
        exitcode_backup=1
        master_exit_code=1
        exit_code=1
        write_log error 'Redis backup callback did not confirm the archive; retention skipped'
        check_exit_code backup "${backup_job_filename}"
        return 1
    fi
    check_exit_code backup "${backup_job_filename}"
    cleanup_old_data
    return 0
}
