"""Наскрізно: тема → збирач знаходить матеріал → бот надсилає картку."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from mm import db, services
from mm.bot import notifier
from mm.collector.parsers import Item
from mm.collector.runner import Collector
from mm.models import Delivery, Source


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))


@pytest.fixture
async def setup_db():
    from mm.models import Base
    from mm.search import backend
    async with db.engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await db.init_db()
    backend().topics.clear()
    async with db.session() as s:
        s.add_all([Source(kind="rss", url="https://ex.ua/rss", name="Приклад"),
                   Source(kind="telegram", url="testchan", name="Тест-канал")])
        await s.commit()
    yield


async def test_full_flow(setup_db):
    user = await services.get_or_create_user(111, "yurii", "Юрій")
    await services.create_topic(user, "Кличко", "Віталій Кличко", sources={"media", "telegram"})
    async with db.session() as s:
        rss, tg = list(await s.scalars(select(Source).order_by(Source.id)))
    c = Collector()
    now = datetime.now(timezone.utc)
    await c.save_and_match(rss, Item("https://ex.ua/1", "Віталія Кличка викликали", "Текст", now), "Текст")
    await c.save_and_match(rss, Item("https://ex.ua/2", "Про погоду", "Сонячно", now), "Сонячно")
    # Старт не має Telegram: пост із каналу не має потрапити
    await c.save_and_match(tg, Item("https://t.me/testchan/1", "Кличко Віталій", "Кличко Віталій", now),
                           "Кличко Віталій")
    async with db.session() as s:
        assert len(list(await s.scalars(select(Delivery)))) == 1

    bot = FakeBot()
    assert await notifier.send_instant(bot) == 1
    chat, text = bot.sent[0]
    assert chat == 111 and "<b>Кличка</b>" in text and "Приклад" in text
    assert await notifier.send_instant(bot) == 0  # не дублюємо

    found = await services.search_mentions("Кличко", {"media"})
    assert [m.url for m, _ in found] == ["https://ex.ua/1"]
    await c.http.aclose()


async def test_topic_limit(setup_db):
    user = await services.get_or_create_user(222)
    for i in range(5):
        await services.create_topic(user, f"t{i}", f"слово{i}")
    with pytest.raises(services.LimitError):
        await services.create_topic(user, "t6", "зайве")


async def test_import_prune(setup_db, tmp_path):
    from mm.sources import import_files
    f = tmp_path / "media.yaml"
    f.write_text('- {name: Новий, kind: rss, url: "https://new.ua/rss"}\n', encoding="utf-8")
    await import_files([str(f)], prune=True)
    async with db.session() as s:
        urls = sorted(x.url for x in await s.scalars(select(Source)))
    assert urls == ["https://new.ua/rss"]


async def test_admin_gets_max_plan(setup_db, monkeypatch):
    from mm.config import get_settings
    monkeypatch.setattr(get_settings(), "admin_usernames", "@Boss")
    u = await services.get_or_create_user(999, "boss")
    assert u.plan == "agency" and u.plan_until is None
    assert (await services.get_or_create_user(998, "other")).plan == "start"
    assert (await services.admin_stats())["Користувачів"] == 2


async def test_api_search_and_stats(setup_db):
    from httpx import ASGITransport, AsyncClient
    from mm.api.main import app
    async with db.session() as s:
        rss = (await s.scalars(select(Source).where(Source.kind == "rss"))).first()
    c = Collector()
    old = datetime.now(timezone.utc).replace(microsecond=0) - __import__("datetime").timedelta(days=40)
    await c.save_and_match(rss, Item("https://ex.ua/old", "Укргазбанк звітував", "", old), "")
    await c.http.aclose()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as cl:
        st = (await cl.get("/stats")).json()
        assert st["media"] == 1 and st["telegram"] == 1
        r7 = (await cl.get("/search", params={"q": "Укргазбанку", "days": 7})).json()
        r90 = (await cl.get("/search", params={"q": "Укргазбанку", "days": 90})).json()
    assert r7["total"] == 0 and r90["total"] == 1
