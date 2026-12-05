# Bot services on Contabo

Seven bots formerly ran in Herdr terminals: logbook_robot, today_is,
friendly_poker, nephrobot, LeonardoAI, modeling_bot and keyword_seeker_robot.
The shutdown on 2026-10-18 at 16:16 UTC stopped Herdr and its terminals
(SIGHUP, with one SIGKILL). The machine booted again at 16:32 UTC. Herdr
restores terminal layout, not the applications previously running there.
The initiator of that shutdown has not been established.

Since 2026-10-25, new_praxis_bot is also managed by systemd and the same
independent monitor, bringing the total to eight bot services. Its environment
uses certifi 2026.10.23. The previous local lockfile was preserved under
`~/infra-recovery/new-praxis-20261025/uv.lock.before`.

## Operation

Run `./scripts/install-bots` to install/enable the user services. User lingering
is enabled, so services start at boot and survive SSH logout. Existing virtual
environments are used with `uv run --no-sync`; no dependency update is performed.
Services retry after 15 seconds even on a clean process exit. An explicit
`systemctl --user stop` remains stopped until started manually or the next boot.

```sh
systemctl --user list-units 'bot-*'
systemctl --user status bot-logbook_robot
journalctl --user -u bot-logbook_robot -n 50
systemctl --user restart bot-logbook_robot
systemctl --user stop bot-logbook_robot
systemctl --user start bot-logbook_robot
systemctl --user status bot-watch.timer
```

Use Herdr panes for the journal/status commands. Do not also run the same bots
manually: duplicate Telegram polling processes conflict.

For new_praxis_bot, use `systemctl --user status bot-new_praxis_bot` and
`journalctl --user -u bot-new_praxis_bot -n 100 -f`. Its rotating file log is
`~/projects/new_praxis_bot/logs/new_praxis_log.log` (500,000 bytes per file,
three previous files retained).

## Notifications

Bot callbacks still send their existing startup/shutdown messages. Services
use SIGTERM and allow 60 seconds to shut down. An independent stop hook records
exit details, and bot-watch.timer checks services every minute. It notifies
about exits, automatic restart counts, inactive services and recovery, even
when the bot's callback cannot run. Fast crashes between checks are retained.
Pending events survive notification/network failure and are retried. Repeated
crashes are limited to one notification per service per five minutes; recovery
is sent immediately at the next check. The first check after boot sends a
monitor startup notification.

Notifications read TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from the private
raw `~/.config/bot-watch/telegram.env` (mode 600, directory mode 700). The
monitoring notifier sends direct messages to the owner's Telegram ID 227434723.
Backup notifications retain their separate configuration and destination.
Notifications use normal Telegram notifications rather than silent messages. State and pending events
are in `~/.local/state/bot-watch` with private permissions. Logs report error
types only to avoid leaking token-bearing URLs.

```sh
~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python scripts/bot-watch.py test
~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python tests/test_bot_watch.py
```

This checks process availability, not every bot function or event-loop
responsiveness. No monitor on this same machine can send an alert while the
entire machine is powered off or disconnected. Detecting that requires a
heartbeat checked by a service outside Contabo; Uptime Kuma on Contabo itself
does not provide that coverage. After recovery, pending alerts are delivered.

## English Buddy

Since 2026-10-25, English Buddy has four independently monitored services:

| Service | Entry point | File log in the project logs directory |
| --- | --- | --- |
| bot-english_buddy_bot | bot-run | main_log.log |
| bot-english_buddy_worker | worker-run --workers 1 | taskiq_worker_log.log |
| bot-english_buddy_scheduler | scheduler-run --skip-first-run | taskiq_scheduler_log.log |
| bot-english_buddy_webapp | webapp-run --host 0.0.0.0 --port 8881 --no-reload | app_log.log |

The project directory is `~/projects/buddies/english_buddy_bot`. All four
services use its existing `.env` via `uv run --no-sync --env-file .env`.
The worker executes queued jobs; the separate scheduler submits recurring
jobs. `--skip-first-run` preserves the documented production behavior.

The owner explicitly chose to preserve direct webapp access on
`0.0.0.0:8881`; the application does not have built-in authentication.
The local URL is `http://127.0.0.1:8881/`, with the existing server address
usable remotely when network/firewall rules permit.

Use `./scripts/install-bots --english-buddy-only` to install/enable just these
four services. The default command includes all twelve managed services.
Certifi is 2026.10.23; the previous lockfile is preserved at
`~/infra-recovery/english-buddy-20261025/uv.lock.before`. The database migration
revision was checked against the code; no migration was performed.

```sh
systemctl --user status 'bot-english_buddy*'
journalctl --user -u 'bot-english_buddy*.service' -n 100 -f
```

Each file log rotates at 50,000,000 bytes and retains three previous files.
Systemd also captures each service's stdout/stderr in the journal.
