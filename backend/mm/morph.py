"""Словоформи для запитів: «Кличко» → кличка, кличку, кличком… і транслітерація.

Розгортаємо форми на боці запиту (pymorphy3 з українським словником), тому
OpenSearch не потребує плагінів морфології: індекс зберігає слова як є.
Зайві «неіснуючі» форми безпечні — вони просто ніколи не збігаються.
"""
from functools import lru_cache

import pymorphy3

from mm.text import tokenize

_morph = None


def morph() -> pymorphy3.MorphAnalyzer:
    global _morph
    if _morph is None:
        _morph = pymorphy3.MorphAnalyzer(lang="uk")
    return _morph


# Закінчення для невідомих прізвищ/назв на приголосний (Камельчук, Ковальчук, Метінвест)
_CONSONANT_ENDINGS = ["а", "у", "ові", "ом", "і", "е"]
_VOWELS = set("аеєиіїоуюяь'")


@lru_cache(maxsize=50_000)
def word_forms(word: str) -> tuple[str, ...]:
    w = tokenize(word)[0] if tokenize(word) else word.lower()
    if len(w) < 3 or not w.replace("'", "").isalpha():
        return (w,)
    parses = morph().parse(w)
    # Беремо лише розбори, де саме це слово — початкова форма; інакше «Київ»
    # потягне форми слова «кий».
    own = [p for p in parses if p.normal_form == w] or parses[:1]
    out = {w}
    for p in own:
        gender = p.tag.gender
        for f in p.lexeme:
            if gender and f.tag.gender and f.tag.gender != gender:
                continue  # Зеленський ≠ Зеленська
            out.add(f.word)
    if out == {w} and w[-1] not in _VOWELS and _is_cyrillic(w):
        out.update(w + e for e in _CONSONANT_ENDINGS)
    return tuple(sorted(out))


def _is_cyrillic(w: str) -> bool:
    return any("а" <= ch <= "я" or ch in "іїєґ" for ch in w)


# Офіційна транслітерація (постанова КМУ №55 від 27.01.2010), спрощено.
_TR = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie", "ж": "zh",
    "з": "z", "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ь": "", "ю": "iu", "я": "ia", "'": "",
}
_TR_START = {"є": "ye", "ї": "yi", "й": "y", "ю": "yu", "я": "ya"}


def translit(word: str) -> str:
    w = word.lower()
    out = []
    for i, ch in enumerate(w):
        if i == 0 and ch in _TR_START:
            out.append(_TR_START[ch])
        elif ch == "г" and i > 0 and w[i - 1] == "з":
            out.append("gh")  # Згорани → Zghorany
        else:
            out.append(_TR.get(ch, ch))
    return "".join(out)


def suggest_variants(phrase: str) -> list[str]:
    """Додаткові варіанти для майстра теми: латиницею (Ukrgasbank-стиль)."""
    toks = tokenize(phrase)
    if not toks or not all(_is_cyrillic(t) for t in toks):
        return []
    lat = " ".join(translit(t) for t in toks)
    return [lat.title() if len(toks) > 1 else lat.capitalize()]
