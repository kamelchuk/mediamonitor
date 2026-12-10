"""Наповнення каталогу джерел.

  python -m mm.catalog discover domains.txt [--out sources/media_catalog.yaml]
      Для кожного домену (рядок: домен[;назва;регіон]) шукає робочу RSS/Atom-стрічку
      або news-sitemap і дописує знайдене у YAML.

  python -m mm.catalog tg-snowball [--rounds 2] [--min-subs 1000] [--max-check 1500]
                                   [--out sources/telegram_catalog.yaml]
      «Сніжна куля»: читає відомі канали, збирає згадані й переслані канали,
      перевіряє кожен (активність, українська мова, кількість підписників)
      і дописує підходящі у YAML.

Після цього: python -m mm.sources import && python -m mm.sources check
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
import yaml
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from mm.collector.parsers import parse_feed, parse_news_sitemap, parse_telegram_page
from mm.config import get_settings

FEED_PATHS = ["/feed/", "/rss/", "/rss.xml", "/feed.xml", "/rss", "/feed", "/index.rss",
              "/ua/rss/", "/uk/rss/"]
FRESH = timedelta(days=30)


def client() -> httpx.AsyncClient:
    s = get_settings()
    return httpx.AsyncClient(headers={"User-Agent": s.user_agent, "Accept-Language": "uk"},
                             timeout=httpx.Timeout(20, connect=10), follow_redirects=True)


def load_yaml(path: Path) -> list[dict]:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or []) if path.exists() else []


def known_urls() -> set[str]:
    out = set()
    for p in Path("sources").glob("*.yaml"):
        for row in load_yaml(p):
            out.add(str(row["url"]).lower().rstrip("/"))
            out.add(urlsplit(str(row["url"])).netloc.removeprefix("www.").lower())
    return out


def append_yaml(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write("- " + yaml.safe_dump(r, allow_unicode=True, default_flow_style=True,
                                          width=1000).strip() + "\n")


# ---------- сайти ----------

def _fresh(items) -> bool:
    now = datetime.now(timezone.utc)
    return any(now - i.published_at <= FRESH for i in items)


async def try_feed(http: httpx.AsyncClient, url: str) -> bool:
    try:
        r = await http.get(url)
        return r.status_code == 200 and _fresh(parse_feed(r.content))
    except Exception:  # noqa: BLE001
        return False


async def discover_domain(http: httpx.AsyncClient, domain: str) -> dict | None:
    base = domain if domain.startswith("http") else f"https://{domain}"
    try:
        r = await http.get(base + "/")
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    home = str(r.url)
    tree = HTMLParser(r.text)
    name = ""
    og = tree.css_first('meta[property="og:site_name"]')
    if og and og.attributes.get("content"):
        name = og.attributes["content"].strip()
    elif tree.css_first("title"):
        name = re.split(r"\s[|—–-]\s", tree.css_first("title").text().strip())[0][:80]
    candidates = []
    for link in tree.css('link[rel="alternate"]'):
        t = (link.attributes.get("type") or "").lower()
        if "rss" in t or "atom" in t:
            candidates.append(urljoin(home, link.attributes.get("href") or ""))
    candidates += [urljoin(home, p) for p in FEED_PATHS]
    for c in dict.fromkeys(candidates):
        if await try_feed(http, c):
            return {"name": name or urlsplit(home).netloc, "kind": "rss", "url": c}
    # news-sitemap з robots.txt
    try:
        rob = await http.get(urljoin(home, "/robots.txt"))
        maps = [ln.split(":", 1)[1].strip() for ln in rob.text.splitlines()
                if ln.lower().startswith("sitemap:")] if rob.status_code == 200 else []
    except httpx.HTTPError:
        maps = []
    for m in sorted(maps, key=lambda u: "news" not in u.lower()):
        if "news" not in m.lower():
            continue
        try:
            sm = await http.get(m)
            if sm.status_code == 200 and _fresh(parse_news_sitemap(sm.content)):
                return {"name": name or urlsplit(home).netloc, "kind": "sitemap", "url": m}
        except Exception:  # noqa: BLE001
            continue
    return None


async def discover(domains_file: str, out: str, concurrency: int = 10) -> None:
    lines = [ln.strip() for ln in Path(domains_file).read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.startswith("#")]
    known = known_urls()
    sem = asyncio.Semaphore(concurrency)
    found, failed = [], []

    async with client() as http:
        async def one(line: str) -> None:
            parts = [p.strip() for p in line.split(";")]
            domain = parts[0].removeprefix("https://").removeprefix("http://").strip("/")
            if domain.removeprefix("www.").lower() in known:
                return
            async with sem:
                row = await discover_domain(http, domain)
            if row:
                if len(parts) > 1 and parts[1]:
                    row["name"] = parts[1]
                if len(parts) > 2 and parts[2]:
                    row["region"] = parts[2]
                found.append(row)
                print("OK ", domain, "→", row["kind"], row["url"])
            else:
                failed.append(domain)
                print("-- ", domain)

        await asyncio.gather(*(one(x) for x in lines))
    append_yaml(Path(out), sorted(found, key=lambda r: r["name"].lower()))
    print(f"\nЗнайдено {len(found)}, без стрічки {len(failed)}. Дописано у {out}")
    if failed:
        Path(out).with_suffix(".failed.txt").write_text("\n".join(sorted(failed)), encoding="utf-8")


# ---------- Telegram ----------

_HANDLE = re.compile(r"^https?://(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})(?:/\d+)?/?$")
_SKIP = {"s", "joinchat", "share", "addstickers", "proxy", "iv", "c", "boost", "addlist", "contact"}
UK_CHARS = set("іїєґІЇЄҐ")
RU_CHARS = set("ыэъёЫЭЪЁ")


def extract_handles(html: str) -> Counter:
    tree = HTMLParser(html)
    c: Counter = Counter()
    for a in tree.css("a[href]"):
        m = _HANDLE.match(a.attributes.get("href") or "")
        if m and m.group(1).lower() not in _SKIP and not m.group(1).lower().endswith("bot"):
            c[m.group(1).lower()] += 1
    return c


def uk_share(text: str) -> float:
    uk = sum(ch in UK_CHARS for ch in text)
    ru = sum(ch in RU_CHARS for ch in text)
    return uk / (uk + ru) if uk + ru else 0.0


_SUBS = re.compile(r"([\d.,\s]+)\s*([KMkм]?)\s*(subscribers|підписник|subscriber)", re.I)


def parse_subscribers(html: str) -> int | None:
    tree = HTMLParser(html)
    for node in tree.css(".tgme_channel_info_counter, .tgme_page_extra"):
        m = _SUBS.search(node.text())
        if m:
            num = float(m.group(1).replace(" ", "").replace(" ", "").replace(",", "."))
            mult = {"k": 1e3, "m": 1e6, "м": 1e6}.get(m.group(2).lower(), 1)
            return int(num * mult)
    return None


async def check_channel(http: httpx.AsyncClient, handle: str, min_subs: int) -> dict | None:
    try:
        r = await http.get(f"https://t.me/s/{handle}")
    except httpx.HTTPError:
        return None
    if r.status_code != 200 or "tgme_widget_message" not in r.text:
        return None
    items = parse_telegram_page(r.text, handle)
    if len(items) < 5:
        return None
    if datetime.now(timezone.utc) - max(i.published_at for i in items) > timedelta(days=14):
        return None
    if uk_share(" ".join(i.text for i in items)) < 0.6:
        return None
    subs = parse_subscribers(r.text)
    if subs is None or subs < min_subs:
        return None
    title_node = HTMLParser(r.text).css_first(".tgme_channel_info_header_title")
    name = title_node.text().strip() if title_node else handle
    return {"name": name[:100], "url": handle, "subscribers": subs}


async def tg_snowball(rounds: int, min_subs: int, max_check: int, out: str,
                      concurrency: int = 4) -> None:
    known = {str(r["url"]).lower() for p in Path("sources").glob("telegram*.yaml")
             for r in load_yaml(p)}
    frontier = set(known)
    rejected: set[str] = set()
    sem = asyncio.Semaphore(concurrency)
    added_total = 0
    async with client() as http:
        for rnd in range(1, rounds + 1):
            counts: Counter = Counter()

            async def read(h: str) -> None:
                async with sem:
                    try:
                        r = await http.get(f"https://t.me/s/{h}")
                        if r.status_code == 200:
                            counts.update(extract_handles(r.text))
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(1)

            await asyncio.gather(*(read(h) for h in frontier))
            cands = [h for h, _ in counts.most_common() if h not in known and h not in rejected]
            cands = cands[:max_check]
            print(f"Раунд {rnd}: прочитано {len(frontier)} каналів, кандидатів {len(cands)}")
            new_rows: list[dict] = []

            async def check(h: str) -> None:
                async with sem:
                    row = await check_channel(http, h, min_subs)
                    await asyncio.sleep(1)
                if row:
                    new_rows.append(row)
                    print(f"OK  @{h}  {row['subscribers']}  {row['name']}")
                else:
                    rejected.add(h)

            await asyncio.gather(*(check(h) for h in cands))
            new_rows.sort(key=lambda r: -r["subscribers"])
            append_yaml(Path(out), new_rows)
            added_total += len(new_rows)
            known |= {r["url"] for r in new_rows}
            frontier = {r["url"] for r in new_rows}
            if not frontier:
                break
    print(f"\nДодано {added_total} каналів у {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover")
    d.add_argument("domains")
    d.add_argument("--out", default="sources/media_catalog.yaml")
    t = sub.add_parser("tg-snowball")
    t.add_argument("--rounds", type=int, default=2)
    t.add_argument("--min-subs", type=int, default=1000)
    t.add_argument("--max-check", type=int, default=1500)
    t.add_argument("--out", default="sources/telegram_catalog.yaml")
    a = ap.parse_args()
    if a.cmd == "discover":
        asyncio.run(discover(a.domains, a.out))
    else:
        asyncio.run(tg_snowball(a.rounds, a.min_subs, a.max_check, a.out))


if __name__ == "__main__":
    sys.exit(main())
