"""Імпорт і перевірка джерел.

  python -m mm.sources import [файли.yaml]   — додати/оновити джерела (за замовчуванням sources/*.yaml)
  python -m mm.sources check                 — перевірити всі джерела й вимкнути непрацюючі
"""
from __future__ import annotations

import asyncio
import glob
import sys

import yaml
from sqlalchemy import select

from mm import db
from mm.collector.runner import Collector
from mm.models import Source


async def import_files(paths: list[str]) -> None:
    await db.init_db()
    added = updated = 0
    async with db.session() as s:
        for path in paths:
            default_kind = "telegram" if "telegram" in path else "rss"
            for row in yaml.safe_load(open(path, encoding="utf-8")) or []:
                url = str(row["url"]).strip()
                kind = row.get("kind", default_kind)
                if kind == "telegram":
                    url = url.removeprefix("https://t.me/").removeprefix("@").strip("/")
                src = await s.scalar(select(Source).where(Source.url == url))
                if src is None:
                    s.add(Source(kind=kind, url=url, name=row["name"], region=row.get("region"),
                                 quality=row.get("quality"), interval_sec=row.get("interval")))
                    added += 1
                else:
                    src.name, src.kind = row["name"], kind
                    src.region, src.quality = row.get("region"), row.get("quality")
                    updated += 1
        await s.commit()
    print(f"Додано {added}, оновлено {updated}")


async def check_all() -> None:
    await db.init_db()
    c = Collector()
    async with db.session() as s:
        sources = list(await s.scalars(select(Source)))

        async def one(src: Source) -> None:
            try:
                items = await c.fetch_source(src)
                ok = bool(items)
                note = f"{len(items)} матеріалів" if ok else "порожньо"
            except Exception as e:  # noqa: BLE001
                ok, note = False, f"{type(e).__name__}: {e}"[:120]
            src.active = ok
            src.etag = src.last_modified = None
            print(f"{'OK ' if ok else 'OFF'} {src.kind:8} {src.name:28} {note}")

        await asyncio.gather(*(one(x) for x in sources))
        await s.commit()
    await c.http.aclose()


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "import"
    if cmd == "import":
        paths = sys.argv[2:] or sorted(glob.glob("sources/*.yaml"))
        asyncio.run(import_files(paths))
    elif cmd == "check":
        asyncio.run(check_all())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
