"""«Зміна позиції»: витяг заяв, два узгоджені проходи порівняння, сповіщення."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mm import db, services
from mm.bot.positions import alert_card, send_alerts
from mm.collector.parsers import Item
from mm.collector.runner import Collector
from mm.models import PositionAlert, PositionDelivery, Source, Statement
from mm.positions import service as pos
from mm.positions.llm import (Comparison, Extracted, Extraction, parse_comparison,
                              parse_extraction)


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))


class FakeLLM:
    def __init__(self, verdicts=("position_change", "position_change"), public=True):
        self.verdicts = list(verdicts)
        self.public = public
        self.extract_calls = 0
        self.compare_calls = 0

    async def extract(self, person, title, text, published):
        self.extract_calls += 1
        if "проти" in text:
            st = Extracted("Я категорично проти виборів під час війни", True,
                           "вибори під час війни", "Виступає проти виборів під час війни.", -2, None, None)
        elif "за вибори" in text:
            st = Extracted("Вибори треба провести вже цього року", True,
                           "вибори під час війни", "Підтримує вибори цього року.", 2, None, None)
        else:
            return Extraction(self.public, [])
        return Extraction(self.public, [st] if self.public else [])

    async def compare(self, person, new, earlier):
        self.compare_calls += 1
        v = self.verdicts.pop(0) if self.verdicts else "consistent"
        return Comparison(earlier[0].id, v, 0.9, "Раніше виступав проти, тепер підтримує.", None)


@pytest.fixture
async def setup_db():
    from mm.models import Base
    from mm.search import backend
    async with db.engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await db.init_db()
    backend().topics.clear()
    async with db.session() as s:
        s.add(Source(kind="rss", url="https://ex.ua/rss", name="Приклад"))
        await s.commit()
    yield


async def _publish(c, src, n, text, when):
    await c.save_and_match(src, Item(f"https://ex.ua/{n}", f"Новина {n}", text, when), text)


async def _setup(llm, admin=True):
    user = await services.get_or_create_user(222, "kamelchuk" if admin else "x", "Юрій")
    if not admin:
        await services.set_plan(user.id, "pro")
        user = await services.get_or_create_user(222, "x", "Юрій")
    async with db.session() as s:
        src = await s.scalar(select(Source))
    c = Collector()
    old = datetime.now(timezone.utc) - timedelta(days=40)
    await _publish(c, src, 1, "Віталій Кличко заявив: «я категорично проти виборів під час війни».", old)
    p = await pos.add_watch(user, "Віталій Кличко")
    return user, src, c, p


async def test_alert_after_two_agreeing_passes(setup_db, monkeypatch):
    monkeypatch.setenv("MM_ADMIN_USERNAMES", "kamelchuk")
    from mm.config import get_settings
    get_settings.cache_clear()
    llm = FakeLLM()
    user, src, c, p = await _setup(llm)
    pipe = pos.Pipeline(llm)
    await pipe.cycle()  # архів: одна заява, порівнювати нема з чим
    async with db.session() as s:
        assert len(list(await s.scalars(select(Statement)))) == 1
    await pos.kv_set("positions_cursor", (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())

    await _publish(c, src, 2, "Віталій Кличко сказав, що він за вибори цього року.", datetime.now(timezone.utc))
    await _publish(c, src, 3, "Про погоду без цитат", datetime.now(timezone.utc))
    await pipe.cycle()
    assert llm.compare_calls == 2
    async with db.session() as s:
        alerts = list(await s.scalars(select(PositionAlert)))
        assert len(alerts) == 1 and alerts[0].verdict == "position_change"
        assert len(list(await s.scalars(select(PositionDelivery)))) == 1

    bot = FakeBot()
    assert await send_alerts(bot) == 1
    chat, text = bot.sent[0]
    assert chat == 222 and "Можлива зміна позиції" in text and "категорично проти" in text
    assert await send_alerts(bot) == 0
    # повторний цикл нічого не аналізує вдруге
    before = llm.extract_calls
    await pipe.cycle()
    assert llm.extract_calls == before
    await c.http.aclose()


async def test_no_alert_when_passes_disagree(setup_db, monkeypatch):
    monkeypatch.setenv("MM_ADMIN_USERNAMES", "kamelchuk")
    from mm.config import get_settings
    get_settings.cache_clear()
    llm = FakeLLM(verdicts=("position_change", "clarification"))
    user, src, c, p = await _setup(llm)
    pipe = pos.Pipeline(llm)
    await pipe.cycle()
    await _publish(c, src, 2, "Віталій Кличко сказав, що він за вибори цього року.", datetime.now(timezone.utc))
    await pipe.cycle()
    async with db.session() as s:
        assert not list(await s.scalars(select(PositionAlert)))
    await c.http.aclose()


async def test_limits_and_private_person(setup_db, monkeypatch):
    monkeypatch.setenv("MM_ADMIN_USERNAMES", "")
    from mm.config import get_settings
    get_settings.cache_clear()
    free = await services.get_or_create_user(333, "free", "Ф")
    with pytest.raises(pos.PositionsError):
        await pos.add_watch(free, "Віталій Кличко")
    await services.set_plan(free.id, "pro")
    free = await services.get_or_create_user(333, "free", "Ф")
    with pytest.raises(pos.PositionsError):
        await pos.add_watch(free, "Кличко")  # потрібні ім'я і прізвище
    await pos.add_watch(free, "Іван Петренко")
    await pos.add_watch(free, "Петро Іваненко")
    with pytest.raises(pos.PositionsError):
        await pos.add_watch(free, "Олена Коваль")  # Профі — 2 особи


def test_parsers_clamp():
    e = parse_extraction({"public_figure": True, "statements": [
        {"quote": "x", "direct": True, "theme": "t", "claim": "c", "stance": 7,
         "conditions": None, "said_on": None}, {"quote": "", "theme": "t"}]})
    assert len(e.statements) == 1 and e.statements[0].stance == 2
    c = parse_comparison({"prior_id": "3", "verdict": "bad", "confidence": 3})
    assert c.prior_id is None and c.verdict == "not_comparable" and c.confidence == 1.0

