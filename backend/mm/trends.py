"""«Тема дня» і «Найпопулярніші теми».

Беремо заголовки за день і виділяємо власні назви: слова з великої літери не на
початку заголовка та абревіатури (НБУ, ЗСУ). Відмінки зводимо простим відрізанням
закінчень (Кличко / Кличка / Кличкові → «кличк»), а показуємо найчастішу форму.
Лічимо кількість матеріалів з терміном за день і зберігаємо в term_daily, тож
вітрина читає готові цифри. Сервіс: python -m mm.trends
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select

from mm import db
from mm.config import get_settings
from mm.filters import is_air_alert
from mm.models import Mention, TermDaily

log = logging.getLogger("mm.trends")

_WORD = re.compile(r"[A-Za-zА-ЯҐЄІЇа-яґєії][A-Za-zА-ЯҐЄІЇа-яґєії'’ʼ-]*")
_ENDINGS = sorted(["ами", "ями", "ові", "еві", "єві", "ого", "ому", "ими", "ій", "ий", "ої", "ою", "ею", "єю",
                   "ів", "їв", "ах", "ях", "ом", "ем", "єм", "ам", "ям", "і", "ї", "у", "ю", "а", "я", "е",
                   "є", "и", "о"], key=len, reverse=True)
# Надто загальні назви, що завжди вгорі і нічого не кажуть
STOP = {"україн", "укр", "росі", "рф", "рос", "сша", "київ", "києв", "telegram", "youtube", "facebook",
        "instagram", "tiktok", "фото", "відео", "онлайн", "новин", "головн", "сьогодн", "наживо", "live",
        "breaking", "термінов", "важлив", "оновлен", "увага", "дайджест", "добр", "ранок", "вечір",
        "день", "тиждень", "надіслат", "підписат", "підпис", "читайт", "дивіт", "украин", "ukraine", "facility", "threads", "abc", "змі", "сми", "киев", "россі", "росси", "russia", "грудн", "листопад", "січн", "лют", "україни", "x", "pdf", "ii", "iii"}
TOP_PER_DAY = 3000
MIN_PER_DAY = 3
# Тема — це те, про що пишуть різні видання. Без цього вгору виходили назва сайту
# в заголовках рубрик («…на Главред») чи оголошення про квартири з одного сайту.
MIN_SOURCES = 4
_SERVICE_URL = re.compile(
    r"https?://[^/]+(/.*)?/(category|categories|tags?|authors?|rubrics?|topics?|page|estate|realty|"
    r"nerukhomist|ads|ogoloshennya|job|jobs|vacanc\w*|catalog|poster|afisha)/", re.IGNORECASE)


@lru_cache(maxsize=200_000)
def term_key(word: str) -> str:
    w = word.lower().replace("’", "'").replace("ʼ", "'")
    if w.isascii():
        return w
    for e in _ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[: -len(e)]
    return w


@lru_cache(maxsize=100_000)
def looks_proper(word: str) -> bool:
    """Для першого слова заголовка: власна назва за словником або невідоме слово."""
    from mm.morph import morph
    parses = morph().parse(word.lower())
    if not any(p.is_known for p in parses):
        return True
    return any(g in str(p.tag) for p in parses[:3] for g in ("Surn", "Name", "Patr", "Geox", "Orgn", "Abbr"))


def candidates(title: str) -> list[str]:
    # дефіс/апостроф на краю — уламок («К-2» → «К-»), а не назва
    words = [w.rstrip("-'’ʼ") for w in _WORD.findall(title or "")]
    out = []
    for i, w in enumerate(words):
        if len(w) < 2:
            continue
        abbr = w.isupper() and 2 <= len(w) <= 6
        proper = (w[0].isupper() and not w.isupper() and len(w) >= 3
                  and (i > 0 or looks_proper(w)))
        if abbr or proper:
            out.append(w)
    return out


def count_titles(titles: list[str], source_ids: list[int] | None = None) -> tuple[Counter, dict[str, str]]:
    """Кількість заголовків з кожним терміном і найчастіша форма для показу.
    З source_ids лишаємо тільки терміни щонайменше з MIN_SOURCES різних джерел."""
    counts: Counter = Counter()
    sources: dict[str, set[int]] = defaultdict(set)
    forms: dict[str, Counter] = defaultdict(Counter)
    for i, t in enumerate(titles):
        seen = set()
        for w in candidates(t):
            k = term_key(w)
            if k in STOP or len(k) < 2:
                continue
            forms[k][w] += 1
            seen.add(k)
        counts.update(seen)
        if source_ids is not None:
            for k in seen:
                sources[k].add(source_ids[i])
    if source_ids is not None:
        counts = Counter({k: n for k, n in counts.items() if len(sources[k]) >= MIN_SOURCES})
    labels = {k: f.most_common(1)[0][0] for k, f in forms.items()}
    return counts, labels


def kind_of(label: str) -> str:
    if label.isupper():
        return "організація"
    from mm.morph import morph
    tags = {str(t) for p in morph().parse(label.lower())[:2] for t in [p.tag]}
    tag = " ".join(tags)
    if "Surn" in tag or "Name" in tag or "Patr" in tag:
        return "особа"
    if "Geox" in tag:
        return "місце"
    return "назва"


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


async def _titles(start: datetime, end: datetime) -> tuple[list[str], list[int]]:
    """Заголовки й джерела за період, без службових сторінок, оголошень і сигналів тривоги."""
    async with db.session() as s:
        rows = (await s.execute(select(Mention.title, Mention.source_id, Mention.url).where(
            Mention.published_at >= start, Mention.published_at < end))).all()
    kept = [(t, sid) for t, sid, url in rows
            if not _SERVICE_URL.search(url or "") and not is_air_alert("", t or "")]
    return [t for t, _ in kept], [sid for _, sid in kept]


async def store(day: str, start: datetime, end: datetime) -> int:
    titles, source_ids = await _titles(start, end)
    counts, labels = await asyncio.to_thread(count_titles, titles, source_ids)
    rows = [TermDaily(day=day, key=k[:80], label=labels[k][:120], n=n)
            for k, n in counts.most_common(TOP_PER_DAY) if n >= MIN_PER_DAY]
    async with db.session() as s:
        await s.execute(delete(TermDaily).where(TermDaily.day == day))
        s.add_all(rows)
        await s.commit()
    return len(titles)


def day_bounds(d: date) -> tuple[datetime, datetime]:
    start = datetime.combine(d, time(0), _tz())
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


async def refresh(full_days: int = 31) -> None:
    now = datetime.now(timezone.utc)
    today = now.astimezone(_tz()).date()
    async with db.session() as s:
        have = set(await s.scalars(select(TermDaily.day).distinct()))
    for i in range(1, full_days + 1):
        d = today - timedelta(days=i)
        if d.isoformat() not in have or i <= 1:  # вчора перераховуємо (дозбір, запізнілі матеріали)
            await store(d.isoformat(), *day_bounds(d))
    await store(today.isoformat(), *day_bounds(today))
    await store("24h", now - timedelta(hours=24), now)
    async with db.session() as s:  # старше 40 днів не потрібне
        old = (today - timedelta(days=40)).isoformat()
        await s.execute(delete(TermDaily).where(TermDaily.day < old, TermDaily.day != "24h"))
        await s.commit()


# ---------- читання для вітрини ----------

async def _day_counts(days: list[str], keys: list[str]) -> dict[str, dict[str, int]]:
    async with db.session() as s:
        rows = await s.execute(select(TermDaily.key, TermDaily.day, TermDaily.n).where(
            TermDaily.day.in_(days), TermDaily.key.in_(keys)))
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for k, d, n in rows:
        out[k][d] = n
    return out


async def trending(limit: int = 8, min_today: int = 15) -> list[dict]:
    """Що зростає: ковзна доба проти середнього за 7 попередніх повних днів.
    «Звичайний» рівень перераховуємо на нинішній обсяг збору: каталог росте, і без
    цього будь-яке слово виглядало б як сплеск."""
    today = datetime.now(timezone.utc).astimezone(_tz()).date()
    week = [(today - timedelta(days=i)).isoformat() for i in range(7, 0, -1)]
    async with db.session() as s:
        cur = (await s.execute(select(TermDaily.key, TermDaily.label, TermDaily.n).where(
            TermDaily.day == "24h", TermDaily.n >= min_today))).all()
        volume = dict((await s.execute(select(TermDaily.day, func.sum(TermDaily.n)).where(
            TermDaily.day.in_([*week, "24h"])).group_by(TermDaily.day))).all())
    if not cur:
        return []
    hist = await _day_counts(week, [k for k, _, _ in cur])
    week_volume = sum(int(volume.get(d) or 0) for d in week)
    scale = int(volume.get("24h") or 0) / week_volume if week_volume else 1 / 7
    scored = []
    for k, label, n in cur:
        base = sum(hist.get(k, {}).values()) * scale
        score = (n + 5) / (base + 5)
        if score < 1.5:
            continue
        scored.append({"key": k, "label": label, "n": n, "base": round(base, 1),
                       "growth": round(n / base, 1) if base >= 1 else None, "new": base < 1,
                       "score": score, "spark": [hist.get(k, {}).get(d, 0) for d in week] + [n]})
    scored.sort(key=lambda x: -x["score"])
    top = scored[:limit]
    for t in top:
        t["kind"] = kind_of(t["label"])
        del t["score"]
    return top


async def popular(days: int, limit: int = 10) -> list[dict]:
    """Найпопулярніші теми за 1, 7 або 30 днів (за кількістю матеріалів)."""
    today = datetime.now(timezone.utc).astimezone(_tz()).date()
    if days <= 1:
        keys_days = ["24h"]
    else:
        keys_days = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, 0, -1)] + ["24h"]
    async with db.session() as s:
        rows = (await s.execute(
            select(TermDaily.key, func.max(TermDaily.label), func.sum(TermDaily.n).label("n"))
            .where(TermDaily.day.in_(keys_days)).group_by(TermDaily.key)
            .order_by(func.sum(TermDaily.n).desc()).limit(limit))).all()
    return [{"key": k, "label": label, "n": int(n), "kind": kind_of(label)} for k, label, n in rows]


async def run() -> None:
    await db.init_db()
    while True:
        try:
            await refresh()
            log.info("trends refreshed")
        except Exception:  # noqa: BLE001
            log.exception("trends refresh failed")
        await asyncio.sleep(20 * 60)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run())


if __name__ == "__main__":
    main()
