import asyncio

from sqlalchemy import text

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mm.config import get_settings
from mm.models import Base

_engine = None
_sessionmaker = None


def engine():
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    return _engine


def session() -> AsyncSession:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(engine(), expire_on_commit=False)
    return _sessionmaker()


# Прості міграції для вже створених таблиць (create_all не додає нові колонки).
# ALTER TABLE бере ексклюзивний замок навіть з IF NOT EXISTS і стає в чергу за відкритою
# транзакцією колектора, зупиняючи всі сервіси, тому виконуємо його лише коли колонки немає.
MIGRATIONS = [
    ("sources", "backfill_done", "BOOLEAN DEFAULT FALSE"),
    ("sources", "backfill_reached", "TIMESTAMPTZ"),
    ("sources", "backfill_count", "INTEGER DEFAULT 0"),
]


async def init_db() -> None:
    """Створити таблиці. Кілька сервісів стартують одночасно, тому в Postgres
    беремо advisory-lock, щоб create_all виконував лише один із них."""
    async with engine().begin() as conn:
        if conn.dialect.name == "postgresql":
            await conn.execute(text("SELECT pg_advisory_xact_lock(727274)"))
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "postgresql":
            for table, column, ddl in MIGRATIONS:
                exists = await conn.scalar(text(
                    "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                    "AND table_name = :t AND column_name = :c"), {"t": table, "c": column})
                if not exists:
                    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}"))


def main() -> None:
    asyncio.run(init_db())
    print("БД готова")


if __name__ == "__main__":
    main()
