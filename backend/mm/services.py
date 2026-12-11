"""Бізнес-логіка, спільна для бота, API і збирача."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from mm import db
from mm.config import get_settings
from mm.models import Delivery, Mention, PersonWatch, PositionDelivery, Source, Topic, User
from mm.plans import get_plan
from mm.query import build_forms, forms_from_json, forms_to_json, match_tokens, parse
from mm.search import LocalBackend, TopicSpec, backend
from mm.text import tokenize

from mm.plans import ALL_KINDS, SEARCH_KINDS, with_implied  # noqa: E402,F401
ADMIN_PLAN = "agency"


class LimitError(Exception):
    pass


async def get_or_create_user(tg_id: int, username: str | None = None,
                             first_name: str | None = None) -> User:
    async with db.session() as s:
        u = await s.scalar(select(User).where(User.tg_id == tg_id))
        if u is None:
            u = User(tg_id=tg_id, username=username, first_name=first_name)
            s.add(u)
            await s.flush()
        else:
            u.username, u.first_name, u.blocked = username, first_name, False
        if get_settings().is_admin(tg_id, username) and u.plan != ADMIN_PLAN:
            u.plan, u.plan_until = ADMIN_PLAN, None  # адміністратори: максимальний тариф безкоштовно
            changed = True
        else:
            changed = False
        await s.commit()
    if changed:
        await sync_all_topics()
    return u


async def list_topics(user_id: int) -> list[Topic]:
    async with db.session() as s:
        return list(await s.scalars(
            select(Topic).where(Topic.user_id == user_id).order_by(Topic.id)))


async def get_topic(user_id: int, topic_id: int) -> Topic | None:
    async with db.session() as s:
        return await s.scalar(select(Topic).where(Topic.id == topic_id, Topic.user_id == user_id))


def allowed_kinds(user: User, wanted: set[str]) -> set[str]:
    plan = get_plan(user.plan)
    kinds = set(wanted) & set(plan.kinds)
    return with_implied(kinds or {"media"})


def topic_spec(t: Topic, user: User) -> TopicSpec:
    q = parse(t.query)
    forms = build_forms(q, forms_from_json(t.forms_json))
    return TopicSpec(id=t.id, query=q, forms=forms, kinds=allowed_kinds(user, t.source_kinds))


async def create_topic(user: User, title: str, query: str, forms: dict | None = None,
                       sources: set[str] | None = None, mode: str = "instant") -> Topic:
    plan = get_plan(user.plan)
    q = parse(query)
    if not q.alts:
        raise ValueError("Порожній запит")
    async with db.session() as s:
        count = await s.scalar(select(func.count()).select_from(Topic).where(
            Topic.user_id == user.id, Topic.active.is_(True)))
        if count >= plan.max_topics:
            raise LimitError(f"На тарифі «{plan.title}» можна до {plan.max_topics} тем.")
        if mode == "digest" and not plan.digests:
            mode = "instant"
        t = Topic(user_id=user.id, title=title[:200], query=query,
                  forms_json=forms_to_json(build_forms(q, forms)),
                  sources=",".join(sorted(allowed_kinds(user, sources or set(ALL_KINDS)))),
                  mode=mode)
        s.add(t)
        await s.commit()
    await backend().put_topic(topic_spec(t, user))
    return t


async def update_topic(user: User, topic_id: int, **fields) -> Topic | None:
    async with db.session() as s:
        t = await s.scalar(select(Topic).where(Topic.id == topic_id, Topic.user_id == user.id))
        if t is None:
            return None
        for k, v in fields.items():
            setattr(t, k, v)
        await s.commit()
    if t.active:
        await backend().put_topic(topic_spec(t, user))
    else:
        await backend().delete_topic(t.id)
    return t


async def delete_topic(user: User, topic_id: int) -> bool:
    async with db.session() as s:
        t = await s.scalar(select(Topic).where(Topic.id == topic_id, Topic.user_id == user.id))
        if t is None:
            return False
        await s.delete(t)
        await s.commit()
    await backend().delete_topic(topic_id)
    return True


async def sync_all_topics() -> int:
    """Перезаписати всі активні теми в пошуковий шар (старт сервісу, зміна тарифу)."""
    n = 0
    async with db.session() as s:
        rows = await s.execute(select(Topic, User).join(User).where(Topic.active.is_(True)))
        for t, u in rows:
            await backend().put_topic(topic_spec(t, u))
            n += 1
    return n


async def set_plan(user_id: int, code: str, days: int | None = 30) -> None:
    async with db.session() as s:
        u = await s.get(User, user_id)
        u.plan = code
        u.plan_until = datetime.now(timezone.utc) + timedelta(days=days) if days else None
        await s.commit()
    await sync_all_topics()


PERIODS: dict[int, str] = {1: "день", 7: "тиждень", 30: "місяць", 90: "3 місяці", 365: "12 місяців"}


def allowed_days(user: User) -> int:
    return get_plan(user.plan).archive_days


async def source_counts() -> dict[str, int]:
    """Скільки джерел моніторимо: {'media': N, 'telegram': M, 'youtube': K}."""
    async with db.session() as s:
        rows = await s.execute(select(Source.kind, func.count()).where(Source.active.is_(True))
                               .group_by(Source.kind))
        out = {"media": 0, "telegram": 0, "youtube": 0}
        for kind, n in rows:
            k = "media" if kind in ("rss", "sitemap") else kind
            if k in out:  # bluesky/threads — пошук по всій мережі, не рахуємо як джерела
                out[k] += n
        return out


async def search_mentions(query: str, kinds: set[str], days: int = 7,
                          size: int = 10) -> list[tuple[Mention, Source]]:
    return (await search_mentions_total(query, kinds, days, size))[1]


async def search_mentions_total(query: str, kinds: set[str], days: int = 7, size: int = 10
                                ) -> tuple[int, list[tuple[Mention, Source]]]:
    q = parse(query)
    if not q.alts:
        return 0, []
    forms = build_forms(q)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    b = backend()
    async with db.session() as s:
        if isinstance(b, LocalBackend):
            # Без OpenSearch шукаємо по заголовках і фрагментах у БД.
            rows = await s.execute(
                select(Mention, Source).join(Source).where(Mention.published_at >= since)
                .order_by(Mention.published_at.desc()).limit(5000))
            out = [(m, src) for m, src in rows if src.media_kind in kinds
                   and match_tokens(q, tokenize(f"{m.title}\n{m.snippet or ''}"), forms)]
            return len(out), out[:size]
        total, ids = await b.search(q, forms, kinds, since=since, size=size)
        if not ids:
            return total, []
        rows = await s.execute(select(Mention, Source).join(Source).where(Mention.id.in_(ids)))
        by_id = {m.id: (m, src) for m, src in rows}
        return total, [by_id[i] for i in ids if i in by_id]


async def record_feedback(delivery_id: int, user_tg: int, value: int) -> None:
    async with db.session() as s:
        d = await s.scalar(select(Delivery).join(Topic).join(User).where(
            Delivery.id == delivery_id, User.tg_id == user_tg))
        if d:
            d.feedback = value
            await s.commit()


async def admin_stats() -> dict[str, int]:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    async with db.session() as s:
        async def count(q):
            return await s.scalar(q) or 0
        return {
            "Користувачів": await count(select(func.count()).select_from(User)),
            "Платних": await count(select(func.count()).select_from(User).where(User.plan != "start")),
            "Активних тем": await count(select(func.count()).select_from(Topic).where(Topic.active.is_(True))),
            "Активних джерел": await count(select(func.count()).select_from(Source).where(Source.active.is_(True))),
            "Матеріалів за 24 год": await count(select(func.count()).select_from(Mention).where(Mention.collected_at >= since)),
            "Сповіщень за 24 год": await count(select(func.count()).select_from(Delivery).where(Delivery.sent_at >= since, Delivery.skipped.is_(False))),
        }


async def delete_user(tg_id: int) -> None:
    async with db.session() as s:
        u = await s.scalar(select(User).where(User.tg_id == tg_id))
        if u is None:
            return
        topic_ids = list(await s.scalars(select(Topic.id).where(Topic.user_id == u.id)))
        await s.execute(Delivery.__table__.delete().where(Delivery.topic_id.in_(topic_ids)))
        await s.execute(Topic.__table__.delete().where(Topic.user_id == u.id))
        await s.execute(PositionDelivery.__table__.delete().where(PositionDelivery.user_id == u.id))
        await s.execute(PersonWatch.__table__.delete().where(PersonWatch.user_id == u.id))
        await s.delete(u)
        await s.commit()
    for tid in topic_ids:
        await backend().delete_topic(tid)
