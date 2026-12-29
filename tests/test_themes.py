"""Colour themes the admin makes (Settings > Appearance), for anyone signed in to pick:
names unique however they're written (and never a built-in's, in any language), only the
theme colours, only colours; only the admin makes, changes or deletes one."""

from __future__ import annotations

from typing import Any

from fetchbox.modules.system.themes import TOKENS, name_key
from tests.conftest import Running


def _theme(name: str, **over: Any) -> dict[str, Any]:
    return {"name": name, "scheme": "dark", "colors": {t: "#123456" for t in TOKENS}, **over}


def test_names_compare_however_written() -> None:
    assert name_key("Nörd") == name_key(" nord ") == name_key("NORD") == "nord"
    assert name_key("Midnight Blue") == name_key("midnight-blue") == "midnightblue"


async def test_make_change_and_delete_a_theme(server: Running) -> None:
    async with server.client() as c:
        r = await c.post("/themes", json=_theme("  Midnight   Blue "))
        assert r.status_code == 201, r.text
        t = r.json()
        assert t["name"] == "Midnight Blue" and t["colors"]["bg"] == "#123456"
        assert list(t["colors"]) == list(TOKENS)
        # the same name however written: refused, a free one said
        for clash in ("midnight blue", "MIDNIGHT-BLUE", "Mídnight Blue"):
            r = await c.post("/themes", json=_theme(clash))
            assert r.status_code == 409, clash
            assert (
                r.json()["detail"]
                == 'There\'s already a theme called Midnight Blue. "Midnight Blue 2" is free.'
            )
        # a built-in's name, in any language Fetchbox is read in: refused
        for builtin in ("Dark", "light", "Nord", "carnival", "GARBAGEFIRE", "ダーク", "Светлая"):
            r = await c.post("/themes", json=_theme(builtin))
            assert r.status_code == 409, builtin
        # only theme colours, only #rrggbb, all of them
        bad = _theme("Bad")
        bad["colors"]["bg"] = "red; background: url(x)"
        assert (await c.post("/themes", json=bad)).status_code == 422
        extra = _theme("Extra")
        extra["colors"]["radius"] = "#000000"
        assert (await c.post("/themes", json=extra)).status_code == 422
        short = _theme("Short")
        del short["colors"]["info-bg"]
        assert (await c.post("/themes", json=short)).status_code == 422
        # upper case kept as colour, written lower
        upper = _theme("Upper", colors={k: "#ABCDEF" for k in TOKENS})
        r = await c.post("/themes", json=upper)
        assert r.status_code == 201 and r.json()["colors"]["bg"] == "#abcdef"
        # renamed: its own name (another way of writing it) is fine; another's isn't
        r = await c.put(f"/themes/{t['id']}", json=_theme("MIDNIGHT blue", scheme="light"))
        assert r.status_code == 200 and r.json()["scheme"] == "light"
        assert (await c.put(f"/themes/{t['id']}", json=_theme("upper"))).status_code == 409
        got = (await c.get("/themes")).json()
        assert [x["name"] for x in got] == ["MIDNIGHT blue", "Upper"]
        assert (await c.delete(f"/themes/{t['id']}")).status_code == 204
        assert (await c.delete(f"/themes/{t['id']}")).status_code == 404
        assert [x["name"] for x in (await c.get("/themes")).json()] == ["Upper"]


async def test_anyone_signed_in_picks_only_the_admin_makes(server: Running) -> None:
    from tests.test_saving import _saver

    async with server.client() as admin:
        await admin.post("/themes", json=_theme("Ocean"))
        bro, _ = await _saver(server, admin)
        try:
            assert [t["name"] for t in (await bro.get("/themes")).json()] == ["Ocean"]
            assert (await bro.post("/themes", json=_theme("Mine"))).status_code == 403
        finally:
            await bro.__aexit__(None, None, None)
    async with server.client("") as nobody:
        assert (await nobody.get("/themes")).status_code == 401
