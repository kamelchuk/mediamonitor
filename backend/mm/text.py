"""Нормалізація і токенізація тексту. Має давати ті самі токени, що й аналізатор
`mm_exact` в OpenSearch (standard tokenizer + lowercase + апострофи → ')."""
import re

APOSTROPHES = "’ʼ‘`´ʹ′"
_APOS_RE = re.compile(f"[{APOSTROPHES}]")
_TOKEN_RE = re.compile(r"\w+(?:'\w+)*", re.UNICODE)


def normalize(text: str) -> str:
    return _APOS_RE.sub("'", text or "")


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(normalize(text))]
