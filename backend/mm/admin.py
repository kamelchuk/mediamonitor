"""Адмінка сайту: вхід за одноразовим посиланням із бота, сесії, користувачі, джерела, журнал.

Пароля немає: посилання отримує лише той, чий Telegram ID є в MM_ADMIN_TG_IDS."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select

from mm import db, services
from mm.config import get_settings
from mm.models import AdminLog, AdminToken, Source, Topic, User
from mm.plans import PLANS, VIRTUAL_KINDS, get_plan
from mm.sources import MANUAL

LOGIN_MINUTES = 10
SESSION_DAYS = 7
PAGE = 50
FAILING = 5  # стільки помилок поспіль вважаємо проблемою, а не випадковим збоєм


def is_web_admin(tg_id: int) -> bool:
    """Лише за Telegram ID: запасний варіант за username для вебвходу заслабкий."""
    return tg_id in get_settings().admin_ids


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


# ---------- вхід ----------

async def _issue(s, kind: str, tg_id: int, ttl: timedelta) -> str:
    token = secrets.token_urlsafe(32)
    s.add(AdminToken(token_hash=_hash(token), kind=kind, tg_id=tg_id,
                     expires_at=datetime.now(timezone.utc) + ttl))
    return token


async def create_login_link(tg_id: int) -> str:
    async with db.session() as s:
        await s.execute(delete(AdminToken).where(AdminToken.expires_at < datetime.now(timezone.utc)))
        # нове посилання скасовує попередні невикористані
        await s.execute(delete(AdminToken).where(AdminToken.kind == "login", AdminToken.tg_id == tg_id))
        token = await _issue(s, "login", tg_id, timedelta(minutes=LOGIN_MINUTES))
        await s.commit()
    # токен після «#»: браузер не надсилає його серверу, тож він не потрапляє в логи nginx
    return f"{get_settings().site_url.rstrip('/')}/admin/login#{token}"


async def login(token: str) -> str | None:
    """Обміняти одноразовий токен на сесію."""
    async with db.session() as s:
        cond = (AdminToken.token_hash == _hash(token), AdminToken.kind == "login",
                AdminToken.expires_at > datetime.now(timezone.utc))
        tg_id = await s.scalar(select(AdminToken.tg_id).where(*cond))
        if tg_id is None or not is_web_admin(tg_id):
            return None
        # видалення вирішує, хто встиг першим: другий одночасний запит отримає 0 рядків
        if (await s.execute(delete(AdminToken).where(*cond))).rowcount != 1:
            return None
        session = await _issue(s, "session", tg_id, timedelta(days=SESSION_DAYS))
        s.add(AdminLog(tg_id=tg_id, action="Вхід в адмінку"))
        await s.commit()
    return session


async def session_admin(token: str) -> int | None:
    """Telegram ID адміна за токеном сесії. Права перевіряються щоразу: прибраний із
    MM_ADMIN_TG_IDS втрачає доступ одразу."""
    async with db.session() as s:
        tg_id = await s.scalar(select(AdminToken.tg_id).where(
            AdminToken.token_hash == _hash(token), AdminToken.kind == "session",
            AdminToken.expires_at > datetime.now(timezone.utc)))
    return tg_id if tg_id is not None and is_web_admin(tg_id) else None


async def logout(token: str) -> None:
    async with db.session() as s:
        await s.execute(delete(AdminToken).where(AdminToken.token_hash == _hash(token)))
        await s.commit()


async def _log(tg_id: int, action: str) -> None:
    async with db.session() as s:
        s.add(AdminLog(tg_id=tg_id, action=action))
        await s.commit()


# ---------- огляд ----------

def _source_row(x: Source) -> dict:
    return {"id": x.id, "kind": x.media_kind, "name": x.name, "url": x.url, "region": x.region,
            "active": x.active, "errors": x.errors_in_row, "last_error": x.last_error,
            "last_ok": _iso(x.last_ok), "last_checked": _iso(x.last_checked), "manual": x.quality == MANUAL}


async def overview() -> dict:
    stats = await services.admin_stats()
    async with db.session() as s:
        by_plan = dict((await s.execute(select(User.plan, func.count()).group_by(User.plan))).all())
        polled = Source.kind.not_in(VIRTUAL_KINDS)
        last = await s.scalar(select(func.max(Source.last_checked)).where(polled))
        failing = (Source.active.is_(True), polled, Source.errors_in_row >= FAILING)
        n_failing = await s.scalar(select(func.count()).select_from(Source).where(*failing)) or 0
        worst = list(await s.scalars(select(Source).where(*failing).order_by(
            Source.errors_in_row.desc(), Source.id).limit(5)))
    return {"stats": [{"label": k, "value": v} for k, v in stats.items()],
            "plans": [{"title": p.title, "n": by_plan.get(p.code, 0)} for p in PLANS.values()],
            "collector_last": _iso(last), "failing": n_failing, "worst": [_source_row(x) for x in worst]}


# ---------- користувачі ----------

async def users(q: str = "", page: int = 1) -> dict:
    async with db.session() as s:
        rows = list(await s.scalars(select(User).order_by(User.id.desc())))
        counts = dict((await s.execute(select(Topic.user_id, func.count()).where(
            Topic.active.is_(True)).group_by(Topic.user_id))).all())
    needle = q.strip().lstrip("@").lower()
    if needle:
        rows = [u for u in rows if needle in f"{u.username or ''} {u.first_name or ''} {u.tg_id}".lower()]
    now = datetime.now(timezone.utc).isoformat()
    items = []
    for u in rows[(page - 1) * PAGE:page * PAGE]:
        until = _iso(u.plan_until)
        items.append({"id": u.id, "tg_id": u.tg_id, "username": u.username, "first_name": u.first_name,
                      "plan": u.plan, "plan_title": get_plan(u.plan).title, "plan_until": until,
                      "expired": bool(until and until < now), "blocked": u.blocked,
                      "admin": get_settings().is_admin(u.tg_id, u.username),
                      "topics": counts.get(u.id, 0), "created_at": _iso(u.created_at)})
    return {"total": len(rows), "page": page, "page_size": PAGE, "items": items,
            "plans": [{"code": p.code, "title": p.title} for p in PLANS.values()]}


async def change_plan(admin_id: int, user_id: int, code: str, days: int | None) -> None:
    if code not in PLANS:
        raise ValueError("Невідомий тариф")
    async with db.session() as s:
        u = await s.get(User, user_id)
    if u is None:
        raise LookupError("Користувача не знайдено")
    if get_settings().is_admin(u.tg_id, u.username):
        raise ValueError("Адміністратор завжди має тариф «Агенція»")
    if code == "start":
        days = None  # безкоштовний тариф не має терміну
    await services.set_plan(user_id, code, days)
    who = f"@{u.username}" if u.username else (u.first_name or str(u.tg_id))
    term = f"на {days} дн." if days else "без терміну"
    await _log(admin_id, f"Тариф {who}: {get_plan(u.plan).title} → {PLANS[code].title}, {term}")


# ---------- джерела ----------

async def sources(q: str = "", status: str = "all", page: int = 1) -> dict:
    async with db.session() as s:
        rows = list(await s.scalars(select(Source).where(
            Source.kind.not_in(VIRTUAL_KINDS)).order_by(Source.name, Source.id)))
    tests = {"all": lambda x: True, "active": lambda x: x.active, "off": lambda x: not x.active,
             "failing": lambda x: x.active and x.errors_in_row >= FAILING}
    counts = {k: sum(1 for x in rows if t(x)) for k, t in tests.items()}
    needle = q.strip().lower()  # кирилицю порівнюємо в Python: lower() у SQLite лише для латиниці
    rows = [x for x in rows if tests[status](x) and needle in f"{x.name} {x.url}".lower()]
    return {"total": len(rows), "page": page, "page_size": PAGE, "counts": counts,
            "items": [_source_row(x) for x in rows[(page - 1) * PAGE:page * PAGE]]}


async def set_source_active(admin_id: int, source_id: int, active: bool) -> None:
    async with db.session() as s:
        src = await s.get(Source, source_id)
        if src is None or src.kind in VIRTUAL_KINDS:
            raise LookupError("Джерело не знайдено")
        src.active = active
        if active:
            src.errors_in_row = 0  # після помилок пауза між спробами росте; перевіряємо одразу
        s.add(AdminLog(tg_id=admin_id, action=f"{'Увімкнено' if active else 'Вимкнено'} джерело «{src.name}» ({src.url})"))
        await s.commit()


def normalize_source(kind: str, url: str) -> str:
    url = url.strip()
    if kind == "telegram":
        handle = re.sub(r"^(https?://)?(t\.me|telegram\.me)/(s/)?", "", url).lstrip("@").strip("/")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", handle):
            raise ValueError("Вкажіть канал як @назва або https://t.me/назва")
        return handle
    if kind == "youtube":
        m = re.search(r"(?:^|/channel/)(UC[A-Za-z0-9_-]{22})(?:[/?]|$)", url)
        if not m:
            raise ValueError("Вкажіть ID каналу YouTube, він починається з UC (24 символи)")
        return m[1]
    if kind in ("rss", "sitemap"):
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme not in ("http", "https") or parts.username or len(url) > 500 \
                or not re.fullmatch(r"([\w-]+\.)+[^\W\d_][\w-]+", host):
            raise ValueError("Вкажіть повну адресу стрічки, наприклад https://site.ua/rss")
        return url
    raise ValueError("Невідомий тип джерела")


async def add_source(admin_id: int, kind: str, url: str, name: str) -> None:
    url, name = normalize_source(kind, url), name.strip()[:200]
    if not name:
        raise ValueError("Вкажіть назву джерела")
    async with db.session() as s:
        if await s.scalar(select(Source.id).where(func.lower(Source.url) == url.lower())):
            raise ValueError("Таке джерело вже є в каталозі")
        s.add(Source(kind=kind, url=url, name=name, quality=MANUAL))
        s.add(AdminLog(tg_id=admin_id, action=f"Додано джерело «{name}» ({url})"))
        await s.commit()


# ---------- журнал ----------

async def log_entries(limit: int = 100) -> list[dict]:
    async with db.session() as s:
        names = dict((await s.execute(select(User.tg_id, User.username).where(
            User.tg_id.in_(select(AdminLog.tg_id))))).all())
        rows = await s.scalars(select(AdminLog).order_by(AdminLog.id.desc()).limit(limit))
        return [{"id": x.id, "who": f"@{names[x.tg_id]}" if names.get(x.tg_id) else str(x.tg_id),
                 "action": x.action, "at": _iso(x.created_at)} for x in rows]
