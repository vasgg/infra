#!/usr/bin/env python3
"""Scheduled full Redis RDB snapshots using the matching official Redis client."""
import datetime
import fcntl
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid
from zoneinfo import ZoneInfo

spec = importlib.util.spec_from_file_location('lifecycle', Path(__file__).with_name('backup-lifecycle.py'))
lifecycle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lifecycle)


def run(args, **kwargs):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)


def backup():
    os.umask(0o077)
    with (lifecycle.ROOT / '.redis-backup.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stage = 'redis-transfer'
        try:
            host = os.environ['DB01_HOST']
            if not re.fullmatch(r'[A-Za-z0-9_.-]+', host):
                raise ValueError('Invalid host')
            now = datetime.datetime.now(ZoneInfo(os.environ.get('TIMEZONE', 'UTC')))
            filename = 'redis_all_' + host.lower() + '_' + now.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.rdb.zst'
            with tempfile.TemporaryDirectory(prefix='.redis-', dir=lifecycle.ROOT) as directory:
                rdb = Path(directory) / 'dump.rdb'
                env = dict(os.environ)
                env.pop('REDISCLI_AUTH', None)
                if os.environ.get('DB01_PASS'):
                    env['REDISCLI_AUTH'] = os.environ['DB01_PASS']
                run(['redis-cli', '-h', host, '-p', os.environ.get('DB01_PORT', '6379'), '--rdb', str(rdb)],
                    env=env, timeout=int(os.environ.get('REDIS_BACKUP_TIMEOUT_SECONDS', '300')))
                stage = 'rdb-validation'
                if not rdb.stat().st_size:
                    raise ValueError('Empty RDB')
                run(['redis-check-rdb', str(rdb)], timeout=120)
                compressed = Path(directory) / filename
                stage = 'compression'
                run(['zstd', '-q', '-3', '-T1', str(rdb), '-o', str(compressed)], timeout=300)
                run(['zstd', '-qt', str(compressed)], timeout=120)
                compressed.replace(lifecycle.ROOT / filename)
            stage = 'publication'
            lifecycle.complete(filename)
            print('[backup] full Redis RDB verified and published', flush=True)
            return 0
        except Exception:
            lifecycle.failed(stage)
            print('[backup] Redis backup failed at ' + stage, file=sys.stderr, flush=True)
            return 1


def next_run(now):
    begin = os.environ.get('DB01_BACKUP_BEGIN', '0410')
    if not re.fullmatch(r'\d{4}', begin):
        raise ValueError('Expected HHMM schedule')
    interval = int(os.environ.get('DB01_BACKUP_INTERVAL', os.environ.get('DEFAULT_BACKUP_INTERVAL', '1440')))
    if interval != 1440:
        raise ValueError('This deployment uses a daily schedule')
    result = now.replace(hour=int(begin[:2]), minute=int(begin[2:]), second=0, microsecond=0)
    if result <= now:
        result += datetime.timedelta(days=1)
    return result


def main():
    if sys.argv[1:] == ['once']:
        return backup()
    if sys.argv[1:] != ['schedule']:
        raise ValueError('Use once or schedule')
    zone = ZoneInfo(os.environ.get('TIMEZONE', 'UTC'))
    while True:
        due = next_run(datetime.datetime.now(zone))
        print('[backup] next Redis RDB: ' + due.isoformat(), flush=True)
        while (delay := (due - datetime.datetime.now(zone)).total_seconds()) > 0:
            time.sleep(min(delay, 30))
        backup()


if __name__ == '__main__':
    raise SystemExit(main())
