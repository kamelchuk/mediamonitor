"""HTTP API для сайту й кабінету. Запуск: uvicorn mm.api.main:app"""
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import func, select

from mm import db, services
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


app = FastAPI(title="MediaMonitor API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["https://mediamonitor.org.ua",
                                                  "http://localhost:3000"],
                   allow_methods=["GET"], allow_headers=["*"])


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
    total, found = await services.search_mentions_total(q, set(services.ALL_KINDS),
                                                        days=days, size=limit)
    return SearchOut(total=total, days=days, items=[
        MentionOut(url=m.url, title=m.title, source=src.name, kind=src.media_kind,
                   published_at=m.published_at.isoformat()) for m, src in found])


class SourceOut(BaseModel):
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
            Source.active.is_(True), Source.kind.not_in(("bluesky", "threads"))).order_by(Source.name))
        out, seen = [], set()
        for src in rows:
            url = public_url(src)
            key = (src.media_kind, url)
            if key in seen:  # у сайту може бути кілька стрічок
                continue
            seen.add(key)
            out.append(SourceOut(kind=src.media_kind, name=src.name, url=url, region=src.region))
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
