"""Telegram-бот. Запуск: python -m mm.bot.main (long polling)."""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from mm import db
from mm.bot import notifier
from mm.bot.handlers import router
from mm.bot.positions import router as positions_router
from mm.bot.throttle import Throttle
from mm.config import get_settings
from mm.search import backend
from mm.services import sync_all_topics

COMMANDS = [
    BotCommand(command="new", description="Нова тема"),
    BotCommand(command="topics", description="Мої теми"),
    BotCommand(command="search", description="Разовий пошук"),
    BotCommand(command="positions", description="Зміна позиції"),
    BotCommand(command="plan", description="Тариф"),
    BotCommand(command="help", description="Довідка"),
]


async def run() -> None:
    s = get_settings()
    if not s.bot_token:
        raise SystemExit("MM_BOT_TOKEN не задано (.env)")
    await db.init_db()
    await backend().ensure_indices()
    await sync_all_topics()
    bot = Bot(s.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    throttle = Throttle(s.bot_rate_burst, s.bot_rate_per_sec, admins=s.is_admin)
    dp.message.outer_middleware(throttle)
    dp.callback_query.outer_middleware(throttle)
    dp.include_router(positions_router)  # раніше за загальний router із fallback
    dp.include_router(router)
    await bot.set_my_commands(COMMANDS)
    asyncio.create_task(notifier.run(bot))
    await dp.start_polling(bot)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run())


if __name__ == "__main__":
    main()
