from datetime import date
from pathlib import Path

from mm.collector.rada import parse_list, parse_sessions, parse_stenogram, speech_items

HTML = (Path(__file__).parent / "data" / "rada_sample.html").read_text(encoding="utf-8")


def test_list():
    assert parse_list(HTML) == [
        ("https://www.rada.gov.ua/meeting/stenogr/show/8862.html", date(2026, 12, 10)),
        ("https://www.rada.gov.ua/meeting/stenogr/show/8863.html", date(2026, 12, 11)),
    ]


def test_speeches():
    sp = parse_stenogram(HTML)
    assert [s.speaker for s in sp] == ["СТЕФАНЧУК Р.О. (головуючий)", "КРАВЧЕНКО О.С.", "ТИЩЕНКО М.М."]
    assert sp[0].at.isoformat() == "2026-12-11T08:02:31+00:00"
    assert "Укренерго" in sp[1].text and "Шановний пане Голово" in sp[1].text
    assert sp[2].role.startswith("член Комітету")
    assert "Службовий" not in " ".join(s.text for s in sp)
    assert "Оплески" not in sp[0].text


def test_items():
    url = "https://www.rada.gov.ua/meeting/stenogr/show/8863.html"
    items = speech_items(url, parse_stenogram(HTML))
    assert len({i.id for i in items}) == 3
    assert items[1].url.startswith(url + "#:~:text=")
    assert items[1].title.startswith("КРАВЧЕНКО О.С.: Шановний пане Голово")
    assert items[2].text.startswith("ТИЩЕНКО М.М., член Комітету")


def test_list_real_markup():
    """Так календар виглядає на rada.gov.ua: рік після </b>, а вгорі — межі всієї сесії."""
    html = ('<p>Вересень 2026 року  - Січень 2027 року</p><h5><b>Вересень</b>, 2026</h5><table>'
            '<a  href="/meeting/stenogr/show/8783.html">1</a></table><h5><b>Грудень</b>, 2026</h5>'
            '<a  href="/meeting/stenogr/show/8863.html">11</a><h5><b>Січень</b>, 2027</h5>')
    assert [d for _, d in parse_list(html)] == [date(2026, 9, 1), date(2026, 12, 11)]


def test_fragment_is_verbatim():
    from urllib.parse import unquote
    html = ("<p>11 грудня 2026 року</p><p>10:00:00</p><p>ТИЩЕНКО М.М.</p><p>Дякую.</p>"
            "<p>Шановний пане <span>Прем’єр</span>-міністр! Я вимагаю від уряду, щоб " + "було так " * 30 + "</p>")
    url = speech_items("https://x/1.html", parse_stenogram(html))[0].url
    frag = url.split("#:~:text=")[1]
    assert "-" not in frag and "," not in frag
    assert unquote(frag) == "Шановний пане Прем’єр-міністр! Я вимагаю від уряду, щоб"


def test_chair_changes():
    """Головуючі міняються посеред засідання, прізвище часто окремим абзацом."""
    long = " Шановні колеги, переходимо до наступного питання порядку денного." * 4
    def p(*xs): return "".join(f"<p>{x}</p>" for x in xs)
    html = p("11 грудня 2026 року", "Веде засідання Голова Верховної Ради України СТЕФАНЧУК Р.О.", "10:00:00",
             "ГОЛОВУЮЧИЙ. Перше." + long,
             "Веде засідання заступник Голови Верховної Ради України", "КОНДРАТЮК О.К.", "10:20:00",
             "ГОЛОВУЮЧА. Друге." + long,
             "Веде засідання Перший заступник Голови Верховної Ради України КОРНІЄНКО О.С.", "10:30:00",
             "ГОЛОВУЮЧИЙ. Третє." + long)
    sp = parse_stenogram(html)
    assert [s.speaker for s in sp] == ["СТЕФАНЧУК Р.О. (головуючий)", "КОНДРАТЮК О.К. (головуюча)",
                                       "КОРНІЄНКО О.С. (головуючий)"]


def test_span_and_video_link():
    from datetime import datetime, timezone
    from mm.collector.rada import stenogram_span
    from mm.models import RadaDay
    from mm.rada_video import parse_duration, pick_video, video_url

    first, last = stenogram_span(HTML, date(2026, 12, 11))
    assert first.isoformat() == "2026-12-11T08:02:31+00:00"
    assert last.isoformat() == "2026-12-11T08:19:55+00:00"
    assert parse_duration("PT1H22M9S") == 4929 and parse_duration("P0D") is None
    items = [{"id": "crVA--w8HZs", "title": "Пленарне засідання Верховної Ради України 11.12.2026"},
             {"id": "eKWDE7Ub9Qo", "title": "НАЖИВО. Пленарне засідання Верховної Ради України 11.12.2026"},
             {"id": "x", "title": "Година запитань до Уряду 11.12.2026"}]
    assert pick_video(items, "2026-12-11") == "eKWDE7Ub9Qo"
    assert pick_video(items, "2026-12-10") is None
    d = RadaDay(day="2026-12-11", first_at=datetime(2026, 12, 11, 8, 2, 31, tzinfo=timezone.utc),
                last_at=datetime(2026, 12, 11, 9, 23, 57, tzinfo=timezone.utc), video_id="eKWDE7Ub9Qo",
                video_dur=4929)
    at = datetime(2026, 12, 11, 8, 47, 31, tzinfo=timezone.utc)
    assert video_url(d, at) == "https://youtu.be/eKWDE7Ub9Qo?t=2680"
    d.video_dur = 9000  # відео обрізано інакше — без хвилини
    assert video_url(d, at) == "https://youtu.be/eKWDE7Ub9Qo"


def test_pick_video_date_without_leading_zero():
    from mm.rada_video import pick_video
    items = [{"id": "rec", "title": "Пленарне засідання Верховної Ради України 09.12.2026"},
             {"id": "live", "title": "НАЖИВО. Пленарне засідання Верховної Ради України 9.12.2026"},
             {"id": "other", "title": "НАЖИВО. Пленарне засідання Верховної Ради України 19.12.2026"}]
    assert pick_video(items, "2026-12-09") == "live"
    assert pick_video(items, "2026-12-19") == "other"


def test_officials_resolve():
    import asyncio
    from mm import db
    from mm.collector.rada import parse_stenogram, speech_items
    from mm.officials import build, key_from_short, parse_kmu_team, resolve, store

    assert key_from_short("КРАВЧЕНКО О. С.") == "кравченко о.с."
    mps9 = ("id,full_name,first_name,second_name,last_name,date_begin,date_end,party_name,photo,anketa_url\n"
            "21253,Тищенко Микола Миколайович,Микола,Миколайович,Тищенко,29.08.2019,,Слуга народу,,\n"
            "100,Стефанчук Руслан Олексійович,Руслан,Олексійович,Стефанчук,29.08.2019,,Слуга народу,,\n")
    team = "<div><h3>Кравченко Олександр Сергійович</h3><p>Міністр економіки України</p></div>"
    assert parse_kmu_team(team) == [("Кравченко Олександр Сергійович", "Міністр економіки України")]
    ass = "mp_id,assistant_fullname,assistant_type_id\n21253,Іваненко Іван Іванович,4\n"
    types = "id,name\n4,На громадських засадах\n"
    b = build({9: mps9}, None, ass, types, [], parse_kmu_team(team))

    async def go():
        await db.init_db()
        await store(b)
        r = await resolve("ТИЩЕНКО М.М.", date(2026, 12, 11))
        assert r and r.full_name == "Тищенко Микола Миколайович" and r.role == "народний депутат"
        k = await resolve("КРАВЧЕНКО О.С.", date(2026, 12, 11))
        assert k and k.role == "Міністр економіки України"
        assert await resolve("НЕВІДОМИЙ А.Б.", date(2026, 12, 11)) is None
        sp = parse_stenogram(HTML)
        who = {"КРАВЧЕНКО О.С.": k, "ТИЩЕНКО М.М.": r,
               "СТЕФАНЧУК Р.О.": await resolve("СТЕФАНЧУК Р.О.", date(2026, 12, 11))}
        items = speech_items("https://www.rada.gov.ua/meeting/stenogr/show/8863.html", sp, who)
        assert items[0].title.startswith("Стефанчук Руслан Олексійович (головуючий): ")
        assert items[1].title.startswith("Кравченко Олександр Сергійович (Міністр економіки України): ")
        assert "КРАВЧЕНКО О.С." in items[1].text and items[1].official_id == k.official_id
    asyncio.run(go())

DATA = Path(__file__).parent / "data"
SES = "https://www.rada.gov.ua/meeting/stenogr/show/"


def test_list_days_with_several_sittings():
    """Уривок сторінки 4-ї сесії VII скликання: 4 лютого і 11 березня 2014 — по два засідання в спливному списку."""
    got = parse_list((DATA / "rada_session_2014.html").read_text(encoding="utf-8"))
    assert got == [
        (SES + "5153.html", date(2014, 2, 4)),
        (SES + "5154.html", date(2014, 2, 4)),
        (SES + "5157.html", date(2014, 2, 5)),
        (SES + "5160.html", date(2014, 2, 6)),
    ] + [x for x in got if x[1].month == 3]
    march = [x for x in got if x[1].month == 3]
    assert (SES + "5190.html", date(2014, 3, 11)) in march and (SES + "5192.html", date(2014, 3, 11)) in march


def test_list_ceremonial_sitting():
    html = ('<h5><b>Серпень</b>, 2019</h5><table><td><span >28</span></td><td class=b_yellow>'
            '<a href="#" class="sel_day" >29</a><div style="position: relative; display:none"><div class="b_hover">'
            '<a  href="/meeting/stenogr/show/7188.html">Урочисте засідання</a><br />'
            '<a  href="/meeting/stenogr/show/7190.html">Засідання 1</a><br /><em></em></div></div></td></table>')
    assert parse_list(html) == [(SES + "7188.html", date(2019, 8, 29)), (SES + "7190.html", date(2019, 8, 29))]


def test_sessions():
    html = ('<div class="conv_text"> IX скликання </div><a href="/meeting/stenogr/71" class="blue">1 сесія</a>'
            '<a href="/meeting/stenogr/88" class="blue">15 сесія</a><br /><div class="conv_text"> VIII скликання </div>'
            '<a href="/meeting/stenogr/59" class="blue">1 сесія</a><a href="/meeting/stenogr">Стенограми</a>'
            '<a href="/meeting/stenogr/show/8863.html">11</a><a href="/meeting/stenogr/71" class="blue">1 сесія</a>')
    assert parse_sessions(html) == ["https://www.rada.gov.ua/meeting/stenogr/71",
                                    "https://www.rada.gov.ua/meeting/stenogr/88",
                                    "https://www.rada.gov.ua/meeting/stenogr/59"]


def test_stenogram_2014_header():
    """2014 рік: «В.В.РИБАК» (ініціали перед прізвищем) і година відкриття «10.25 година» в рядку дати."""
    from mm.collector.rada import stenogram_span
    html = (DATA / "rada_stenogram_2014.html").read_text(encoding="utf-8")
    sp = parse_stenogram(html)
    assert sp[0].speaker == "РИБАК В.В. (головуючий)"
    assert sp[0].at.isoformat() == "2014-02-05T08:25:00+00:00"
    first, _ = stenogram_span(html, date(2014, 2, 5))
    assert first.isoformat() == "2014-02-05T08:25:00+00:00"


def test_chair_initials_first_and_colon_time():
    long = " Шановні колеги, переходимо до наступного питання порядку денного." * 4
    def p(*xs): return "".join(f"<p>{x}</p>" for x in xs)
    html = p("22 лютого 2014 року, 10:05 година", "Веде засідання Голова Верховної Ради України О.В. ТУРЧИНОВ",
             "ГОЛОВУЮЧИЙ. Перше." + long, "Веде засідання Перший заступник Голови Верховної Ради України", "Р.Я.КОШУЛИНСЬКИЙ",
             "ГОЛОВУЮЧИЙ. Друге." + long)
    sp = parse_stenogram(html)
    assert [s.speaker for s in sp] == ["ТУРЧИНОВ О.В. (головуючий)", "КОШУЛИНСЬКИЙ Р.Я. (головуючий)"]
    assert sp[0].at.isoformat() == "2014-02-22T08:05:00+00:00"


def test_span_ignores_scheduled_hour():
    """«10 година» — лише розклад: початок відліку для відео — перша позначка часу, а не 10:00."""
    from mm.collector.rada import stenogram_span
    html = "<p>11 грудня 2026 року, 10 година</p><p>10:02:31</p><p>ГОЛОВУЮЧИЙ. Добрий день.</p><p>11:23:57</p>"
    first, last = stenogram_span(html, date(2026, 12, 11))
    assert first.isoformat() == "2026-12-11T08:02:31+00:00" and last.isoformat() == "2026-12-11T09:23:57+00:00"


def test_socials_import():
    import asyncio
    from mm import db
    from mm.models import OfficialPost, OfficialSocial
    from mm.officials import build, read_socials, store, store_socials
    from sqlalchemy import select

    mps9 = ("id,full_name,first_name,second_name,last_name,date_begin,date_end,party_name,photo,anketa_url\n"
            "21253,Пашковський Максим Ігорович,Максим,Ігорович,Пашковський,29.08.2019,,,,\n")
    f1 = ("категорія,особа,посада,партія (за даними Ради),rada_id,wikidata,платформа,url,впевненість,джерела,примітки\n"
          "Нардеп IX,Пашковський Максим Ігорович,нардеп,,21253,Q1,Facebook,https://www.facebook.com/m.p,висока,Wikidata,\n"
          "Установа,Офіс Президента,,,,,Facebook,https://facebook.com/op,висока,,\n")
    f3 = ("категорія,особа,посади (за Wikidata),останній рік на посаді (орієнтовно),wikidata,платформа,url,впевненість,джерела,примітки\n"
          "Посадовець (чинний або колишній),Іванов Іван Іванович,міністр,2020,Q2,X,https://x.com/ivanov,середня,Wikidata,\n"
          "Окупаційні «посади» / колаборанти,Зрадник Петро Петрович,гауляйтер,2024,Q3,Telegram,https://t.me/z,середня,,\n")
    rows = read_socials([f1, f3])
    assert [r["name"] for r in rows] == ["Пашковський Максим Ігорович", "Іванов Іван Іванович"]

    async def go():
        await db.init_db()
        for _ in range(2):  # повторний імпорт не дублює і не губить посад
            await store(build({9: mps9}, None, None, None, [], []))
            assert await store_socials(rows) == 2
        async with db.session() as s:
            soc = list(await s.scalars(select(OfficialSocial)))
            posts = list(await s.scalars(select(OfficialPost).where(OfficialPost.source == "socials")))
        assert len(soc) == 2 and {x.official_id for x in soc} >= {21253}
        assert len(posts) == 1 and posts[0].title == "міністр"
    asyncio.run(go())

def test_kmu_team_real_markup():
    """Так рядок уряду виглядає на kmu.gov.ua: апостроф закодовано (&#039;), ПІБ і посада — окремими блоками."""
    from mm.officials import parse_kmu_team
    html = ('<ul class="row"> <li class="team-item text-center col-md-3 col-sm-4 col-xs-6"> <span class="photo" '
            'style="background-image: url(https://www.kmu.gov.ua/storage/app/resources/resize/145_145_0_0_auto/a.png);">'
            '</span> <a href="/profile/sergii-koretskyi" class="team-item-link" aria-label="Корецький Сергій Федорович"> '
            'Корецький Сергій Федорович </a><br> <span class="employment"> Прем&#039;єр-міністр України </span> </li>'
            '<li class="team-item text-center col-md-3 col-sm-4 col-xs-6"> <a href="/profile/x" class="team-item-link" '
            'aria-label="Улютін Денис Валерійович"> Улютін Денис Валерійович </a><br> <span class="employment"> '
            'Міністр соціальної політики, сім&#039;ї та єдності України </span> </li></ul>')
    assert parse_kmu_team(html) == [("Корецький Сергій Федорович", "Прем'єр-міністр України"),
                                    ("Улютін Денис Валерійович", "Міністр соціальної політики, сім'ї та єдності України")]


def test_socials_reversed_name_and_orphans():
    import asyncio
    from mm import db
    from mm.models import Official, OfficialSocial
    from mm.officials import build, read_socials, store, store_socials, synthetic_id
    from sqlalchemy import select

    mps9 = ("id,full_name,first_name,second_name,last_name,date_begin,date_end,party_name,photo,anketa_url\n"
            "100,Стефанчук Руслан Олексійович,Руслан,Олексійович,Стефанчук,29.08.2019,,,,\n")
    head = "категорія,особа,посади (за Wikidata),wikidata,платформа,url,впевненість,джерела\n"
    rows = read_socials([head + "Посадовець,Руслан Стефанчук,голова,Q1,X,https://x.com/rs,висока,W\n"])

    async def go():
        await db.init_db()
        await store(build({9: mps9}, None, None, None, [], []))
        async with db.session() as s:  # дублікат від попереднього імпорту
            s.add(Official(id=synthetic_id("Руслан Стефанчук"), full_name="Руслан Стефанчук", last_name="Руслан",
                           first_name="Стефанчук", second_name="", key="руслан с."))
            await s.commit()
        assert await store_socials(rows) == 1
        async with db.session() as s:
            soc = list(await s.scalars(select(OfficialSocial)))
            dup = await s.get(Official, synthetic_id("Руслан Стефанчук"))
        assert [x.official_id for x in soc] == [100] and dup is None
    asyncio.run(go())


def test_alias_and_namesakes():
    import asyncio
    from mm import db
    from mm.officials import build, candidates, pick_by_hint, resolve, store

    mps8 = ("id,full_name,first_name,second_name,last_name,date_begin,date_end,party_name,photo,anketa_url\n"
            "1792,Тимошенко Юлія Володимирівна,Юлія,Володимирівна,Тимошенко,27.11.2014,29.08.2019,,,\n"
            "18141,Тимошенко Юрій Володимирович,Юрій,Володимирович,Тимошенко,27.11.2014,29.08.2019,,,\n"
            "21134,Сірко Юлія Леонідівна,Юлія,Леонідівна,Сірко,27.11.2014,29.08.2019,,,\n")
    manual = [{"name": "Сірко Юлія Леонідівна", "aliases": ["Клименко Юлія Леонідівна"]}]

    async def go():
        await db.init_db()
        await store(build({8: mps8}, None, None, None, manual, []))
        r = await resolve("КЛИМЕНКО Ю.Л.", date(2017, 3, 1))
        assert r and r.official_id == 21134 and r.full_name == "Сірко Юлія Леонідівна"
        assert await resolve("ТИМОШЕНКО Ю.В.", date(2017, 3, 1)) is None
        c = await candidates("ТИМОШЕНКО Ю.В.", date(2017, 3, 1))
        assert pick_by_hint(c, "Слово надається Тимошенко Юлії Володимирівні").official_id == 1792
        assert pick_by_hint(c, "Будь ласка, Юрій Тимошенко").official_id == 18141
        assert pick_by_hint(c, "Будь ласка, Юлія Володимирівна, вам слово").official_id == 1792
        assert pick_by_hint(c, "Будь ласка, наступний виступ") is None
    asyncio.run(go())


def test_pick_video_old_titles():
    from mm.rada_video import pick_video
    items = [{"id": "a", "title": "Ранкове пленарне засідання ВРУ 17.01.2017"},
             {"id": "b", "title": "Пленарне засідання Верхоної Ради України 5.02.21"},
             {"id": "c", "title": "Позачергове пленарне засідання ВРУ /04.03.2020/ Част.2"},
             {"id": "d", "title": "Позачергове пленарне засідання ВРУ /04.03.2020/"},
             {"id": "e", "title": "21.03.2018 Парламентські слухання. Частина 3."},
             {"id": "f", "title": "Пленарне засідання Верховної Ради України 11.07.18"}]
    assert pick_video(items, "2017-01-17") == "a"
    assert pick_video(items, "2021-02-05") == "b"
    assert pick_video(items, "2020-03-04") == "d"
    assert pick_video(items, "2018-03-21") is None
    assert pick_video(items, "2018-07-11") == "f"


def test_videos_several_per_day():
    from datetime import datetime, timezone
    from mm.rada_video import locate, pick_videos
    items = [{"id": "m", "title": "Ранкове пленарне заcідання ВРУ 13.03.2018"},
             {"id": "e", "title": "Вечірнє пленарне засідання ВРУ 13.03.2018"},
             {"id": "s1", "title": "Позачергова сесія Верховної Ради України 21.07.2020 ч.1"},
             {"id": "s2", "title": "Позачергова сесія Верховної Ради України 21.07.2020 ч.2"},
             {"id": "nd", "title": "Ранкове пленарне засідання Верховної Ради України", "published": "2019-10-29"}]
    assert pick_videos(items, "2018-03-13") == ["m", "e"]
    assert pick_videos(items, "2020-07-21") == ["s1", "s2"]
    assert pick_videos(items, "2019-10-29") == ["nd"]
    u = timezone.utc
    sits = [(datetime(2018, 3, 13, 8, 0, tzinfo=u), datetime(2018, 3, 13, 10, 0, tzinfo=u)),
            (datetime(2018, 3, 13, 13, 0, tzinfo=u), datetime(2018, 3, 13, 15, 0, tzinfo=u))]
    vids = [("m", items[0]["title"], 7200), ("e", items[1]["title"], 7210)]
    assert locate(datetime(2018, 3, 13, 14, 0, tzinfo=u), sits, vids) == "https://youtu.be/e?t=3580"
    assert locate(datetime(2018, 3, 13, 9, 0, tzinfo=u), sits, vids) == "https://youtu.be/m?t=3580"
    one = [(datetime(2020, 7, 21, 8, 0, tzinfo=u), datetime(2020, 7, 21, 12, 0, tzinfo=u))]
    parts = [("s2", items[3]["title"], 7200), ("s1", items[2]["title"], 7200)]
    assert locate(datetime(2020, 7, 21, 11, 0, tzinfo=u), one, parts) == "https://youtu.be/s2?t=3580"
    assert locate(datetime(2020, 7, 21, 11, 0, tzinfo=u), one, [("s1", items[2]["title"], 600)]) is None


def test_socials_foreign_rada_id_needs_surname():
    import asyncio
    from mm import db
    from mm.models import OfficialSocial
    from mm.officials import build, read_socials, store, store_socials
    from sqlalchemy import select

    mps9 = ("id,full_name,first_name,second_name,last_name,date_begin,date_end,party_name,photo,anketa_url\n"
            "77,Петренко Петро Петрович,Петро,Петрович,Петренко,29.08.2019,,,,\n")
    f = ("категорія,особа,посада,rada_id,wikidata,платформа,url,впевненість,джерела\n"
         "Нардеп,Іваненко Іван Іванович,нардеп II,77,,Facebook,https://facebook.com/iv,висока,ЧЕСНО\n")

    async def go():
        await db.init_db()
        await store(build({9: mps9}, None, None, None, [], []))
        await store_socials(read_socials([f]))
        async with db.session() as s:
            soc = list(await s.scalars(select(OfficialSocial)))
        assert soc and soc[0].official_id != 77
    asyncio.run(go())
