#!/usr/bin/env bash
# Щоденний бекап MediaMonitor: дамп Postgres + знімок (snapshot) OpenSearch.
#   Postgres:   /var/backups/mediamonitor/pg/mm-YYYY-MM-DD.dump (pg_dump -Fc)
#               зберігаємо 3 щоденні + 2 щотижневі (неділя, у pg/weekly/)
#   OpenSearch: інкрементні знімки в /var/backups/mediamonitor/opensearch, зберігаємо 14 днів
# Якщо задано MM_STORAGEBOX, копіює все на Hetzner Storage Box (rsync по SSH, порт 23).
# Перед стартом перевіряє вільне місце; у Telegram — тиха позначка про успіх і гучна про збій.
# Запуск: cron, див. deploy/ops/README.md.  Відновлення — там же.
set -Eeuo pipefail
source "$(dirname "$(readlink -f "$0")")/common.sh"

BACKUP_ROOT=${MM_BACKUP_ROOT:-/var/backups/mediamonitor}
PG_DIR=$BACKUP_ROOT/pg
OS_DIR=${MM_SNAPSHOT_DIR:-$BACKUP_ROOT/opensearch}
KEEP_DAILY=${KEEP_DAILY:-3}
KEEP_WEEKLY=${KEEP_WEEKLY:-2}
KEEP_OS_DAYS=${KEEP_OS_DAYS:-14}
MIN_FREE_GB=${MIN_FREE_GB:-5}
DAY=$(date +%F)
STEP="старт"

fail() {
  notify "🔴 MediaMonitor: бекап $DAY не вдався (крок: $STEP). Деталі: /var/log/mm-backup.log" || true
  exit 1
}
trap fail ERR

mkdir -p "$PG_DIR/weekly" "$OS_DIR"
chown 1000:1000 "$OS_DIR"   # OpenSearch у контейнері працює від uid 1000

STEP="перевірка вільного місця"
free_gb=$(df -BG --output=avail "$BACKUP_ROOT" | tail -1 | tr -dc 0-9)
last=$(ls -1t "$PG_DIR"/mm-*.dump 2>/dev/null | head -1 || true)
need_gb=$MIN_FREE_GB
if [ -n "$last" ]; then
  last_gb=$(( $(stat -c %s "$last") / 1024 / 1024 / 1024 + 1 ))
  need_gb=$(( need_gb + 2 * last_gb ))
fi
if [ "$free_gb" -lt "$need_gb" ]; then
  notify "🔴 MediaMonitor: бекап $DAY пропущено — на диску ${free_gb} ГБ вільно, потрібно щонайменше ${need_gb} ГБ."
  exit 1
fi

STEP="дамп Postgres"
tmp="$PG_DIR/.mm-$DAY.dump.part"
dc exec -T postgres pg_dump -U mm -d mm -Fc -Z 6 > "$tmp"
STEP="перевірка дампу"
dc exec -T postgres pg_restore -l < "$tmp" > /dev/null
mv -f "$tmp" "$PG_DIR/mm-$DAY.dump"
chmod 600 "$PG_DIR/mm-$DAY.dump"
pg_size=$(du -h "$PG_DIR/mm-$DAY.dump" | cut -f1)
if [ "$(date +%u)" = 7 ]; then
  ln -f "$PG_DIR/mm-$DAY.dump" "$PG_DIR/weekly/mm-$DAY.dump"   # жорстке посилання: місце не дублюється
fi
STEP="ротація Postgres"
ls -1t "$PG_DIR"/mm-*.dump | tail -n +$((KEEP_DAILY + 1)) | xargs -r rm -f
{ ls -1t "$PG_DIR"/weekly/mm-*.dump 2>/dev/null || true; } | tail -n +$((KEEP_WEEKLY + 1)) | xargs -r rm -f

STEP="знімок OpenSearch"
os() { dc exec -T opensearch curl -fsS -H 'Content-Type: application/json' "$@"; }
os -X PUT "localhost:9200/_snapshot/mm_backup" \
   -d '{"type":"fs","settings":{"location":"/mnt/snapshots","compress":true}}' > /dev/null
snap="mm-$(date +%Y%m%d-%H%M)"
res=$(os -X PUT "localhost:9200/_snapshot/mm_backup/$snap?wait_for_completion=true" \
   -d '{"indices":"mm-*","include_global_state":false}')
echo "$res" | grep -q '"state":"SUCCESS"' || { echo "$res" >&2; false; }
STEP="ротація OpenSearch"
cutoff=$(date -d "-$KEEP_OS_DAYS days" +%Y%m%d)
for s in $(os "localhost:9200/_cat/snapshots/mm_backup?h=id" | tr -d '\r'); do
  d=${s#mm-}; d=${d%%-*}
  if [[ "$d" =~ ^[0-9]{8}$ ]] && [ "$d" -lt "$cutoff" ]; then
    os -X DELETE "localhost:9200/_snapshot/mm_backup/$s" > /dev/null
  fi
done
os_size=$(du -sh "$OS_DIR" | cut -f1)

STEP="копія на Storage Box"
# Необов'язково: MM_STORAGEBOX=uXXXXXX@uXXXXXX.your-storagebox.de у .env і ключ /root/.ssh/mm_storagebox.
# Дзеркалить pg/ і opensearch/ (та сама ротація) у mediamonitor/ на Storage Box.
offsite=""
SBOX=$(env_get MM_STORAGEBOX)
if [ -n "$SBOX" ]; then
  SBOX_SSH="ssh -p 23 -i ${MM_STORAGEBOX_KEY:-/root/.ssh/mm_storagebox} -o BatchMode=yes -o StrictHostKeyChecking=accept-new"
  rsync -a -H --delete --partial -e "$SBOX_SSH" "$PG_DIR" "$OS_DIR" "$SBOX:mediamonitor/"
  offsite=" Копія на Storage Box оновлена."
fi

trap - ERR
free_after=$(df -h --output=avail "$BACKUP_ROOT" | tail -1 | tr -d ' ')
notify "✅ Бекап $DAY: Postgres $pg_size, знімки OpenSearch разом $os_size. Вільно на диску: $free_after.$offsite" silent || true
echo "$(date -Is) ok pg=$pg_size os=$os_size free=$free_after"
