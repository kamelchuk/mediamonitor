"""Розсилка знайдених згадок: миттєво і дайджестами."""
from __future__ import annotations

import asyncio
import html
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import func, select

from mm.plans import VIRTUAL_KINDS  # noqa: E402
from mm import db
from mm.bot.cards import mention_card, short_line
from mm.rada_video import video_links
from mm.bot.keyboards import feedback_kb
from mm.config import get_settings
from mm.models import Delivery, Mention, Source, Topic, User
from mm.plans import get_plan
from mm.query import build_forms, forms_from_json, parse

log = logging.getLogger("mm.notifier")
MAX_AGE = timedelta(hours=36)  # не надсилаємо застарілі збіги (напр. після простою)
DIGEST_MAX = 20


async def _sent_today(s, user_id: int) -> int:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    return await s.scalar(select(func.count()).select_from(Delivery).join(Topic).where(
        Topic.user_id == user_id, Delivery.sent_at >= since, Delivery.skipped.is_(False))) or 0


async def _send(bot: Bot, chat_id: int, text: str, **kw) -> bool:
    for _ in range(3):
        try:
            await bot.send_message(chat_id, text, disable_web_page_preview=True, **kw)
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except TelegramForbiddenError:
            raise
    return False


def _pending(mode: str):
    return (select(Delivery, Topic, User, Mention, Source)
            .join(Topic, Delivery.topic_id == Topic.id).join(User, Topic.user_id == User.id)
            .join(Mention, Delivery.mention_id == Mention.id).join(Source, Mention.source_id == Source.id)
            .where(Delivery.sent_at.is_(None), Delivery.skipped.is_(False), Topic.active.is_(True),
                   Topic.mode == mode, User.blocked.is_(False))
            .order_by(Mention.published_at))


async def send_instant(bot: Bot) -> int:
    now = datetime.now(timezone.utc)
    sent = 0
    async with db.session() as s:
        rows = (await s.execute(_pending("instant").limit(500))).all()
        quota: dict[int, int] = {}
        videos = await video_links([(m, src) for _, _, _, m, src in rows])
        for d, t, u, m, src in rows:
            pub = m.published_at if m.published_at.tzinfo else m.published_at.replace(tzinfo=timezone.utc)
            plan = get_plan(u.plan)
            if now - pub > MAX_AGE:
                d.skipped, d.sent_at = True, now
                continue
            if plan.daily_notifications is not None:
                if u.id not in quota:
                    quota[u.id] = plan.daily_notifications - await _sent_today(s, u.id)
                if quota[u.id] <= 0:
                    d.skipped, d.sent_at = True, now
                    continue
                quota[u.id] -= 1
                if quota[u.id] == 0:
                    tail = (f"\n\n⚠️ Це останнє сповіщення на сьогодні за тарифом «{plan.title}». "
                            "Без лімітів — від 149 грн: /plan")
                else:
                    tail = ""
            else:
                tail = ""
            q = parse(t.query)
            forms = build_forms(q, forms_from_json(t.forms_json))
            try:
                ok = await _send(bot, u.tg_id, mention_card(m, src, q, forms, t.title, videos.get(m.id)) + tail,
                                 reply_markup=feedback_kb(d.id))
            except TelegramForbiddenError:
                u.blocked = True
                continue
            if ok:
                d.sent_at = now
                sent += 1
                await asyncio.sleep(0.05)  # ліміти Telegram: ~30 повідомлень/с
        await s.commit()
    return sent


async def send_digests(bot: Bot) -> int:
    now = datetime.now(timezone.utc)
    sent = 0
    async with db.session() as s:
        rows = (await s.execute(_pending("digest"))).all()
        by_topic: dict[int, list] = defaultdict(list)
        for row in rows:
            by_topic[row[1].id].append(row)
        for items in by_topic.values():
            t, u = items[0][1], items[0][2]
            shown = items[-DIGEST_MAX:]
            videos = await video_links([(m, src) for _, _, _, m, src in shown])
            lines = [short_line(m, src, videos.get(m.id)) for _, _, _, m, src in shown]
            more = len(items) - len(lines)
            text = (f"🗞 <b>Дайджест: {html.escape(t.title)}</b> — {len(items)} згадок\n\n"
                    + "\n".join(lines) + (f"\n…і ще {more}" if more > 0 else ""))
            try:
                if await _send(bot, u.tg_id, text):
                    for d, *_ in items:
                        d.sent_at = now
                    sent += 1
            except TelegramForbiddenError:
                u.blocked = True
        await s.commit()
    return sent


STALL_AFTER = timedelta(minutes=30)
_stall_alerted = False


async def _collector_last() -> datetime | None:
    """Коли колектор востаннє опитав джерело (backfill і дозбір цю мітку не оновлюють)."""
    async with db.session() as s:
        last = await s.scalar(select(func.max(Source.last_checked)).where(
            Source.kind.not_in(VIRTUAL_KINDS)))
    if last is None:
        return None
    return last if last.tzinfo else last.replace(tzinfo=timezone.utc)


async def _admin_ids() -> list[int]:
    st = get_settings()
    names = {x.strip().lstrip("@").lower() for x in st.admin_usernames.split(",") if x.strip()}
    async with db.session() as s:
        return [u.tg_id for u in await s.scalars(select(User))
                if u.tg_id in st.admin_ids or (u.username and u.username.lower() in names)]


async def check_stall(bot: Bot, admins: list[int] | None = None) -> None:
    """Попередити адміністраторів, якщо колектор не опитує джерела понад 30 хв
    або база не відповідає (наприклад, зависла на блокуванні)."""
    global _stall_alerted
    try:
        last = await asyncio.wait_for(_collector_last(), timeout=20)
        if last is None:
            return
        mins = int((datetime.now(timezone.utc) - last).total_seconds() // 60)
        stalled = datetime.now(timezone.utc) - last > STALL_AFTER
        problem = f"колектор не опитував джерела {mins} хв"
    except asyncio.TimeoutError:
        stalled, problem = True, "база даних не відповідає понад 20 с (можливе блокування)"
    if stalled == _stall_alerted:
        return
    _stall_alerted = stalled
    text = (f"⚠️ Збір зупинився: {problem}. Перевірте сервер."
            if stalled else "✅ Збір відновився, джерела знову опитуються.")
    for tg in admins if admins is not None else _admins_cache:
        try:
            await _send(bot, tg, text)
        except TelegramForbiddenError:
            pass


_admins_cache: list[int] = []


async def watchdog(bot: Bot) -> None:
    """Окрема задача: не залежить від циклу розсилки, який теж може зависнути на базі."""
    global _admins_cache
    while True:
        try:
            _admins_cache = await asyncio.wait_for(_admin_ids(), timeout=20)
        except Exception:  # noqa: BLE001
            pass  # лишаємо попередній список
        try:
            await check_stall(bot)
        except Exception:  # noqa: BLE001
            log.exception("watchdog failed")
        await asyncio.sleep(120)


async def run(bot: Bot) -> None:
    asyncio.create_task(watchdog(bot))
    st = get_settings()
    tz = ZoneInfo(st.timezone)
    hours = {int(h) for h in st.digest_hours.split(",") if h.strip()}
    last_digest: str | None = None
    while True:
        try:
            await send_instant(bot)
            from mm.bot.positions import send_alerts
            await send_alerts(bot)
            local = datetime.now(tz)
            key = f"{local:%Y-%m-%d}-{local.hour}"
            if local.hour in hours and key != last_digest:
                last_digest = key
                n = await send_digests(bot)
                log.info("digests sent: %d", n)
        except Exception:  # noqa: BLE001
            log.exception("notifier failed")
        await asyncio.sleep(st.notify_interval_sec)
