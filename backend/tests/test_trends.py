from datetime import datetime, timedelta, timezone

import pytest

from mm import db, trends
from mm.models import Mention, Source
from mm.trends import candidates, count_titles, term_key


def test_terms_group_cases():
    counts, labels = count_titles([
        "Зеленський зустрівся з Кличком у Києві",
        "Кличко прокоментував графіки Укренерго",
        "Мер Кличко і НБУ",
        "Голова НБУ виступив",
    ])
    assert term_key("Кличком") == term_key("Кличко")
    assert counts[term_key("Кличко")] == 3 and counts["нбу"] == 2
    assert labels[term_key("Кличко")] == "Кличко"
    assert candidates("Кличко заявив") == ["Кличко"]
    assert candidates("Графіки відключень") == []  # звичайне слово на початку заголовка


@pytest.fixture
async def setup_db():
    from mm.models import Base
    async with db.engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await db.init_db()
    yield


async def test_trending_and_popular(setup_db):
    now = datetime.now(timezone.utc)
    async with db.session() as s:
        src = Source(kind="rss", url="https://ex.ua/rss", name="Приклад")
        s.add(src)
        await s.flush()
        n = 0
        for d in range(1, 8):  # тиждень тому: Укренерго по 2 на день, НБУ по 20
            for i in range(2):
                n += 1
                s.add(Mention(id=f"u{n}", source_id=src.id, url=f"u{n}", title="Заява Укренерго",
                              published_at=now - timedelta(days=d, hours=1)))
            for i in range(20):
                n += 1
                s.add(Mention(id=f"n{n}", source_id=src.id, url=f"n{n}", title="Рішення НБУ",
                              published_at=now - timedelta(days=d, hours=1)))
        for i in range(40):  # сьогодні Укренерго різко зростає
            n += 1
            s.add(Mention(id=f"t{n}", source_id=src.id, url=f"t{n}", title="Графіки від Укренерго",
                          published_at=now - timedelta(hours=2)))
        for i in range(20):
            n += 1
            s.add(Mention(id=f"b{n}", source_id=src.id, url=f"b{n}", title="Рішення НБУ",
                          published_at=now - timedelta(hours=2)))
        await s.commit()
    await trends.refresh(full_days=8)
    top = await trends.trending()
    assert top[0]["label"] == "Укренерго" and top[0]["n"] == 40 and len(top[0]["spark"]) == 8
    assert all(t["label"] != "НБУ" for t in top)  # стабільне — не тренд
    pop = await trends.popular(7)
    assert pop[0]["label"] == "НБУ" and pop[0]["n"] == 140


def test_start_deeplink_decode():
    import base64
    from mm.bot.handlers import decode_start_topic
    p = "t_" + base64.urlsafe_b64encode("Укренерго".encode()).decode().rstrip("=")
    assert decode_start_topic(p) == "Укренерго"
    assert decode_start_topic("t_!!!") is None
    assert decode_start_topic("abc") is None
    assert decode_start_topic(None) is None
