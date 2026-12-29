"""Colour themes the admin makes (Settings > Appearance), beside the built-in ones (Dark,
Light, Nord, Carnival, Garbagefire), for anyone signed in to pick in the top bar.

A theme is a name, light or dark (form controls, scrollbars and shadows follow it), and a
value for every colour token the built-in themes set: only those tokens, only colours
(#rrggbb), so a theme can't put anything else into the page. Names are unique however
they're written ("nord", "Nord ", "NÖRD": the same), and none can be a built-in's, in any
language Fetchbox is read in.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fetchbox.core.errors import NotFoundError, ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.core.ids import new_id
from fetchbox.modules.auth import scopes as sc
from fetchbox.modules.auth.deps import authenticated, require
from fetchbox.modules.system.models import ThemeRow

# Every colour token (web/src/lib/app.css), in the order the editor shows them
TOKENS: tuple[str, ...] = (
    "bg", "surface", "surface-2", "border", "text", "muted", "accent", "accent-text",
    "ok", "warn", "error", "ready", "ok-bg", "warn-bg", "error-bg", "ready-bg", "info-bg",
)  # fmt: skip
_HEX = re.compile(r"^#[0-9a-f]{6}$")
# The built-ins' names, in each language Fetchbox is read in (and their ids)
BUILT_IN = (
    "dark", "light", "nord", "carnival", "garbagefire",
    "ダーク", "ライト", "Тёмная", "Светлая",
)  # fmt: skip
MAX_THEMES = 50

router = APIRouter(prefix="/themes", tags=["themes"])
_admin = [Depends(require(sc.ADMIN))]


def name_key(name: str) -> str:
    """A name as compared: no accents, no case, no spaces or punctuation ("Nörd 2" ->
    "nord2")."""
    plain = unicodedata.normalize("NFKD", name)
    plain = "".join(c for c in plain if not unicodedata.combining(c)).casefold()
    return "".join(c for c in plain if c.isalnum())


_RESERVED = {name_key(n) for n in BUILT_IN}


class ThemeIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    scheme: Literal["dark", "light"]
    colors: dict[str, str] = Field(description="Every colour token, each #rrggbb")

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not name_key(v):
            raise ValueError("a name needs a letter or a number")
        return v

    @field_validator("colors")
    @classmethod
    def _colors(cls, v: dict[str, str]) -> dict[str, str]:
        out = {k: str(c).strip().lower() for k, c in v.items()}
        if missing := [t for t in TOKENS if t not in out]:
            raise ValueError(f"missing colours: {', '.join(missing)}")
        if extra := [k for k in out if k not in TOKENS]:
            raise ValueError(f"not a colour of a theme: {', '.join(extra)}")
        if bad := [k for k, c in out.items() if not _HEX.match(c)]:
            raise ValueError(f"not a colour (#rrggbb): {', '.join(bad)}")
        return {t: out[t] for t in TOKENS}


class ThemeOut(BaseModel):
    id: str
    name: str
    scheme: Literal["dark", "light"]
    colors: dict[str, str]


def _out(r: ThemeRow) -> ThemeOut:
    return ThemeOut(id=r.id, name=r.name, scheme=r.scheme, colors=r.colors)


def _taken(name: str, suggestion: str) -> ProblemError:
    return ProblemError(409, "Conflict",
                        f'There\'s already a theme called {name}. "{suggestion}" is free.',
                        slug="theme-name-taken")  # fmt: skip


async def _free_name(request: Request, name: str, but: str | None = None) -> str:
    """The first of "Nord 2", "Nord 3"… no theme (or built-in) is called."""
    taken = set(_RESERVED)
    async with request.app.state.fb.db.sessionmaker() as s:
        taken |= {k for i, k in (await s.execute(select(ThemeRow.id, ThemeRow.name_key)))
                  if i != but}  # fmt: skip
    base = re.sub(r"\s+\d+$", "", name).strip() or name
    n = 2
    while name_key(f"{base} {n}") in taken:
        n += 1
    return f"{base} {n}"[:40]


async def _check(request: Request, body: ThemeIn, but: str | None = None) -> str:
    key = name_key(body.name)
    if key in _RESERVED:
        raise _taken(body.name, await _free_name(request, body.name, but))
    async with request.app.state.fb.db.sessionmaker() as s:
        other = (
            await s.execute(select(ThemeRow.id, ThemeRow.name).where(ThemeRow.name_key == key))
        ).first()
    if other is not None and other[0] != but:
        # (said as the theme that has it is called: "Midnight Blue", typed "midnight-blue")
        raise _taken(other[1], await _free_name(request, other[1], but))
    return key


@router.get("", response_model=list[ThemeOut], dependencies=[Depends(authenticated())])
async def list_themes(request: Request) -> list[ThemeOut]:
    """The admin's themes, by name: anyone signed in can pick one."""
    async with request.app.state.fb.db.sessionmaker() as s:
        rows = (await s.execute(select(ThemeRow))).scalars()
        return sorted((_out(r) for r in rows), key=lambda t: t.name.casefold())


@router.post("", status_code=201, response_model=ThemeOut, dependencies=_admin,
             responses=pr(409, 422))  # fmt: skip
async def create_theme(body: ThemeIn, request: Request) -> ThemeOut:
    """A new theme. Its name taken (by another theme or a built-in, however written): 409,
    saying a free one ("Nord 2")."""
    key = await _check(request, body)
    async with request.app.state.fb.db.sessionmaker() as s:
        if len(list((await s.execute(select(ThemeRow.id))).scalars())) >= MAX_THEMES:
            raise ProblemError(409, "Conflict", f"At most {MAX_THEMES} themes",
                               slug="too-many-themes")  # fmt: skip
        row = ThemeRow(id=new_id(), name=body.name, name_key=key, scheme=body.scheme,
                       colors=body.colors)  # fmt: skip
        s.add(row)
        try:
            await s.commit()
        except IntegrityError:  # (the same name, saved at the same moment)
            raise _taken(body.name, await _free_name(request, body.name)) from None
        return _out(row)


@router.put("/{theme_id}", response_model=ThemeOut, dependencies=_admin,
            responses=pr(404, 409, 422))  # fmt: skip
async def update_theme(theme_id: str, body: ThemeIn, request: Request) -> ThemeOut:
    """A theme changed: its name, light or dark, its colours (all of them)."""
    key = await _check(request, body, but=theme_id)
    async with request.app.state.fb.db.sessionmaker() as s:
        row = await s.get(ThemeRow, theme_id)
        if row is None:
            raise NotFoundError("theme", theme_id)
        row.name, row.name_key, row.scheme, row.colors = body.name, key, body.scheme, body.colors
        try:
            await s.commit()
        except IntegrityError:
            raise _taken(body.name, await _free_name(request, body.name, theme_id)) from None
        return _out(row)


@router.delete("/{theme_id}", status_code=204, dependencies=_admin, responses=pr(404))
async def delete_theme(theme_id: str, request: Request) -> Response:
    """A theme gone: whoever had it picked is on Dark the next time they open Fetchbox."""
    async with request.app.state.fb.db.sessionmaker() as s:
        row = await s.get(ThemeRow, theme_id)
        if row is None:
            raise NotFoundError("theme", theme_id)
        await s.delete(row)
        await s.commit()
    return Response(status_code=204)
