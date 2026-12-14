#!/usr/bin/env bash
# Моніторинг MediaMonitor, запуск щохвилини-дві з cron. Сповіщення в Telegram адміну
# (той самий бот @mediamonitoruabot, chat = MM_ALERT_CHAT_ID або перший MM_ADMIN_TG_IDS).
# Пише лише при зміні стану: «впало» (після 2 невдалих перевірок поспіль), нагадування
# кожні REMIND_MIN хвилин, поки не працює, і «відновилося».
set -uo pipefail
source "$(dirname "$(readlink -f "$0")")/common.sh"

SITE_URL=${MM_SITE_URL:-https://mediamonitor.org.ua}
API_URL=${MM_API_URL:-https://api.mediamonitor.org.ua}
STATE_DIR=${MM_MONITOR_STATE:-/var/lib/mm-monitor}
FAILS_TO_ALERT=${FAILS_TO_ALERT:-2}
REMIND_MIN=${REMIND_MIN:-120}
DISK_WARN=${DISK_WARN:-85}           # % зайнятого місця на /
FRESH_MAX_MIN=${FRESH_MAX_MIN:-90}   # найновіша згадка в індексі не старша за N хв
CERT_WARN_DAYS=${CERT_WARN_DAYS:-14}
mkdir -p "$STATE_DIR"
now=$(date +%s)

# report ІМ'Я ok|fail "що сталося"
report() {
  local name=$1 status=$2 msg=$3 f="$STATE_DIR/$1"
  local fails=0 alerted=0 last=0
  [ -f "$f" ] && read -r fails alerted last < "$f"
  if [ "$status" = ok ]; then
    if [ "$alerted" = 1 ]; then
      notify "🟢 Відновилося: $name — $msg"
    fi
    rm -f "$f"
    return
  fi
  fails=$((fails + 1))
  if [ "$fails" -ge "$FAILS_TO_ALERT" ]; then
    if [ "$alerted" = 0 ]; then
      notify "🔴 MediaMonitor: $name — $msg" && { alerted=1; last=$now; }
    elif [ $((now - last)) -ge $((REMIND_MIN * 60)) ]; then
      notify "🔴 Досі не працює: $name — $msg" && last=$now
    fi
  fi
  echo "$fails $alerted $last" > "$f"
}

http_check() {  # http_check ІМ'Я URL [рядок, що має бути у відповіді]
  local body code
  body=$(curl -sS -m 20 -o - -w '\n%{http_code}' "$2" 2>&1)
  code=${body##*$'\n'}
  if [ "$code" = 200 ] && { [ -z "${3:-}" ] || grep -q "$3" <<<"$body"; }; then
    report "$1" ok "$2 відповідає"
  else
    report "$1" fail "$2 відповідає кодом ${code:-—}"
  fi
}

# 1. Сайт і API (через nginx і TLS, як бачить відвідувач)
http_check "сайт" "$SITE_URL/"
http_check "API" "$API_URL/health" '"ok"'

# 2. Контейнери: усі створені сервіси compose мають бути running
down=$(dc ps -a --format '{{.Service}} {{.State}}' 2>/dev/null | awk '$2!="running"{print $1}' | sort | xargs)
if dc ps -a --format '{{.Service}}' >/dev/null 2>&1; then
  if [ -z "$down" ]; then report "контейнери" ok "усі сервіси працюють"
  else report "контейнери" fail "не працюють: $down"; fi
else
  report "контейнери" fail "docker compose не відповідає"
fi

# 3. Бот: контейнер працює і токен приймається Telegram
if [ "$(dc ps --format '{{.State}}' bot 2>/dev/null)" != running ]; then
  report "бот" fail "контейнер bot не працює"
elif ! curl -fsS -m 20 "https://api.telegram.org/bot${TG_TOKEN}/getMe" | grep -q '"ok":true'; then
  report "бот" fail "Telegram не приймає токен бота або недоступний"
else
  report "бот" ok "бот працює"
fi

# 4. Свіжість даних: збирачі пишуть нові згадки
latest=$(dc exec -T opensearch curl -fsS -H 'Content-Type: application/json' \
  "localhost:9200/mm-docs/_search?filter_path=hits.hits._source.published_at" \
  -d '{"size":1,"_source":["published_at"],"sort":[{"published_at":"desc"}],
       "query":{"range":{"published_at":{"lte":"now"}}}}' 2>/dev/null \
  | grep -o '"published_at":"[^"]*"' | cut -d'"' -f4)
if [ -z "$latest" ]; then
  report "збір згадок" fail "не вдалося прочитати індекс mm-docs"
else
  age=$(( (now - $(date -d "$latest" +%s)) / 60 ))
  if [ "$age" -gt "$FRESH_MAX_MIN" ]; then
    report "збір згадок" fail "нових згадок немає вже $age хв"
  else
    report "збір згадок" ok "остання згадка $age хв тому"
  fi
fi

# 5. Диск
used=$(df --output=pcent / | tail -1 | tr -dc 0-9)
avail=$(df -h --output=avail / | tail -1 | tr -d ' ')
if [ "$used" -ge "$DISK_WARN" ]; then
  report "диск" fail "зайнято ${used}%, вільно $avail"
else
  report "диск" ok "зайнято ${used}%, вільно $avail"
fi

# 6. Сертифікат HTTPS (раз на годину достатньо)
if [ ! -f "$STATE_DIR/.cert-checked" ] || [ $((now - $(stat -c %Y "$STATE_DIR/.cert-checked"))) -ge 3600 ]; then
  touch "$STATE_DIR/.cert-checked"
  host=${SITE_URL#https://}; host=${host%%/*}
  end=$(echo | timeout 20 openssl s_client -connect "$host:443" -servername "$host" 2>/dev/null \
        | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
  if [ -n "$end" ]; then
    days=$(( ($(date -d "$end" +%s) - now) / 86400 ))
    if [ "$days" -lt "$CERT_WARN_DAYS" ]; then
      FAILS_TO_ALERT=1 report "сертифікат" fail "HTTPS-сертифікат спливає через $days дн."
    else
      report "сертифікат" ok "сертифікат дійсний ще $days дн."
    fi
  fi
fi

# 7. Бекап: останній дамп Postgres не старший за 26 год
lastdump=$(ls -1t "${MM_BACKUP_ROOT:-/var/backups/mediamonitor}"/pg/mm-*.dump 2>/dev/null | head -1)
if [ -n "$lastdump" ]; then
  hrs=$(( (now - $(stat -c %Y "$lastdump")) / 3600 ))
  if [ "$hrs" -gt 26 ]; then
    FAILS_TO_ALERT=1 report "бекап" fail "останній бекап $hrs год тому"
  else
    report "бекап" ok "останній бекап $hrs год тому"
  fi
fi
exit 0
