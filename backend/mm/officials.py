"""Довідник посадовців: нардепи VII–IX скликань і помічники (відкриті дані Ради),
поточний уряд (kmu.gov.ua), Президенти, прем'єри, керівники ОП (mm/data/officials.yaml).

  python -m mm.officials import     — оновити довідник
  python -m mm.officials resolve "КРАВЧЕНКО О.С." 2026-12-11
"""
from __future__ import annotations

import csv
import html as htmlmod
import hashlib
import io
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import yaml
from sqlalchemy import delete, select

from mm import db
from mm.config import get_settings
from mm.models import Assistant, Official, OfficialPost, OfficialSocial

log = logging.getLogger("mm.officials")

OGD = "https://data.rada.gov.ua/ogd/mps"
MPS = {7: f"{OGD}/skl7/mps07-data.csv", 8: f"{OGD}/skl8/mps08-data.csv", 9: f"{OGD}/skl9/mps09-data.csv"}
POSTS9 = f"{OGD}/skl9/mp-posts_full.csv"
ASSISTANTS9 = f"{OGD}/skl9/mp-assistants.csv"
ASSISTANT_TYPES9 = f"{OGD}/skl9/mp-assistant_dict.csv"
MANUAL = Path(__file__).parent / "data" / "officials.yaml"
SOCIALS_DIR = Path(__file__).parent / "data" / "socials"
SKIP_CATEGORIES = ("Установа", "Окупаційні")  # акаунти органів і «посади» окупантів не імпортуємо
SYNTHETIC_BASE = 10_000_000
KIND_ORDER = {"president": 0, "speaker": 1, "cabinet": 2, "op": 3, "mp": 4, "other": 5}
ALIAS = "alias"  # пост-псевдонім: title — попереднє ПІБ (зміна прізвища), за яким шукаємо у стенограмах


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("’", "'").replace("ʼ", "'").replace("`", "'")).strip()


def make_key(last: str, first: str, second: str) -> str:
    ini = "".join(f"{x[0]}." for x in (first, second) if x)
    return f"{norm(last).lower()} {ini.lower()}".strip()


def key_from_short(short: str) -> str:
    """«КРАВЧЕНКО О.С.» / «КРАВЧЕНКО О. С.» → «кравченко о.с.»"""
    s = norm(short).lower()
    m = re.match(r"^(.+?)\s+((?:\w\.\s?){1,2})$", s)
    if not m:
        return s
    return f"{m.group(1)} {m.group(2).replace(' ', '')}"


def synthetic_id(full_name: str) -> int:
    return SYNTHETIC_BASE + int(hashlib.sha1(norm(full_name).lower().encode()).hexdigest()[:7], 16)


def split_name(full: str) -> tuple[str, str, str]:
    parts = norm(full).split(" ")
    return parts[0], parts[1] if len(parts) > 1 else "", " ".join(parts[2:])


def _iso(d: str | None) -> str | None:
    if not d:
        return None
    d = d.strip()
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", d)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    if re.match(r"^\d{4}-\d{2}-\d{2}", d):
        return d[:10]
    return None


def _rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))


# ---------- імпорт ----------

@dataclass
class Bundle:
    officials: dict[int, dict]
    posts: list[dict]
    assistants: list[dict]


def build(mps: dict[int, str], posts9: str | None, assistants9: str | None, types9: str | None,
          manual: list[dict], cabinet: list[tuple[str, str]]) -> Bundle:
    officials: dict[int, dict] = {}
    posts: list[dict] = []
    for conv, text in sorted(mps.items()):
        for r in _rows(text):
            try:
                oid = int(r["id"])
            except (KeyError, ValueError):
                continue
            last, first, second = r.get("last_name", ""), r.get("first_name", ""), r.get("second_name", "")
            if not last:
                last, first, second = split_name(r.get("full_name", ""))
            officials[oid] = {  # пізніші скликання перезаписують фото й анкету
                "id": oid, "full_name": norm(r.get("full_name") or f"{last} {first} {second}"),
                "last_name": norm(last), "first_name": norm(first), "second_name": norm(second),
                "key": make_key(last, first, second), "photo": r.get("photo") or None,
                "anketa_url": r.get("anketa_url") or None, "birthday": _iso(r.get("birthday")),
            }
            posts.append({"official_id": oid, "source": f"mps{conv}", "kind": "mp",
                          "title": f"Народний депутат України {conv} скликання",
                          "date_begin": _iso(r.get("date_begin")), "date_end": _iso(r.get("date_end")),
                          "convocation": conv, "district": r.get("district_text") or None,
                          "party": r.get("party_name") or r.get("party_text") or None})
    if posts9:
        for r in _rows(posts9):
            try:
                oid = int(r["mp_id"])
            except (KeyError, ValueError):
                continue
            if oid not in officials:
                continue
            title = norm(r.get("post_title") or f"{r.get('post_name', '')} {r.get('unit_name', '')}")
            low = title.lower()
            kind = "faction" if ("фракці" in low or "груп" in low) else "committee" if "комітет" in low else "rada"
            posts.append({"official_id": oid, "source": "posts9", "kind": kind, "title": title,
                          "date_begin": None, "date_end": None, "convocation": 9, "district": None, "party": None})
    for person in manual + [{"name": n, "posts": [{"kind": "cabinet", "title": t}]} for n, t in cabinet]:
        name = norm(person["name"])
        last, first, second = split_name(name)
        key = make_key(last, first, second)
        oid = next((o["id"] for o in officials.values() if o["full_name"].lower() == name.lower()), None)
        if oid is None:
            oid = synthetic_id(name)
            officials.setdefault(oid, {"id": oid, "full_name": name, "last_name": last, "first_name": first,
                                       "second_name": second, "key": key, "photo": person.get("photo"),
                                       "anketa_url": None, "birthday": None})
        for alias in person.get("aliases", []) or []:
            posts.append({"official_id": oid, "source": "manual", "kind": ALIAS, "title": norm(alias),
                          "date_begin": None, "date_end": None, "convocation": None, "district": None, "party": None})
        for p in person.get("posts", []):
            posts.append({"official_id": oid, "source": "kmu" if (name, p["title"]) in set(cabinet) else "manual",
                          "kind": p["kind"], "title": p["title"],
                          "date_begin": _iso(str(p["from"])) if p.get("from") else None,
                          "date_end": _iso(str(p["to"])) if p.get("to") else None,
                          "convocation": None, "district": None, "party": None})
    assistants: list[dict] = []
    if assistants9:
        types = {r["id"]: r["name"] for r in _rows(types9 or "")} if types9 else {}
        for r in _rows(assistants9):
            try:
                oid = int(r["mp_id"])
            except (KeyError, ValueError):
                continue
            assistants.append({"official_id": oid, "full_name": norm(r.get("assistant_fullname", "")),
                               "kind": types.get(r.get("assistant_type_id", ""), "")})
    return Bundle(officials, posts, assistants)


_KMU_ROW = re.compile(r"([А-ЯІЇЄҐ][а-яіїєґ'’\-]+\s+[А-ЯІЇЄҐ][а-яіїєґ'’\-]+\s+[А-ЯІЇЄҐ][а-яіїєґ'’\-]+)\s*[—–-]\s*"
                      r"((?:Прем|Перш|Віце|Міністр)[^<\n]{3,200})")


def parse_kmu_team(html: str) -> list[tuple[str, str]]:
    """Склад уряду зі сторінки kmu.gov.ua/uryad-ta-organi-vladi/team: (ПІБ, посада)."""
    text = htmlmod.unescape(re.sub(r"<[^>]+>", "\n", html))  # «Прем&#039;єр-міністр»
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    out: list[tuple[str, str]] = []
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    name_re = re.compile(r"^[А-ЯІЇЄҐ][а-яіїєґ'’\-]+ [А-ЯІЇЄҐ][а-яіїєґ'’\-]+ [А-ЯІЇЄҐ][а-яіїєґ'’\-]+$")
    for i, ln in enumerate(lines):
        m = _KMU_ROW.search(ln)
        if m:
            out.append((norm(m.group(1)), norm(m.group(2))))
        elif name_re.match(ln) and i + 1 < len(lines) and re.match(r"^(Прем|Перш|Віце|Міністр)", lines[i + 1]):
            out.append((norm(ln), norm(lines[i + 1])))
    seen: set[str] = set()
    return [x for x in out if not (x[0] in seen or seen.add(x[0]))]


async def import_all(http) -> dict[str, int]:
    mps: dict[int, str] = {}
    for conv, url in MPS.items():
        r = await http.get(url)
        r.raise_for_status()
        mps[conv] = r.content.decode("utf-8-sig", errors="replace")

    async def opt(url: str) -> str | None:
        try:
            r = await http.get(url)
            r.raise_for_status()
            return r.content.decode("utf-8-sig", errors="replace")
        except Exception as e:  # noqa: BLE001
            log.warning("officials %s: %s", url, e)
            return None

    posts9, ass9, types9 = await opt(POSTS9), await opt(ASSISTANTS9), await opt(ASSISTANT_TYPES9)
    cabinet: list[tuple[str, str]] = []
    team = await opt("https://www.kmu.gov.ua/uryad-ta-organi-vladi/team")
    if team:
        cabinet = parse_kmu_team(team)
    manual = yaml.safe_load(MANUAL.read_text(encoding="utf-8")) or []
    b = build(mps, posts9, ass9, types9, manual, cabinet)
    await store(b)
    socials = await store_socials(socials_from_files())
    stats = {"officials": len(b.officials), "posts": len(b.posts), "assistants": len(b.assistants),
             "cabinet": len(cabinet), "socials": socials}
    log.info("officials imported: %s", stats)
    return stats


async def store(b: Bundle) -> None:
    now = datetime.now(timezone.utc)
    async with db.session() as s:
        existing = {o.id: o for o in await s.scalars(select(Official))}
        for oid, data in b.officials.items():
            o = existing.get(oid)
            if o is None:
                s.add(Official(**data, updated_at=now))
            else:
                for k, v in data.items():
                    setattr(o, k, v)
                o.updated_at = now
        await s.flush()
        await s.execute(delete(OfficialPost))
        s.add_all([OfficialPost(**p) for p in b.posts])
        if b.assistants:
            await s.execute(delete(Assistant))
            s.add_all([Assistant(**a) for a in b.assistants])
        await s.commit()
    _CACHE.clear()


# ---------- соцмережі ----------

def read_socials(texts: list[str]) -> list[dict]:
    rows = []
    for text in texts:
        rows += _rows(text)
    out, seen = [], set()
    for r in rows:
        cat, name, url = r.get("категорія", ""), norm(r.get("особа", "")), (r.get("url") or "").strip()
        if not name or not url.startswith("http") or cat.startswith(SKIP_CATEGORIES):
            continue
        key = (name.lower(), url.rstrip("/").lower())
        if key in seen:
            continue
        seen.add(key)
        rid = (r.get("rada_id") or "").strip()
        out.append({"name": name, "rada_id": int(rid) if rid.isdigit() else None, "url": url,
                    "platform": (r.get("платформа") or "").strip() or "інше",
                    "confidence": (r.get("впевненість") or "").strip() or "середня",
                    "sources": (r.get("джерела") or "")[:300] or None,
                    "wikidata": (r.get("wikidata") or "").strip() or None,
                    "post": (r.get("посада") or r.get("посади (за Wikidata)") or "").strip()})
    return out


async def store_socials(rows: list[dict]) -> int:
    """Повністю замінює таблицю соцмереж: файли — єдине джерело, імпорт можна повторювати."""
    async with db.session() as s:
        offs = list(await s.scalars(select(Official)))
        by_id = {o.id: o for o in offs}
        by_name: dict[str, list[Official]] = {}
        for o in offs:
            for k in _name_keys(o):
                by_name.setdefault(k, []).append(o)
        await s.execute(delete(OfficialSocial))
        await s.execute(delete(OfficialPost).where(OfficialPost.source == "socials"))
        has_posts = set(await s.scalars(select(OfficialPost.official_id).distinct()))
        n = 0
        for r in rows:
            o = by_id.get(r["rada_id"]) if r["rada_id"] else None
            # id I–III скликань свої й можуть збігтися з чужим id: довіряємо лише разом із прізвищем
            oid = o.id if o is not None and o.last_name and o.last_name.lower() in r["name"].lower() else None
            if oid is None:
                oid = _match_name(by_name, r["name"])
            if oid is None:  # посадовець без даних Ради: створюємо запис для досьє
                oid = synthetic_id(r["name"])
                if oid not in by_id:
                    last, first, second = split_name(r["name"])
                    o = Official(id=oid, full_name=r["name"], last_name=last, first_name=first, second_name=second,
                                 key=make_key(last, first, second))
                    s.add(o)
                    by_id[oid] = o
                    for k in _name_keys(o):
                        by_name.setdefault(k, []).append(o)
            if r["post"] and oid not in has_posts:  # для тих, про кого більше нічого не знаємо
                s.add(OfficialPost(official_id=oid, source="socials", kind="other", title=r["post"][:400]))
                has_posts.add(oid)
            s.add(OfficialSocial(official_id=oid, platform=r["platform"], url=r["url"], confidence=r["confidence"],
                                 sources=r["sources"], wikidata=r["wikidata"]))
            n += 1
        await s.flush()
        await _drop_orphans(s)
        await s.commit()
    return n


def _name_keys(o: Official) -> set[str]:
    """Ключі для пошуку за ПІБ у будь-якому порядку слів: «Прізвище Ім'я По батькові», «Ім'я Прізвище»."""
    keys = {norm(o.full_name).lower()}
    if o.last_name and o.first_name:
        keys.add(f"{o.first_name} {o.last_name}".lower())
        keys.add(f"{o.last_name} {o.first_name}".lower())
        if o.second_name:
            keys.add(f"{o.first_name} {o.second_name} {o.last_name}".lower())
    return keys


def _match_name(by_name: dict[str, list[Official]], name: str) -> int | None:
    """Однозначний збіг; серед кандидатів перевага справжнім записам (не синтетичним)."""
    cands = {o.id: o for o in by_name.get(norm(name).lower(), [])}
    if len(cands) > 1:
        real = [i for i in cands if i < SYNTHETIC_BASE]
        if len(real) == 1:
            return real[0]
    return next(iter(cands)) if len(cands) == 1 else None


async def _drop_orphans(s) -> None:
    """Прибрати синтетичні записи без постів і соцмереж (дублікати з попередніх імпортів)."""
    from mm.models import SpeechSpeaker
    used = set(await s.scalars(select(OfficialPost.official_id).distinct()))
    used |= set(await s.scalars(select(OfficialSocial.official_id).distinct()))
    used |= set(await s.scalars(select(SpeechSpeaker.official_id).distinct().where(
        SpeechSpeaker.official_id >= SYNTHETIC_BASE)))
    orphans = [i for i in await s.scalars(select(Official.id).where(Official.id >= SYNTHETIC_BASE)) if i not in used]
    if orphans:
        await s.execute(delete(Official).where(Official.id.in_(orphans)))
        log.info("officials: removed %d orphan duplicates", len(orphans))


def socials_from_files() -> list[dict]:
    return read_socials([p.read_text(encoding="utf-8-sig") for p in sorted(SOCIALS_DIR.glob("*.csv"))])


# ---------- визначення промовця ----------

_CACHE: dict[str, object] = {}


@dataclass
class Resolved:
    official_id: int
    full_name: str
    role: str
    first_name: str = ""
    last_name: str = ""
    second_name: str = ""


async def _index() -> dict[str, list[tuple[Official, list[OfficialPost]]]]:
    if "idx" in _CACHE:
        return _CACHE["idx"]  # type: ignore[return-value]
    async with db.session() as s:
        offs = {o.id: o for o in await s.scalars(select(Official))}
        posts: dict[int, list[OfficialPost]] = {}
        for p in await s.scalars(select(OfficialPost)):
            posts.setdefault(p.official_id, []).append(p)
    idx: dict[str, list] = {}
    for o in offs.values():
        ps = posts.get(o.id, [])
        keys = {o.key}
        for p in ps:
            if p.kind == ALIAS:
                last, first, second = split_name(p.title)
                keys.add(make_key(last, first, second))
        for k in keys:
            idx.setdefault(k, []).append((o, ps))
    _CACHE["idx"] = idx
    return idx


def _active(p: OfficialPost, on: str) -> bool:
    return (p.date_begin is None or p.date_begin <= on) and (p.date_end is None or on <= p.date_end)


def role_on(posts: list[OfficialPost], on: str) -> str:
    main = [p for p in posts if p.kind in KIND_ORDER and _active(p, on)]
    if not main:
        return ""
    # точні дати важливіші за поточний склад без дат
    main.sort(key=lambda p: (p.date_begin is None and p.source == "kmu", KIND_ORDER[p.kind]))
    p = main[0]
    if p.kind == "mp":
        return "народний депутат"
    return p.title


async def candidates(short: str, on: date) -> list[Resolved]:
    """Усі, хто підходить під «КРАВЧЕНКО О.С.» на дату (чинні на посаді, якщо такі є)."""
    idx = await _index()
    cands = idx.get(key_from_short(short), [])
    day = on.isoformat()
    active = [(o, ps) for o, ps in cands if any(_active(p, day) for p in ps if p.kind in KIND_ORDER)]
    return [Resolved(o.id, o.full_name, role_on(ps, day), o.first_name, o.last_name,
                     o.second_name)
            for o, ps in (active if active else cands)]


async def resolve(short: str, on: date) -> Resolved | None:
    """«КРАВЧЕНКО О.С.» на дату → повне ім'я і посада. None, якщо не впізнали однозначно."""
    pick = await candidates(short, on)
    return pick[0] if len(pick) == 1 else None


def _stem(word: str) -> str:
    w = word.lower()
    return w[:-1] if len(w) > 3 else w


def pick_by_hint(cands: list[Resolved], hint: str) -> Resolved | None:
    """Розрізнити тезок з однаковими ініціалами за текстом поруч («Слово надається Тимошенко Юлії…»,
    «Будь ласка, Юлія Володимирівна»): ім'я і ще прізвище або по батькові рівно одного кандидата."""
    low = hint.lower()

    def has(word: str) -> bool:
        return bool(word) and re.search(rf"\b{re.escape(_stem(word))}", low) is not None
    hits = [r for r in cands if has(r.first_name) and (has(r.last_name) or has(r.second_name))]
    return hits[0] if len(hits) == 1 else None


def main() -> None:
    import asyncio
    import sys

    import httpx

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    async def go() -> None:
        await db.init_db()
        if len(sys.argv) > 1 and sys.argv[1] == "import":
            async with httpx.AsyncClient(timeout=60, follow_redirects=True,
                                         headers={"User-Agent": get_settings().user_agent}) as http:
                print(await import_all(http))
        elif len(sys.argv) > 3 and sys.argv[1] == "resolve":
            print(await resolve(sys.argv[2], date.fromisoformat(sys.argv[3])))
        else:
            print(__doc__)

    asyncio.run(go())


if __name__ == "__main__":
    main()
