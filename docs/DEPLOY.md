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

## Резервні копії

```bash
docker compose exec postgres pg_dump -U mm mm | gzip > /root/backup-$(date +%F).sql.gz
```
(далі — щоденний cron і копія в Hetzner Storage Box.)
