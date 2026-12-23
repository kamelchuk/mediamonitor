"""HTTP API для сайту й кабінету. Запуск: uvicorn mm.api.main:app"""
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import func, select

from mm.plans import VIRTUAL_KINDS  # noqa: E402
from mm import db, services
from mm.api.admin import router as admin_router
from mm.config import get_settings
from mm.models import Mention, Source  # noqa: F401
from mm.morph import suggest_variants
from mm.plans import PLANS
from mm.query import build_forms, parse
from mm.search import backend


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    await backend().ensure_indices()
    yield
    await backend().close()


_docs = get_settings().api_docs  # у проді опис API вимкнено (MM_API_DOCS=true — увімкнути)
app = FastAPI(title="MediaMonitor API", version="0.1.0", lifespan=lifespan,
              docs_url="/docs" if _docs else None, redoc_url="/redoc" if _docs else None,
              openapi_url="/openapi.json" if _docs else None)
app.add_middleware(CORSMiddleware, allow_origins=["https://mediamonitor.org.ua",
                                                  "http://localhost:3000"],
                   allow_methods=["GET"], allow_headers=["*"])
app.include_router(admin_router)


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/plans")
async def plans() -> list[dict]:
    return [p.__dict__ for p in PLANS.values()]


@app.get("/stats")
async def stats() -> dict:
    """Скільки моніторимо — для лічильників на сайті."""
    async with db.session() as s:
        rows = await s.execute(select(Source.kind, func.count()).where(Source.active.is_(True))
                               .group_by(Source.kind))
        mentions = await s.scalar(select(func.count()).select_from(Mention))
    counts = await services.source_counts()
    return {"media": counts["media"], "telegram": counts["telegram"],
            "sources": {k: n for k, n in rows}, "mentions": mentions}


class FormsOut(BaseModel):
    forms: dict[str, list[str]]
    variants: list[str]


@app.get("/forms", response_model=FormsOut)
async def forms(q: str = Query(..., max_length=300)) -> FormsOut:
    """Які словоформи шукатимемо — для майстра теми на сайті."""
    tq = parse(q)
    variants = [v for a in tq.alts if not a.exact for v in suggest_variants(" ".join(a.words))]
    return FormsOut(forms=build_forms(tq), variants=variants)


class MentionOut(BaseModel):
    url: str
    title: str
    source: str
    kind: str
    published_at: str


class SearchOut(BaseModel):
    total: int
    days: int
    items: list[MentionOut]


@app.get("/search", response_model=SearchOut)
async def search(q: str = Query(..., max_length=300), days: int = Query(7, ge=1, le=365),
                 limit: int = Query(10, ge=1, le=20)) -> SearchOut:
    """Публічний демо-пошук для сайту: за 1–365 днів, до 20 найсвіжіших результатів."""
    total, found = await services.search_mentions_total(q, set(services.SEARCH_KINDS),
                                                        days=days, size=limit)
    return SearchOut(total=total, days=days, items=[
        MentionOut(url=m.url, title=m.title, source=src.name, kind=src.media_kind,
                   published_at=m.published_at.isoformat()) for m, src in found])


class SourceOut(BaseModel):
    id: int
    kind: str
    name: str
    url: str
    region: str | None = None


def public_url(src: Source) -> str:
    """Посилання на джерело для людей (не на технічну стрічку)."""
    if src.kind == "telegram":
        return f"https://t.me/{src.url.lstrip('@')}"
    if src.kind == "youtube":
        return src.url if src.url.startswith("http") else f"https://www.youtube.com/channel/{src.url}"
    if src.url.startswith("http"):
        u = urlsplit(src.url)
        return f"{u.scheme}://{u.netloc}/"
    return src.url


@app.get("/sources", response_model=list[SourceOut])
async def sources() -> list[SourceOut]:
    """Публічний каталог джерел моніторингу для сайту."""
    async with db.session() as s:
        rows = await s.scalars(select(Source).where(
            Source.active.is_(True), Source.kind.not_in(VIRTUAL_KINDS)).order_by(Source.name))
        out, seen = [], set()
        for src in rows:
            url = public_url(src)
            key = (src.media_kind, url)
            if key in seen:  # у сайту може бути кілька стрічок
                continue
            seen.add(key)
            out.append(SourceOut(id=src.id, kind=src.media_kind, name=src.name, url=url, region=src.region))
        return out


# ---------- вітрина головної сторінки ----------

_showcase_cache: tuple[float, dict] | None = None


@app.get("/showcase")
async def showcase() -> dict:
    """Жива статистика для головної: джерела, обсяги, динаміка, топ джерел, свіжі матеріали.
    Кешується на 60 с, бо сторінку відкривають усі відвідувачі."""
    import time
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    from mm.config import get_settings
    global _showcase_cache
    if _showcase_cache and time.monotonic() - _showcase_cache[0] < 60:
        return _showcase_cache[1]
    now = datetime.now(timezone.utc)
    day, month = now - timedelta(hours=24), now - timedelta(days=30)
    tz = ZoneInfo(get_settings().timezone)
    counts = await services.source_counts()
    async with db.session() as s:
        kinds = dict((await s.execute(select(Source.kind, func.count()).where(
            Source.active.is_(True)).group_by(Source.kind))).all())
        regions = await s.scalar(select(func.count(func.distinct(Source.region))).where(
            Source.active.is_(True), Source.region.is_not(None), Source.region != "національне")) or 0
        total = await s.scalar(select(func.count()).select_from(Mention)) or 0
        n_day = await s.scalar(select(func.count()).select_from(Mention).where(
            Mention.published_at >= day, Mention.published_at <= now)) or 0
        n_month = await s.scalar(select(func.count()).select_from(Mention).where(
            Mention.published_at >= month, Mention.published_at <= now)) or 0
        # по типах за добу
        kind_col = Source.kind
        by_kind_raw = (await s.execute(select(kind_col, func.count()).join(Mention).where(
            Mention.published_at >= day, Mention.published_at <= now).group_by(kind_col))).all()
        by_kind: dict[str, int] = {}
        for k, n in by_kind_raw:
            mk = "media" if k in ("rss", "sitemap") else k
            by_kind[mk] = by_kind.get(mk, 0) + n
        # динаміка за 30 днів (за київським часом)
        times = await s.scalars(select(Mention.published_at).where(
            Mention.published_at >= month, Mention.published_at <= now))
        daily: dict[str, int] = {}
        for t in times:
            t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
            key = t.astimezone(tz).strftime("%Y-%m-%d")
            daily[key] = daily.get(key, 0) + 1
        today = now.astimezone(tz).date()
        days = [(today - timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
        top = (await s.execute(select(Source.name, Source.kind, func.count().label("n")).join(Mention)
                               .where(Mention.published_at >= day, Mention.published_at <= now)
                               .group_by(Source.id, Source.name, Source.kind)
                               .order_by(func.count().desc()).limit(8))).all()
        latest = (await s.execute(select(Mention, Source).join(Source).where(
            Mention.published_at <= now).order_by(Mention.published_at.desc()).limit(8))).all()
        last = await s.scalar(select(func.max(Mention.collected_at)))
    data = {
        "sources": {"media": counts.get("media", 0), "telegram": counts.get("telegram", 0),
                    "youtube": counts.get("youtube", 0)},
        "networks": [n for n, k in (("Bluesky", "bluesky"), ("Threads", "threads")) if kinds.get(k)],
        "regions": regions,
        "mentions": {"total": total, "day": n_day, "month": n_month},
        "by_kind_day": by_kind,
        "daily": [{"date": d, "n": daily.get(d, 0)} for d in days],
        "top_sources": [{"name": n, "kind": "media" if k in ("rss", "sitemap") else k, "n": c}
                        for n, k, c in top],
        "latest": [{"title": m.title[:160], "url": m.url, "source": src.name, "kind": src.media_kind,
                    "published_at": m.published_at.isoformat()} for m, src in latest],
        "last_collected_at": last.isoformat() if last else None,
    }
    _showcase_cache = (time.monotonic(), data)
    return data


# ---------- тема дня і популярні теми ----------

_trends_cache: tuple[float, dict] | None = None


@app.get("/trends")
async def trends_api() -> dict:
    """«Тема дня» (що зростає за добу) і «Найпопулярніші теми» за 1/7/30 днів. Кеш 5 хв."""
    import time

    from mm import trends
    global _trends_cache
    if _trends_cache and time.monotonic() - _trends_cache[0] < 300:
        return _trends_cache[1]
    top = await trends.trending(8)
    hero = None
    if top:
        hero = dict(top[0])
        found = await services.search_mentions(hero["label"], set(services.SEARCH_KINDS), days=1, size=3)
        hero["headlines"] = [{"title": m.title[:160], "url": m.url, "source": src.name,
                              "kind": src.media_kind, "published_at": m.published_at.isoformat()}
                             for m, src in found]
    data = {"trending": top, "hero": hero,
            "popular": {str(d): await trends.popular(d, 10) for d in (1, 7, 30)}}
    _trends_cache = (time.monotonic(), data)
    return data


# ---------- повна стрічка з фільтрами ----------

KIND_DB = {"media": ("rss", "sitemap"), "telegram": ("telegram",), "youtube": ("youtube",),
           "bluesky": ("bluesky",), "threads": ("threads",), "rada": ("rada",)}


def _title_key(title: str) -> str:
    from mm.text import tokenize
    return " ".join(tokenize(title)[:10])


@app.get("/feed")
async def feed(q: str = Query("", max_length=300), hours: int = Query(24, ge=1, le=168),
               kinds: str = Query(""), region: str = Query("", max_length=64),
               source_id: int | None = None, collapse: bool = True, quotes: bool = False,
               before: str | None = None, since: str | None = None,
               limit: int = Query(20, ge=1, le=50)) -> dict:
    """Стрічка «Щойно знайдено»: фільтри за словами, періодом, типом, областю, джерелом;
    передруки (однакові заголовки) згортаються; since — лише лічильник нових для автооновлення."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import or_

    from mm.search import LocalBackend
    from mm.snippet import make_snippet
    from mm.text import tokenize
    from mm.query import match_tokens

    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=hours)
    wanted = [k for k in kinds.split(",") if k in KIND_DB] or list(KIND_DB)
    tq = parse(q) if q.strip() else None
    forms = build_forms(tq) if tq and tq.alts else None
    b = backend()
    ids: list[str] | None = None
    if forms is not None and not isinstance(b, LocalBackend):
        _, ids = await b.search(tq, forms, set(KIND_DB), since=start, size=2000)

    def base(stmt, with_kinds: bool = True):
        stmt = stmt.where(Mention.published_at >= start, Mention.published_at <= now)
        if with_kinds:
            stmt = stmt.where(Source.kind.in_([k for w in wanted for k in KIND_DB[w]]))
        if region == "*":
            stmt = stmt.where(Source.region.is_not(None), Source.region != "національне")
        elif region:
            stmt = stmt.where(Source.region == region)
        if source_id:
            stmt = stmt.where(Source.id == source_id)
        if quotes:
            stmt = stmt.where(or_(*[c.contains(m) for c in (Mention.title, Mention.snippet)
                                    for m in ("«", "\"", "“")]))
        if ids is not None:
            stmt = stmt.where(Mention.id.in_(ids or ["-"]))
        return stmt

    def local_ok(m: Mention) -> bool:
        if forms is None or ids is not None:
            return True
        return bool(match_tokens(tq, tokenize(f"{m.title}\n{m.snippet or ''}"), forms))

    async with db.session() as s:
        # лічильники за типами (без фільтра типу), для бокової панелі
        facets: dict[str, int] = {k: 0 for k in KIND_DB}
        if forms is None or ids is not None:
            for k, n in (await s.execute(base(select(Source.kind, func.count()).select_from(Mention)
                                                  .join(Source), with_kinds=False)
                                             .group_by(Source.kind))).all():
                facets["media" if k in ("rss", "sitemap") else k] += n
        stmt = base(select(Mention, Source).join(Source)).order_by(Mention.published_at.desc())
        new_count = 0
        if since:
            try:
                t = datetime.fromisoformat(since)
                new_count = await s.scalar(base(select(func.count()).select_from(Mention).join(Source))
                                           .where(Mention.published_at > t)) or 0
            except ValueError:
                pass
        if before:
            try:
                stmt = stmt.where(Mention.published_at < datetime.fromisoformat(before))
            except ValueError:
                pass
        rows = (await s.execute(stmt.limit(limit * 5 if collapse else limit * 2))).all()
        if forms is not None and ids is None:  # без OpenSearch — фільтруємо тут
            rows = [r for r in rows if local_ok(r[0])]
            for m, src in rows:
                facets[src.media_kind] += 1
        total = sum(facets[k] for k in wanted)
    items: list[dict] = []
    groups: dict[str, dict] = {}
    for m, src in rows:
        key = _title_key(m.title) if collapse else m.id
        if key in groups:
            groups[key]["dups"] += 1
            continue
        if len(items) >= limit:
            continue
        snippet_src = f"{m.title}. {m.snippet or ''}"
        item = {"id": m.id, "url": m.url, "title": m.title[:200],
                "snippet": make_snippet(snippet_src, tq, forms) if forms else
                make_snippet(m.snippet or "", parse(""), {}, width=200),
                "source": src.name, "source_id": src.id, "kind": src.media_kind,
                "region": src.region, "official": (src.quality or "") == "official",
                "published_at": m.published_at.isoformat(), "dups": 0}
        groups[key] = item
        items.append(item)
    from mm.models import SpeechSpeaker
    from mm.rada_video import video_links
    async with db.session() as s2:
        spk = dict((await s2.execute(select(SpeechSpeaker.mention_id, SpeechSpeaker.official_id).where(
            SpeechSpeaker.mention_id.in_([i["id"] for i in items])))).all()) if items else {}
    for it in items:
        it["official_id"] = spk.get(it["id"])
    vids = await video_links([(m, src) for m, src in rows if m.id in {i["id"] for i in items}])
    for it in items:
        it["video"] = vids.get(it["id"])
    return {"total": total, "facets": facets, "items": items, "new": new_count,
            "next_before": items[-1]["published_at"] if len(items) >= limit else None}


@app.get("/regions")
async def regions() -> list[str]:
    async with db.session() as s:
        rows = await s.scalars(select(Source.region).where(
            Source.active.is_(True), Source.region.is_not(None)).distinct().order_by(Source.region))
        return [r for r in rows if r and r != "національне"]



# ---------- довідник посадовців і досьє ----------

@app.get("/officials")
async def officials_list(q: str = Query("", max_length=100), current: bool = True, limit: int = Query(50, ge=1, le=500)) -> list[dict]:
    """Пошук посадовців за прізвищем; current — лише чинні (нардепи IX без date_end, уряд, Президент)."""
    from mm.models import Official, OfficialPost
    async with db.session() as s:
        offs = list(await s.scalars(select(Official).order_by(Official.full_name)))
        if q.strip():  # кирилицю порівнюємо в Python: lower() у SQLite лише для латиниці
            needle = q.strip().lower().replace("’", "'")
            offs = [o for o in offs if needle in o.full_name.lower().replace("’", "'")]
        posts: dict[int, list] = {}
        if offs:
            for p in await s.scalars(select(OfficialPost).where(OfficialPost.official_id.in_([o.id for o in offs]))):
                posts.setdefault(p.official_id, []).append(p)
    out = []
    for o in offs:
        ps = posts.get(o.id, [])
        now = [p for p in ps if p.date_end is None and p.kind in ("mp", "speaker", "cabinet", "president", "op")
               and (p.kind != "mp" or p.convocation == 9)]
        if current and not now:
            continue
        faction = next((p.title for p in ps if p.kind == "faction"), None)
        out.append({"id": o.id, "full_name": o.full_name, "photo": o.photo,
                    "role": (now[0].title if now else (ps[0].title if ps else "")), "faction": faction})
        if len(out) >= limit:
            break
    return out


@app.get("/officials/{oid}")
async def official_card(oid: int) -> dict:
    from fastapi import HTTPException

    from mm.models import Assistant, Official, OfficialPost, OfficialSocial, SpeechSpeaker
    async with db.session() as s:
        o = await s.get(Official, oid)
        if o is None:
            raise HTTPException(404, "not found")
        posts = list(await s.scalars(select(OfficialPost).where(OfficialPost.official_id == oid)))
        aliases = [p.title for p in posts if p.kind == "alias"]
        posts = [p for p in posts if p.kind != "alias"]
        socials = list(await s.scalars(select(OfficialSocial).where(OfficialSocial.official_id == oid)
                                       .order_by(OfficialSocial.platform)))
        assistants = list(await s.scalars(select(Assistant).where(Assistant.official_id == oid)
                                          .order_by(Assistant.kind, Assistant.full_name)))
        n_speeches = await s.scalar(select(func.count()).select_from(SpeechSpeaker)
                                    .where(SpeechSpeaker.official_id == oid)) or 0
        first_sp = await s.scalar(select(func.min(SpeechSpeaker.at)).where(SpeechSpeaker.official_id == oid))
        rows = (await s.execute(select(Mention, Source).join(Source).join(
            SpeechSpeaker, SpeechSpeaker.mention_id == Mention.id).where(SpeechSpeaker.official_id == oid)
            .order_by(Mention.published_at.desc()).limit(10))).all()
    from mm.rada_video import video_links
    vids = await video_links(rows)
    speeches = [{"id": m.id, "title": m.title, "url": m.url, "published_at": m.published_at.isoformat(),
                 "video": vids.get(m.id)} for m, _ in rows]
    # згадки в медіа: ім'я і прізвище поруч, у будь-якому порядку й відмінку
    q = f"{o.first_name} {o.last_name}" if o.first_name else o.full_name
    total, found = await services.search_mentions_total(q, set(services.SEARCH_KINDS), days=30, size=10)
    mentions = [{"title": m.title, "url": m.url, "source": src.name, "kind": src.media_kind,
                 "published_at": m.published_at.isoformat()} for m, src in found]
    kind_order = {"president": 0, "speaker": 1, "cabinet": 2, "op": 3, "mp": 4, "faction": 5, "committee": 6, "rada": 7}
    posts.sort(key=lambda p: (p.date_end is not None, kind_order.get(p.kind, 9), -(p.convocation or 0)))
    by_kind: dict[str, int] = {}
    for a in assistants:
        by_kind[a.kind] = by_kind.get(a.kind, 0) + 1
    return {
        "id": o.id, "full_name": o.full_name, "photo": o.photo, "anketa_url": o.anketa_url, "birthday": o.birthday,
        "aliases": aliases,
        "posts": [{"kind": p.kind, "title": p.title, "date_begin": p.date_begin, "date_end": p.date_end,
                   "convocation": p.convocation, "district": p.district, "party": p.party} for p in posts],
        "socials": [{"platform": x.platform, "url": x.url, "confidence": x.confidence, "sources": x.sources}
                    for x in sorted(socials, key=lambda x: (x.confidence != "висока", x.platform))],
        "assistants": {"total": len(assistants), "by_kind": by_kind,
                       "items": [{"full_name": a.full_name, "kind": a.kind} for a in assistants],
                       "source": "https://data.rada.gov.ua/open/data/mps-skl9"},
        "speeches": {"total": n_speeches, "since": first_sp.isoformat() if first_sp else None, "latest": speeches},
        "mentions": {"total_30d": total, "latest": mentions, "query": q},
    }
