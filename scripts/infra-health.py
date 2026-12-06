#!/usr/bin/env python3
"""Read-only infrastructure probes; --run persists samples and alerts on transitions."""
import argparse
import datetime as dt
import fcntl
import http.client
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = Path.home() / '.local/state/infra-health'
ERROR_COUNTERS = ('vector_component_errors_total', 'vl_errors_total', 'vl_http_errors_total',
                  'vl_udp_errors_total', 'vm_http_request_errors_total', 'vm_tcplistener_errors_total')
COUNTERS = ERROR_COUNTERS + ('vector_component_discarded_events_total', 'vl_rows_dropped_total')


def command(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=8, cwd=ROOT)
    if result.returncode:
        # Docker/config stderr and subprocess exceptions can contain credentials.
        raise RuntimeError('probe command failed')
    return result.stdout.strip()


def http_get(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        data = response.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise ValueError('metrics response too large')
    return data.decode()


def parse_metrics(body):
    samples = {}
    for line in body.splitlines():
        match = re.fullmatch(r'([a-zA-Z_:][a-zA-Z0-9_:]*(?:\{.*\})?)\s+(\S+)(?:\s+\S+)?', line)
        if match:
            value = float(match[2])
            if math.isfinite(value):
                samples[match[1]] = value
    return samples


def metric_sum(samples, name, label=None):
    return sum(value for key, value in samples.items()
               if key.split('{')[0] == name and (label is None or label in key))


def counter_delta(current, previous):
    if previous is None:
        return 0  # First observation is a baseline, not an incident history.
    return sum(max(0, value - previous.get(key, 0)) if value >= previous.get(key, 0)
               else value for key, value in current.items())


def backup_health(receipt, size, checksum_size, delivery_failed, now, max_age):
    try:
        stamp, filename = receipt.split()
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', filename):
            raise ValueError('invalid filename')
        parsed = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError('timestamp must have timezone')
        age = now - parsed.timestamp()
        valid = -300 <= age <= max_age and size > 0 and checksum_size > 0
    except (ValueError, OverflowError):
        return False, False, None
    return valid, not delivery_failed, round(age)


def collect(config, previous, now):
    checks, measurements, counters = {}, {}, {}

    def add(key, ok, description, immediate=False):
        checks[key] = {'ok': bool(ok), 'description': description, 'immediate': immediate}

    compose = ['docker', 'compose', '--env-file', 'config/backups/.env', '-p',
               'infra-backups', '-f', 'compose.backups.yml']
    try:
        services = command(compose + ['config', '--services']).splitlines()
        if not services or any(not re.fullmatch(r'[a-zA-Z0-9_-]+', s) for s in services):
            raise ValueError('invalid service list')
        add('backups.discovery', True, 'Backup service discovery')
    except Exception:
        services = []
        add('backups.discovery', False, 'Cannot discover backup services / Docker unavailable')
    for service in services:
        prefix = 'backup.' + service
        try:
            container = 'infra-backups-' + service + '-1'
            running = command(['docker', 'inspect', '--format', '{{.State.Running}}', container]) == 'true'
            add(prefix + '.running', running, service + ': backup container running')
            if not running:
                continue
            receipt = command(['docker', 'exec', container, 'sh', '-c',
                               'head -c 4096 /backup/.last-success 2>/dev/null || true'])
            pieces = receipt.split()
            filename = pieces[1] if len(pieces) == 2 else ''
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', filename):
                raise ValueError('invalid receipt')
            # Only validated basenames reach the container; shell positional args
            # keep filenames out of shell code. No database contents are read.
            details = command(['docker', 'exec', container, 'sh', '-c',
                               'stat -c %s "/backup/$1" 2>/dev/null || echo 0; '
                               'stat -c %s "/backup/$1.md5" 2>/dev/null || echo 0; '
                               'if [ -e /backup/.telegram-failed ]; then echo 1; else echo 0; fi; '
                               'if [ -e /backup/.backup-failed ]; then echo 1; else echo 0; fi',
                               '_', filename]).splitlines()
            size, checksum_size, delivery, pipeline_failure = map(int, details)
            max_age = config['backup_age_overrides_hours'].get(service, config['backup_max_age_hours']) * 3600
            fresh, delivered, age = backup_health(receipt, size, checksum_size, delivery, now, max_age)
            add(prefix + '.archive', fresh, service + ': fresh receipt, archive and checksum required')
            add(prefix + '.telegram', delivered, service + ': backup Telegram delivery')
            add(prefix + '.pipeline', not pipeline_failure, service + ': last backup verification succeeded', immediate=True)
            measurements[prefix] = {'age_seconds': age, 'archive_bytes': size}
        except Exception:
            add(prefix + '.archive', False, service + ': backup receipt/archive cannot be verified')

    try:
        info = dict(line.split('=', 1) for line in command([
            'systemctl', 'show', 'vector.service', '-p', 'ActiveState',
            '-p', 'MemoryCurrent', '-p', 'CPUUsageNSec']).splitlines())
        active = info.get('ActiveState') == 'active'
        measurements['vector_systemd'] = {
            key: int(info[key]) for key in ['MemoryCurrent', 'CPUUsageNSec']
            if info.get(key, '').isdigit()}
    except Exception:
        active = False
    add('vector.service', active, 'Vector system service active')
    try:
        http_get('http://127.0.0.1:9428/health')
        add('victorialogs.health', True, 'VictoriaLogs HTTP health')
    except Exception:
        add('victorialogs.health', False, 'VictoriaLogs HTTP health')
    for component, port in [('vector', 9598), ('victorialogs', 9428)]:
        try:
            samples = parse_metrics(http_get(f'http://127.0.0.1:{port}/metrics'))
            expected = 'vector_buffer_size_bytes' if component == 'vector' else 'vl_storage_is_read_only'
            if not any(key.split('{')[0] == expected for key in samples):
                raise ValueError('expected metrics absent')
            add(component + '.metrics', True, component + ': metrics endpoint')
            current = {k: v for k, v in samples.items() if k.split('{')[0] in COUNTERS}
            old = previous.get('counters', {}).get(component)
            counters[component] = current
            errors = {k: v for k, v in current.items() if k.split('{')[0] in ERROR_COUNTERS}
            drops = {k: v for k, v in current.items() if k.split('{')[0] not in ERROR_COUNTERS}
            errors_old = None if old is None else {k: v for k, v in old.items() if k.split('{')[0] in ERROR_COUNTERS}
            drops_old = None if old is None else {k: v for k, v in old.items() if k.split('{')[0] not in ERROR_COUNTERS}
            delta_errors, delta_drops = counter_delta(errors, errors_old), counter_delta(drops, drops_old)
            add(component + '.errors', delta_errors == 0, component + ': increasing error counters')
            add(component + '.drops', delta_drops == 0, component + ': dropped events increased', immediate=True)
            measurements[component] = {'errors_delta': delta_errors, 'drops_delta': delta_drops}
            if component == 'vector':
                queued = metric_sum(samples, 'vector_buffer_size_bytes', 'buffer_id="victorialogs"')
                old_queue = previous.get('measurements', {}).get('vector', {}).get('buffer_bytes', queued)
                streak = previous.get('growth_checks', 0) + 1 if queued > old_queue else 0
                measurements[component].update(buffer_bytes=queued, growth_checks=streak)
                add('vector.buffer', queued < config['vector_buffer_max_mib'] * 1024**2 and
                    streak < config['vector_buffer_growth_checks'], 'Vector queue too large or keeps growing')
            else:
                add('victorialogs.writable', metric_sum(samples, 'vl_storage_is_read_only') == 0,
                    'VictoriaLogs storage writable')
                measurements[component].update(
                    data_bytes=metric_sum(samples, 'vl_data_size_bytes'),
                    rows=metric_sum(samples, 'vl_storage_rows'),
                    rss_bytes=metric_sum(samples, 'process_resident_memory_bytes'),
                    cpu_seconds=metric_sum(samples, 'process_cpu_seconds_total'))
        except Exception:
            add(component + '.metrics', False, component + ': metrics endpoint unavailable/invalid')
    disk = shutil.disk_usage(ROOT)
    measurements['disk'] = {'free_bytes': disk.free, 'total_bytes': disk.total}
    add('disk.free', disk.free >= config['disk_min_free_gib'] * 1024**3 and
        disk.free / disk.total * 100 >= config['disk_min_free_percent'], 'Disk free space below threshold')
    try:
        token, chat = telegram_credentials()
        add('notifications.config', bool(token and chat), 'Telegram notification credentials configured')
    except Exception:
        add('notifications.config', False, 'Telegram notification credentials unavailable')
    return {'time': now, 'checks': checks, 'measurements': measurements, 'counters': counters,
            'growth_checks': measurements.get('vector', {}).get('growth_checks', 0)}


def transitions(sample, old, config):
    states = old.get('alerts', {})
    updated = {}
    # Missing probes must not resolve previously active alerts (e.g. Docker down).
    for key in set(states) | set(sample['checks']):
        state = dict(states.get(key, {'active': False, 'announced': False, 'bad': 0, 'good': 0}))
        check = sample['checks'].get(key)
        if check is not None:
            state['description'] = check['description']
            state['bad'] = 0 if check['ok'] else state['bad'] + 1
            state['good'] = state['good'] + 1 if check['ok'] else 0
            threshold = 1 if check.get('immediate') else config['failure_checks']
            if state['bad'] >= threshold:
                state['active'] = True
            if state['good'] >= config['recovery_checks']:
                state['active'] = False
        updated[key] = state
    return updated


def pending_alerts(states):
    return [key for key in sorted(states) if states[key]['active'] != states[key]['announced']][:20]


def notification_text(states, keys):
    lines = ['INFRA ' + socket.gethostname()]
    for key in keys:
        state = states[key]
        lines.append(('PROBLEM: ' if state['active'] else 'RECOVERED: ') + key + ' — ' + state['description'])
    return '\n'.join(lines)


def telegram_credentials():
    # These files use Compose raw syntax: no shell sourcing or quote stripping.
    env = {}
    for line in (ROOT / 'config/backups/common.env').read_text().splitlines():
        if '=' in line and not line.startswith('#'):
            key, value = line.split('=', 1)
            env[key] = value
    return env['TELEGRAM_BOT_TOKEN'], env['TELEGRAM_CHAT_ID']


def send_telegram(message):
    try:
        token, chat = telegram_credentials()
        if not token or not chat:
            return False
        connection = http.client.HTTPSConnection('api.telegram.org', timeout=10)
        try:
            body = urllib.parse.urlencode({'chat_id': chat, 'text': message})
            connection.request('POST', '/bot' + token + '/sendMessage', body,
                               {'Content-Type': 'application/x-www-form-urlencoded'})
            response = connection.getresponse()
            payload = response.read(65536)
            return response.status == 200 and json.loads(payload).get('ok') is True
        finally:
            connection.close()
    except Exception:
        # Never log a URL, Telegram response, env value or exception message.
        return False


def atomic_json(path, data):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.write-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, sort_keys=True)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def persist(directory, sample, config):
    atomic_json(directory / 'state.json', sample)
    history = directory / 'history'
    history.mkdir(mode=0o700, exist_ok=True)
    day = dt.datetime.fromtimestamp(sample['time'], dt.timezone.utc).strftime('%Y-%m-%d')
    summary = {k: sample[k] for k in ['time', 'measurements', 'checks']}
    with (history / (day + '.jsonl')).open('a') as stream:
        stream.write(json.dumps(summary, sort_keys=True) + '\n')
    cutoff = dt.datetime.fromtimestamp(sample['time'], dt.timezone.utc).date() - dt.timedelta(days=config['history_days'] - 1)
    for path in history.glob('????-??-??.jsonl'):
        try:
            if dt.date.fromisoformat(path.stem) < cutoff:
                path.unlink()
        except ValueError:
            continue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='Read-only probes, no state or notifications')
    mode.add_argument('--run', action='store_true', help='Scheduled sample, transitions, notifications')
    mode.add_argument('--status', action='store_true', help='Show the last persisted sample')
    mode.add_argument('--test-notification', action='store_true', help='Send one clearly labelled delivery test')
    parser.add_argument('--config', type=Path, default=ROOT / 'config/monitoring/health.json')
    parser.add_argument('--state-dir', type=Path, default=STATE_DIR)
    args = parser.parse_args()
    if args.test_notification:
        ok = send_telegram('INFRA ' + socket.gethostname() + ': notification delivery test. No incident is being reported.')
        print('Notification test: ' + ('delivered (API confirmed)' if ok else 'FAILED'))
        return 0 if ok else 2
    config = json.loads(args.config.read_text())
    for key, value in config.items():
        if key == 'backup_age_overrides_hours':
            assert isinstance(value, dict) and all(isinstance(v, (int, float)) and v > 0 for v in value.values())
        else:
            assert isinstance(value, (int, float)) and value > 0, 'invalid threshold'
    path = args.state_dir / 'state.json'
    old = json.loads(path.read_text()) if path.exists() else {}
    if args.status:
        print(json.dumps(old, indent=2)); return 0
    if args.check:
        sample = collect(config, old, time.time())
        print(json.dumps(sample, indent=2))
        return 0 if all(c['ok'] for c in sample['checks'].values()) else 1
    os.umask(0o077)
    args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (args.state_dir / '.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Another check is running'); return 0
        old = json.loads(path.read_text()) if path.exists() else {}
        sample = collect(config, old, time.time())
        states = transitions(sample, old, config)
        sample['alerts'] = states
        keys = pending_alerts(states)
        sample['last_notification_attempt'] = old.get('last_notification_attempt', 0)
        sample['notification_failed'] = old.get('notification_failed', False)
        if keys and sample['time'] - sample['last_notification_attempt'] >= config['notification_retry_seconds']:
            sample['last_notification_attempt'] = sample['time']
            delivered = send_telegram(notification_text(states, keys))
            sample['notification_failed'] = not delivered
            if delivered:
                for key in keys:
                    states[key]['announced'] = states[key]['active']
        elif not keys:
            sample['notification_failed'] = False
        persist(args.state_dir, sample, config)
        print(json.dumps({'checked_at': sample['time'], 'failed_checks': [k for k, c in sample['checks'].items() if not c['ok']],
                          'active_alerts': [k for k, s in states.items() if s['active']],
                          'notification_failed': sample['notification_failed']}))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print('infra-health failed: ' + type(error).__name__ + ' (details suppressed)')
        raise SystemExit(2)
