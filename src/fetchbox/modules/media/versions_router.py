"""A title's versions: extra copies in other quality profiles (see versions.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from fetchbox.core.errors import problem_responses as pr
from fetchbox.modules.auth.deps import CurrentPrincipal, require
from fetchbox.modules.media.router import WantedOut
from fetchbox.modules.media.versions import VersionInfo, VersionsService

router = APIRouter(tags=["versions"])
_read = [Depends(require("media:read"))]
_write = [Depends(require("media:write"))]


def _svc(request: Request) -> VersionsService:
    svc: VersionsService = request.app.state.versions
    return svc


class VersionOut(BaseModel):
    id: str | None = Field(description="None: the main version (the title's own profile)")
    profile_id: str
    profile_name: str
    resolution: str = Field(description='"2160p": its good-enough quality\'s resolution')
    main: bool
    scope: str = Field(description="title (future episodes too), seasons, or items")
    seasons: list[int] | None = None


class VersionsOut(BaseModel):
    versions: list[VersionOut]
    items: list[WantedOut] = Field(description="The extra versions' wanted items")


class VersionIn(BaseModel):
    profile_id: str
    season: int | None = Field(default=None, ge=0, description="Just this season (else all)")
    item_ids: list[str] | None = Field(
        default=None, description="Just these episodes (their main wanted items' ids)"
    )
    search: bool = Field(
        default=True,
        description="Search for it straight away (else at the next search for missing)",
    )


class VersionAddedOut(BaseModel):
    version: VersionOut
    added: int = Field(description="Wanted items added for it (searched like any other)")


def _out(v: VersionInfo) -> VersionOut:
    return VersionOut.model_validate(v, from_attributes=True)


@router.get(
    "/titles/{title_id}/versions", response_model=VersionsOut, dependencies=_read, responses=pr(404)
)
async def list_versions(title_id: str, request: Request) -> VersionsOut:
    """Its versions (the main one first) and the extra versions' items."""
    svc = _svc(request)
    versions = await svc.every(title_id)
    items = await svc.items(title_id)
    return VersionsOut(
        versions=[_out(v) for v in versions],
        items=[WantedOut.model_validate(w) for w in items],
    )


@router.get(
    "/titles/{title_id}/versions/estimate",
    response_model=dict[str, int],
    dependencies=_read,
    responses=pr(404),
)
async def estimate_versions(
    title_id: str,
    request: Request,
    season: Annotated[int | None, Query(ge=0)] = None,
    item_ids: Annotated[list[str] | None, Query()] = None,
) -> dict[str, int]:
    """Roughly how many bytes a version in each profile of its kind would take, for the
    whole title, a season or some episodes: {profile id: bytes}."""
    return await _svc(request).estimate(title_id, season=season, item_ids=item_ids)


@router.post(
    "/titles/{title_id}/versions",
    status_code=201,
    response_model=VersionAddedOut,
    dependencies=_write,
    responses=pr(404, 409, 422),
)
async def add_version(
    title_id: str, body: VersionIn, request: Request, p: CurrentPrincipal
) -> VersionAddedOut:
    """Add a version in another profile, to the whole title (its future episodes too), a
    season (its future episodes too) or some episodes; adding to one it has widens it."""
    after = None
    if not body.search:
        from datetime import timedelta

        from fetchbox.core.db import utcnow

        hours = request.app.state.config.current.search.missing_every_hours
        after = utcnow() + timedelta(hours=hours)
    v, new = await _svc(request).add(
        title_id,
        body.profile_id,
        season=body.season,
        item_ids=body.item_ids,
        actor=p.actor(),
        search_after=after,
    )
    return VersionAddedOut(version=_out(v), added=len(new))


class VersionRemovedOut(BaseModel):
    removed: int


@router.delete(
    "/titles/{title_id}/versions/{version_id}",
    response_model=VersionRemovedOut,
    dependencies=_write,
    responses=pr(404, 409),
)
async def remove_version(
    title_id: str,
    version_id: str,
    request: Request,
    p: CurrentPrincipal,
    season: Annotated[int | None, Query(ge=0)] = None,
    item_ids: Annotated[list[str] | None, Query()] = None,
    delete_files: bool = False,
) -> VersionRemovedOut:
    """Take a version off the whole title, a season or some episodes; its files are
    recycled (delete_files) or kept on disk. A version covering nothing goes."""
    n = await _svc(request).remove(
        title_id,
        version_id,
        season=season,
        item_ids=item_ids,
        delete_files=delete_files,
        library=request.app.state.library,
        actor=p.actor(),
    )
    return VersionRemovedOut(removed=n)
