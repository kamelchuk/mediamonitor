# Розгортання на Hetzner

Потрібно: сервер Ubuntu 24.04, мінімум 4 ГБ RAM (рекомендовано CX32: 4 vCPU / 8 ГБ),
доступ root по SSH, домен mediamonitor.org.ua (DNS на imena.ua).

## 1. DNS (панель imena.ua)

Додати A-записи на IP сервера:

| Ім'я | Тип | Значення |
|---|---|---|
| `@` | A | IP сервера |
| `www` | A | IP сервера |
| `api` | A | IP сервера |

## 2. Сервер

```bash
apt update && apt -y upgrade
curl -fsSL https://get.docker.com | sh
echo "vm.max_map_count=262144" > /etc/sysctl.d/99-opensearch.conf && sysctl --system
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
```

## 3. Код

Репозиторій приватний, тому на сервері створюємо ключ лише для читання (deploy key):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/mediamonitor -N ""
cat ~/.ssh/mediamonitor.pub
```

Публічний ключ додати в GitHub: репозиторій → Settings → Deploy keys → Add (без права запису). Далі:

```bash
GIT_SSH_COMMAND="ssh -i ~/.ssh/mediamonitor" git clone git@github.com:kamelchuk/mediamonitor.git /opt/mediamonitor
cd /opt/mediamonitor
cp .env.example .env
nano .env        # тут токен бота, пароль БД. Токен нікуди більше не пересилати.
chmod 600 .env
```

## 4. Запуск

```bash
docker compose up -d --build
docker compose run --rm collector python -m mm.sources import   # завантажити джерела
docker compose run --rm collector python -m mm.sources check    # перевірити й вимкнути непрацюючі
docker compose logs -f collector bot
```

Перевірка: https://mediamonitor.org.ua, https://api.mediamonitor.org.ua/health, бот @mediamonitoruabot → /start.

## Оновлення

```bash
cd /opt/mediamonitor && GIT_SSH_COMMAND="ssh -i ~/.ssh/mediamonitor" git pull && docker compose up -d --build
```

## Адмінка

`https://mediamonitor.org.ua/admin`: огляд, користувачі й тарифи, джерела, журнал дій. Пароля немає: адмін
(Telegram ID у `MM_ADMIN_TG_IDS`) надсилає боту `/admin` і отримує одноразове посилання на 10 хвилин.
Сесія діє 7 днів. Щоб забрати доступ, приберіть ID з `.env` і перезапустіть `api` та `bot`
(`docker compose up -d api bot`). Усі сесії разом закриває
`docker compose exec postgres psql -U mm -c "DELETE FROM admin_tokens"`.

API адмінки назовні закриває nginx: `location /admin` у блоці `api.` файлу `deploy/nginx/mediamonitor.conf`.

## Резервні копії й моніторинг

Щоденний бекап Postgres і OpenSearch та сповіщення в Telegram про падіння — див. [deploy/ops/README.md](../deploy/ops/README.md).

## Безпека (nginx на спільному сервері)
У проді mediamonitor працює за системним nginx (без caddy): site → 127.0.0.1:3100, api → 127.0.0.1:8100.
Готовий vhost із заголовками безпеки (HSTS, CSP, X-Frame-Options, nosniff, Referrer-Policy),
обмеженням частоти запитів (API 10 запитів/с з IP, сайт 20/с) і переадресацією www → основний домен:

```bash
cp /etc/nginx/sites-available/mediamonitor.conf /root/mediamonitor.conf.bak-$(date +%F)
# звірити шляхи сертифіката в старому файлі з deploy/nginx/mediamonitor.conf
cp deploy/nginx/mediamonitor-limits.conf /etc/nginx/conf.d/
cp deploy/nginx/mediamonitor.conf /etc/nginx/sites-available/mediamonitor.conf
nginx -t && systemctl reload nginx      # якщо nginx -t лається — повернути .bak, нічого не перезавантажувати
```
Сертифікат має покривати mediamonitor.org.ua, www. і api. (`certbot certificates`). Зони лімітів мають префікс `mm_`
і не зачіпають інших сайтів на сервері.

Адміністратора бота краще задавати за Telegram ID: `MM_ADMIN_TG_IDS=<id>` (тоді `MM_ADMIN_USERNAMES` ігнорується,
бо username можна змінити, і його може зайняти інша людина). Поки ID не задано, бот пише в лог потрібне значення:
`docker compose logs bot | grep MM_ADMIN_TG_IDS`.

Опис API (`/docs`, `/openapi.json`) у проді вимкнено; для розробки — `MM_API_DOCS=true`.
