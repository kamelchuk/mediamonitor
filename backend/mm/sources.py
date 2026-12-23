"""Імпорт і перевірка джерел.

  python -m mm.sources import [файли.yaml]   — додати/оновити джерела; без аргументів бере
                                             sources/*.yaml і прибирає джерела, яких там немає
  python -m mm.sources check                 — перевірити всі джерела й вимкнути непрацюючі
"""
from __future__ import annotations

import asyncio
import glob
import sys

import yaml
from sqlalchemy import func, select

from mm.plans import VIRTUAL_KINDS  # noqa: E402
from mm import db
from mm.collector.runner import Collector
from mm.models import Mention, Source

MANUAL = "manual"  # Source.quality для джерел, доданих в адмінці: у yaml їх немає, prune їх не чіпає


async def import_files(paths: list[str], prune: bool = False) -> None:
    """prune=True: джерела, яких немає у файлах, видаляються (або вимикаються,
    якщо з них уже є згадки)."""
    await db.init_db()
    added = updated = removed = 0
    seen: set[str] = set()
    async with db.session() as s:
        for path in paths:
            default_kind = "telegram" if "telegram" in path else "rss"
            for row in yaml.safe_load(open(path, encoding="utf-8")) or []:
                url = str(row["url"]).strip()
                kind = row.get("kind", default_kind)
                if kind == "telegram":
                    url = url.removeprefix("https://t.me/").removeprefix("@").strip("/")
                seen.add(url)
                src = await s.scalar(select(Source).where(Source.url == url))
                if src is None:
                    s.add(Source(kind=kind, url=url, name=row["name"], region=row.get("region"),
                                 quality=row.get("quality"), interval_sec=row.get("interval")))
                    added += 1
                else:
                    src.name, src.kind = row["name"], kind
                    src.region, src.quality = row.get("region"), row.get("quality")
                    updated += 1
        if prune:
            for src in list(await s.scalars(select(Source).where(
                    Source.url.not_in(seen), Source.kind.not_in(VIRTUAL_KINDS),
                    func.coalesce(Source.quality, "") != MANUAL))):
                has = await s.scalar(select(Mention.id).where(Mention.source_id == src.id).limit(1))
                if has:
                    src.active = False
                else:
                    await s.delete(src)
                removed += 1
        await s.commit()
    print(f"Додано {added}, оновлено {updated}, прибрано {removed}")


async def check_all() -> None:
    await db.init_db()
    c = Collector()
    async with db.session() as s:
        # соцмережі читає сервіс social через API, тут їх не перевіряємо (інакше вимикались би)
        sources = list(await s.scalars(select(Source).where(
            Source.kind.not_in(VIRTUAL_KINDS))))

        async def one(src: Source) -> None:
            src.etag = src.last_modified = None  # інакше 304 рахується як «порожньо»
            try:
                items = await c.fetch_source(src)
                ok = bool(items)
                note = f"{len(items)} матеріалів" if ok else "порожньо"
            except Exception as e:  # noqa: BLE001
                ok, note = False, f"{type(e).__name__}: {e}"[:120]
            src.active = ok
            print(f"{'OK ' if ok else 'OFF'} {src.kind:8} {src.name:28} {note}")

        await asyncio.gather(*(one(x) for x in sources))
        await s.commit()
    await c.http.aclose()


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "import"
    if cmd == "import":
        paths = sys.argv[2:] or sorted(glob.glob("sources/*.yaml"))
        # повний імпорт стандартного набору прибирає джерела, яких більше немає у файлах
        asyncio.run(import_files(paths, prune=not sys.argv[2:]))
    elif cmd == "check":
        asyncio.run(check_all())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
