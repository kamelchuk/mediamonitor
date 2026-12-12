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
from mm.models import Mention, RadaDay, Source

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


def pick_video(items: list[dict], day: str) -> str | None:
    """Відео засідання цього дня. Назви бувають різні: «Пленарне засідання … 09.12.2026»,
    «Ранкове пленарне засідання ВРУ 17.01.2017», «… 11.07.18», «Позачергове … /04.03.2020/ Част.2».
    Перевага: трансляція «НАЖИВО», далі відео без поділу на частини, далі ранкове."""
    y, mo, d = day.split("-")
    date_re = re.compile(rf"(?<!\d)0?{int(d)}\.0?{int(mo)}\.(?:{y}|{y[2:]})(?!\d)")
    found = []
    for it in items:
        low = it["title"].lower()
        if "засідан" not in low or "слухан" in low or not date_re.search(it["title"]):
            continue
        part = bool(re.search(r"част", low))
        found.append(((0 if "наживо" in low else 1, part, 0 if "ранков" in low else 1), it["id"]))
    found.sort(key=lambda x: x[0])
    return found[0][1] if found else None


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
    out = {}
    for m, _ in rada:
        u = video_url(days.get(day_key(m.published_at)), m.published_at)
        if u:
            out[m.id] = u
    return out


async def note_span(day: str, first: datetime, last: datetime) -> None:
    async with db.session() as s:
        row = await s.get(RadaDay, day)
        if row is None:
            s.add(RadaDay(day=day, first_at=first, last_at=last))
        else:
            row.first_at = min(row.first_at or first, first) if row.first_at else first
            row.last_at = max(row.last_at or last, last) if row.last_at else last
        await s.commit()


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
        items += [{"id": it["snippet"]["resourceId"]["videoId"], "title": it["snippet"]["title"]}
                  for it in page]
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


async def _assign(todo: list[RadaDay], items: list[dict], http, auth: dict) -> int:
    now = datetime.now(timezone.utc)
    picks = {d.day: pick_video(items, d.day) for d in todo}
    ids = sorted({v for v in picks.values() if v})
    durs = await _durations(http, auth, ids) if ids else {}
    found = 0
    async with db.session() as s:
        for d in todo:
            row = await s.get(RadaDay, d.day)
            row.video_checked = now
            vid = picks.get(d.day)
            # трансляція ще йде (тривалість P0D) — повернемося пізніше
            if vid and durs.get(vid):
                row.video_id, row.video_dur = vid, durs[vid]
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
    async with db.session() as s:
        todo = list(await s.scalars(select(RadaDay).where(RadaDay.video_id.is_(None))))
    if not todo:
        return {"days": 0, "found": 0, "videos": 0}
    auth = {"X-Goog-Api-Key": key}
    # плейлист «Пленарні засідання» цілком (~20 одиниць); свіжі дні знаходить find_videos з uploads
    items = await _uploads(http, auth, "", max_pages, PLENARY)
    found = await _assign(todo, items, http, auth)
    stats = {"days": len(todo), "found": found, "videos": len(items)}
    log.info("rada videos archive: %s", stats)
    return stats
