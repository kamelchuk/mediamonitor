"""Особи, заяви і сповіщення про можливу зміну позиції.

Конвеєр:
1. Нові матеріали, де згадано особу і є ознаки прямої мови, йдуть у модель:
   вона витягає заяви саме цієї особи (тема, суть, позиція −2..+2, умови).
2. Кожну нову заяву порівнюємо з давнішими заявами тієї ж особи на схожу тему.
   Порівняння робимо двічі; сповіщаємо, лише якщо обидва проходи погодились
   (зміна позиції або суперечність, упевненість ≥ 0.8). «Суперечність» —
   лише між двома прямими цитатами, інакше це «можлива зміна позиції».
3. Для нової особи спершу аналізуємо архів, щоб було з чим порівнювати;
   знайдене в архіві видно в /positions, але не надсилається сповіщенням.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from mm import db
from mm.config import get_settings
from mm.models import (KV, Mention, Person, PersonScan, PersonWatch, PositionAlert,
                       PositionDelivery, Source, Statement, User)
from mm.plans import ALL_KINDS, SEARCH_KINDS, get_plan  # noqa: F401
from mm.positions.llm import LLM, StatementView
from mm.query import build_forms, matches, parse
from mm.text import normalize, tokenize

log = logging.getLogger("mm.positions")

MIN_CONFIDENCE = 0.8
ALERT_VERDICTS = ("position_change", "contradiction")
NOTIFY_MAX_AGE = timedelta(days=7)  # сповіщаємо лише про свіжі заяви
CANDIDATES = 10
TEXT_LIMIT = 6000

# Ознаки прямої мови або висловленої позиції.
_SPEECH = re.compile(
    r"[«“\"]|заяв|сказа|наголоси|наголош|зазнач|підкресли|повідоми|вважа|переконан|запевни|"
    r"пообіця|обіця|написа|розпові|відповів|відповіла|прокоментува|висловив|висловила|наполяга|"
    r"визна|закликав|закликала|зауваж|додав|додала|каже|говорить|пише|переконує|упевнен|впевнен|"
    r"виступ|позиці|інтерв", re.IGNORECASE)


class PositionsError(Exception):
    pass


def person_key(name: str) -> str:
    return " ".join(tokenize(name))


def person_query(name: str) -> str:
    # Ім'я та прізвище поруч у будь-якому порядку і відмінку (див. mm.query).
    return " ".join(name.split())


def quote_key(quote: str) -> str:
    return "".join(tokenize(quote))[:100]


def stems(text: str) -> set[str]:
    return {t[:5] for t in tokenize(text) if len(t) >= 4}


def has_speech(text: str) -> bool:
    return bool(_SPEECH.search(normalize(text)))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------- керування списком осіб ----------

async def list_watched(user_id: int) -> list[Person]:
    async with db.session() as s:
        return list(await s.scalars(select(Person).join(PersonWatch).where(
            PersonWatch.user_id == user_id).order_by(PersonWatch.created_at)))


async def add_watch(user: User, name: str) -> Person:
    name = " ".join(name.split())
    words = tokenize(name)
    if len(words) < 2 or len(name) > 100:
        raise PositionsError("Напишіть ім'я і прізвище, наприклад: Віталій Кличко")
    plan = get_plan(user.plan)
    if plan.persons <= 0:
        raise PositionsError("«Зміна позиції» доступна з тарифу «Профі». Тарифи: /plan")
    async with db.session() as s:
        n = await s.scalar(select(func.count()).select_from(PersonWatch).where(
            PersonWatch.user_id == user.id)) or 0
        if n >= plan.persons:
            raise PositionsError(f"На тарифі «{plan.title}» можна стежити за {plan.persons} особами. "
                                 "Приберіть когось зі списку або змініть тариф (/plan).")
        key = person_key(name)
        p = await s.scalar(select(Person).where(Person.key == key))
        if p is None:
            p = Person(name=name, key=key, query=person_query(name))
            s.add(p)
            await s.flush()
        exists = await s.scalar(select(PersonWatch).where(
            PersonWatch.user_id == user.id, PersonWatch.person_id == p.id))
        if exists is None:
            s.add(PersonWatch(user_id=user.id, person_id=p.id))
        await s.commit()
        return p


async def remove_watch(user_id: int, person_id: int) -> bool:
    async with db.session() as s:
        w = await s.scalar(select(PersonWatch).where(
            PersonWatch.user_id == user_id, PersonWatch.person_id == person_id))
        if w is None:
            return False
        await s.delete(w)
        await s.commit()
        return True


async def get_watched(user_id: int, person_id: int) -> Person | None:
    async with db.session() as s:
        return await s.scalar(select(Person).join(PersonWatch).where(
            PersonWatch.user_id == user_id, Person.id == person_id))


async def recent_statements(person_id: int, limit: int = 5) -> list[tuple[Statement, Mention, Source]]:
    async with db.session() as s:
        rows = await s.execute(
            select(Statement, Mention, Source).join(Mention, Statement.mention_id == Mention.id)
            .join(Source, Mention.source_id == Source.id).where(Statement.person_id == person_id)
            .order_by(Statement.said_at.desc()).limit(limit))
        return [tuple(r) for r in rows]


async def count_statements(person_id: int) -> int:
    async with db.session() as s:
        return await s.scalar(select(func.count()).select_from(Statement).where(
            Statement.person_id == person_id)) or 0


@dataclass
class AlertView:
    alert: PositionAlert
    person: Person
    old: Statement
    old_m: Mention
    old_src: Source
    new: Statement
    new_m: Mention
    new_src: Source
    delivery_id: int | None = None
    tg_id: int | None = None


def _alert_query():
    Old, New = aliased(Statement), aliased(Statement)
    OldM, NewM = aliased(Mention), aliased(Mention)
    OldS, NewS = aliased(Source), aliased(Source)
    q = (select(PositionAlert, Person, Old, OldM, OldS, New, NewM, NewS)
         .join(Person, PositionAlert.person_id == Person.id)
         .join(Old, PositionAlert.old_id == Old.id).join(OldM, Old.mention_id == OldM.id)
         .join(OldS, OldM.source_id == OldS.id)
         .join(New, PositionAlert.new_id == New.id).join(NewM, New.mention_id == NewM.id)
         .join(NewS, NewM.source_id == NewS.id))
    return q


async def recent_alerts(person_id: int, limit: int = 3) -> list[AlertView]:
    async with db.session() as s:
        rows = await s.execute(_alert_query().where(PositionAlert.person_id == person_id)
                               .order_by(PositionAlert.created_at.desc()).limit(limit))
        return [AlertView(*r) for r in rows]


async def pending_deliveries(limit: int = 100) -> list[AlertView]:
    async with db.session() as s:
        rows = await s.execute(
            _alert_query().add_columns(PositionDelivery.id, User.tg_id)
            .join(PositionDelivery, PositionDelivery.alert_id == PositionAlert.id)
            .join(User, PositionDelivery.user_id == User.id)
            .where(PositionDelivery.sent_at.is_(None), User.blocked.is_(False))
            .order_by(PositionAlert.created_at).limit(limit))
        return [AlertView(*r) for r in rows]


async def mark_delivered(delivery_id: int) -> None:
    async with db.session() as s:
        d = await s.get(PositionDelivery, delivery_id)
        if d:
            d.sent_at = datetime.now(timezone.utc)
            await s.commit()


async def record_feedback(delivery_id: int, user_tg: int, value: int) -> None:
    async with db.session() as s:
        d = await s.scalar(select(PositionDelivery).join(User).where(
            PositionDelivery.id == delivery_id, User.tg_id == user_tg))
        if d:
            d.feedback = value
            await s.commit()


# ---------- службове ----------

async def kv_get(key: str) -> str | None:
    async with db.session() as s:
        row = await s.get(KV, key)
        return row.value if row else None


async def kv_set(key: str, value: str) -> None:
    async with db.session() as s:
        row = await s.get(KV, key)
        if row:
            row.value = value
        else:
            s.add(KV(key=key, value=value))
        await s.commit()


class BudgetExceeded(Exception):
    pass


# ---------- конвеєр ----------

class Pipeline:
    def __init__(self, llm: LLM) -> None:
        self.llm = llm
        self.st = get_settings()

    async def _spend(self) -> None:
        key = f"llm_calls:{datetime.now(timezone.utc):%Y-%m-%d}"
        used = int(await kv_get(key) or 0)
        if used >= self.st.positions_daily_calls:
            raise BudgetExceeded
        await kv_set(key, str(used + 1))

    async def watched_persons(self) -> list[Person]:
        async with db.session() as s:
            return list(await s.scalars(select(Person).where(
                Person.id.in_(select(PersonWatch.person_id))).order_by(Person.id)))

    async def _scanned(self, person_id: int, mention_id: str) -> bool:
        async with db.session() as s:
            return await s.get(PersonScan, (person_id, mention_id)) is not None

    async def process_mention(self, person: Person, m: Mention, src: Source) -> int:
        """Витягти заяви особи з матеріалу. Повертає кількість нових заяв."""
        if await self._scanned(person.id, m.id):
            return 0
        await self._spend()
        pub = _aware(m.published_at)
        text = (m.snippet or "")[:TEXT_LIMIT]
        try:
            res = await self.llm.extract(person.name, m.title, text, f"{pub:%Y-%m-%d}")
        except BudgetExceeded:
            raise
        except Exception:  # noqa: BLE001
            log.exception("extract failed for %s", m.url)
            return 0
        added = 0
        async with db.session() as s:
            s.add(PersonScan(person_id=person.id, mention_id=m.id))
            if res is not None:
                p = await s.get(Person, person.id)
                if res.statements or p.public is None:
                    p.public = res.public_figure
                if res.public_figure:
                    for st in res.statements:
                        qk = quote_key(st.quote)
                        dup = await s.scalar(select(Statement.id).where(
                            Statement.person_id == person.id, Statement.quote_key == qk))
                        if dup:
                            continue  # передрук тієї самої цитати
                        said = pub
                        if st.said_on:
                            try:
                                d = datetime.fromisoformat(st.said_on[:10]).replace(tzinfo=timezone.utc)
                                if d < pub:
                                    said = d
                            except ValueError:
                                pass
                        s.add(Statement(person_id=person.id, mention_id=m.id, quote=st.quote,
                                        quote_key=qk, direct=st.direct, theme=st.theme,
                                        claim=st.claim, stance=st.stance, conditions=st.conditions,
                                        said_at=said))
                        added += 1
            await s.commit()
        return added

    async def _candidates(self, s, st: Statement) -> list[Statement]:
        gap = timedelta(days=self.st.positions_min_gap_days)
        rows = list(await s.scalars(select(Statement).where(
            Statement.person_id == st.person_id, Statement.id != st.id,
            Statement.mention_id != st.mention_id,
            Statement.said_at <= _aware(st.said_at) - gap).order_by(Statement.said_at.desc()).limit(300)))
        mine = stems(f"{st.theme} {st.claim}")
        scored = [(len(mine & stems(f"{o.theme} {o.claim}")), o) for o in rows]
        scored = [x for x in scored if x[0] > 0]
        scored.sort(key=lambda x: (-x[0], -_aware(x[1].said_at).timestamp()))
        return [o for _, o in scored[:CANDIDATES]]

    @staticmethod
    def _view(st: Statement) -> StatementView:
        return StatementView(id=st.id, date=f"{_aware(st.said_at):%Y-%m-%d}", quote=st.quote,
                             claim=st.claim, theme=st.theme, stance=st.stance,
                             conditions=st.conditions, direct=st.direct)

    async def compare_statement(self, person: Person, st_id: int) -> PositionAlert | None:
        async with db.session() as s:
            st = await s.get(Statement, st_id)
            cands = await self._candidates(s, st)
            if not cands:
                st.compared = True
                await s.commit()
                return None
        new_view = self._view(st)
        views = [self._view(c) for c in cands]
        results = []
        for _ in range(2):  # два незалежні проходи мають погодитись
            await self._spend()
            try:
                r = await self.llm.compare(person.name, new_view, views)
            except Exception:  # noqa: BLE001
                log.exception("compare failed for statement %s", st_id)
                r = None
            if r is None or r.verdict not in ALERT_VERDICTS or r.confidence < MIN_CONFIDENCE:
                break
            results.append(r)
        async with db.session() as s:
            st = await s.get(Statement, st_id)
            st.compared = True
            alert = None
            by_id = {c.id: c for c in cands}
            if (len(results) == 2 and results[0].prior_id == results[1].prior_id
                    and results[0].prior_id in by_id):
                old = by_id[results[0].prior_id]
                contradiction = (all(r.verdict == "contradiction" for r in results)
                                 and old.direct and st.direct)
                recent = await s.scalar(select(PositionAlert.id).where(
                    PositionAlert.person_id == person.id, PositionAlert.old_id == old.id,
                    PositionAlert.created_at >= datetime.now(timezone.utc) - timedelta(days=7)))
                if not recent:
                    notify = datetime.now(timezone.utc) - _aware(st.said_at) <= NOTIFY_MAX_AGE
                    alert = PositionAlert(
                        person_id=person.id, old_id=old.id, new_id=st.id,
                        verdict="contradiction" if contradiction else "position_change",
                        confidence=min(r.confidence for r in results),
                        explanation=results[0].explanation, after_event=results[0].after_event,
                        notify=notify)
                    s.add(alert)
                    await s.flush()
                    if notify:
                        users = await s.scalars(select(PersonWatch.user_id).where(
                            PersonWatch.person_id == person.id))
                        for uid in users:
                            s.add(PositionDelivery(alert_id=alert.id, user_id=uid))
            await s.commit()
            return alert

    async def compare_pending(self, person: Person) -> int:
        async with db.session() as s:
            ids = list(await s.scalars(select(Statement.id).where(
                Statement.person_id == person.id, Statement.compared.is_(False))
                .order_by(Statement.said_at)))
        n = 0
        for sid in ids:
            if await self.compare_statement(person, sid):
                n += 1
        return n

    async def backfill(self, person: Person) -> int:
        """Архів за positions_backfill_days: щоб нові заяви було з чим порівнювати."""
        from mm.services import search_mentions
        found = await search_mentions(person.query, set(SEARCH_KINDS),
                                      days=self.st.positions_backfill_days,
                                      size=self.st.positions_backfill_max * 3)
        q = parse(person.query)
        forms = build_forms(q)
        picked = [(m, src) for m, src in found
                  if has_speech(f"{m.title}\n{m.snippet or ''}")
                  and matches(q, f"{m.title}\n{m.snippet or ''}", forms)]
        picked.sort(key=lambda x: _aware(x[0].published_at))
        added = 0
        for m, src in picked[-self.st.positions_backfill_max:]:
            added += await self.process_mention(person, m, src)
        async with db.session() as s:
            p = await s.get(Person, person.id)
            p.backfill_done = True
            await s.commit()
        return added

    async def scan_new(self, persons: list[Person]) -> int:
        cursor = await kv_get("positions_cursor")
        since = (datetime.fromisoformat(cursor) if cursor
                 else datetime.now(timezone.utc) - timedelta(hours=1))
        async with db.session() as s:
            rows = (await s.execute(
                select(Mention, Source).join(Source).where(Mention.collected_at > since)
                .order_by(Mention.collected_at).limit(1000))).all()
        if not rows:
            return 0
        specs = []
        for p in persons:
            if p.public is False and await count_statements(p.id) == 0:
                continue  # не публічна особа — не аналізуємо
            q = parse(p.query)
            specs.append((p, q, build_forms(q)))
        added = 0
        for m, src in rows:
            text = f"{m.title}\n{m.snippet or ''}"
            if not has_speech(text):
                continue
            for p, q, forms in specs:
                if matches(q, text, forms):
                    added += await self.process_mention(p, m, src)
            await kv_set("positions_cursor", _aware(m.collected_at).isoformat())
        await kv_set("positions_cursor", _aware(rows[-1][0].collected_at).isoformat())
        return added

    async def cycle(self) -> None:
        persons = await self.watched_persons()
        if not persons:
            return
        try:
            for p in persons:
                if not p.backfill_done:
                    n = await self.backfill(p)
                    log.info("backfill %s: %d statements", p.name, n)
            added = await self.scan_new(persons)
            alerts = 0
            for p in persons:
                alerts += await self.compare_pending(p)
            if added or alerts:
                log.info("positions: %d new statements, %d alerts", added, alerts)
        except BudgetExceeded:
            log.warning("positions: daily model call budget reached (%d)", self.st.positions_daily_calls)
