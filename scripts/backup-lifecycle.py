#!/usr/bin/env python3
"""Verify and publish backup receipts; keep delivery and retention consistent."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path('/backup')
SCRIPTS = Path('/infra-scripts')


def atomic(path, text):
    temporary = path.with_name(path.name + '.tmp-' + str(os.getpid()))
    temporary.write_text(text)
    temporary.replace(path)


def failed(stage):
    atomic(ROOT / '.backup-failed', datetime.datetime.now(datetime.timezone.utc).isoformat() + '\n')
    # Engine errors can contain credentials or row contents. Never forward them.
    subprocess.run([str(SCRIPTS / 'notify-error.sh'),
                    datetime.datetime.now(datetime.timezone.utc).isoformat(), '', '1',
                    'Database backup failed', 'Stage: ' + stage], check=False)


def complete(filename, sidecar=False):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]+', filename):
        raise ValueError('Invalid archive name')
    archive = ROOT / filename
    if archive.is_symlink() or not archive.is_file() or archive.stat().st_size == 0:
        raise ValueError('Archive missing')
    subprocess.run(['zstd', '-qt', str(archive)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with archive.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'md5').hexdigest()
    if sidecar:
        metadata = json.loads(Path(str(archive) + '.json').read_text())
        if (metadata.get('status') != 'ok' or metadata.get('size') != archive.stat().st_size
                or metadata.get('checksums', {}).get('compressed_md5') != checksum):
            raise ValueError('Sidecar checksum mismatch')
    atomic(Path(str(archive) + '.md5'), checksum + '  ' + filename + '\n')
    # Preserve the receipt and Telegram contract used by the monitoring probes.
    subprocess.run([str(SCRIPTS / 'post/10-complete.sh'), '0', '', '', '', '', '', '', filename, '', '', '0'], check=True)
    (ROOT / '.backup-failed').unlink(missing_ok=True)
    minutes = int(os.environ.get('INFRA_RETENTION_MINUTES', '20160'))
    if minutes <= 0:
        return
    cutoff = time.time() - minutes * 60
    for old in ROOT.iterdir():
        if (old.name == filename or old.is_symlink() or not old.is_file()
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*\.(sql|sqlite3|rdb)\.zst', old.name)
                or old.stat().st_mtime >= cutoff):
            continue
        old.unlink()
        for extension in ['.md5', '.json']:
            Path(str(old) + extension).unlink(missing_ok=True)


def main():
    os.umask(0o077)
    try:
        if os.environ.get('DBB_STATUS') != 'ok':
            failed('database-dump')
            return 1
        filename = os.environ.get('DBB_FILENAME', '')
        if filename.startswith('/backup/'):
            filename = filename[len('/backup/'):]
        complete(filename, sidecar=True)
        return 0
    except Exception:
        failed('archive-verification-or-publication')
        print('[backup] lifecycle failed; inspect the failure marker and last verified receipt', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
