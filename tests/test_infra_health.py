import contextlib
import importlib.util
import json
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('infra_health', ROOT / 'scripts/infra-health.py')
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)
CONFIG = json.loads((ROOT / 'config/monitoring/health.json').read_text())


class HealthTests(unittest.TestCase):
    def test_stale_missing_corrupt_future_and_delivery(self):
        now = 1793736000
        stamp = health.dt.datetime.fromtimestamp(now, health.dt.timezone.utc).isoformat()
        receipt = stamp + ' redis.rdb.zst'
        self.assertEqual(health.backup_health(receipt, 100, 74, 0, now, 93600)[:2], (True, True))
        for age, size, checksum in [(93601, 100, 74), (0, 0, 74), (0, 100, 0), (-301, 100, 74)]:
            self.assertFalse(health.backup_health(receipt, size, checksum, 0, now + age, 93600)[0])
        for bad in ['', stamp + ' ../secret', 'invalid file', '2026-11-03T00:00:00 file']:
            self.assertFalse(health.backup_health(bad, 100, 74, 0, now, 93600)[0])
        self.assertEqual(health.backup_health(receipt, 100, 74, 1, now, 93600)[:2], (True, False))

    def test_debounce_recovery_and_no_repeated_alert(self):
        def sample(ok):
            return {'checks': {'backup.test.archive': {'ok': ok, 'description': 'test'}}}
        old = {}
        first = health.transitions(sample(False), old, CONFIG)
        self.assertEqual(health.pending_alerts(first), [])
        second = health.transitions(sample(False), {'alerts': first}, CONFIG)
        self.assertEqual(health.pending_alerts(second), ['backup.test.archive'])
        second['backup.test.archive']['announced'] = True  # API-confirmed send
        repeated = health.transitions(sample(False), {'alerts': second}, CONFIG)
        self.assertEqual(health.pending_alerts(repeated), [])
        recovery = health.transitions(sample(True), {'alerts': repeated}, CONFIG)
        self.assertEqual(health.pending_alerts(recovery), [])
        recovery = health.transitions(sample(True), {'alerts': recovery}, CONFIG)
        self.assertEqual(health.pending_alerts(recovery), ['backup.test.archive'])
        self.assertIn('RECOVERED', health.notification_text(recovery, ['backup.test.archive']))

    def test_failed_notification_remains_pending_and_missing_probe_not_recovery(self):
        failed = {'checks': {'x': {'ok': False, 'description': 'drop', 'immediate': True}}}
        states = health.transitions(failed, {}, CONFIG)
        self.assertEqual(health.pending_alerts(states), ['x'])
        again = health.transitions(failed, {'alerts': states}, CONFIG)
        self.assertEqual(health.pending_alerts(again), ['x'])
        again['x']['announced'] = True
        unseen = health.transitions({'checks': {}}, {'alerts': again}, CONFIG)
        self.assertTrue(unseen['x']['active'])

    def test_counter_baseline_reset_and_new_series(self):
        self.assertEqual(health.counter_delta({'a': 100}, None), 0)
        self.assertEqual(health.counter_delta({'a': 100}, {'a': 100}), 0)
        self.assertEqual(health.counter_delta({'a': 102, 'b': 1}, {'a': 100}), 3)
        self.assertEqual(health.counter_delta({'a': 2}, {'a': 100}), 2)
        parsed = health.parse_metrics('# comment\nx{a="b"} 3 123\ny NaN\nz +Inf\n')
        self.assertEqual(parsed, {'x{a="b"}': 3})

    @patch.object(health, 'telegram_credentials', return_value=('fixture', 'fixture'))
    @patch.object(health, 'http_get')
    @patch.object(health, 'command')
    def test_new_project_discovered_and_probe_failures(self, command, get, credentials):
        stamp = '2026-11-03T00:00:00+00:00'
        now = health.dt.datetime.fromisoformat(stamp).timestamp()
        def cmd(args):
            if args[-1] == '--services': return 'new-project'
            if args[:2] == ['docker', 'inspect']: return 'true'
            if args[0] == 'systemctl': return 'ActiveState=active\nMemoryCurrent=100\nCPUUsageNSec=200'
            if 'head -c' in ' '.join(args): return stamp + ' archive.zst'
            return '123\n74\n0\n0'
        command.side_effect = cmd
        get.side_effect = lambda url: 'vector_buffer_size_bytes{buffer_id="victorialogs"} 0' if ':9598' in url else ('OK' if url.endswith('/health') else 'vl_storage_is_read_only 0\nvl_http_errors_total{path="/insert/jsonline"} 3')
        result = health.collect(CONFIG, {}, now)
        self.assertTrue(result['checks']['backup.new-project.archive']['ok'])
        self.assertTrue(result['checks']['backup.new-project.pipeline']['ok'])
        command.side_effect = lambda args: '123\n74\n0\n1' if cmd(args) == '123\n74\n0\n0' else cmd(args)
        failed = health.collect(CONFIG, {}, now)
        self.assertFalse(failed['checks']['backup.new-project.pipeline']['ok'])
        self.assertTrue(failed['checks']['backup.new-project.pipeline']['immediate'])
        command.side_effect = cmd
        result = health.collect(CONFIG, {'counters': {'victorialogs': {'vl_http_errors_total{path="/insert/jsonline"}': 1}}}, now)
        self.assertFalse(result['checks']['victorialogs.errors']['ok'])
        self.assertEqual(result['measurements']['victorialogs']['errors_delta'], 2)
        command.side_effect = RuntimeError('simulated failure with private details')
        get.side_effect = TimeoutError('private URL must not escape')
        result = health.collect(CONFIG, {}, now)
        self.assertFalse(result['checks']['backups.discovery']['ok'])
        self.assertFalse(result['checks']['victorialogs.health']['ok'])
        self.assertNotIn('private', json.dumps(result))

    @patch.object(health, 'telegram_credentials', return_value=('fixture-token', 'fixture-chat'))
    @patch.object(health.http.client, 'HTTPSConnection')
    def test_telegram_checks_http_and_api_and_hides_errors(self, connection, credentials):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"ok":true}'
        self.assertTrue(health.send_telegram('test'))
        response.read.return_value = b'{"ok":false}'
        self.assertFalse(health.send_telegram('test'))
        response.status = 500
        response.read.return_value = b'{"ok":true}'
        self.assertFalse(health.send_telegram('test'))
        connection.side_effect = OSError('secret URL')
        self.assertFalse(health.send_telegram('test'))

    def test_history_retention_and_atomic_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'history').mkdir()
            for name in ['2026-09-01.jsonl', '2026-11-01.jsonl', 'keep.txt']:
                (root / 'history' / name).write_text('old')
            now = health.dt.datetime(2026, 11, 3, tzinfo=health.dt.timezone.utc).timestamp()
            sample = {'time': now, 'checks': {}, 'measurements': {}}
            health.persist(root, sample, CONFIG)
            self.assertEqual(json.loads((root / 'state.json').read_text()), sample)
            self.assertFalse((root / 'history/2026-09-01.jsonl').exists())
            self.assertTrue((root / 'history/2026-11-01.jsonl').exists())
            self.assertTrue((root / 'history/keep.txt').exists())

    def test_persisted_delivery_retry_and_recovery_end_to_end(self):
        with tempfile.TemporaryDirectory() as directory:
            argv = ['infra-health.py', '--run', '--state-dir', directory]
            def sample(now, ok):
                return {'time': now, 'checks': {'backup.test': {'ok': ok, 'description': 'test'}},
                        'measurements': {}, 'counters': {}}
            samples = [sample(1000, False), sample(1300, False), sample(1400, False),
                       sample(1600, False), sample(1900, False), sample(2200, True), sample(2500, True)]
            with patch('sys.argv', argv), patch.object(health, 'collect', side_effect=samples), \
                    patch.object(health, 'send_telegram', side_effect=[False, True, True]) as send, \
                    contextlib.redirect_stdout(io.StringIO()):
                for _ in samples:
                    self.assertEqual(health.main(), 0)
            self.assertEqual(send.call_count, 3)
            self.assertIn('PROBLEM', send.call_args_list[0].args[0])
            self.assertIn('RECOVERED', send.call_args_list[-1].args[0])
            state = json.loads((Path(directory) / 'state.json').read_text())
            self.assertFalse(state['alerts']['backup.test']['active'])
            self.assertFalse(state['notification_failed'])


if __name__ == '__main__':
    unittest.main()
