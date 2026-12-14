# Спільне для mm-backup.sh і mm-monitor.sh. Підключається через `source`.
# Токен бота й ID адміна читаються з .env (сам .env не виконується як shell-скрипт).
MM_DIR=${MM_DIR:-/opt/mediamonitor}
MM_ENV=${MM_ENV:-$MM_DIR/.env}

env_get() {  # env_get NAME -> значення з .env без лапок
  local v
  v=$(grep -E "^$1=" "$MM_ENV" 2>/dev/null | tail -n1 | cut -d= -f2-)
  v=${v%$'\r'}; v=${v#\"}; v=${v%\"}; v=${v#\'}; v=${v%\'}
  printf '%s' "$v"
}

TG_TOKEN=$(env_get MM_BOT_TOKEN)
# Куди слати: MM_ALERT_CHAT_ID, інакше перший з MM_ADMIN_TG_IDS
TG_CHAT=$(env_get MM_ALERT_CHAT_ID)
[ -n "$TG_CHAT" ] || TG_CHAT=$(env_get MM_ADMIN_TG_IDS | cut -d, -f1 | tr -d ' ')

# notify "текст" [silent]
notify() {
  local silent=false
  [ "${2:-}" = silent ] && silent=true
  if [ -z "$TG_TOKEN" ] || [ -z "$TG_CHAT" ]; then
    echo "notify: немає MM_BOT_TOKEN або MM_ADMIN_TG_IDS у $MM_ENV" >&2
    echo "$1" >&2
    return 1
  fi
  curl -fsS -m 20 -o /dev/null "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${TG_CHAT}" \
    --data-urlencode "text=$1" \
    --data-urlencode "disable_notification=${silent}" \
    --data-urlencode "disable_web_page_preview=true" \
    || { echo "notify: Telegram не прийняв повідомлення" >&2; return 1; }
}

dc() { docker compose --project-directory "$MM_DIR" "$@"; }
