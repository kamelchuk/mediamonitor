"""Стенограми пленарних засідань Верховної Ради (rada.gov.ua/meeting/stenogr).

Кожен виступ стає окремим матеріалом: промовець, час за стенограмою, текст.
Посилання веде на сторінку стенограми з текстовим фрагментом (#:~:text=…), тож
браузер прокручує одразу до потрібного місця й підсвічує його.

  python -m mm.collector.rada            — збирати постійно (служба social запускає це сама)
  python -m mm.collector.rada once       — один прохід по поточній сесії
"""
from __future__ import annotations

import asyncio
import html as htmlmod
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from urllib.parse import quote, urljoin
from zoneinfo import ZoneInfo

from sqlalchemy import select

from mm import db
from mm.collector.parsers import Item, doc_id
from mm.config import get_settings
from mm.models import RadaDay
from mm.rada_video import find_videos, note_span

log = logging.getLogger("mm.rada")

BASE = "https://www.rada.gov.ua"
LIST_URL = BASE + "/meeting/stenogr"
KYIV = ZoneInfo("Europe/Kyiv")
MIN_LEN = 160          # коротші репліки (процедурні) не зберігаємо
TEXT_LEN = 20000       # найдовший виступ, що йде в пошук
INTERVAL = 30 * 60

MONTHS_NOM = {"січень": 1, "лютий": 2, "березень": 3, "квітень": 4, "травень": 5, "червень": 6,
              "липень": 7, "серпень": 8, "вересень": 9, "жовтень": 10, "листопад": 11, "грудень": 12}
MONTHS_GEN = {"січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6,
              "липня": 7, "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12}

_UP = "А-ЯІЇЄҐ"
# День з кількома засіданнями (ранкове й вечірнє, «продовження», «Урочисте засідання»): число дня —
# посилання-заглушка class="sel_day", а самі стенограми — у спливному списку з підписами.
_LIST_RE = re.compile(
    r"(?P<month>" + "|".join(MONTHS_NOM) + r")(?:</b>)?,?\s+(?P<year>\d{4})\b"
    r"|class=\"sel_day\"[^>]*>\s*(?P<selday>\d{1,2})\s*<"
    r"|href=\"(?P<url>/meeting/stenogr/show/\d+\.html)\"[^>]*>\s*(?P<label>[^<]*?)\s*<",
    re.IGNORECASE)
_SESSION_RE = re.compile(r"href=\"(/meeting/stenogr/\d+)/?\"")
_P_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
_BR = re.compile(r"<br\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
# «05 лютого 2014 року, 10.25 година» — у старих стенограмах першої позначки часу немає, лише ця
_DATE = re.compile(r"^(\d{1,2})\s+(" + "|".join(MONTHS_GEN) + r")\s+(\d{4})\s+року"
                   r"(?:,\s*(\d{1,2})(?:[.:](\d{2}))?\s+годин)?", re.IGNORECASE)
_CHAIR = re.compile(r"Веде засідання\b.*?\b([" + _UP + r"][" + _UP + r"’'\-]+\s+[" + _UP + r"]\.\s?[" + _UP + r"]\.)")
# до 2015 року ініціали стоять перед прізвищем: «В.В.РИБАК», «О.В. ТУРЧИНОВ»
_INV = r"([" + _UP + r"]\.\s?[" + _UP + r"]\.)\s?([" + _UP + r"][" + _UP + r"’'\-]+)(?![" + _UP + r"а-яіїєґ])"
_CHAIR_INV = re.compile(r"Веде засідання\b.*?(?<![" + _UP + r"а-яіїєґ])" + _INV)
_ONLY_INV = re.compile(r"^" + _INV + r"$")
_NAME = r"[" + _UP + r"][" + _UP + r"’'\-]+(?:\s[" + _UP + r"][" + _UP + r"’'\-]+)?\s[" + _UP + r"]\.\s?(?:[" + _UP + r"]\.)?"
_HEAD = re.compile(r"^(ГОЛОВУЮЧИЙ|ГОЛОВУЮЧА|ГОЛОСИ? ІЗ ЗАЛУ|ГОЛОС ІЗ ЗАЛУ|" + _NAME + r")(.*)$", re.DOTALL)
_ONLY_NAME = re.compile(r"^" + _NAME + r"$")
_REMARK = re.compile(r"^\((?:[^()]{0,80})\)\.?$")
_SKIP_SPEAKERS = ("ГОЛОСИ ІЗ ЗАЛУ", "ГОЛОС ІЗ ЗАЛУ", "ГОЛОСИ ІЗ ЗАЛУ")


@dataclass
class Speech:
    speaker: str           # «КРАВЧЕНКО О.С.» або «СТЕФАНЧУК Р.О. (головуючий)»
    role: str              # «член Комітету …», якщо вказано
    at: datetime           # час за стенограмою (UTC)
    text: str
    n: int                 # порядковий номер виступу в стенограмі
    lead: str = ""         # перший змістовний абзац: з нього робимо посилання на місце


class RadaItem(Item):
    """Item з власним id: у всіх виступів одна сторінка, різниться лише фрагмент адреси."""

    def __init__(self, url: str, title: str, text: str, published_at: datetime, key: str):
        super().__init__(url=url, title=title, text=text, published_at=published_at)
        self._key = key

    @property
    def id(self) -> str:  # type: ignore[override]
        return doc_id(self._key)


def _clean(fragment: str) -> str:
    return _WS.sub(" ", htmlmod.unescape(_TAG.sub("", _BR.sub(" ", fragment)))).replace(" ", " ").strip()


def parse_list(html: str) -> list[tuple[str, date]]:
    """Список стенограм сесії: календар «<b>Вересень</b>, 2026» → дні-посилання.

    Звичайний день — посилання з числом. День із кількома засіданнями — число без стенограми
    (class="sel_day") і спливний список «Засідання 08», «Засідання 08 (продовження)»: їх датуємо цим числом.
    """
    out: list[tuple[str, date]] = []
    month = year = sel_day = None
    for m in _LIST_RE.finditer(html):
        if m.group("month"):
            month, year, sel_day = MONTHS_NOM[m.group("month").lower()], int(m.group("year")), None
        elif m.group("selday"):
            sel_day = int(m.group("selday"))
        elif month and year:
            label = m.group("label")
            day = int(label) if label.isdigit() else sel_day if label else None
            if day is None:
                continue
            try:
                out.append((urljoin(BASE, m.group("url")), date(year, month, day)))
            except ValueError:
                continue
    seen: set[str] = set()
    return [x for x in out if not (x[0] in seen or seen.add(x[0]))]


def parse_sessions(html: str) -> list[str]:
    """Сторінки всіх сесій усіх скликань (/meeting/stenogr/НОМЕР) з головної сторінки стенограм."""
    seen: set[str] = set()
    return [u for u in (urljoin(BASE, m.group(1)) for m in _SESSION_RE.finditer(html))
            if not (u in seen or seen.add(u))]


def _chair_name(p: str, whole: bool = False) -> str:
    """Прізвище головуючого з абзацу «Веде засідання …» (або абзацу з самим прізвищем), як «РИБАК В.В.»."""
    if whole:
        if _ONLY_NAME.match(p):
            return _WS.sub(" ", p)
        m = _ONLY_INV.match(p)
    else:
        m = _CHAIR.search(p)
        if m:
            return _WS.sub(" ", m.group(1))
        m = _CHAIR_INV.search(p)
    return f"{m.group(2)} {m.group(1).replace(' ', '')}" if m else ""


def _opening(p: str) -> tuple[date, dtime | None] | None:
    """Рядок дати засідання: день і, якщо вказано, година відкриття («10.25 година»)."""
    m = _DATE.match(p)
    if not m:
        return None
    day = date(int(m.group(3)), MONTHS_GEN[m.group(2).lower()], int(m.group(1)))
    at = None
    if m.group(4) and int(m.group(4)) < 24 and int(m.group(5) or 0) < 60:
        at = dtime(int(m.group(4)), int(m.group(5) or 0))
    return day, at


def _split_head(par: str) -> tuple[str, str, str] | None:
    """Абзац, що починається з промовця: (промовець, посада, текст у цьому ж абзаці)."""
    m = _HEAD.match(par)
    if not m:
        return None
    name, rest = m.group(1).strip(), m.group(2)
    if name.startswith(("ГОЛОВУЮЧ", "ГОЛОС")):
        return name, "", rest.lstrip(" .").strip()
    if rest.startswith(","):
        rest = rest[1:].strip()
        if len(rest) < 300 and not re.search(r"\.\s+[" + _UP + r"«]", rest):
            return name, rest.rstrip("."), ""
        role, _, text = rest.partition(". ")
        return name, role, text.strip()
    if rest and not rest[0].isspace() and rest[0] != ".":
        return None  # слово великими літерами в середині речення, не промовець
    return name, "", rest.lstrip(" .").strip()


def parse_stenogram(html: str, fallback_day: date | None = None) -> list[Speech]:
    pars = [_clean(p) for p in _P_RE.findall(html)]
    pars = [p for p in pars if p]
    day = fallback_day
    start = 0
    clock = dtime(10, 0)
    for i, p in enumerate(pars[:400]):
        op = _opening(p)
        if op:
            day, opened = op
            clock = opened or clock
            start = i + 1
            break
    if day is None:
        return []
    chair, chair_next = "", False
    speeches: list[Speech] = []
    cur: dict | None = None

    def close() -> None:
        if cur and cur["speaker"] not in _SKIP_SPEAKERS:
            text = " ".join(cur["parts"]).strip()
            if len(text) >= MIN_LEN:
                at = datetime.combine(day, cur["clock"], KYIV).astimezone(timezone.utc)
                speeches.append(Speech(cur["speaker"], cur["role"], at, text[:TEXT_LEN], len(speeches) + 1,
                                       next((x for x in cur["parts"] if len(x.split()) >= 4), cur["parts"][0])))

    for p in pars[start:]:
        if p.startswith("Веде засідання"):
            # головують по черзі; прізвище буває в цьому ж абзаці або в наступному
            chair = _chair_name(p)
            chair_next = not chair
            continue
        if chair_next:
            chair_next = False
            name = _chair_name(p, whole=True)
            if name:
                chair = name
                continue
        tm = _TIME.match(p)
        if tm:
            clock = dtime(int(tm.group(1)) % 24, int(tm.group(2)), int(tm.group(3) or 0))
            continue
        if _REMARK.match(p) or set(p) <= set("–—-_ "):
            continue
        head = _split_head(p)
        if head:
            close()
            name, role, text = head
            if name.startswith("ГОЛОВУЮЧ"):
                name = f"{chair} ({name.lower()})" if chair else name.capitalize()
            cur = {"speaker": _WS.sub(" ", name), "role": role, "clock": clock, "parts": [text] if text else []}
        elif cur is not None:
            cur["parts"].append(p)
    close()
    return speeches


def stenogram_span(html: str, day: date) -> tuple[datetime, datetime] | None:
    """Перша й остання позначки часу стенограми (UTC)."""
    pars = [_clean(x) for x in _P_RE.findall(html)]
    times = [_TIME.match(p) for p in pars]
    times = [dtime(int(m.group(1)) % 24, int(m.group(2)), int(m.group(3) or 0)) for m in times if m]
    # Година відкриття з рядка дати рахується, лише коли вказано хвилини («10.25 година» у 2014 році).
    # Нинішнє «10 година» — це розклад, а не факт: відео обрізане по першу позначку (10:02:31), і
    # якщо почати відлік з 10:00, посилання на хвилину відео зсунуться.
    opening = next((m for m in map(_DATE.match, pars[:400]) if m), None)
    if opening and opening.group(5):
        at = _opening(opening.group(0))[1]
        if at:
            times.append(at)
    if not times:
        return None
    to = lambda t: datetime.combine(day, t, KYIV).astimezone(timezone.utc)  # noqa: E731
    return to(min(times)), to(max(times))


def _fragment(lead: str, before: str = "", words: int = 8) -> str:
    """Текстовий фрагмент для адреси: перші слова абзацу дослівно, з розділовими знаками
    (інакше браузер не знайде місце). Якщо такий початок уже був вище — беремо довший."""
    w = lead.split()
    n = words
    while n < min(len(w), 16) and " ".join(w[:n]) in before:
        n += 1
    while n > 4 and len(quote(" ".join(w[:n]), safe="")) > 850:  # адреса в базі до 1000 знаків
        n -= 1
    return quote(" ".join(w[:n]), safe="").replace("-", "%2D")  # дефіс у фрагменті службовий


def speech_items(page_url: str, speeches: list[Speech]) -> list[RadaItem]:
    items = []
    before = ""
    for s in speeches:
        first = ""
        for sentence in re.split(r"(?<=[.!?…])\s", s.text):  # саме «Дякую.» заголовком не годиться
            first = f"{first} {sentence}".strip()
            if len(first) >= 60:
                break
        if len(first) > 150:
            first = first[:147].rsplit(" ", 1)[0] + "…"
        title = f"{s.speaker}: {first}"
        url = f"{page_url}#:~:text={_fragment(s.lead or s.text, before)}"
        before += " " + s.text
        body = f"{s.speaker}{', ' + s.role if s.role else ''}. {s.text}"
        items.append(RadaItem(url=url, title=title, text=body, published_at=s.at,
                              key=f"{page_url}?speech={s.n}"))
    return items


# ---------- збір ----------

async def collect_once(c, src, days_notify: int = 2) -> int:
    """Пройти всі стенограми поточної сесії; нові виступи зберегти.
    Сповіщаємо лише про виступи останніх days_notify днів, решту — в архів."""
    from mm.models import Mention

    r = await c.http.get(LIST_URL)
    r.raise_for_status()
    listing = parse_list(r.text)
    today = datetime.now(KYIV).date()
    saved = 0
    for url, day in sorted(listing, key=lambda x: x[1], reverse=True):
        recent = (today - day).days <= days_notify
        async with db.session() as s:
            has_any = await s.scalar(select(Mention.id).where(Mention.id == doc_id(f"{url}?speech=1")))
            has_span = await s.get(RadaDay, day.isoformat()) is not None
        if has_any and not recent and (has_span or (today - day).days > 14):
            continue  # стару стенограму вже зібрано; свіжі перечитуємо — Рада дописує їх протягом дня
        try:
            page = await c.http.get(url)
            page.raise_for_status()
        except Exception as e:  # noqa: BLE001
            log.warning("rada %s: %s", url, e)
            continue
        span = stenogram_span(page.text, day)
        if span:
            await note_span(day.isoformat(), *span)
        items = speech_items(url, parse_stenogram(page.text, day))
        if not items:
            continue
        async with db.session() as s:
            known = set(await s.scalars(select(Mention.id).where(Mention.id.in_([i.id for i in items]))))
        for it in items:
            if it.id in known:
                continue
            await c.save_and_match(src, it, it.text, notify=recent)
            saved += 1
        await asyncio.sleep(2)
    log.info("rada: %d stenograms listed, %d new speeches", len(listing), saved)
    return saved


async def run_rada(c, src) -> None:
    while True:
        try:
            await collect_once(c, src)
            try:
                await find_videos(c.http, get_settings().youtube_api_key)
            except Exception as e:  # noqa: BLE001
                log.warning("rada videos: %s", type(e).__name__)  # без тексту: у ньому може бути ключ
            async with db.session() as s:
                from mm.models import Source
                row = await s.get(Source, src.id)
                if row:
                    row.last_checked = row.last_ok = datetime.now(timezone.utc)
                    row.last_error, row.errors_in_row = None, 0
                    await s.commit()
        except Exception as e:  # noqa: BLE001
            log.exception("rada collect failed: %s", e)
        await asyncio.sleep(INTERVAL)


def main() -> None:
    import sys

    from mm.collector.runner import Collector
    from mm.collector.social import ensure_source
    from mm.search import backend

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    async def go() -> None:
        await db.init_db()
        await backend().ensure_indices()
        c = Collector()
        src = await ensure_source("rada", "Стенограми Верховної Ради", True)
        if len(sys.argv) > 1 and sys.argv[1] == "once":
            await collect_once(c, src)
        else:
            await run_rada(c, src)

    asyncio.run(go())


if __name__ == "__main__":
    main()
