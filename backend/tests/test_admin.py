"""Адмінка: вхід лише для адміна за одноразовим посиланням, тарифи, джерела."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from mm import admin, db, services
from mm.config import get_settings
from mm.models import AdminToken, Source, User

BOSS = 42


@pytest.fixture
async def api(monkeypatch):
    from mm.api.main import app
    from mm.models import Base
    async with db.engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await db.init_db()
    monkeypatch.setattr(get_settings(), "admin_tg_ids", str(BOSS))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as cl:
        yield cl


async def _login(api) -> dict:
    token = (await admin.create_login_link(BOSS)).split("#")[1]
    r = await api.post("/admin/login", json={"token": token})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['session']}"}


async def test_everything_needs_session(api):
    for method, path in [("GET", "/admin/overview"), ("GET", "/admin/users"), ("GET", "/admin/sources"),
                         ("GET", "/admin/log"), ("POST", "/admin/sources"), ("POST", "/admin/users/1/plan"),
                         ("POST", "/admin/sources/1/active")]:
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            assert (await api.request(method, path, headers=headers, json={})).status_code == 401, path


async def test_login_link_is_single_use(api):
    token = (await admin.create_login_link(BOSS)).split("#")[1]
    assert (await api.post("/admin/login", json={"token": token})).status_code == 200
    assert (await api.post("/admin/login", json={"token": token})).status_code == 401
    # токен входу сам по собі не є сесією
    t2 = (await admin.create_login_link(BOSS)).split("#")[1]
    assert (await api.get("/admin/overview", headers={"Authorization": f"Bearer {t2}"})).status_code == 401


async def test_new_link_cancels_previous_and_expires(api):
    old = (await admin.create_login_link(BOSS)).split("#")[1]
    new = (await admin.create_login_link(BOSS)).split("#")[1]
    assert (await api.post("/admin/login", json={"token": old})).status_code == 401
    async with db.session() as s:
        await s.execute(update(AdminToken).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await s.commit()
    assert (await api.post("/admin/login", json={"token": new})).status_code == 401


async def test_logout_and_revoked_admin(api, monkeypatch):
    h = await _login(api)
    assert (await api.get("/admin/overview", headers=h)).status_code == 200
    monkeypatch.setattr(get_settings(), "admin_tg_ids", "7")
    assert (await api.get("/admin/overview", headers=h)).status_code == 401
    monkeypatch.setattr(get_settings(), "admin_tg_ids", str(BOSS))
    await api.post("/admin/logout", headers=h)
    assert (await api.get("/admin/overview", headers=h)).status_code == 401


async def test_change_plan(api):
    u = await services.get_or_create_user(100, "olena", "Олена")
    boss = await services.get_or_create_user(BOSS, "boss")
    h = await _login(api)
    r = await api.post(f"/admin/users/{u.id}/plan", headers=h, json={"plan": "pro", "days": 30})
    assert r.status_code == 200
    row = (await api.get("/admin/users", headers=h, params={"q": "олена"})).json()["items"][0]
    assert row["plan"] == "pro" and row["plan_until"] and not row["expired"]
    assert (await api.post(f"/admin/users/{u.id}/plan", headers=h, json={"plan": "vip"})).status_code == 400
    assert (await api.post(f"/admin/users/{boss.id}/plan", headers=h, json={"plan": "start"})).status_code == 400
    assert (await api.post("/admin/users/999/plan", headers=h, json={"plan": "pro"})).status_code == 404
    await api.post(f"/admin/users/{u.id}/plan", headers=h, json={"plan": "start", "days": 30})
    async with db.session() as s:
        assert (await s.get(User, u.id)).plan_until is None
    log = (await api.get("/admin/log", headers=h)).json()
    assert "Старт → Профі, на 30 дн." in log[1]["action"] and log[0]["who"] == "@boss"


async def test_sources_add_toggle_and_survive_prune(api, tmp_path):
    from mm.sources import import_files
    h = await _login(api)
    body = {"kind": "telegram", "url": "https://t.me/s/New_Chan", "name": "Новий канал"}
    assert (await api.post("/admin/sources", headers=h, json=body)).status_code == 200
    assert (await api.post("/admin/sources", headers=h, json=body)).status_code == 400  # дублікат
    row = (await api.get("/admin/sources", headers=h, params={"q": "новий"})).json()["items"][0]
    assert row["url"] == "New_Chan" and row["active"] and row["manual"]
    await api.post(f"/admin/sources/{row['id']}/active", headers=h, json={"active": False})
    assert (await api.get("/admin/sources", headers=h, params={"status": "off"})).json()["total"] == 1
    f = tmp_path / "media.yaml"
    f.write_text('- {name: Інше, kind: rss, url: "https://new.ua/rss"}\n', encoding="utf-8")
    await import_files([str(f)], prune=True)
    async with db.session() as s:
        assert await s.scalar(select(Source.id).where(Source.url == "New_Chan"))


@pytest.mark.parametrize("kind,url", [
    ("rss", "file:///etc/passwd"), ("rss", "http://localhost/rss"), ("rss", "http://127.0.0.1/x"),
    ("rss", "http://opensearch:9200/"), ("telegram", "a b"), ("youtube", "https://youtube.com/@name")])
def test_bad_source_urls(kind, url):
    with pytest.raises(ValueError):
        admin.normalize_source(kind, url)


async def test_bot_sends_link_only_to_admin_in_private(api):
    from mm.bot.handlers import _send_admin_link
    sent = []

    def msg(uid, chat="private"):
        async def answer(text, **kw):
            sent.append(text)
        return SimpleNamespace(from_user=SimpleNamespace(id=uid), chat=SimpleNamespace(type=chat), answer=answer)

    assert not await _send_admin_link(msg(7))
    assert not await _send_admin_link(msg(BOSS, "group"))
    assert sent == []
    assert await _send_admin_link(msg(BOSS)) and "/admin/login#" in sent[0]
