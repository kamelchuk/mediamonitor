from datetime import date
from pathlib import Path

from mm.collector.rada import parse_list, parse_stenogram, speech_items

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
