"""Тарифи. Ціни й ліміти — з погодженої концепції (грудень 2026)."""
from dataclasses import dataclass


# Типи джерел. bluesky і threads — пошук за словами по всій мережі.
ALL_KINDS: tuple[str, ...] = ("media", "telegram", "youtube", "bluesky", "threads")
KIND_LABELS = {"media": "Онлайн-ЗМІ", "telegram": "Telegram", "youtube": "YouTube",
               "bluesky": "Bluesky", "threads": "Threads"}
KIND_ICONS = {"media": "📰", "telegram": "✈️", "youtube": "▶️", "bluesky": "🦋", "threads": "🧵"}


@dataclass(frozen=True)
class Plan:
    code: str
    title: str
    price_uah: int
    max_topics: int
    daily_notifications: int | None  # None = без ліміту
    archive_days: int
    kinds: tuple[str, ...]  # які типи джерел входять у тариф
    digests: bool           # дайджести 9:00 / 18:00
    persons: int = 0        # «Зміна позиції»: скільки осіб можна відстежувати

    @property
    def telegram(self) -> bool:
        return "telegram" in self.kinds


PLANS: dict[str, Plan] = {
    p.code: p
    for p in [
        Plan("start", "Старт", 0, 5, 20, 7, ("media",), digests=False),
        Plan("personal", "Особистий", 149, 10, None, 30, ("media", "telegram"), digests=True),
        Plan("pro", "Профі", 499, 20, None, 365, ALL_KINDS, digests=True, persons=2),
        Plan("business", "Бізнес", 1490, 50, None, 365, ALL_KINDS, digests=True, persons=10),
        Plan("agency", "Агенція", 4900, 200, None, 365, ALL_KINDS, digests=True, persons=50),
    ]
}

DEFAULT_PLAN = "start"


def get_plan(code: str | None) -> Plan:
    return PLANS.get(code or DEFAULT_PLAN, PLANS[DEFAULT_PLAN])


def min_plan_for(kind: str) -> Plan:
    return next(p for p in PLANS.values() if kind in p.kinds)
