"""HTTP API для сайту й кабінету. Запуск: uvicorn mm.api.main:app"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import func, select

from mm import db, services
from mm.models import Mention, Source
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
    async with db.session() as s:
        rows = await s.execute(select(Source.kind, func.count()).where(Source.active.is_(True))
                               .group_by(Source.kind))
        mentions = await s.scalar(select(func.count()).select_from(Mention))
    return {"sources": {k: n for k, n in rows}, "mentions": mentions}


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


@app.get("/search", response_model=list[MentionOut])
async def search(q: str = Query(..., max_length=300), days: int = Query(7, le=7),
                 limit: int = Query(10, le=20)) -> list[MentionOut]:
    """Демо-пошук для лендингу (публічний, обмежений 7 днями й 20 результатами)."""
    found = await services.search_mentions(q, set(services.ALL_KINDS), days=days, size=limit)
    return [MentionOut(url=m.url, title=m.title, source=src.name, kind=src.media_kind,
                       published_at=m.published_at.isoformat()) for m, src in found]
