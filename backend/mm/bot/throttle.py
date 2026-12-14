"""Антифлуд бота: «відро жетонів» на кожного користувача.

Кожне повідомлення чи натискання кнопки забирає жетон; жетони відновлюються з часом.
Коли запас вичерпано, оновлення мовчки відкидається (одне попередження на хвилину).
"""
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

WARN = "Забагато запитів поспіль. Зачекайте кілька секунд і спробуйте ще раз."


class Throttle(BaseMiddleware):
    def __init__(self, burst: int = 6, per_sec: float = 0.5, admins: Callable[[int, str | None], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.burst, self.per_sec, self.admins, self.clock = burst, per_sec, admins, clock
        self._buckets: dict[int, tuple[float, float]] = {}  # tg_id -> (жетони, коли оновлено)
        self._warned: dict[int, float] = {}

    def allow(self, uid: int) -> bool:
        now = self.clock()
        tokens, at = self._buckets.get(uid, (float(self.burst), now))
        tokens = min(float(self.burst), tokens + (now - at) * self.per_sec)
        if len(self._buckets) > 50_000:  # не тримаємо в пам'яті давно неактивних
            self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 600}
        if tokens < 1:
            self._buckets[uid] = (tokens, now)
            return False
        self._buckets[uid] = (tokens - 1, now)
        return True

    def should_warn(self, uid: int) -> bool:
        now = self.clock()
        if now - self._warned.get(uid, -1e9) < 60:
            return False
        self._warned[uid] = now
        return True

    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        user = getattr(event, "from_user", None)
        if user is None or (self.admins and self.admins(user.id, user.username)) or self.allow(user.id):
            return await handler(event, data)
        if self.should_warn(user.id):
            if isinstance(event, CallbackQuery):
                await event.answer(WARN, show_alert=False)
            elif isinstance(event, Message):
                await event.answer(WARN)
        elif isinstance(event, CallbackQuery):
            await event.answer()
        return None
