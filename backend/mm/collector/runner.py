"""Збирач: опитує джерела, зберігає нові матеріали, індексує і шукає збіги з темами.

Запуск: python -m mm.collector.runner   (або mm-collector)
"""
from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy import or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert

from mm.plans import VIRTUAL_KINDS  # noqa: E402
from mm import db
from mm.filters import is_air_alert, is_junk
from mm.config import get_settings
from mm.collector.parsers import (Item, extract_article_text, parse_feed, parse_news_sitemap,
                                  parse_telegram_page)
from mm.models import Delivery, Mention, Source
from mm.search import Doc, LocalBackend, backend
from mm.services import sync_all_topics

log = logging.getLogger("mm.collector")
MAX_AGE = timedelta(days=2)   # старіші матеріали з фіду не беремо (перший прохід)
SNIPPET_LEN = 4000  # зберігаємо початок тексту для фрагмента навколо згадки


class Collector:
    def __init__(self) -> None:
        self.s = get_settings()
        self.http = httpx.AsyncClient(
            headers={"User-Agent": self.s.user_agent, "Accept-Language": "uk,en;q=0.5"},
            timeout=httpx.Timeout(20, connect=10), follow_redirects=True,
            limits=httpx.Limits(max_connections=self.s.collector_concurrency * 2))
        self.sem = asyncio.Semaphore(self.s.collector_concurrency)
        self.host_locks: dict[str, asyncio.Semaphore] = {}
        self.robots: dict[str, RobotFileParser | None] = {}

    # ---------- HTTP ----------
    def _host_sem(self, url: str) -> asyncio.Semaphore:
        host = urlsplit(url).netloc
        return self.host_locks.setdefault(host, asyncio.Semaphore(2))

    async def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self.robots:
            rp = RobotFileParser()
            try:
                r = await self.http.get(base + "/robots.txt")
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
                self.robots[base] = rp
            except httpx.HTTPError:
                self.robots[base] = None
        rp = self.robots[base]
        return rp is None or rp.can_fetch(self.s.user_agent, url)

    # ---------- джерела ----------
    async def fetch_source(self, src: Source) -> list[Item]:
        if src.kind == "telegram":
            url = f"https://t.me/s/{src.url.lstrip('@')}"
        elif src.kind == "youtube":
            url = f"https://www.youtube.com/feeds/videos.xml?channel_id={src.url}"
        else:
            url = src.url
        headers = {}
        if src.etag:
            headers["If-None-Match"] = src.etag
        if src.last_modified:
            headers["If-Modified-Since"] = src.last_modified
        async with self.sem, self._host_sem(url):
            r = await self.http.get(url, headers=headers)
        if r.status_code == 304:
            return []
        r.raise_for_status()
        src.etag = r.headers.get("etag")
        src.last_modified = r.headers.get("last-modified")
        if src.kind == "telegram":
            return parse_telegram_page(r.text, src.url)
        if src.kind == "sitemap":
            return parse_news_sitemap(r.content)
        return parse_feed(r.content)

    async def full_text(self, item: Item) -> str:
        if not self.s.fetch_full_text or not await self.allowed(item.url):
            return item.text
        try:
            async with self.sem, self._host_sem(item.url):
                r = await self.http.get(item.url)
            if r.status_code == 200 and "html" in r.headers.get("content-type", ""):
                text = await asyncio.to_thread(extract_article_text, r.text, item.url)
                if len(text) > len(item.text):
                    return text
        except httpx.HTTPError as e:
            log.debug("full text %s: %s", item.url, e)
        return item.text

    # ---------- обробка ----------
    async def process_source(self, src: Source) -> int:
        now = datetime.now(timezone.utc)
        try:
            items = await self.fetch_source(src)
            src.last_ok, src.last_error, src.errors_in_row = now, None, 0
        except Exception as e:  # noqa: BLE001 — одне джерело не має валити збирач
            src.last_error, src.errors_in_row = f"{type(e).__name__}: {e}"[:500], src.errors_in_row + 1
            log.warning("source %s (%s): %s", src.id, src.url, src.last_error)
            items = []
        src.last_checked = now
        items = [i for i in items if now - i.published_at <= MAX_AGE]
        if not items:
            return 0
        async with db.session() as s:
            known = set(await s.scalars(select(Mention.id).where(
                Mention.id.in_([i.id for i in items]))))
        new = [i for i in items if i.id not in known]
        if src.kind == "sitemap" or src.kind == "rss":
            texts = await asyncio.gather(*(self.full_text(i) for i in new))
        else:
            texts = [i.text for i in new]
        count = 0
        for item, text in zip(new, texts):
            if not item.title and text:
                item.title = text[:140]
            await self.save_and_match(src, item, text)
            count += 1
        return count

    async def save_and_match(self, src: Source, item: Item, text: str, notify: bool = True) -> None:
        if is_air_alert(item.title, text):
            return  # сигнали тривоги й прольоти ракет/БпЛА не індексуємо (mm.filters)
        if is_junk(item.url, item.title):
            return  # рубрики, теги, автори, музичний довідник Lux FM, оголошення 0352.ua
        doc = Doc(id=item.id, source_id=src.id, kind=src.media_kind, url=item.url,
                  title=item.title, text=text, published_at=item.published_at)
        b = backend()
        await b.index_doc(doc)
        # архівні матеріали лише індексуємо: сповіщення — тільки про нове
        topic_ids = await b.percolate(doc) if notify else []
        async with db.session() as s:
            ins = pg_insert if s.bind.dialect.name == "postgresql" else sqlite_insert
            await s.execute(ins(Mention).values(
                id=item.id, source_id=src.id, url=item.url, title=item.title,
                snippet=text[:SNIPPET_LEN], published_at=item.published_at,
                collected_at=datetime.now(timezone.utc)).on_conflict_do_nothing())
            if topic_ids:
                await s.execute(ins(Delivery).values(
                    [{"topic_id": t, "mention_id": item.id} for t in topic_ids]
                ).on_conflict_do_nothing())
            await s.commit()
        if topic_ids:
            log.info("match %s → topics %s", item.url, topic_ids)

    def due(self, src: Source, now: datetime) -> bool:
        if src.last_checked is None:
            return True
        default = self.s.telegram_interval_sec if src.kind == "telegram" else self.s.rss_interval_sec
        interval = src.interval_sec or default
        # джерела, що постійно падають, опитуємо рідше (до 1 год)
        interval = min(interval * (2 ** min(src.errors_in_row, 4)), 3600)
        last = src.last_checked if src.last_checked.tzinfo else src.last_checked.replace(tzinfo=timezone.utc)
        return now - last >= timedelta(seconds=interval)

    async def cycle(self) -> None:
        now = datetime.now(timezone.utc)
        async with db.session() as s:
            sources = list(await s.scalars(select(Source).where(
                Source.active.is_(True), Source.kind.not_in(VIRTUAL_KINDS))))
            due = [src for src in sources if self.due(src, now)]
            random.shuffle(due)
            results = await asyncio.gather(*(self.process_source(src) for src in due))
            await s.commit()  # зберегти last_checked / etag / помилки
        if due:
            log.info("cycle: %d sources, %d new items", len(due), sum(results))

    async def run(self) -> None:
        await db.init_db()
        await backend().ensure_indices()
        await sync_all_topics()
        while True:
            try:
                if isinstance(backend(), LocalBackend):
                    await sync_all_topics()  # без OpenSearch теми живуть у пам'яті процесу
                await self.cycle()
            except Exception:  # noqa: BLE001
                log.exception("cycle failed")
            await asyncio.sleep(15)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(Collector().run())


if __name__ == "__main__":
    main()
