"""/titles/{id}/keep: keeping a title only for a while (until it's watched, or for some
days), and what's on its way to being deleted (keeping.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from fetchbox.core.errors import problem_responses as pr
from fetchbox.modules.auth.deps import CurrentPrincipal, require
from fetchbox.modules.media.keeping import KeepService, TitleKeepIn

router = APIRouter(tags=["keeping"])
_read = [Depends(require("media:read"))]
_write = [Depends(require("media:write"))]


class KeepItemOut(BaseModel):
    wanted_item_id: str
    arrived_at: datetime
    watched_at: datetime | None = None
    expires_at: datetime | None = Field(None, description="When its files are deleted")
    warned_at: datetime | None = None
    deleted_at: datetime | None = Field(None, description="Deleted: watched (or its days up), "
                                        "not kept")  # fmt: skip


class KeepOut(BaseModel):
    mode: str = Field(description="forever, watched or days")
    days: int | None = None
    grace_days: int = Field(description="Watched: deleted this many days later (Settings)")
    watch_app: str = Field("", description="The media server that says what's watched "
                           "(Plex, Jellyfin, Emby), or empty: none connected, so until watched "
                           "waits")  # fmt: skip
    items: list[KeepItemOut]


class ExtendIn(BaseModel):
    days: int = Field(ge=1, le=365)
    wanted_item_ids: list[str] | None = Field(None, description="Empty: every one on its way")


class DeleteNowIn(BaseModel):
    wanted_item_ids: list[str] | None = Field(None, description="Empty: every one on its way")


class WatchingOut(BaseModel):
    app: str = Field(description="The media server that says what's watched (Plex, "
                     "Jellyfin, Emby), or empty: none connected, so until watched can't be "
                     "chosen")  # fmt: skip


class LeavingOut(BaseModel):
    title_id: str
    expires_at: datetime = Field(description="When the first of it is deleted")


def _svc(request: Request) -> KeepService:
    svc: KeepService = request.app.state.keeping
    return svc


def _user(p: Any) -> str | None:
    return str(p.id) if getattr(p, "type", None) == "user" else None


@router.get("/keep/watching", response_model=WatchingOut, dependencies=_read)
async def watching(request: Request) -> Any:
    """Whether "until watched" can be chosen: the media server that would say so."""
    return {"app": await _svc(request)._app()}


@router.get("/titles/{title_id}/keep", response_model=KeepOut, dependencies=_read,
            responses=pr(404))  # fmt: skip
async def get_keep(title_id: str, request: Request) -> Any:
    """How long the title is kept, and each item on its way to being deleted."""
    return await _svc(request).get(title_id)


@router.put("/titles/{title_id}/keep", response_model=KeepOut, dependencies=_write,
            responses=pr(404, 422))  # fmt: skip
async def set_keep(title_id: str, body: TitleKeepIn, request: Request, p: CurrentPrincipal) -> Any:
    """Keep it for good, until it's watched (movies and shows), or for some days."""
    return await _svc(request).choose(title_id, body.mode, body.days, user_id=_user(p),
                                      actor=p.actor())  # fmt: skip


@router.post("/titles/{title_id}/keep/extend", response_model=KeepOut, dependencies=_write,
             responses=pr(404, 422))  # fmt: skip
async def extend_keep(title_id: str, body: ExtendIn, request: Request) -> Any:
    """What's on its way to being deleted, kept some days longer."""
    return await _svc(request).extend(title_id, body.days, body.wanted_item_ids)


@router.post("/titles/{title_id}/keep/delete", response_model=KeepOut, dependencies=_write,
             responses=pr(404, 409))  # fmt: skip
async def delete_now(
    title_id: str, body: DeleteNowIn, request: Request, p: CurrentPrincipal
) -> Any:
    """Delete now: what's on its way (or these of its items) deleted now, to the recycle
    folder."""
    return await _svc(request).delete_now(title_id, body.wanted_item_ids, actor=p.actor())


class NotKeptOut(BaseModel):
    title_id: str
    watched: bool = Field(description="Deleted after it was watched (else its days were up)")


@router.get("/keep/not-kept", response_model=list[NotKeptOut], dependencies=_read)
async def not_kept(request: Request) -> Any:
    """Titles whose files watch-once has deleted, every one: shown as "Watched · not kept"
    (the title stays, no longer wanted)."""
    return [NotKeptOut(title_id=t, watched=w) for t, w in (await _svc(request).not_kept()).items()]


@router.get("/keep/leaving", response_model=list[LeavingOut], dependencies=_read)
async def leaving(request: Request) -> Any:
    """Every title with something on its way to being deleted (Library's Leaving soon)."""
    return [LeavingOut(title_id=t, expires_at=w)
            for t, w in (await _svc(request).leaving()).items()]  # fmt: skip
