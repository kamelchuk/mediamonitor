"""Фрагмент навколо згадки з виділенням (HTML для Telegram)."""
import html
import re

from mm.query import FormsMap, TopicQuery, _alt_spans
from mm.text import normalize

_WORD = re.compile(r"\w+(?:'\w+)*", re.UNICODE)


def make_snippet(text: str, q: TopicQuery, forms: FormsMap, width: int = 220) -> str:
    text = normalize(text)
    words = list(_WORD.finditer(text))
    tokens = [m.group(0).lower() for m in words]
    spans: list[tuple[int, int]] = []
    for a in q.alts:
        spans.extend(_alt_spans(a, tokens, forms))
    if not spans:
        cut = text[:width].strip()
        return html.escape(cut + ("…" if len(text) > width else ""))
    hit = set()
    for s, e in spans:
        hit.update(range(s, e + 1))
    first = min(s for s, _ in spans)
    center = words[first].start()
    start = max(0, center - width // 2)
    end = min(len(text), start + width)
    # не рвемо слова
    while start > 0 and text[start - 1].isalnum():
        start -= 1
    while end < len(text) and text[end].isalnum():
        end += 1
    out, pos = [], start
    for i, m in enumerate(words):
        if m.end() <= start or m.start() >= end:
            continue
        out.append(html.escape(text[pos:m.start()]))
        w = html.escape(m.group(0))
        out.append(f"<b>{w}</b>" if i in hit else w)
        pos = m.end()
    out.append(html.escape(text[pos:end]))
    s = "".join(out).strip()
    return ("…" if start > 0 else "") + s + ("…" if end < len(text) else "")
