"""API адмінки. Викликає лише сервер сайту (site/app/admin) з токеном сесії в Authorization;
назовні nginx закриває /admin на api.mediamonitor.org.ua."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from mm import admin


def _token(authorization: Annotated[str, Header()] = "") -> str:
    return authorization.removeprefix("Bearer ").strip()


Token = Annotated[str, Depends(_token)]


async def _admin(token: Token) -> int:
    tg_id = await admin.session_admin(token) if token else None
    if tg_id is None:
        raise HTTPException(401, "Потрібен вхід")
    return tg_id


Admin = Annotated[int, Depends(_admin)]
router = APIRouter(prefix="/admin", include_in_schema=False)


class LoginIn(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class PlanIn(BaseModel):
    plan: str = Field(max_length=16)
    days: int | None = Field(None, ge=1, le=3650)


class ActiveIn(BaseModel):
    active: bool


class SourceIn(BaseModel):
    kind: Literal["rss", "sitemap", "telegram", "youtube"]
    url: str = Field(max_length=500)
    name: str = Field(max_length=200)


async def _run(coro) -> dict:
    try:
        await coro
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True}


@router.post("/login")
async def login(body: LoginIn) -> dict:
    session = await admin.login(body.token)
    if session is None:
        raise HTTPException(401, "Посилання недійсне або вже використане")
    return {"session": session, "max_age": admin.SESSION_DAYS * 86400}


@router.post("/logout")
async def logout(token: Token) -> dict:
    await admin.logout(token)
    return {"ok": True}


@router.get("/overview")
async def overview(_: Admin) -> dict:
    return await admin.overview()


@router.get("/users")
async def users(_: Admin, q: str = Query("", max_length=100), page: int = Query(1, ge=1, le=10000)) -> dict:
    return await admin.users(q, page)


@router.post("/users/{user_id}/plan")
async def user_plan(who: Admin, user_id: int, body: PlanIn) -> dict:
    return await _run(admin.change_plan(who, user_id, body.plan, body.days))


@router.get("/sources")
async def sources(_: Admin, q: str = Query("", max_length=100),
                  status: Literal["all", "active", "off", "failing"] = "all",
                  page: int = Query(1, ge=1, le=10000)) -> dict:
    return await admin.sources(q, status, page)


@router.post("/sources")
async def add_source(who: Admin, body: SourceIn) -> dict:
    return await _run(admin.add_source(who, body.kind, body.url, body.name))


@router.post("/sources/{source_id}/active")
async def source_active(who: Admin, source_id: int, body: ActiveIn) -> dict:
    return await _run(admin.set_source_active(who, source_id, body.active))


@router.get("/log")
async def log(_: Admin) -> list[dict]:
    return await admin.log_entries()
