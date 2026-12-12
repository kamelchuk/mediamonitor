"""Оформлення карток згадок."""
import html
from datetime import datetime
from zoneinfo import ZoneInfo

from mm.config import get_settings
from mm.models import Mention, Source
from mm.plans import KIND_ICONS
from mm.query import FormsMap, TopicQuery
from mm.snippet import make_snippet

MONTHS = ["січ.", "лют.", "бер.", "квіт.", "трав.", "черв.", "лип.", "серп.", "вер.", "жовт.",
          "лист.", "груд."]


def fmt_dt(dt: datetime) -> str:
    local = dt.astimezone(ZoneInfo(get_settings().timezone))
    return f"{local.day} {MONTHS[local.month - 1]}, {local:%H:%M}"


def mention_card(m: Mention, src: Source, q: TopicQuery, forms: FormsMap,
                 topic_title: str | None = None, video: str | None = None) -> str:
    icon = KIND_ICONS.get(src.media_kind, "📰")
    parts = []
    if topic_title:
        parts.append(f"🔔 <b>{html.escape(topic_title)}</b>")
    parts.append(f'<a href="{html.escape(m.url)}">{html.escape(m.title)}</a>')
    snip = make_snippet(f"{m.title}. {m.snippet or ''}", q, forms)
    if snip and src.media_kind == "media" or len(m.title) < len(m.snippet or ""):
        parts.append(snip)
    parts.append(f"{icon} {html.escape(src.name)} · {fmt_dt(m.published_at)}")
    if video:
        parts.append(f'▶️ <a href="{html.escape(video)}">Дивитися у відео засідання</a>')
    return "\n".join(parts)


def short_line(m: Mention, src: Source, video: str | None = None) -> str:
    tail = f' · <a href="{html.escape(video)}">▶️ відео</a>' if video else ""
    return (f'• <a href="{html.escape(m.url)}">{html.escape(m.title[:120])}</a> '
            f"— {html.escape(src.name)}, {fmt_dt(m.published_at)}{tail}")
