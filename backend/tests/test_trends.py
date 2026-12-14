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


async def test_trending_and_popular(setup_db, monkeypatch):
    monkeypatch.setattr(trends, "MIN_SOURCES", 1)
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


def test_labels_in_nominative():
    counts, labels = count_titles([
        "Привітали Зеленського у Києві",
        "Лист Зеленському",
        "Президент Зеленський заявив про переговори",
        "Удар по Харкову: у Харкові пролунали вибухи",
        "У Харкові відновили світло",
        "Розмова з Трампом про мир",
        "Віткофф і Трампа обговорили угоду",
        "Новини Європи: Польщі і Німеччини",
        "Кличка звинуватили",
        "Мер Кличко відповів",
        "У Львові пройшла акція",
        "Розмова з Умєровим",
        "Призначення Безуглої",
    ], known={"умєров"})
    key = term_key
    assert labels[key("Зеленський")] == "Зеленський" and counts[key("Зеленський")] == 3
    assert labels[key("Харків")] == "Харків" and counts[key("Харків")] == 2
    assert labels[key("Трамп")] == "Трамп" and counts[key("Трамп")] == 2
    assert labels[key("Кличко")] == "Кличко" and counts[key("Кличко")] == 2
    assert labels[key("Європа")] == "Європа"
    assert labels[key("Польща")] == "Польща" and labels[key("Німеччина")] == "Німеччина"
    assert labels[key("Львів")] == "Львів"
    assert labels[key("Умєров")] == "Умєров"
    assert labels[key("Безугла")] == "Безугла"
    assert key("Київ") not in counts  # «Києві» зводиться до «Київ», а він у стоп-списку


def test_nominative_keeps_case_and_abbr():
    from collections import Counter
    from mm.trends import nominative
    assert nominative("НБУ", Counter()) == "НБУ"
    assert nominative("МакГрегора", Counter()) == "МакГрегор"
    assert nominative("Івано-Франківську", Counter({"івано-франківськ": 2})) == "Івано-Франківськ"
    assert nominative("Стармера", Counter({"стармер": 1})) == "Стармер"


def test_one_site_is_not_a_topic():
    titles = ["Симоненко - всі новини на Главред"] * 50 + ["Загинув генерал Сірченко"] * 5
    counts, _ = count_titles(titles, [1] * 50 + [1, 2, 3, 4, 5])
    assert term_key("Главред") not in counts
    assert counts[term_key("Сірченко")] == 5


def test_service_pages_excluded():
    rx = trends._SERVICE_URL
    assert rx.search("https://glavred.net/rubric/simonenko")
    assert rx.search("https://www.0352.ua/estate/324619")
    assert not rx.search("https://www.unian.ua/incidents/valeriy-zaluzhniy-zayaviv")


def test_start_deeplink_decode():
    import base64
    from mm.bot.handlers import decode_start_topic
    p = "t_" + base64.urlsafe_b64encode("Укренерго".encode()).decode().rstrip("=")
    assert decode_start_topic(p) == "Укренерго"
    assert decode_start_topic("t_!!!") is None
    assert decode_start_topic("abc") is None
    assert decode_start_topic(None) is None


def test_candidates_skip_hyphen_fragments():
    assert candidates("Графіки: удар по К-2 та НАТО") == ["НАТО"]
    assert candidates("Зустріч в Іво-Франківську") == ["Іво-Франківську"]
