# VictoriaLogs и Vector на Contabo

## Схема и границы этого шага

VictoriaLogs 1.55.0 работает отдельным Compose-проектом `infra-logs`.
Образ закреплён версией и digest. Данные — Docker volume `infra-logs_logs_data`.
Vector 0.59.0 устанавливается нативной systemd-службой, бинарный архив проверяется
по закреплённому SHA256. Foundation подключается отдельно, VPS в Тбилиси выключен.

Установка не требует изменения основного `.env`, перезапуска PostgreSQL, Redis,
Caddy или Docker. Для регистрации Vector нужны административные права Ubuntu.

Источники Vector:

- stdout/stderr Docker-контейнеров, автоматически включая новые контейнеры;
- journald только для `ssh.service`, `docker.service`, `containerd.service`, `cron.service`.

Логи приложений Docker не читаются повторно из файлов или journald. Сам VictoriaLogs
исключён из Docker-источника, а Vector не включён в journald, чтобы избежать циклов
при ошибках отправки. Их собственные журналы остаются доступны через Compose/systemctl.
Для фоновых процессов в tmux и произвольных файлов отдельный сбор пока не настроен.

В Ubuntu 24.04/systemd 255 необходимо `current_boot_only: true`: Vector запрещает
`false` для systemd 250–257. Journald читается только в пределах текущей загрузки ОС;
непрочитанные записи предыдущей загрузки после перезагрузки сервера не подхватываются.
Уже доставленные записи остаются в VictoriaLogs. Ограничение описано в
[release notes Vector](https://vector.dev/releases/0.52.0/).

## Установка

На сервере из `~/projects/infra`:

```sh
./scripts/logs validate
./scripts/logs pull
./scripts/logs up
sudo ./scripts/install-vector
```

Команды выше предназначены для новой установки.
У SSH-пользователя нет беспарольного sudo.
Пароль sudo вводится только в собственном терминале сервера, не в переписке.

`install-vector` предназначен для **первой установки** и останавливается при обнаружении
существующей службы/конфигурации/учётной записи Vector. Он проверяет архив, конфигурацию,
регрессионные тесты и unit; создаёт системного пользователя `vector`; устанавливает
root-owned бинарник, конфигурацию и unit; включает службу и проверяет endpoint метрик.
Другие службы не перезапускаются. Проверка окружения выполняется ещё до установки файлов.

Для осмотренной незавершённой установки от 11 октября добавлен режим
`sudo ./scripts/install-vector --resume`: он принимает только известные контрольные
суммы установленного бинарника/старого конфига, неизменённые unit и VRL, ожидаемого
пользователя, выключенную и неактивную службу. Сохраняет прежние настройки в
`/var/backups/vector-install.*`, исправляет конфигурацию и завершает запуск без
повторного скачивания. Это разовое восстановление, а не универсальный upgrade-режим.

Vector получает группы `docker` и `systemd-journal`. Первая фактически даёт широкие
права управления Docker/хостом: `docker.sock` не предоставляет отдельных read-only
разрешений. `NoNewPrivileges`, ограничения systemd и непривилегированный UID полезны,
но не устраняют этот риск. API Vector отключён, метрики доступны только локально.

## Скрипты и файлы

| Файл | Назначение |
| --- | --- |
| `scripts/logs` | Выбирает только `compose.logs.yml` и проект `infra-logs`; не читает основной `.env` |
| `scripts/install-vector` | Однократная установка native Vector с sudo |
| `config/logs/vector.yaml` | Источники, транспорт, буфер, метрики |
| `config/logs/normalize.vrl` | Метаданные, JSON и маскирование секретов |
| `config/logs/vector.service` | Пользователь, права, лимиты и автоперезапуск Vector |
| `tests/vector.json` | Проверки времени, метаданных, вложенных секретов и plaintext |

После установки Vector использует копии в `/etc/vector`, а не файлы рабочего каталога.
Путь `config/logs/normalize.vrl` разрешается относительно `/etc/vector`.
Правка репозитория сама по себе запущенную службу не меняет.

Проверка изменений до применения:

```sh
cd ~/projects/infra
vector validate --no-environment config/logs/vector.yaml
vector test config/logs/vector.yaml tests/vector.json
```

Для обновления конфигурации сначала сохраните `/etc/vector` в защищённый каталог для
отката, установите новые `vector.yaml` и `config/logs/normalize.vrl` через `sudo install`,
затем проверьте установленную конфигурацию от имени агента:

```sh
sudo sh -c 'cd /etc/vector && runuser -u vector -- /usr/local/bin/vector validate --skip-healthchecks /etc/vector/vector.yaml'
sudo systemctl restart vector
```

Перезапускается только Vector. Приложения продолжают писать локальные логи, однако
Docker-источник не даёт гарантии чтения всех сообщений, появившихся во время остановки
агента. Изменение `data_dir`/имени sink может оставить старый буфер непрочитанным —
не делайте это при наличии очереди.

Обновление версий — отдельная операция: проверить release notes, заменить digest/SHA256,
провести те же тесты, сохранить прежние конфиги/бинарник и совместимую копию хранилища.
Автоматического обновления версий нет; `install-vector` не является upgrade-скриптом.

## Доступ и поиск

На ноутбуке:

```sh
ssh -N -L 127.0.0.1:9428:127.0.0.1:9428 contabo
```

Открыть `http://127.0.0.1:9428/select/vmui/`. Пока туннель работает, доступны UI и API.
При конфликте локального порта используйте `19428` слева и откройте этот порт в браузере.
На публичном IP ни 9428, ни 9598 не публикуются. На самом Contabo API доступен локальным
пользователям; встроенной аутентификации эта конфигурация не добавляет.

Примеры LogsQL после включения агента:

```text
host:="contabo"
host:="contabo" service:="postgres"
host:="contabo" source_type:="journald"
host:="contabo" level:="error"
host:="contabo" "error"
request_id:="нужный-id"
```

Верхние поля: `host`, `service`, `project`, `source_type`, `timestamp`.
После приёма VictoriaLogs использует `_time`, `_msg` и `_stream`.
Время берётся из Docker/journald, сохраняется как UTC; не подменяется временем
из JSON приложения. Часовой пояс отображения UI проверяйте при выборе интервала.
JSON сохраняется в `event` после удаления чувствительных полей; существующие
`level`, `request_id`, `trace_id`, `status`, `duration` дополнительно поднимаются наверх.
В plaintext уровень не угадывается, поэтому поиск по тексту нужен тоже.

## Секреты и ограничения обработки

Docker labels и произвольные метаданные journald не пересылаются; сохраняются только
выбранные поля. Чувствительные JSON-ключи удаляются рекурсивно, включая объекты в массивах.
Из строк маскируются Telegram-токены, JWT, известные URL с user/password,
Authorization/cookie/password/token и сходные key=value-поля, блоки private key.
Для plaintext правило удаляет остаток строки после чувствительного ключа — это
намеренная потеря части сообщения ради защиты. JSON-сообщение сериализуется заново
после удаления секретов, поэтому исходные байты не сохраняются.

Маскирование происходит **до** записи в disk buffer. При ошибке VRL событие отбрасывается,
а не пропускается без обработки. Нет общего фильтра `/health`.
Регулярные выражения не гарантируют обнаружение любых возможных секретов: новые форматы
логов нужно проверять и добавлять тесты. Приложениям также не следует логировать секреты.

## Буфер, хранение, ресурсы

- Vector: disk buffer 512 МиБ в `/var/lib/vector`, `when_full: block`, batch до 1 МиБ/2 с,
  HTTP timeout 30 с, повторные попытки с задержкой до 30 с. Под нагрузкой память
  ограничивается systemd: `MemoryHigh=256M`, `MemoryMax=512M`, `CPUQuota=50%` (0.5 vCPU).
- Метрики Vector: `http://127.0.0.1:9598/metrics`; API для tap/top не включён.
- VictoriaLogs: retention 7 дней для начального замера, ограничение удаления старых
  дневных разделов при 10 ГиБ, прекращение приёма при свободном месте менее 5 ГиБ;
  контейнер максимум 1 ГиБ RAM и 1 vCPU, кэши до 512 МиБ.
- Ограничение retention по размеру **не является жёсткой квотой**: последние дневные
  разделы сохраняются, очистка периодическая. Свободное место нужно наблюдать отдельно.
- Переход к 30 дням — после замера реального роста за несколько суток.

Если VictoriaLogs недоступен, Vector повторяет доставку и использует ограниченную очередь.
При заполнении очереди блокируется сбор; приложения продолжают писать в свои локальные
журналы. Их ротация может удалить ещё не прочитанные сообщения. Disk buffer не означает
exactly-once, возможны дубликаты и потери при сбоях/переполнении. Docker source не имеет
полноценного устойчивого checkpoint для всех сценариев перезапуска.

Проверка состояния:

```sh
./scripts/logs status
./scripts/logs logs
systemctl status vector --no-pager
sudo journalctl -u vector --since '10 minutes ago' --no-pager
curl -fsS http://127.0.0.1:9598/metrics | grep -E '^vector_(buffer_(size|max_size)_(bytes|events)|component_(errors|discarded_events|sent_events)_total)'
docker stats --no-stream infra-logs-victorialogs-1
df -h /
```

Размер очереди в версии 0.59.0 показывают `vector_buffer_size_bytes` и
`vector_buffer_size_events`, предел — `vector_buffer_max_size_bytes` (512 МиБ).
Наблюдайте рост очереди, ошибки доставки/преобразования и отброшенные события.
Локальный `infra-health.timer` опрашивает метрики каждые 5 минут,
сохраняет историю и отправляет уведомления о сбоях/восстановлении в Telegram;
см. [мониторинг и пороги](monitoring.md). Отдельный Prometheus не установлен.
Ошибки самого агента проверяются локальным `journalctl`.

## Приёмка и откат

До постоянной установки проверяются `vector validate`, восемь VRL-тестов и сквозная
доставка из временного Docker-контейнера через native Vector. Отдельный тест останавливает
новый VictoriaLogs, создаёт событие, аварийно завершает тестовый агент и проверяет доставку
из disk buffer после восстановления. Он не затрагивает PostgreSQL/Redis/Caddy.

При новой установке после `sudo ./scripts/install-vector` обязательно проверить:

1. `systemctl is-active vector` и доступность метрик.
2. Поступление реальных Docker-логов и journald по двум разным `source_type`.
3. Корректность host/service/UTC и отсутствие дублей в выбранных контрольных событиях.
4. Ошибки агента, размер очереди, RAM/CPU и рост диска спустя несколько суток.

Откат останавливает только новые компоненты, сохраняя данные:

```sh
sudo systemctl disable --now vector
./scripts/logs stop
```

Не используйте `docker compose down -v`: volume содержит историю логов.
Persistent volume переживает пересоздание контейнера, но не потерю VPS. Независимая
резервная копия истории логов пока не автоматизирована. Для согласованной ручной копии
остановите VictoriaLogs, снимите архив volume, запустите его снова:

```sh
umask 077
./scripts/logs stop
docker run --rm --network none --entrypoint tar \
  -v infra-logs_logs_data:/storage:ro infra-db-backup:nfrastack-5.1.1 \
  -czf - -C /storage . > "$HOME/victorialogs-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
./scripts/logs up
```

Если архивирование завершилось ошибкой, всё равно верните хранилище командой `up`.
Восстанавливать сначала в отдельный volume с той же закреплённой версией, проверять
чтение и запросы; рабочий volume не перезаписывать. Копию следует унести с VPS.
Vector во время короткой остановки хранилища использует свой буфер.

Официальные справочники:

- https://docs.victoriametrics.com/victorialogs/data-ingestion/vector/
- https://docs.victoriametrics.com/victorialogs/#retention
- https://vector.dev/docs/reference/configuration/sources/docker_logs/
- https://vector.dev/docs/reference/configuration/sources/journald/
- https://vector.dev/docs/architecture/buffering-model/
