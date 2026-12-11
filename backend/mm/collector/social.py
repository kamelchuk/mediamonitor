"""Пошук за словами по соцмережах з відкритим пошуком: Bluesky і Threads.

На відміну від сайтів і каналів, тут немає списку джерел: для кожної теми
формуємо пошукові запити, а точний збіг (відмінки, мінус-слова) перевіряє
перколятор, як і для решти матеріалів.

Запуск: python -m mm.collector.social
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from mm import db
from mm.collector.parsers import Item
from mm.collector.runner import Collector
from mm.config import get_settings
from mm.models import Source, Topic, User
from mm.morph import morph
from mm.plans import get_plan
from mm.query import parse
from mm.search import backend
from mm.services import sync_all_topics

log = logging.getLogger("mm.social")
CASES = ("gent", "datv", "ablt", "loct")


def search_terms(query: str) -> list[str]:
    """Запити для пошуку платформи. Пошук Bluesky/Threads не знає відмінків,
    тому для одного слова додаємо основні відмінкові форми."""
    terms: list[str] = []
    for a in parse(query).alts:
        phrase = " ".join(a.words)
        if a.exact or len(a.words) > 1:
            terms.append(f'"{phrase}"' if a.exact else phrase)
            continue
        terms.append(phrase)
        p = morph().parse(phrase)[0]
        if p.normal_form == phrase and p.tag.POS in ("NOUN", "ADJF"):
            for case in CASES:
                f = p.inflect({case})
                if f and f.word not in terms:
                    terms.append(f.word)
    return terms


async def active_terms(kind: str) -> list[str]:
    async with db.session() as s:
        rows = await s.execute(select(Topic, User).join(User).where(Topic.active.is_(True)))
        terms: list[str] = []
        for t, u in rows:
            if kind in t.source_kinds and kind in get_plan(u.plan).kinds:
                for term in search_terms(t.query):
                    if term not in terms:
                        terms.append(term)
        return terms


async def ensure_source(kind: str, name: str, active: bool) -> Source:
    async with db.session() as s:
        src = await s.scalar(select(Source).where(Source.url == kind))
        if src is None:
            src = Source(kind=kind, url=kind, name=name, backfill_done=True,
                         quality="official" if kind == "rada" else None)
            s.add(src)
        src.active = active
        await s.commit()
        return src


class Bluesky:
    kind = "bluesky"

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.s = get_settings()
        self.http = http
        self.jwt: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.s.bsky_handle and self.s.bsky_app_password)

    async def login(self) -> None:
        r = await self.http.post(f"{self.s.bsky_pds}/xrpc/com.atproto.server.createSession",
                                 json={"identifier": self.s.bsky_handle,
                                       "password": self.s.bsky_app_password})
        r.raise_for_status()
        self.jwt = r.json()["accessJwt"]

    async def search(self, term: str, since: datetime) -> list[Item]:
        if not self.jwt:
            await self.login()
        params = {"q": term, "sort": "latest", "limit": 100,
                  "since": since.strftime("%Y-%m-%dT%H:%M:%SZ")}
        for attempt in range(2):
            r = await self.http.get(f"{self.s.bsky_pds}/xrpc/app.bsky.feed.searchPosts",
                                    params=params, headers={"Authorization": f"Bearer {self.jwt}"})
            if r.status_code in (400, 401) and attempt == 0 and "xpired" in r.text + "Token":
                await self.login()
                continue
            r.raise_for_status()
            break
        items = []
        for post in r.json().get("posts", []):
            rec = post.get("record", {})
            text = rec.get("text", "").strip()
            author = post.get("author", {})
            rkey = post.get("uri", "").rsplit("/", 1)[-1]
            if not text or not rkey:
                continue
            url = f"https://bsky.app/profile/{author.get('handle')}/post/{rkey}"
            who = author.get("displayName") or author.get("handle") or ""
            published = _dt(rec.get("createdAt")) or _dt(post.get("indexedAt"))
            items.append(Item(url, f"{who}: {text[:120]}", text, published))
        return items


class Threads:
    kind = "threads"

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.s = get_settings()
        self.http = http

    @property
    def enabled(self) -> bool:
        return bool(self.s.threads_access_token)

    async def token(self) -> str:
        """Довгостроковий токен живе 60 днів: раз на тиждень подовжуємо його
        (th_refresh_token) і зберігаємо новий у БД, а не в .env."""
        from mm.positions.service import kv_get, kv_set
        tok = await kv_get("threads_token") or self.s.threads_access_token
        refreshed = await kv_get("threads_token_refreshed")
        now = datetime.now(timezone.utc)
        if refreshed is None or now - datetime.fromisoformat(refreshed) > timedelta(days=7):
            host = self.s.threads_api_base.split("/v1")[0]
            try:
                r = await self.http.get(f"{host}/refresh_access_token", params={
                    "grant_type": "th_refresh_token", "access_token": tok})
                r.raise_for_status()
                tok = r.json()["access_token"]
                await kv_set("threads_token", tok)
                log.info("threads: token refreshed")
            except Exception as e:  # noqa: BLE001
                log.warning("threads: token refresh failed: %s", type(e).__name__)
            await kv_set("threads_token_refreshed", now.isoformat())
        return tok

    async def search(self, term: str, since: datetime) -> list[Item]:
        r = await self.http.get(f"{self.s.threads_api_base}/keyword_search", params={
            "q": term, "search_type": "RECENT", "limit": 100,
            "since": int(since.timestamp()),
            "fields": "id,text,permalink,timestamp,username",
            "access_token": await self.token()})
        r.raise_for_status()
        items = []
        for p in r.json().get("data", []):
            text, url = (p.get("text") or "").strip(), p.get("permalink")
            if not text or not url:
                continue
            published = _dt(p.get("timestamp")) or datetime.now(timezone.utc)
            items.append(Item(url, f"@{p.get('username', '')}: {text[:120]}", text, published))
        return items


def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00").replace("+0000", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


async def run_network(net, src: Source, c: Collector, interval_fn) -> None:
    last: dict[str, datetime] = {}
    while True:
        started = time.monotonic()
        terms = await active_terms(net.kind)
        for term in terms:
            since = last.get(term, datetime.now(timezone.utc) - timedelta(hours=6))
            try:
                items = await net.search(term, since)
            except httpx.HTTPStatusError as e:
                log.warning("%s search %r: %s %s", net.kind, term, e.response.status_code,
                            e.response.text[:200])
                if e.response.status_code == 429:
                    await asyncio.sleep(300)
                continue
            except httpx.HTTPError as e:
                log.warning("%s search %r: %s", net.kind, term, e)
                continue
            last[term] = datetime.now(timezone.utc) - timedelta(minutes=2)
            for it in items:
                await c.save_and_match(src, it, it.text)
            await asyncio.sleep(1)
        log.info("%s: %d terms checked", net.kind, len(terms))
        await asyncio.sleep(max(60, interval_fn(len(terms)) - (time.monotonic() - started)))


async def run() -> None:
    s = get_settings()
    await db.init_db()
    await backend().ensure_indices()
    await sync_all_topics()
    c = Collector()
    jobs = []
    for net, name, interval in (
        (Bluesky(c.http), "Bluesky", lambda n: s.bsky_interval_sec),
        (Threads(c.http), "Threads", lambda n: max(900, n * 86400 / s.threads_daily_budget)),
    ):
        src = await ensure_source(net.kind, name, net.enabled)
        if net.enabled:
            jobs.append(run_network(net, src, c, interval))
            log.info("%s enabled", name)
        else:
            log.info("%s disabled (no credentials in .env)", name)
    from mm.collector.rada import run_rada
    rada = await ensure_source("rada", "Стенограми Верховної Ради", True)
    jobs.append(run_rada(c, rada))
    if not jobs:
        while True:  # нічого не налаштовано — чекаємо, не перезапускаючи контейнер
            await asyncio.sleep(3600)
    await asyncio.gather(*jobs)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run())


if __name__ == "__main__":
    main()
