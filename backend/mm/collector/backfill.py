"""Дозавантаження архіву: історія Telegram-каналів і старі статті сайтів (через sitemap).

Працює окремим сервісом з низькою швидкістю, щоб не заважати основному збирачу
і не навантажувати сайти. Архівні матеріали тільки індексуються — сповіщень
про них не буде, вони доступні в пошуку за період.

Запуск: python -m mm.collector.backfill
"""
from __future__ import annotations

import asyncio
import gzip
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

import httpx
from sqlalchemy import select

from mm import db
from mm.collector.parsers import (Item, SitemapEntry, canonical_url, extract_article,
                                  parse_sitemap, parse_telegram_page, telegram_post_id)
from mm.collector.runner import SNIPPET_LEN, Collector  # noqa: F401
from mm.config import get_settings
from mm.models import Mention, Source
from mm.search import backend

log = logging.getLogger("mm.backfill")
MAX_TG_PAGES = 2000          # запобіжник від нескінченного гортання
MAX_SITEMAPS = 60            # скільки дочірніх sitemap читаємо з одного індексу


_URL_DATE = re.compile(r"(20\d\d)[-_/.]?(0[1-9]|1[0-2])(?:[-_/.]?(0[1-9]|[12]\d|3[01]))?(?!\d)")


_NOT_ARTICLE = re.compile(r"/(category|categories|tag|tags|author|authors|rubric|rubrics|page|topics?)/|/(page/\d+)/?$",
                          re.IGNORECASE)


def url_period_end(url: str) -> datetime | None:
    """Дата з назви дочірньої карти (sitemap-2024-04.xml → кінець квітня 2024)."""
    m = _URL_DATE.search(url.rsplit("/", 1)[-1]) or _URL_DATE.search(url)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), m.group(3)
    if d:
        return datetime(y, mo, int(d), 23, 59, tzinfo=timezone.utc)
    nxt = datetime(y + (mo == 12), mo % 12 + 1, 1, tzinfo=timezone.utc)
    return nxt - timedelta(seconds=1)


class Backfill:
    def __init__(self) -> None:
        self.s = get_settings()
        self.c = Collector()
        self.sem = asyncio.Semaphore(self.s.backfill_concurrency)
        self.last_hit: dict[str, float] = {}
        self.host_locks: dict[str, asyncio.Lock] = {}

    async def get(self, url: str) -> httpx.Response:
        """GET із паузою між запитами до одного сайту."""
        host = urlsplit(url).netloc
        lock = self.host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            wait = self.last_hit.get(host, 0) + self.s.backfill_host_delay_sec - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                return await self.c.http.get(url)
            finally:
                self.last_hit[host] = time.monotonic()

    async def known(self, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        async with db.session() as s:
            return set(await s.scalars(select(Mention.id).where(Mention.id.in_(ids))))

    # ---------- Telegram ----------
    async def telegram(self, src: Source, cutoff: datetime) -> tuple[int, datetime | None]:
        handle = src.url.lstrip("@")
        before: int | None = None
        saved, reached = 0, None
        for _ in range(MAX_TG_PAGES):
            url = f"https://t.me/s/{handle}" + (f"?before={before}" if before else "")
            r = await self.get(url)
            if r.status_code == 429:
                await asyncio.sleep(60)
                continue
            r.raise_for_status()
            items = parse_telegram_page(r.text, handle)
            ids = [telegram_post_id(i.url) for i in items]
            ids = [i for i in ids if i]
            if not items or not ids:
                break
            fresh = [i for i in items if i.published_at >= cutoff]
            new_ids = await self.known([i.id for i in fresh])
            for it in fresh:
                if it.id not in new_ids:
                    await self.c.save_and_match(src, it, it.text, notify=False)
                    saved += 1
            reached = min(i.published_at for i in items)
            if reached < cutoff or min(ids) <= 1:
                break
            if before is not None and min(ids) >= before:
                break  # сторінка не зрушила — виходимо
            before = min(ids)
        return saved, reached

    # ---------- сайти ----------
    async def fetch_xml(self, url: str) -> bytes | None:
        try:
            r = await self.get(url)
        except httpx.HTTPError:
            return None
        if r.status_code != 200:
            return None
        data = r.content
        if url.endswith(".gz") or data[:2] == b"\x1f\x8b":
            try:
                data = gzip.decompress(data)
            except OSError:
                return None
        return data if data.lstrip()[:1] == b"<" else None

    async def sitemap_roots(self, base: str) -> list[str]:
        roots: list[str] = []
        try:
            r = await self.get(base + "/robots.txt")
            if r.status_code == 200:
                for line in r.text.splitlines():
                    if line.lower().startswith("sitemap:"):
                        loc = line.split(":", 1)[1].strip()
                        if loc:
                            roots.append(urljoin(base + "/", loc))
        except httpx.HTTPError:
            pass
        # стандартні адреси пробуємо завжди: у robots.txt буває зламаний рядок Sitemap
        for d in (base + "/sitemap.xml", base + "/sitemap_index.xml"):
            if d not in roots:
                roots.append(d)
        return roots

    async def article_urls(self, base: str, cutoff: datetime) -> list[tuple[str, datetime | None]]:
        queue = await self.sitemap_roots(base)
        seen_maps: set[str] = set()
        urls: dict[str, datetime | None] = {}
        while queue and len(seen_maps) < MAX_SITEMAPS and len(urls) < self.s.backfill_max_per_site:
            sm = queue.pop(0)
            if sm in seen_maps:
                continue
            seen_maps.add(sm)
            data = await self.fetch_xml(sm)
            if not data:
                continue
            try:
                entries: list[SitemapEntry] = parse_sitemap(data)
            except Exception:  # noqa: BLE001 — зламаний XML
                continue
            for e in entries:
                e.loc = urljoin(sm, e.loc.strip())  # відносні адреси в картах сайтів
                if not e.loc.startswith(("http://", "https://")):
                    continue
                if e.is_index:
                    # дочірні карти, свіжіші за межу; без lastmod — за датою в назві
                    when = e.lastmod or url_period_end(e.loc)
                    if when is None or when >= cutoff:
                        queue.append(e.loc)
                elif _NOT_ARTICLE.search(urlsplit(e.loc).path):
                    continue  # рубрики, теги, автори, сторінки списків
                elif e.lastmod is not None and e.lastmod >= cutoff:
                    if urlsplit(e.loc).netloc.removeprefix("www.") == urlsplit(base).netloc.removeprefix("www."):
                        urls[canonical_url(e.loc)] = e.lastmod
        ordered = sorted(urls.items(), key=lambda kv: kv[1] or cutoff, reverse=True)
        return ordered[: self.s.backfill_max_per_site]

    async def site(self, src: Source, cutoff: datetime) -> tuple[int, datetime | None]:
        parts = urlsplit(src.url)
        base = f"{parts.scheme}://{parts.netloc}"
        candidates = await self.article_urls(base, cutoff)
        saved, reached = 0, None
        batch = 50
        for i in range(0, len(candidates), batch):
            chunk = candidates[i:i + batch]
            known = await self.known([Item(u, "", "", cutoff).id for u, _ in chunk])
            for url, lastmod in chunk:
                item = Item(url, "", "", lastmod or cutoff)
                if item.id in known or not await self.c.allowed(url):
                    continue
                try:
                    r = await self.get(url)
                except httpx.HTTPError:
                    continue
                if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                    continue
                title, text, date = await asyncio.to_thread(extract_article, r.text, url)
                published = date or lastmod
                if not title or not published or published < cutoff:
                    continue
                if date and lastmod and date.date() == lastmod.date():
                    published = lastmod  # у sitemap точніший час
                item = Item(url, title, text, min(published, datetime.now(timezone.utc)))
                await self.c.save_and_match(src, item, text, notify=False)
                saved += 1
                reached = min(reached or item.published_at, item.published_at)
        return saved, reached

    # ---------- цикл ----------
    async def one(self, src: Source) -> None:
        now = datetime.now(timezone.utc)
        if src.kind == "telegram":
            cutoff = now - timedelta(days=self.s.backfill_days_telegram)
            job = self.telegram
        elif src.kind in ("rss", "sitemap"):
            cutoff = now - timedelta(days=self.s.backfill_days_media)
            job = self.site
        else:
            return
        async with self.sem:
            log.info("backfill start %s (%s)", src.name, src.url)
            try:
                saved, reached = await job(src, cutoff)
            except Exception as e:  # noqa: BLE001
                log.warning("backfill %s failed: %s", src.url, e)
                return
        async with db.session() as s:
            row = await s.get(Source, src.id)
            row.backfill_done = True
            row.backfill_reached = reached
            row.backfill_count = (row.backfill_count or 0) + saved
            await s.commit()
        log.info("backfill done %s: %d items, back to %s", src.name, saved, reached)

    async def run(self) -> None:
        await db.init_db()
        await backend().ensure_indices()
        while True:
            async with db.session() as s:
                todo = list(await s.scalars(select(Source).where(
                    Source.active.is_(True), Source.backfill_done.is_(False))))
            if todo:
                log.info("backfill: %d sources in queue", len(todo))
                await asyncio.gather(*(self.one(src) for src in todo))
            await asyncio.sleep(600)


async def fill_gap(since: datetime, media: bool = False) -> None:
    """Дозібрати пропущене після простою: python -m mm.collector.backfill gap 2026-12-10T15:00+00:00
    Telegram гортаємо назад до `since`; з --media так само проходимо sitemap сайтів.
    Уже відомі матеріали пропускаються, сповіщень про архівне не надсилаємо."""
    await db.init_db()
    b = Backfill()
    kinds = ("telegram", "rss", "sitemap") if media else ("telegram",)
    async with db.session() as s:
        todo = list(await s.scalars(select(Source).where(
            Source.active.is_(True), Source.kind.in_(kinds))))
    log.info("gap fill since %s: %d sources", since.isoformat(), len(todo))
    total = 0

    async def one(src: Source) -> None:
        nonlocal total
        job = b.telegram if src.kind == "telegram" else b.site
        async with b.sem:
            try:
                saved, _ = await job(src, since)
                total += saved
            except Exception as e:  # noqa: BLE001
                log.warning("gap %s failed: %s", src.url, e)
    await asyncio.gather(*(one(src) for src in todo))
    log.info("gap fill done: %d items saved", total)


def main() -> None:
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if len(sys.argv) > 2 and sys.argv[1] == "gap":
        since = datetime.fromisoformat(sys.argv[2])
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        asyncio.run(fill_gap(since, media="--media" in sys.argv))
        return
    asyncio.run(Backfill().run())


if __name__ == "__main__":
    main()
