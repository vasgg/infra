import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result

lifecycle = module('lifecycle', ROOT / 'scripts/backup-lifecycle.py')
redis = module('redis_backup', ROOT / 'scripts/redis-backup.py')


class LifecycleTests(unittest.TestCase):
    def test_validated_backup_prunes_only_expired_archives(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'pgsql-db-full.sql.zst'
            archive.write_bytes(b'compressed fixture')
            Path(str(archive) + '.json').write_text(json.dumps({'status': 'ok', 'size': archive.stat().st_size,
                'checksums': {'compressed_md5': hashlib.md5(archive.read_bytes()).hexdigest()}}))
            stale = root / 'pgsql-old.sql.zst'
            stale.write_bytes(b'old'); os.utime(stale, (1, 1))
            Path(str(stale) + '.md5').write_text('old checksum')
            keep = root / 'important.txt'; keep.write_text('keep'); os.utime(keep, (1, 1))
            link = root / 'linked.sql.zst'; link.symlink_to(keep)
            with patch.object(lifecycle, 'ROOT', root), patch.object(lifecycle.subprocess, 'run') as run:
                lifecycle.complete(archive.name, sidecar=True)
            self.assertTrue(archive.exists()); self.assertTrue(keep.exists()); self.assertTrue(link.is_symlink())
            self.assertFalse(stale.exists()); self.assertFalse(Path(str(stale) + '.md5').exists())
            self.assertEqual(Path(str(archive) + '.md5').read_text().split()[0], hashlib.md5(archive.read_bytes()).hexdigest())
            self.assertEqual(run.call_count, 2)

    def test_bad_sidecar_never_publishes_or_prunes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); archive = root / 'new.sql.zst'; archive.write_bytes(b'bad')
            Path(str(archive) + '.json').write_text(json.dumps({'status': 'ok', 'size': 3, 'checksums': {'compressed_md5': 'wrong'}}))
            receipt = root / '.last-success'; receipt.write_text('old receipt')
            with patch.object(lifecycle, 'ROOT', root), patch.object(lifecycle.subprocess, 'run') as run:
                with self.assertRaises(ValueError): lifecycle.complete(archive.name, sidecar=True)
            self.assertEqual(receipt.read_text(), 'old receipt'); self.assertEqual(run.call_count, 1)

    def test_archive_cannot_escape_backup_directory(self):
        for value in ['../outside.sql.zst', '/backup/file.sql.zst', '.hidden.sql.zst']:
            with self.assertRaises(ValueError): lifecycle.complete(value)

    def test_failed_dump_does_not_publish_engine_error_details(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(lifecycle, 'ROOT', root), patch.dict(os.environ, {'DBB_STATUS': 'failed', 'DBB_ERROR': 'sensitive fixture'}), patch.object(lifecycle.subprocess, 'run') as run:
                self.assertEqual(lifecycle.main(), 1)
                self.assertNotIn('sensitive fixture', repr(run.call_args))
            self.assertTrue((root / '.backup-failed').exists())
            self.assertFalse((root / '.last-success').exists())

    def test_redis_schedule_keeps_local_clock(self):
        zone = ZoneInfo('Asia/Tbilisi')
        with patch.dict(os.environ, {'DB01_BACKUP_BEGIN': '0410', 'DEFAULT_BACKUP_INTERVAL': '1440'}):
            before = datetime.datetime(2026, 12, 7, 3, 0, tzinfo=zone)
            self.assertEqual(redis.next_run(before), before.replace(hour=4, minute=10))
            after = before.replace(hour=5)
            self.assertEqual(redis.next_run(after), before.replace(day=8, hour=4, minute=10))

if __name__ == '__main__': unittest.main()
