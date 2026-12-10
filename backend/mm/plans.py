"""Тарифи. Ціни й ліміти — з погодженої концепції (грудень 2026)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    code: str
    title: str
    price_uah: int
    max_topics: int
    daily_notifications: int | None  # None = без ліміту
    archive_days: int
    telegram: bool      # чи входять Telegram-канали
    digests: bool       # дайджести 9:00 / 18:00


PLANS: dict[str, Plan] = {
    p.code: p
    for p in [
        Plan("start", "Старт", 0, 5, 20, 7, telegram=False, digests=False),
        Plan("personal", "Особистий", 149, 10, None, 30, telegram=True, digests=True),
        Plan("pro", "Профі", 499, 20, None, 365, telegram=True, digests=True),
        Plan("business", "Бізнес", 1490, 50, None, 365, telegram=True, digests=True),
        Plan("agency", "Агенція", 4900, 200, None, 365, telegram=True, digests=True),
    ]
}

DEFAULT_PLAN = "start"


def get_plan(code: str | None) -> Plan:
    return PLANS.get(code or DEFAULT_PLAN, PLANS[DEFAULT_PLAN])
