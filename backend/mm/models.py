"""Таблиці: користувачі, теми, джерела, згадки, доставки."""
from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(128))
    plan: Mapped[str] = mapped_column(String(16), default="start")
    plan_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)  # користувач заблокував бота
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    topics: Mapped[list["Topic"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    query: Mapped[str] = mapped_column(Text)          # запит у синтаксисі mm.query
    forms_json: Mapped[str | None] = mapped_column(Text)  # підтверджені словоформи (JSON)
    sources: Mapped[str] = mapped_column(String(64), default="media,telegram,youtube,bluesky,threads")
    mode: Mapped[str] = mapped_column(String(16), default="instant")  # instant | digest
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="topics")

    @property
    def source_kinds(self) -> set[str]:
        return {s for s in self.sources.split(",") if s}


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # rss | sitemap | telegram | youtube | bluesky | threads
    url: Mapped[str] = mapped_column(String(500), unique=True)  # для telegram — handle каналу
    name: Mapped[str] = mapped_column(String(200))
    region: Mapped[str | None] = mapped_column(String(64))
    quality: Mapped[str | None] = mapped_column(String(32))  # imi_white | nrada | risky ...
    interval_sec: Mapped[int | None] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    etag: Mapped[str | None] = mapped_column(String(200))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    last_checked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ok: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    errors_in_row: Mapped[int] = mapped_column(Integer, default=0)
    # дозавантаження архіву (mm.collector.backfill)
    backfill_done: Mapped[bool] = mapped_column(Boolean, default=False)
    backfill_reached: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    backfill_count: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def media_kind(self) -> str:
        return "media" if self.kind in ("rss", "sitemap") else self.kind


class Mention(Base):
    """Знайдений матеріал (стаття або пост). Повний текст живе в OpenSearch."""
    __tablename__ = "mentions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # sha1(url)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str] = mapped_column(Text)
    snippet: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Delivery(Base):
    """Збіг «тема ↔ згадка» і факт відправки користувачу."""
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("topic_id", "mention_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    mention_id: Mapped[str] = mapped_column(ForeignKey("mentions.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    skipped: Mapped[bool] = mapped_column(Boolean, default=False)  # ліміт тарифу тощо
    feedback: Mapped[int | None] = mapped_column(Integer)  # 1 = 👍, -1 = 👎
