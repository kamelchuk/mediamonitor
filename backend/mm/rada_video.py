"""Посилання з виступу в стенограмі на потрібну хвилину відео засідання (канал «Рада»).

Відео прямої трансляції на YouTube починається з відкриття засідання, тож
t = час виступу − перша позначка часу стенограми (мінус 20 с запасу).
Якщо довжина відео не збігається з проміжком стенограми (більше ніж на 3 хв),
хвилину не ставимо: таке відео обрізано інакше.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from mm import db
from mm.models import Mention, RadaDay, RadaSitting, RadaVideo, Source

log = logging.getLogger("mm.rada")

CHANNEL = "UC5V8mErVFOpcQXEb3y9IMZw"
UPLOADS = "UU" + CHANNEL[2:]
PLENARY = "PL_7kofV6sT8NRjSqT25vA1xVoKNcvCPD9"  # плейлист «Пленарні засідання» (з 2017 року; uploads віддає лише 20 000 останніх)
API = "https://www.googleapis.com/youtube/v3"
KYIV = ZoneInfo("Europe/Kyiv")
LEAD = 20
TOLERANCE = 180
MAX_PAGES = 8  # 400 відео — приблизно два тижні каналу
_DUR = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")


def parse_duration(iso: str) -> int | None:
    m = _DUR.match(iso or "")
    if not m:
        return None
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


_LATIN = str.maketrans("aceiopxyACEIOPXHKMBT", "асеіорхуАСЕІОРХНКМВТ")  # латинські літери в кириличних назвах
_PART = re.compile(r"(?:част\w*|ч)\.?\s*(\d+)")
_ANY_DATE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{2,4}")


def _title(t: str) -> str:
    return t.translate(_LATIN).lower()


def _is_sitting(low: str) -> bool:
    return ("засідан" in low or "сесі" in low or "година запитань" in low or "урочист" in low) and "слухан" not in low


def pick_videos(items: list[dict], day: str) -> list[str]:
    """Усі відео засідань цього дня, найкраще першим. Назви бувають різні: «Пленарне засідання … 09.12.2026»,
    «Ранкове пленарне заcідання ВРУ 17.01.2017» (латинська c), «… 11.07.18», «Позачергова сесія … ч.1»;
    без дати в назві — за датою публікації. Перевага: «НАЖИВО», далі ціле (не частина), далі ранкове."""
    y, mo, d = day.split("-")
    date_re = re.compile(rf"(?<!\d)0?{int(d)}\.0?{int(mo)}\.(?:{y}|{y[2:]})(?!\d)")
    found = []
    for it in items:
        low = _title(it["title"])
        if not _is_sitting(low):
            continue
        if _ANY_DATE.search(low):
            if not date_re.search(low):
                continue
        elif (it.get("published") or "")[:10] != day:
            continue
        found.append(((0 if "наживо" in low else 1, bool(_PART.search(low)), "година запитань" in low,
                       0 if "ранков" in low else 1, low), it["id"]))
    found.sort(key=lambda x: x[0])
    return list(dict.fromkeys(v for _, v in found))


def pick_video(items: list[dict], day: str) -> str | None:
    v = pick_videos(items, day)
    return v[0] if v else None


def _slot(low: str) -> int | None:
    return 0 if "ранков" in low else 1 if "вечірн" in low else None


def _part(low: str) -> int:
    m = _PART.search(low)
    return int(m.group(1)) if m else 0


def _utc(x: datetime) -> datetime:
    return x if x.tzinfo else x.replace(tzinfo=timezone.utc)


def locate(at: datetime, sittings: list[tuple[datetime, datetime]], videos: list[tuple[str, str, int | None]]) -> str | None:
    """Кілька відео за день: знайти засідання, до якого належить момент, його відео (ранкове/вечірнє),
    а всередині — частину за сумою тривалостей. None, якщо тривалості не сходяться з проміжком стенограми."""
    at = _utc(at)
    sits = sorted((_utc(a), _utc(b)) for a, b in sittings)
    k = next((i for i, (a, b) in enumerate(sits) if a - timedelta(minutes=2) <= at <= b + timedelta(minutes=2)), None)
    vids = [(vid, _title(t), dur) for vid, t, dur in videos if dur and "наживо" not in _title(t)
            and "година запитань" not in _title(t)]
    if k is None or not vids:
        return None
    slotted = {_slot(t) for _, t, _ in vids}
    if len(sits) > 1 and slotted >= {0, 1}:
        group = [v for v in vids if _slot(v[1]) == min(k, 1)]
    elif len(sits) == 1:
        group = vids
    else:
        return None
    group.sort(key=lambda v: _part(v[1]))
    if len(group) > 1 and len({_part(t) for _, t, _ in group}) != len(group):
        return None  # кілька цілих відео одного засідання: невідомо, яке з них
    first, last = sits[k]
    total = sum(d for _, _, d in group)
    if abs(total - (last - first).total_seconds()) > TOLERANCE * len(group):
        return None
    off = int((at - first).total_seconds())
    cum = 0
    for vid, _, dur in group:
        if off < cum + dur or vid == group[-1][0]:
            t = min(max(0, off - cum - LEAD), max(0, dur - 5))
            return f"https://youtu.be/{vid}?t={t}"
        cum += dur
    return None


def video_url(day: RadaDay | None, at: datetime) -> str | None:
    if not day or not day.video_id or not day.first_at:
        return None
    first = day.first_at if day.first_at.tzinfo else day.first_at.replace(tzinfo=timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if day.video_dur and day.last_at:
        last = day.last_at if day.last_at.tzinfo else day.last_at.replace(tzinfo=timezone.utc)
        if abs(day.video_dur - (last - first).total_seconds()) > TOLERANCE:
            return f"https://youtu.be/{day.video_id}"
    t = max(0, int((at - first).total_seconds()) - LEAD)
    if day.video_dur:
        t = min(t, max(0, day.video_dur - 5))
    return f"https://youtu.be/{day.video_id}?t={t}"


def day_key(at: datetime) -> str:
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(KYIV).date().isoformat()


async def video_links(pairs: list[tuple[Mention, Source]]) -> dict[str, str]:
    """Посилання на відео для виступів зі стенограм серед переданих матеріалів."""
    rada = [(m, s) for m, s in pairs if s.kind == "rada"]
    if not rada:
        return {}
    keys = {day_key(m.published_at) for m, _ in rada}
    async with db.session() as s:
        days = {d.day: d for d in await s.scalars(select(RadaDay).where(RadaDay.day.in_(keys)))}
        sits: dict[str, list] = {}
        for x in await s.scalars(select(RadaSitting).where(RadaSitting.day.in_(keys))):
            sits.setdefault(x.day, []).append((x.first_at, x.last_at))
        vids: dict[str, list] = {}
        for v in await s.scalars(select(RadaVideo).where(RadaVideo.day.in_(keys))):
            vids.setdefault(v.day, []).append((v.video_id, v.title, v.dur))
    out = {}
    for m, _ in rada:
        k = day_key(m.published_at)
        u = video_url(days.get(k), m.published_at)
        if u and "?t=" not in u and len(vids.get(k, [])) > 1:
            u = locate(m.published_at, sits.get(k, []), vids[k]) or u
        if u:
            out[m.id] = u
    return out


async def note_span(day: str, first: datetime, last: datetime, url: str | None = None) -> None:
    async with db.session() as s:
        if url:
            sit = await s.get(RadaSitting, url)
            if sit is None:
                s.add(RadaSitting(url=url, day=day, first_at=first, last_at=last))
            else:
                sit.first_at, sit.last_at = first, last
        row = await s.get(RadaDay, day)
        if row is None:
            s.add(RadaDay(day=day, first_at=first, last_at=last))
        else:
            row.first_at = min(row.first_at or first, first) if row.first_at else first
            row.last_at = max(row.last_at or last, last) if row.last_at else last
        await s.commit()


def _kyiv_day(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KYIV).date().isoformat()
    except ValueError:
        return ""


async def _uploads(http, auth: dict, oldest: str, max_pages: int, playlist: str = UPLOADS) -> list[dict]:
    """Відео каналу від найновіших, доки не дійдемо до дня oldest (1 одиниця квоти на сторінку з 50)."""
    items: list[dict] = []
    page_token = None
    for _ in range(max_pages):
        params = {"part": "snippet", "playlistId": playlist, "maxResults": 50}
        if page_token:
            params["pageToken"] = page_token
        r = await http.get(f"{API}/playlistItems", params=params, headers=auth)
        r.raise_for_status()
        data = r.json()
        page = data.get("items", [])
        items += [{"id": it["snippet"]["resourceId"]["videoId"], "title": it["snippet"]["title"],
                   "published": _kyiv_day(it["snippet"].get("publishedAt", ""))} for it in page]
        page_token = data.get("nextPageToken")
        last_day = page[-1]["snippet"].get("publishedAt", "")[:10] if page else ""
        if not page_token or (playlist == UPLOADS and last_day and last_day < oldest):
            break
    return items


async def _durations(http, auth: dict, ids: list[str]) -> dict[str, int | None]:
    durs: dict[str, int | None] = {}
    for i in range(0, len(ids), 50):  # videos.list бере до 50 id за раз, 1 одиниця квоти
        r = await http.get(f"{API}/videos", params={"part": "contentDetails", "id": ",".join(ids[i:i + 50])},
                           headers=auth)
        r.raise_for_status()
        durs |= {it["id"]: parse_duration(it["contentDetails"].get("duration", "")) for it in r.json().get("items", [])}
    return durs


async def _assign(todo: list[RadaDay], items: list[dict], http, auth: dict, keep_main: bool = False) -> int:
    now = datetime.now(timezone.utc)
    titles = {it["id"]: it["title"] for it in items}
    picks = {d.day: pick_videos(items, d.day) for d in todo}
    ids = sorted({v for vs in picks.values() for v in vs})
    durs = await _durations(http, auth, ids) if ids else {}
    found = 0
    async with db.session() as s:
        for d in todo:
            row = await s.get(RadaDay, d.day)
            row.video_checked = now
            vids = [v for v in picks.get(d.day, []) if durs.get(v)]
            # трансляція ще йде (тривалість P0D) — повернемося пізніше
            if not vids:
                continue
            if not (keep_main and row.video_id):  # знайдену раніше трансляцію «НАЖИВО» не підміняємо
                row.video_id, row.video_dur = vids[0], durs[vids[0]]
            for v in vids:
                old = await s.get(RadaVideo, v)
                if old is None:
                    s.add(RadaVideo(video_id=v, day=d.day, title=titles[v][:300], dur=durs[v]))
                else:
                    old.day, old.title, old.dur = d.day, titles[v][:300], durs[v]
            found += 1
        await s.commit()
    return found


async def find_videos(http, key: str, max_age_days: int = 14) -> int:
    """Знайти відео засідань для днів без відео. ~2 одиниці квоти YouTube на виклик."""
    if not key:
        return 0
    now = datetime.now(timezone.utc)
    since = (now.astimezone(KYIV).date() - timedelta(days=max_age_days)).isoformat()
    async with db.session() as s:
        todo = list(await s.scalars(select(RadaDay).where(RadaDay.day >= since, RadaDay.video_id.is_(None))))
    todo = [d for d in todo if not d.video_checked or now - (d.video_checked if d.video_checked.tzinfo
                                                             else d.video_checked.replace(tzinfo=timezone.utc)) > timedelta(minutes=50)]
    if not todo:
        return 0
    # ключ у заголовку, не в адресі: httpx пише адреси запитів у журнал сервісу
    auth = {"X-Goog-Api-Key": key}
    # канал викладає ~20 відео на день: одна сторінка (50) — це 2–3 дні
    items = await _uploads(http, auth, min(d.day for d in todo), MAX_PAGES)
    found = await _assign(todo, items, http, auth)
    log.info("rada videos: %d days checked, %d found", len(todo), found)
    return found


async def find_videos_archive(http, key: str, max_pages: int = 1500) -> dict[str, int]:
    """Разовий прохід плейлистом засідань для старих днів: 1 одиниця квоти на 50 відео, плюс 1 на 50 знайдених."""
    if not key:
        return {"days": 0, "found": 0, "videos": 0}
    async with db.session() as s:  # усі дні: зберегти й другі відео дня (вечірнє засідання, частини)
        todo = list(await s.scalars(select(RadaDay)))
    if not todo:
        return {"days": 0, "found": 0, "videos": 0}
    auth = {"X-Goog-Api-Key": key}
    # плейлист «Пленарні засідання» цілком (~20 одиниць); свіжі дні знаходить find_videos з uploads
    items = await _uploads(http, auth, "", max_pages, PLENARY)
    found = await _assign(todo, items, http, auth, keep_main=True)
    stats = {"days": len(todo), "found": found, "videos": len(items)}
    log.info("rada videos archive: %s", stats)
    return stats
