"""Мова запитів теми.

  Кличко                       — слово в усіх відмінках
  Віталій Кличко               — обидва слова поруч (до 2 слів між ними, будь-який порядок)
  "Київська міська рада"       — точна фраза, без відмінків
  Укргазбанк, Ukrgasbank       — кома, новий рядок, «|» або «АБО» = будь-який варіант
  Шевченко -Тарас -кобзар      — мінус-слова: матеріал із ними відкидається
"""
import json
import re
from dataclasses import dataclass, field

from mm.morph import word_forms
from mm.text import normalize, tokenize

SLOP = 2
_ALT_SPLIT = re.compile(r"\s*(?:,|;|\n|\|| АБО | або | OR )\s*")
_EXCL_RE = re.compile(r'(?:(?<=\s)|^)-(?:"([^"]+)"|(\S+))')
_QUOTES = '"«»“”„'


@dataclass
class Alt:
    words: list[str]
    exact: bool = False


@dataclass
class TopicQuery:
    alts: list[Alt] = field(default_factory=list)
    exclude: list[Alt] = field(default_factory=list)

    def all_words(self) -> list[str]:
        seen: list[str] = []
        for a in self.alts + self.exclude:
            if a.exact:
                continue
            for w in a.words:
                if w not in seen:
                    seen.append(w)
        return seen


def _unify_quotes(s: str) -> str:
    for q in _QUOTES:
        s = s.replace(q, '"')
    return s


def parse(raw: str) -> TopicQuery:
    s = _unify_quotes(normalize(raw)).strip()
    q = TopicQuery()
    for m in _EXCL_RE.finditer(s):
        phrase, word = m.group(1), m.group(2)
        toks = tokenize(phrase or word)
        if toks:
            q.exclude.append(Alt(toks, exact=bool(phrase)))
    s = _EXCL_RE.sub(" ", s)
    for part in _ALT_SPLIT.split(s):
        part = part.strip()
        if not part:
            continue
        exact = part.startswith('"') and part.endswith('"') and len(part) > 1
        toks = tokenize(part)
        if toks:
            q.alts.append(Alt(toks, exact=exact))
    return q


FormsMap = dict[str, list[str]]


def build_forms(q: TopicQuery, confirmed: FormsMap | None = None) -> FormsMap:
    confirmed = confirmed or {}
    return {w: confirmed.get(w) or list(word_forms(w)) for w in q.all_words()}


def forms_to_json(forms: FormsMap) -> str:
    return json.dumps(forms, ensure_ascii=False)


def forms_from_json(s: str | None) -> FormsMap:
    return json.loads(s) if s else {}


# ---------- OpenSearch ----------

FIELD = "content"  # заголовок + текст, аналізатор mm_exact


def _alt_clause(a: Alt, forms: FormsMap, field_name: str = FIELD) -> dict:
    variants = [[w] if a.exact else forms.get(w, [w]) for w in a.words]
    if len(variants) == 1:
        return {"terms": {field_name: variants[0]}}
    return {
        "span_near": {
            "clauses": [
                {"span_or": {"clauses": [{"span_term": {field_name: v}} for v in vs]}}
                for vs in variants
            ],
            "slop": 0 if a.exact else SLOP,
            "in_order": a.exact,
        }
    }


def to_opensearch(q: TopicQuery, forms: FormsMap, kinds: set[str] | None = None) -> dict:
    should = [_alt_clause(a, forms) for a in q.alts]
    query: dict = {"bool": {"should": should, "minimum_should_match": 1}}
    if q.exclude:
        query["bool"]["must_not"] = [_alt_clause(a, forms) for a in q.exclude]
    if kinds:
        query["bool"]["filter"] = [{"terms": {"kind": sorted(kinds)}}]
    return query


# ---------- Локальна перевірка (тести, режим без OpenSearch, підсвітка) ----------

def _positions(tokens: list[str], variants: set[str]) -> list[int]:
    return [i for i, t in enumerate(tokens) if t in variants]


def _alt_spans(a: Alt, tokens: list[str], forms: FormsMap) -> list[tuple[int, int]]:
    variants = [{w} if a.exact else set(forms.get(w, [w])) for w in a.words]
    pos_lists = [_positions(tokens, v) for v in variants]
    if any(not p for p in pos_lists):
        return []
    n = len(variants)
    spans = []
    if a.exact:
        for start in pos_lists[0]:
            if all(start + k < len(tokens) and tokens[start + k] in variants[k] for k in range(n)):
                spans.append((start, start + n - 1))
        return spans
    if n == 1:
        return [(p, p) for p in pos_lists[0]]
    window = n - 1 + SLOP
    for start in pos_lists[0]:
        chosen = [start]
        for pl in pos_lists[1:]:
            near = [p for p in pl if abs(p - start) <= window and p not in chosen]
            if not near:
                break
            chosen.append(min(near, key=lambda p: abs(p - start)))
        else:
            if max(chosen) - min(chosen) <= window:
                spans.append((min(chosen), max(chosen)))
    return spans


def match_tokens(q: TopicQuery, tokens: list[str], forms: FormsMap) -> list[tuple[int, int]]:
    """Повертає позиції збігів (порожньо, якщо матеріал не підходить)."""
    if any(_alt_spans(e, tokens, forms) for e in q.exclude):
        return []
    spans: list[tuple[int, int]] = []
    for a in q.alts:
        spans.extend(_alt_spans(a, tokens, forms))
    return sorted(set(spans))


def matches(q: TopicQuery, text: str, forms: FormsMap) -> bool:
    return bool(match_tokens(q, tokenize(text), forms))
