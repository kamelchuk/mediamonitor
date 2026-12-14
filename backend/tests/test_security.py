from mm.bot.throttle import Throttle
from mm.config import Settings


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_throttle_bucket():
    c = Clock()
    th = Throttle(burst=3, per_sec=0.5, clock=c)
    assert [th.allow(1) for _ in range(4)] == [True, True, True, False]
    assert th.allow(2)  # інший користувач не страждає
    c.t = 2.0  # +1 жетон
    assert th.allow(1) and not th.allow(1)


def test_throttle_warns_once_a_minute():
    c = Clock()
    th = Throttle(clock=c)
    assert th.should_warn(1) and not th.should_warn(1)
    c.t = 61
    assert th.should_warn(1)


def test_admin_by_id_ignores_username():
    s = Settings(admin_tg_ids="42", admin_usernames="kamelchuk", _env_file=None)
    assert s.is_admin(42, None)
    assert not s.is_admin(7, "kamelchuk")


def test_admin_by_username_fallback():
    s = Settings(admin_tg_ids="", admin_usernames="@KamelChuk", _env_file=None)
    assert s.is_admin(7, "kamelchuk")
    assert not s.is_admin(7, "other")


def test_api_docs_off_by_default():
    from mm.api.main import app
    assert app.docs_url is None and app.openapi_url is None
