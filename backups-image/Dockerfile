FROM tiredofit/db-backup@sha256:761d8613c2c5921ea71f91408eadfe2ad43294c0731abc5b5e0cfc241696e08a

# Match cleanup to Redis archive names. Fail if the pinned source changes.
RUN test "$(grep -Fc 'backup_job_filename_base=redis_${backup_job_db_host,,}' /assets/functions/10-db-backup)" -eq 1 \
    && sed -i 's/backup_job_filename_base=redis_${backup_job_db_host,,}/backup_job_filename_base=redis_all_${backup_job_db_host,,}/' /assets/functions/10-db-backup
