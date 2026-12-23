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
        from mm.plans import with_implied
        return with_implied({s for s in self.sources.split(",") if s})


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


# ---------- «Зміна позиції і суперечності» ----------

class Person(Base):
    """Публічна особа, за заявами якої стежимо. Спільна для всіх користувачів."""
    __tablename__ = "persons"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    key: Mapped[str] = mapped_column(String(200), unique=True)  # нормалізоване ім'я
    query: Mapped[str] = mapped_column(Text)                    # запит у синтаксисі mm.query
    public: Mapped[bool | None] = mapped_column(Boolean)        # None = ще не перевірено
    backfill_done: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PersonWatch(Base):
    __tablename__ = "person_watches"
    __table_args__ = (UniqueConstraint("user_id", "person_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Statement(Base):
    """Заява особи, витягнута з матеріалу."""
    __tablename__ = "statements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), index=True)
    mention_id: Mapped[str] = mapped_column(ForeignKey("mentions.id", ondelete="CASCADE"), index=True)
    quote: Mapped[str] = mapped_column(Text)
    quote_key: Mapped[str] = mapped_column(String(120), index=True)  # для відсіву передруків
    direct: Mapped[bool] = mapped_column(Boolean, default=False)     # пряма цитата / власний пост
    theme: Mapped[str] = mapped_column(String(200))
    claim: Mapped[str] = mapped_column(Text)
    stance: Mapped[int] = mapped_column(Integer, default=0)          # −2..+2
    conditions: Mapped[str | None] = mapped_column(Text)
    said_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    compared: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PositionAlert(Base):
    """Знайдена можлива зміна позиції або суперечність між двома заявами."""
    __tablename__ = "position_alerts"
    __table_args__ = (UniqueConstraint("old_id", "new_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), index=True)
    old_id: Mapped[int] = mapped_column(ForeignKey("statements.id", ondelete="CASCADE"))
    new_id: Mapped[int] = mapped_column(ForeignKey("statements.id", ondelete="CASCADE"))
    verdict: Mapped[str] = mapped_column(String(24))  # position_change | contradiction
    confidence: Mapped[float] = mapped_column()
    explanation: Mapped[str] = mapped_column(Text)
    after_event: Mapped[str | None] = mapped_column(Text)
    notify: Mapped[bool] = mapped_column(Boolean, default=True)  # False — знайдено в архіві
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class PositionDelivery(Base):
    __tablename__ = "position_deliveries"
    __table_args__ = (UniqueConstraint("alert_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("position_alerts.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feedback: Mapped[int | None] = mapped_column(Integer)


class KV(Base):
    """Дрібний службовий стан (курсори, лічильники)."""
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class PersonScan(Base):
    """Матеріал уже проаналізовано для цієї особи (щоб не платити за повтор)."""
    __tablename__ = "person_scans"
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True)
    mention_id: Mapped[str] = mapped_column(ForeignKey("mentions.id", ondelete="CASCADE"), primary_key=True)


class TermDaily(Base):
    """Скільки матеріалів за день згадували слово чи ім'я (для «Теми дня»).
    day — дата за Києвом YYYY-MM-DD або '24h' для ковзної доби."""
    __tablename__ = "term_daily"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    n: Mapped[int] = mapped_column(Integer)


class RadaDay(Base):
    """День пленарного засідання: проміжок за позначками часу стенограми і відео трансляції
    на каналі «Рада» (для посилань на потрібну хвилину)."""
    __tablename__ = "rada_days"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)  # YYYY-MM-DD за Києвом
    first_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    video_id: Mapped[str | None] = mapped_column(String(20))
    video_dur: Mapped[int | None] = mapped_column(Integer)  # секунд
    video_checked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RadaSitting(Base):
    """Окреме засідання (стенограма) дня: ранкове, вечірнє, позачергове."""
    __tablename__ = "rada_sittings"
    url: Mapped[str] = mapped_column(String(300), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RadaVideo(Base):
    """Усі відео дня на каналі «Рада»: ранкове й вечірнє засідання, частини."""
    __tablename__ = "rada_videos"
    video_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    title: Mapped[str] = mapped_column(String(300))
    dur: Mapped[int | None] = mapped_column(Integer)


# ---------- довідник посадовців (нардепи, уряд, Президент, ОП) ----------

class Official(Base):
    """Посадова особа. Для нардепів id — ідентифікатор Ради (однаковий в усіх скликаннях),
    для решти — від 10 000 000 (див. mm.officials)."""
    __tablename__ = "officials"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    full_name: Mapped[str] = mapped_column(String(200))
    last_name: Mapped[str] = mapped_column(String(80))
    first_name: Mapped[str] = mapped_column(String(80), default="")
    second_name: Mapped[str] = mapped_column(String(80), default="")
    key: Mapped[str] = mapped_column(String(100), index=True)  # «кравченко о.с.»
    photo: Mapped[str | None] = mapped_column(String(300))
    anketa_url: Mapped[str | None] = mapped_column(String(300))
    birthday: Mapped[str | None] = mapped_column(String(10))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OfficialPost(Base):
    __tablename__ = "official_posts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    official_id: Mapped[int] = mapped_column(ForeignKey("officials.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20))   # mps7 | mps8 | mps9 | posts9 | kmu | manual
    kind: Mapped[str] = mapped_column(String(20))     # mp | faction | committee | cabinet | president | op
    title: Mapped[str] = mapped_column(Text)  # назви підкомітетів бувають до 650 знаків
    date_begin: Mapped[str | None] = mapped_column(String(10))  # YYYY-MM-DD
    date_end: Mapped[str | None] = mapped_column(String(10))
    convocation: Mapped[int | None] = mapped_column(Integer)
    district: Mapped[str | None] = mapped_column(String(300))
    party: Mapped[str | None] = mapped_column(String(300))


class Assistant(Base):
    """Помічники-консультанти чинних нардепів (відкриті дані Ради, щоденний знімок)."""
    __tablename__ = "mp_assistants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    official_id: Mapped[int] = mapped_column(Integer, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(120))


class SpeechSpeaker(Base):
    """Хто виголосив виступ зі стенограми (для досьє)."""
    __tablename__ = "speech_speakers"
    mention_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    official_id: Mapped[int] = mapped_column(Integer, index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class OfficialSocial(Base):
    """Офіційні акаунти посадовців у соцмережах (mm/data/socials/*.csv)."""
    __tablename__ = "official_socials"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    official_id: Mapped[int] = mapped_column(Integer, index=True)
    platform: Mapped[str] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(String(500))
    confidence: Mapped[str] = mapped_column(String(20))  # висока | середня
    sources: Mapped[str | None] = mapped_column(String(300))
    wikidata: Mapped[str | None] = mapped_column(String(20))


# ---------- адмінка сайту ----------

class AdminToken(Base):
    """Одноразове посилання входу (login) або відкрита сесія (session). Зберігаємо лише
    sha256 токена: копія бази не дає змоги увійти."""
    __tablename__ = "admin_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # login | session
    tg_id: Mapped[int] = mapped_column(BigInteger, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdminLog(Base):
    """Журнал дій в адмінці."""
    __tablename__ = "admin_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
