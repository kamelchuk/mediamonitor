"""Розбір RSS/Atom, news-sitemap і веб-версії Telegram-каналів (t.me/s/<канал>)."""
from __future__ import annotations

import calendar
import hashlib
import html as htmlmod
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

import feedparser
from selectolax.lexbor import LexborHTMLParser as HTMLParser


@dataclass
class Item:
    url: str
    title: str
    text: str
    published_at: datetime

    @property
    def id(self) -> str:
        return doc_id(self.url)


def doc_id(url: str) -> str:
    return hashlib.sha1(canonical_url(url).encode()).hexdigest()


_UTM = re.compile(r"([?&])(utm_[^=&]+|fbclid|gclid|ref)=[^&#]*")


def canonical_url(url: str) -> str:
    u = _UTM.sub(r"\1", url.strip()).replace("?&", "?").rstrip("?&")
    return u.split("#")[0]


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def strip_html(s: str) -> str:
    return _WS.sub(" ", htmlmod.unescape(_TAG.sub(" ", s or ""))).strip()


def _dt(struct) -> datetime | None:
    if not struct:
        return None
    return datetime.fromtimestamp(calendar.timegm(struct), tz=timezone.utc)


def parse_feed(data: bytes, now: datetime | None = None) -> list[Item]:
    now = now or datetime.now(timezone.utc)
    feed = feedparser.parse(data)
    items = []
    for e in feed.entries:
        url = e.get("link")
        title = strip_html(e.get("title", ""))
        if not url or not title:
            continue
        body = ""
        if e.get("content"):
            body = " ".join(c.get("value", "") for c in e.content)
        body = strip_html(body or e.get("summary", "") or e.get("media_description", ""))
        published = _dt(e.get("published_parsed") or e.get("updated_parsed")) or now
        items.append(Item(canonical_url(url), title, body, min(published, now)))
    return items


_NS = {
    "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "news": "http://www.google.com/schemas/sitemap-news/0.9",
}


def parse_news_sitemap(data: bytes, now: datetime | None = None) -> list[Item]:
    now = now or datetime.now(timezone.utc)
    root = ET.fromstring(data)
    items = []
    for u in root.findall("sm:url", _NS):
        loc = u.findtext("sm:loc", default="", namespaces=_NS).strip()
        title = u.findtext("news:news/news:title", default="", namespaces=_NS).strip()
        date = (u.findtext("news:news/news:publication_date", default="", namespaces=_NS)
                or u.findtext("sm:lastmod", default="", namespaces=_NS)).strip()
        if not loc:
            continue
        try:
            published = datetime.fromisoformat(date.replace("Z", "+00:00")) if date else now
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
        except ValueError:
            published = now
        items.append(Item(canonical_url(loc), title, "", min(published, now)))
    return items


def parse_telegram_page(html: str, handle: str) -> list[Item]:
    """Публічна веб-версія каналу: https://t.me/s/<handle> (останні ~20 постів)."""
    tree = HTMLParser(html)
    items = []
    for msg in tree.css("div.tgme_widget_message[data-post]"):
        post = msg.attributes.get("data-post") or ""
        text_node = msg.css_first(".tgme_widget_message_text")
        if text_node is None:
            continue  # фото/відео без підпису — немає що шукати
        for br in text_node.css("br"):
            br.replace_with("\n")
        text = _WS.sub(" ", text_node.text(separator=" ")).strip()
        if not text:
            continue
        t = msg.css_first("time[datetime]")
        try:
            published = datetime.fromisoformat(t.attributes["datetime"]) if t else None
        except (ValueError, KeyError):
            published = None
        published = (published or datetime.now(timezone.utc)).astimezone(timezone.utc)
        first_line = text.split(". ")[0]
        title = first_line[:140] + ("…" if len(first_line) > 140 else "")
        items.append(Item(f"https://t.me/{post}", title, text, published))
    return items


def extract_article_text(html: str, url: str) -> str:
    """Повний текст статті для індексу (користувачу показуємо лише фрагмент)."""
    import trafilatura

    return trafilatura.extract(html, url=url, include_comments=False,
                               include_tables=False, favor_recall=True) or ""


def telegram_post_id(url: str) -> int | None:
    try:
        return int(url.rstrip("/").rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return None


@dataclass
class SitemapEntry:
    loc: str
    lastmod: datetime | None
    is_index: bool


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_sitemap(data: bytes) -> list[SitemapEntry]:
    """Звичайний sitemap або sitemap index: посилання і дати зміни."""
    root = ET.fromstring(data)
    is_index = root.tag.endswith("sitemapindex")
    tag = "sm:sitemap" if is_index else "sm:url"
    out = []
    for node in root.findall(tag, _NS):
        loc = (node.findtext("sm:loc", default="", namespaces=_NS) or "").strip()
        if not loc:
            continue
        lastmod = _parse_dt(node.findtext("sm:lastmod", default=None, namespaces=_NS)
                            or node.findtext("news:news/news:publication_date", default=None,
                                             namespaces=_NS))
        out.append(SitemapEntry(loc, lastmod, is_index))
    return out


def extract_article(html: str, url: str) -> tuple[str, str, datetime | None]:
    """(заголовок, текст, дата публікації) для архівних статей."""
    import trafilatura

    doc = trafilatura.bare_extraction(html, url=url, with_metadata=True, favor_recall=True)
    if not doc:
        return "", "", None
    if not isinstance(doc, dict):
        doc = doc.as_dict()
    return doc.get("title") or "", doc.get("text") or "", _parse_dt(doc.get("date"))
