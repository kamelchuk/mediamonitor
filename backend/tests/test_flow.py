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
    async with db.session() as s:
        s.add(Source(kind="bluesky", url="bluesky:search", name="Bluesky"))
        await s.commit()
    await import_files([str(f)], prune=True)
    async with db.session() as s:
        urls = sorted(x.url for x in await s.scalars(select(Source)))
    assert urls == ["bluesky:search", "https://new.ua/rss"]  # службові рядки соцмереж не чіпаємо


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


async def test_backfill_telegram_pages(setup_db, monkeypatch):
    """Гортаємо t.me/s/ назад, архів не створює сповіщень."""
    from mm.collector.backfill import Backfill
    from datetime import timedelta
    user = await services.get_or_create_user(333, "admin")
    await services.set_plan(user.id, "pro")
    await services.create_topic(user, "Кличко", "Кличко", sources={"media", "telegram"})
    now = datetime.now(timezone.utc)

    def page(ids, days_ago):
        msgs = "".join(
            f'<div class="tgme_widget_message" data-post="testchan/{i}">'
            f'<div class="tgme_widget_message_text">Кличко пост {i}</div>'
            f'<time datetime="{(now - timedelta(days=d)).isoformat()}"></time></div>'
            for i, d in zip(ids, days_ago))
        return f"<html>{msgs}</html>"

    pages = {None: page([30, 31], [1, 1]), 30: page([10, 11], [20, 20]), 10: page([1, 2], [200, 200])}

    class R:
        def __init__(self, text):
            self.text, self.status_code = text, 200
        def raise_for_status(self):
            pass

    bf = Backfill()

    async def fake_get(url):
        before = int(url.split("before=")[1]) if "before=" in url else None
        return R(pages[before])

    monkeypatch.setattr(bf, "get", fake_get)
    async with db.session() as s:
        tg = (await s.scalars(select(Source).where(Source.kind == "telegram"))).first()
    saved, reached = await bf.telegram(tg, now - timedelta(days=90))
    assert saved == 4  # пости старші за 90 днів не беремо
    async with db.session() as s:
        assert list(await s.scalars(select(Delivery))) == []
    total, _ = await services.search_mentions_total("Кличко", {"telegram"}, days=30)
    assert total == 4
    await bf.c.http.aclose()


async def test_delete_me(setup_db):
    u = await services.get_or_create_user(444)
    await services.create_topic(u, "x", "Нафтогаз")
    await services.delete_user(444)
    assert await services.list_topics(u.id) == []


async def test_api_sources(setup_db):
    async with db.session() as s:
        s.add(Source(kind="rss", url="https://ex.ua/other-feed", name="Приклад"))
        s.add(Source(kind="youtube", url="UCabc", name="Канал"))
        await s.commit()
    from mm.api.main import sources
    items = await sources()
    urls = {(i.kind, i.url) for i in items}
    assert ("media", "https://ex.ua/") in urls and ("telegram", "https://t.me/testchan") in urls
    assert ("youtube", "https://www.youtube.com/channel/UCabc") in urls
    assert sum(1 for i in items if i.url == "https://ex.ua/") == 1


async def test_api_showcase(setup_db):
    import mm.api.main as api
    api._showcase_cache = None
    async with db.session() as s:
        rss = (await s.scalars(select(Source).where(Source.kind == "rss"))).first()
    c = Collector()
    now = datetime.now(timezone.utc)
    await c.save_and_match(rss, Item("https://ex.ua/a", "Новина А", "Текст", now), "Текст")
    data = await api.showcase()
    assert data["mentions"]["day"] == 1 and data["mentions"]["total"] == 1
    assert len(data["daily"]) == 30 and data["daily"][-1]["n"] == 1
    assert data["top_sources"][0]["name"] == "Приклад" and data["latest"][0]["url"] == "https://ex.ua/a"
    assert data["by_kind_day"] == {"media": 1}
    await c.http.aclose()


async def test_stall_alert(setup_db, monkeypatch):
    import asyncio
    from datetime import timedelta
    from mm.config import get_settings
    monkeypatch.setenv("MM_ADMIN_USERNAMES", "kamelchuk")
    get_settings.cache_clear()
    notifier._stall_alerted = False
    await services.get_or_create_user(555, "kamelchuk", "Ю")
    async with db.session() as s:
        for src in await s.scalars(select(Source)):
            src.last_checked = datetime.now(timezone.utc) - timedelta(hours=2)
        await s.commit()
    admins = await notifier._admin_ids()
    bot = FakeBot()
    await notifier.check_stall(bot, admins)
    await notifier.check_stall(bot, admins)  # не повторюємо
    assert len(bot.sent) == 1 and "зупинився" in bot.sent[0][1]

    async def hang():
        await asyncio.sleep(60)
    notifier._stall_alerted = False
    monkeypatch.setattr(notifier, "_collector_last", hang)
    real_wait = asyncio.wait_for
    monkeypatch.setattr(notifier.asyncio, "wait_for", lambda c, timeout: real_wait(c, 0.05))
    await notifier.check_stall(bot, admins)
    assert "не відповідає" in bot.sent[-1][1]
    get_settings.cache_clear()


async def test_api_feed(setup_db):
    import mm.api.main as api
    async with db.session() as s:
        rss, tg = list(await s.scalars(select(Source).order_by(Source.id)))
    c = Collector()
    now = datetime.now(timezone.utc)
    await c.save_and_match(rss, Item("https://ex.ua/1", "Кличко провів нараду", "Мер Кличко сказав «так»", now), "Мер Кличко сказав «так»")
    await c.save_and_match(rss, Item("https://ex.ua/2", "Кличко провів нараду", "Передрук", now), "Передрук")
    await c.save_and_match(tg, Item("https://t.me/testchan/5", "Про погоду", "Сонячно", now), "Сонячно")
    d = await api.feed(q="", hours=24, kinds="", region="", source_id=None, collapse=True, quotes=False,
                       before=None, since=None, limit=20)
    assert d["facets"]["media"] == 2 and d["facets"]["telegram"] == 1
    assert len(d["items"]) == 2 and any(i["dups"] == 1 for i in d["items"])
    d = await api.feed(q="Кличко", hours=24, kinds="media", region="", source_id=None, collapse=False,
                       quotes=True, before=None, since=None, limit=20)
    assert [i["url"] for i in d["items"]] == ["https://ex.ua/1"] and "<b>" in d["items"][0]["snippet"]
    await c.http.aclose()


async def test_api_official_card(setup_db):
    import mm.api.main as api
    from mm.models import SpeechSpeaker
    from mm.officials import build, store
    mps9 = ("id,full_name,first_name,second_name,last_name,date_begin,date_end,party_name,photo,anketa_url\n"
            "21253,Тищенко Микола Миколайович,Микола,Миколайович,Тищенко,29.08.2019,,Слуга народу,p.jpg,a\n")
    posts9 = "mp_id,full_name,post_name,unit_name,post_title\n21253,x,Член,фракції,Член депутатської фракції X\n"
    ass = "mp_id,assistant_fullname,assistant_type_id\n21253,Іваненко Іван Іванович,4\n21253,Петренко Петро,2\n"
    await store(build({9: mps9}, posts9, ass, "id,name\n4,На громадських засадах\n2,На постійній основі\n", [], []))
    async with db.session() as s:
        rss = (await s.scalars(select(Source).order_by(Source.id))).first()
    now = datetime.now(timezone.utc)
    await Collector().save_and_match(rss, Item("https://ex.ua/t1", "Тищенко Микола заявив", "Тищенко Микола заявив про бюджет", now), "Тищенко Микола заявив про бюджет")
    async with db.session() as s:
        s.add(SpeechSpeaker(mention_id="m1", official_id=21253, at=now))
        await s.commit()
    card = await api.official_card(21253)
    assert card["full_name"] == "Тищенко Микола Миколайович"
    assert card["assistants"]["total"] == 2 and card["assistants"]["by_kind"]["На громадських засадах"] == 1
    assert card["speeches"]["total"] == 1
    assert card["mentions"]["total_30d"] >= 1
    lst = await api.officials_list(q="тищ", current=True, limit=10)
    assert lst and lst[0]["faction"] == "Член депутатської фракції X"
