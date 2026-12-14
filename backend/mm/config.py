"""Налаштування з оточення (.env). Секрети — тільки тут, ніколи в коді."""
import logging
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="MM_", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./mediamonitor.db"
    opensearch_url: str = "http://localhost:9200"
    opensearch_user: str | None = None
    opensearch_password: str | None = None
    index_prefix: str = "mm"

    bot_token: str = ""
    site_url: str = "https://mediamonitor.org.ua"
    admin_tg_ids: str = ""        # Telegram ID адміністраторів через кому (рекомендовано)
    admin_usernames: str = ""     # запасний варіант, лише якщо admin_tg_ids порожнє
    api_docs: bool = False        # /docs, /redoc, /openapi.json в API (лише для розробки)
    bot_rate_burst: int = 6       # антифлуд бота: скільки повідомлень поспіль
    bot_rate_per_sec: float = 0.5  # і з якою швидкістю відновлюється запас

    user_agent: str = "MediaMonitorBot/0.1 (+https://mediamonitor.org.ua/bot)"
    collector_concurrency: int = 16
    rss_interval_sec: int = 300        # як часто опитувати RSS за замовчуванням
    telegram_interval_sec: int = 180   # як часто опитувати канали
    fetch_full_text: bool = True       # тягнути повний текст статті для індексу
    notify_interval_sec: int = 20
    # Bluesky: окремий акаунт + App Password (Settings → Privacy and security → App passwords)
    youtube_api_key: str = ""  # YouTube Data API v3: час відео засідань Ради
    bsky_handle: str = ""
    bsky_app_password: str = ""
    bsky_pds: str = "https://bsky.social"
    bsky_interval_sec: int = 600
    # Threads: токен застосунку Meta з дозволом threads_keyword_search
    threads_access_token: str = ""
    threads_api_base: str = "https://graph.threads.net/v1.0"
    threads_daily_budget: int = 2000
    # архів: на скільки днів назад дозавантажувати (впливає на диск!)
    backfill_days_telegram: int = 90
    backfill_days_media: int = 30
    backfill_concurrency: int = 6
    backfill_host_delay_sec: float = 2.0
    backfill_max_per_site: int = 3000
    # «Зміна позиції»: витяг заяв і порівняння через Claude API
    anthropic_api_key: str = ""
    positions_extract_model: str = "claude-opus-5-5"
    positions_compare_model: str = "claude-opus-5-5"
    positions_daily_calls: int = 600     # стеля викликів моделі на добу
    positions_interval_sec: int = 120
    positions_backfill_days: int = 90
    positions_backfill_max: int = 40     # скільки архівних матеріалів аналізувати на нову особу
    positions_min_gap_days: int = 3      # порівнюємо лише із заявами, старшими за N днів
    digest_hours: str = "9,18"         # години дайджесту (Київ)
    timezone: str = "Europe/Kyiv"

    @property
    def admin_ids(self) -> set[int]:
        return {int(x) for x in self.admin_tg_ids.split(",") if x.strip()}

    def is_admin(self, tg_id: int, username: str | None) -> bool:
        """Адмін за Telegram ID (ID не змінюється). Якщо MM_ADMIN_TG_IDS задано, username
        не враховуються: username можна змінити, і його може зайняти інша людина."""
        if self.admin_ids:
            return tg_id in self.admin_ids
        names = {x.strip().lstrip("@").lower() for x in self.admin_usernames.split(",") if x.strip()}
        if username and username.lower() in names:
            logging.getLogger(__name__).warning(
                "адмін за username @%s: задайте MM_ADMIN_TG_IDS=%s у .env", username, tg_id)
            return True
        return False


@lru_cache
def get_settings() -> Settings:
    return Settings()
