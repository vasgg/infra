#!/usr/bin/env python3
"""Watch systemd bot processes; keep notifications independent of bot callbacks."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

PROJECTS = (
    "logbook_robot", "today_is", "friendly_poker", "nephrobot",
    "LeonardoAI", "modeling_bot", "keyword_seeker_robot", "new_praxis_bot",
    "english_buddy_bot", "english_buddy_worker", "english_buddy_scheduler", "english_buddy_webapp",
)
UNITS = tuple(f"bot-{name}.service" for name in PROJECTS)
ROOT = Path.home() / ".local/state/bot-watch"
CONFIG = Path.home() / ".config/bot-watch/telegram.env"


def save(path, value):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def load(path):
    return json.loads(path.read_text()) if path.exists() else {}


def send(text):
    # Values are literal, not shell syntax. Never log the configuration,
    # request URLs or exception messages (URLs contain the Telegram token).
    config = {}
    for line in CONFIG.read_text().splitlines():
        if line and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            config[key.strip()] = value
    token = config.get("TELEGRAM_BOT_TOKEN", "")
    chat = config.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        raise RuntimeError("Missing Telegram configuration")
    payload = urllib.parse.urlencode({"chat_id": chat, "text": text,
                                     "disable_notification": "false"}).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=payload,
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        if not json.load(response).get("ok"):
            raise RuntimeError("Telegram did not acknowledge delivery")
    print("Telegram delivery confirmed", flush=True)


def states():
    result = subprocess.run(
        ["systemctl", "--user", "show", *UNITS, "--property=Id,ActiveState,SubState,NRestarts"],
        check=True, capture_output=True, text=True, timeout=15,
    )
    found = {}
    for block in result.stdout.strip().split("\n\n"):
        properties = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if properties.get("Id") in UNITS:
            found[properties["Id"]] = properties
    if set(found) != set(UNITS):
        raise RuntimeError("Incomplete service inventory")
    return found


def record(unit):
    if unit not in UNITS:
        raise ValueError("Unknown bot unit")
    save(ROOT / f"{unit}.{time.time_ns()}.pending", {
        "time": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "result": os.environ.get("SERVICE_RESULT", "unknown"),
        "code": os.environ.get("EXIT_CODE", "unknown"),
        "status": os.environ.get("EXIT_STATUS", "unknown"),
    })
    print(f"Recorded stop: {unit}", flush=True)


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def check():
    previous = load(ROOT / "state.json")
    boot = boot_id()
    current = states()
    now = time.time()
    # Persist only acknowledged events so unavailable Telegram is retried.
    if previous.get("boot") != boot:
        send("Contabo: мониторинг ботов запущен после загрузки сервера. "
             "Контроль служб и автоперезапуск включены.")
        previous = {"boot": boot, "units": {}}
        save(ROOT / "state.json", previous)
    for unit, info in current.items():
        old = previous.setdefault("units", {}).get(unit, {})
        pending_paths = sorted(ROOT.glob(f"{unit}.*.pending"))
        pending = load(pending_paths[-1]) if pending_paths else {}
        running = info.get("ActiveState") == "active" and info.get("SubState") == "running"
        restarts = int(info.get("NRestarts", 0))
        changed = restarts != old.get("restarts", restarts)
        down = not running and old.get("running", True)
        recovered = running and old.get("running") is False
        if pending or changed or down or recovered:
            # A crash loop must not flood the admin, but retain its latest event.
            if now - old.get("sent_at", 0) < 300 and not recovered:
                continue
            message = [f"Contabo: {unit}"]
            if pending:
                message.append(f"Процесс завершился: {pending['time']}; "
                               f"result={pending['result']}, "
                               f"{pending['code']}={pending['status']}.")
            message.append("Служба работает." if running else
                           f"ВНИМАНИЕ: служба {info.get('ActiveState')}/{info.get('SubState')}.")
            message.append(f"Автоматических перезапусков: {restarts}.")
            send("\n".join(message))
            # Remove only acknowledged events. Concurrent stop hooks write new
            # unique files without waiting for Telegram or the monitor lock.
            for pending_path in pending_paths:
                pending_path.unlink(missing_ok=True)
            sent_at = now
        else:
            sent_at = old.get("sent_at", 0)
        previous["units"][unit] = {"running": running, "restarts": restarts, "sent_at": sent_at}
        save(ROOT / "state.json", previous)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("check", "record", "test"))
    parser.add_argument("unit", nargs="?")
    args = parser.parse_args()
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.mode == "record":
        record(args.unit)
        return
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.mode == "test":
            send("Contabo: проверка независимого оповещения. "
                 f"В мониторинг включено служб: {len(PROJECTS)}.")
        else:
            check()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"bot-watch failed ({type(error).__name__}); pending events retained", flush=True)
        raise SystemExit(1) from None
