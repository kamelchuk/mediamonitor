"""Сервіс «Зміна позиції». Запуск: python -m mm.positions.worker"""
import asyncio
import logging

from mm import db
from mm.config import get_settings
from mm.positions.service import Pipeline

log = logging.getLogger("mm.positions")


async def run() -> None:
    st = get_settings()
    await db.init_db()
    if not st.anthropic_api_key:
        log.warning("MM_ANTHROPIC_API_KEY не задано: «Зміна позиції» вимкнена")
        while True:  # не падаємо, щоб docker не перезапускав сервіс по колу
            await asyncio.sleep(3600)
    from mm.positions.llm import ClaudeLLM
    pipe = Pipeline(ClaudeLLM())
    log.info("positions enabled: extract=%s compare=%s budget=%d/day",
             st.positions_extract_model, st.positions_compare_model, st.positions_daily_calls)
    while True:
        try:
            await pipe.cycle()
        except Exception:  # noqa: BLE001
            log.exception("positions cycle failed")
        await asyncio.sleep(st.positions_interval_sec)


SAMPLE = ("Віталій Кличко заявив журналістам: «Я переконаний, що вибори під час війни проводити не можна, "
          "спершу треба забезпечити безпеку людей»." )


async def selftest() -> None:
    """Перевірити ключ і схеми одним викликом кожного кроку (без запису в БД)."""
    from mm.positions.llm import ClaudeLLM, StatementView
    llm = ClaudeLLM()
    ex = await llm.extract("Віталій Кличко", "Кличко про вибори", SAMPLE, "2026-12-10")
    print("extract:", ex)
    if ex and ex.statements:
        st = ex.statements[0]
        new = StatementView(2, "2026-12-10", "Вибори треба провести вже навесні", "Підтримує вибори навесні",
                            st.theme, 2, None, True)
        old = StatementView(1, "2026-10-01", st.quote, st.claim, st.theme, st.stance, st.conditions, True)
        print("compare:", await llm.compare("Віталій Кличко", new, [old]))


def main() -> None:
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(selftest() if "--selftest" in sys.argv else run())


if __name__ == "__main__":
    main()
