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
