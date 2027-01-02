# Моніторинг і бекапи

Усе працює з cron на самому сервері й пише в Telegram адміну через бота @mediamonitoruabot
(кому: `MM_ALERT_CHAT_ID` у `.env`, інакше перший ID з `MM_ADMIN_TG_IDS`).

## Що перевіряє `mm-monitor.sh` (кожні 2 хв)

| Перевірка | Коли тривога |
|---|---|
| сайт | `https://mediamonitor.org.ua/` не відповідає 200 |
| API | `https://api.mediamonitor.org.ua/health` не відповідає `ok` |
| контейнери | будь-який сервіс compose не в стані running |
| бот | контейнер `bot` не працює або Telegram не приймає токен |
| збір згадок | найновіша згадка в OpenSearch старша за 90 хв |
| диск | `/` зайнятий на 85% і більше |
| сертифікат | HTTPS-сертифікат спливає менше ніж за 14 днів |
| бекап | останній дамп Postgres старший за 26 год |

Тривога надходить після двох невдалих перевірок поспіль (≈4 хв), нагадування — раз на 2 год,
поки не полагодиться, і окреме повідомлення «Відновилося». Пороги — змінні на початку скрипта.
Стан лежить у `/var/lib/mm-monitor/`, журнал — `/var/log/mm-monitor.log`.

Скрипт працює на тому ж сервері, тож якщо сервер вимкнеться повністю, він не повідомить.
Для цього варто додати зовнішню перевірку (UptimeRobot, безкоштовно) на `https://api.mediamonitor.org.ua/health`.

## Що робить `mm-backup.sh` (щодня о 01:30 UTC)

* **Postgres** (користувачі, теми, підписки, посадовці, стенограми…): `pg_dump -Fc` у
  `/var/backups/mediamonitor/pg/mm-РРРР-ММ-ДД.dump`, перевірка дампу `pg_restore -l`.
  Зберігається 3 щоденні і 2 щотижневі (неділя, `pg/weekly/`, жорсткі посилання — місце не дублюється). Кількість — змінні `KEEP_DAILY`, `KEEP_WEEKLY`.
* **OpenSearch** (архів згадок `mm-docs` і перколятор `mm-topics`): знімок у репозиторій
  `mm_backup` → `/var/backups/mediamonitor/opensearch`. Знімки інкрементні, займають
  приблизно розмір індексу; зберігаються 14 днів.
* Перед стартом перевіряє вільне місце (5 ГБ + 2 × останній дамп), інакше пропускає й пише в Telegram.
* Успіх — тихе повідомлення з розмірами, збій — гучне.

Локальні бекапи рятують від помилки в даних чи невдалої міграції; від втрати самого сервера —
копія на Hetzner Storage Box (rsync по SSH, порт 23, дзеркало `pg/` і `opensearch/` у `mediamonitor/`).

### Підключення Storage Box
```bash
ssh-keygen -t ed25519 -N "" -C mediamonitor-backup -f /root/.ssh/mm_storagebox
cat /root/.ssh/mm_storagebox.pub     # вставити як SSH-ключ Storage Box у Hetzner Console
```
У Hetzner Console у Storage Box увімкнути SSH-доступ (і доступ ззовні, якщо Storage Box не в тому ж проєкті).
Далі в `.env`: `MM_STORAGEBOX=uXXXXXX@uXXXXXX.your-storagebox.de` і перевірка:
```bash
ssh -p 23 -i /root/.ssh/mm_storagebox uXXXXXX@uXXXXXX.your-storagebox.de ls
deploy/ops/mm-backup.sh
```

## Встановлення на сервері

```bash
cd /opt/mediamonitor
mkdir -p /var/backups/mediamonitor/opensearch && chown 1000:1000 /var/backups/mediamonitor/opensearch
docker compose up -d opensearch           # підхопити path.repo і том для знімків (≈1 хв без пошуку)
cp deploy/ops/mediamonitor.cron /etc/cron.d/mediamonitor && chmod 644 /etc/cron.d/mediamonitor
cp deploy/ops/logrotate.conf /etc/logrotate.d/mediamonitor
deploy/ops/mm-backup.sh && deploy/ops/mm-monitor.sh   # перший прогін вручну
```

## Відновлення

Postgres (усі сервіси, крім postgres, зупинити):
```bash
docker compose stop collector backfill social positions trends bot api
docker compose exec -T postgres pg_restore -U mm -d mm --clean --if-exists < /var/backups/mediamonitor/pg/mm-2026-12-14.dump
docker compose up -d
```

OpenSearch:
```bash
docker compose exec opensearch curl -s localhost:9200/_cat/snapshots/mm_backup
docker compose exec opensearch curl -s -XDELETE localhost:9200/mm-docs,mm-topics
docker compose exec opensearch curl -s -XPOST -H 'Content-Type: application/json' \
  localhost:9200/_snapshot/mm_backup/ІМ'Я_ЗНІМКА/_restore -d '{"indices":"mm-*"}'
```
