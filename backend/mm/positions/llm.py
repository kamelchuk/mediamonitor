"""Виклики Claude: витяг заяв особи з тексту і порівняння двох заяв.

Обидва кроки повертають JSON за схемою (structured outputs), тож розбір
відповіді не залежить від вільного тексту моделі.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Protocol

from mm.config import get_settings

log = logging.getLogger("mm.positions.llm")

VERDICTS = ("consistent", "clarification", "position_change", "contradiction", "not_comparable")

EXTRACT_SYSTEM = """You analyse Ukrainian news texts and social media posts for a media-monitoring service.
Task: find statements made BY one specific person (the target) and describe each one neutrally.

Rules:
- Only statements whose speaker is the target. Ignore what others say about the target.
- A statement must express a position: an opinion, assessment, promise, demand or claim about a policy or issue. Skip greetings, pure facts of schedule ("met with", "visited"), and condolences.
- quote: copy the words exactly as they appear in the text (original language), at most 400 characters. If the text only paraphrases the target, copy the paraphrase sentence.
- direct: true only if the quote is the target's own words in quotation marks, or the text is the target's own post. Paraphrase by a journalist = false.
- theme: the specific question the statement takes a side on, in Ukrainian, 2-8 words, phrased neutrally (e.g. "зниження віку мобілізації", "вибори під час війни").
- claim: one neutral Ukrainian sentence: what the target says about the theme. No evaluation of the target.
- stance: the target's position on the theme from -2 (strongly against) to 2 (strongly for); 0 if neutral or unclear.
- conditions: conditions or caveats the target attaches ("лише після закінчення війни"), or null.
- said_on: if the text says the statement was made on an earlier date than publication (e.g. "ще у 2023 році заявляв"), that date as YYYY-MM-DD (use the first day of the month/year if only those are known); otherwise null.
- public_figure: whether the target is a public figure (politician, official, public servant, party/organisation leader, well-known public persona). Private individuals: false, and return no statements.
- If the text mentions a different person with the same name, return no statements.
Return at most 5 statements, most significant first. Return an empty list when there are none."""

COMPARE_SYSTEM = """You compare statements made by one public figure at different times, for a media-monitoring service that warns subscribers about possible changes of position.
You get one NEW statement and a numbered list of EARLIER statements by the same person.

1. Pick the single earlier statement that is about the same specific question as the new one (prior_id). If none is about the same question, prior_id = null and verdict = "not_comparable".
2. Classify the pair:
- "consistent": same position.
- "clarification": same position with added detail or conditions, or a narrower/wider scope.
- "position_change": the person now holds a clearly different position on the same question (e.g. was against, now for), whether or not they acknowledge it.
- "contradiction": the two statements cannot both be true or sincerely held at the same time and the person does not acknowledge any change (e.g. "we never promised X" vs an earlier "we promise X").
- "not_comparable": different questions, different conditions, sarcasm, quoting someone else, or too vague to tell.
3. confidence: 0..1, how sure you are of the verdict. Be conservative: a wrong accusation of inconsistency harms a real person. Differences in wording, emphasis or tone are not a change. When the earlier conditions no longer hold (e.g. a war started), a change is still a change, but describe the event in after_event.
4. explanation: one or two neutral Ukrainian sentences describing the difference factually, without judging the person (no "збрехав", "лицемір" and similar).
5. after_event: if the texts mention an event between the two statements that may explain the change, name it briefly in Ukrainian; otherwise null."""

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "public_figure": {"type": "boolean"},
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string"},
                    "direct": {"type": "boolean"},
                    "theme": {"type": "string"},
                    "claim": {"type": "string"},
                    "stance": {"type": "integer", "enum": [-2, -1, 0, 1, 2]},
                    "conditions": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "said_on": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                },
                "required": ["quote", "direct", "theme", "claim", "stance", "conditions", "said_on"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["public_figure", "statements"],
    "additionalProperties": False,
}

COMPARE_SCHEMA = {
    "type": "object",
    "properties": {
        "prior_id": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "confidence": {"type": "number"},
        "explanation": {"type": "string"},
        "after_event": {"anyOf": [{"type": "string"}, {"type": "null"}]},
    },
    "required": ["prior_id", "verdict", "confidence", "explanation", "after_event"],
    "additionalProperties": False,
}


@dataclass
class Extracted:
    quote: str
    direct: bool
    theme: str
    claim: str
    stance: int
    conditions: str | None
    said_on: str | None


@dataclass
class Extraction:
    public_figure: bool
    statements: list[Extracted]


@dataclass
class Comparison:
    prior_id: int | None
    verdict: str
    confidence: float
    explanation: str
    after_event: str | None


@dataclass
class StatementView:
    """Те, що бачить модель під час порівняння."""
    id: int
    date: str
    quote: str
    claim: str
    theme: str
    stance: int
    conditions: str | None
    direct: bool

    def render(self) -> str:
        lines = [f"[{self.id}] {self.date} · тема: {self.theme} · позиція {self.stance:+d}"
                 + (" · пряма цитата" if self.direct else " · переказ"),
                 f"Цитата: {self.quote}", f"Суть: {self.claim}"]
        if self.conditions:
            lines.append(f"Умови: {self.conditions}")
        return "\n".join(lines)


class LLM(Protocol):
    async def extract(self, person: str, title: str, text: str, published: str) -> Extraction | None: ...
    async def compare(self, person: str, new: StatementView,
                      earlier: list[StatementView]) -> Comparison | None: ...


def _clip_stance(v) -> int:
    try:
        return max(-2, min(2, int(v)))
    except (TypeError, ValueError):
        return 0


def parse_extraction(data: dict) -> Extraction:
    out = []
    for st in data.get("statements") or []:
        quote = (st.get("quote") or "").strip()
        theme = (st.get("theme") or "").strip()
        if not quote or not theme:
            continue
        out.append(Extracted(quote=quote[:600], direct=bool(st.get("direct")), theme=theme[:200],
                             claim=(st.get("claim") or "").strip(), stance=_clip_stance(st.get("stance")),
                             conditions=(st.get("conditions") or None), said_on=st.get("said_on") or None))
    return Extraction(public_figure=bool(data.get("public_figure")), statements=out[:5])


def parse_comparison(data: dict) -> Comparison:
    verdict = data.get("verdict")
    if verdict not in VERDICTS:
        verdict = "not_comparable"
    try:
        conf = max(0.0, min(1.0, float(data.get("confidence") or 0)))
    except (TypeError, ValueError):
        conf = 0.0
    pid = data.get("prior_id")
    return Comparison(prior_id=pid if isinstance(pid, int) else None, verdict=verdict, confidence=conf,
                      explanation=(data.get("explanation") or "").strip(),
                      after_event=data.get("after_event") or None)


# Моделі, для яких вмикаємо серверний запасний варіант на випадок помилкової відмови.
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5")


class ClaudeLLM:
    def __init__(self, api_key: str | None = None) -> None:
        import anthropic  # імпорт тут: без ключа модуль не потрібен
        st = get_settings()
        self.client = anthropic.AsyncAnthropic(api_key=api_key or st.anthropic_api_key or None,
                                               timeout=120.0, max_retries=3)
        self.extract_model = st.positions_extract_model
        self.compare_model = st.positions_compare_model

    async def _json(self, model: str, system: str, user: str, schema: dict, effort: str,
                    max_tokens: int) -> dict | None:
        kw = dict(model=model, max_tokens=max_tokens, system=system,
                  messages=[{"role": "user", "content": user}],
                  output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}})
        if model in _FALLBACK_MODELS:
            resp = await self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            resp = await self.client.messages.create(**kw)
        if resp.stop_reason in ("refusal", "max_tokens"):
            log.warning("model stop_reason=%s request=%s", resp.stop_reason, getattr(resp, "_request_id", ""))
            return None
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if not text:
            return None
        return json.loads(text)

    async def extract(self, person: str, title: str, text: str, published: str) -> Extraction | None:
        user = (f"Target person: {person}\nPublication date: {published}\n\n"
                f"<title>{title}</title>\n<text>\n{text}\n</text>")
        data = await self._json(self.extract_model, EXTRACT_SYSTEM, user, EXTRACT_SCHEMA,
                                effort="low", max_tokens=8000)
        return parse_extraction(data) if data is not None else None

    async def compare(self, person: str, new: StatementView,
                      earlier: list[StatementView]) -> Comparison | None:
        user = (f"Person: {person}\n\nNEW statement:\n{new.render()}\n\nEARLIER statements:\n\n"
                + "\n\n".join(e.render() for e in earlier))
        data = await self._json(self.compare_model, COMPARE_SYSTEM, user, COMPARE_SCHEMA,
                                effort="medium", max_tokens=8000)
        return parse_comparison(data) if data is not None else None
