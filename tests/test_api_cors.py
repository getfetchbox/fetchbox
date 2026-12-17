"""Web pages on other websites calling the API from a browser (Settings > Apps): off by
default; any website, or those listed; never with the sign-in cookie; only /api/."""

from __future__ import annotations

import httpx

SITE = "http://michael.example:5874"


async def _set(c: httpx.AsyncClient, mode: str, sites: list[str] | None = None) -> None:
    body = {
        "network": {
            "api_websites": mode,
            **({"api_website_list": sites} if sites is not None else {}),
        }
    }
    r = await c.patch("/system/config", json=body)
    assert r.status_code == 200, r.text


async def _preflight(c: httpx.AsyncClient, origin: str) -> httpx.Response:
    return await c.options("/system/status", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-api-key"})  # fmt: skip


async def test_off_by_default(c: httpx.AsyncClient) -> None:
    r = await c.get("/system/status", headers={"Origin": SITE})
    assert r.status_code == 200 and "access-control-allow-origin" not in r.headers
    assert "access-control-allow-origin" not in (await _preflight(c, SITE)).headers


async def test_any_website_with_its_key(c: httpx.AsyncClient) -> None:
    await _set(c, "any")
    p = await _preflight(c, SITE)
    assert p.status_code == 204 and p.headers["access-control-allow-origin"] == "*"
    assert p.headers["access-control-allow-headers"] == "x-api-key"
    assert "access-control-allow-credentials" not in p.headers  # (never the cookie)
    r = await c.get("/system/status", headers={"Origin": "https://anything.example"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    assert "ETag" in r.headers["access-control-expose-headers"]
    # (the key is still needed: this client sends one; a key's absence is still 401)
    async with httpx.AsyncClient(transport=c._transport, base_url=str(c.base_url)) as bare:
        r = await bare.get("/titles", headers={"Origin": SITE})
        assert r.status_code == 401 and r.headers["access-control-allow-origin"] == "*"


async def test_only_the_listed_websites(c: httpx.AsyncClient) -> None:
    await _set(c, "listed", [SITE + "/", "  HTTPS://Other.example  ", SITE])
    cfg = (await c.get("/system/config")).json()["config"]["network"]
    assert cfg["api_website_list"] == [SITE, "https://other.example"]  # (tidied, once each)
    p = await _preflight(c, SITE)
    assert p.status_code == 204 and p.headers["access-control-allow-origin"] == SITE
    r = await c.get("/system/status", headers={"Origin": "https://other.example"})
    assert r.headers["access-control-allow-origin"] == "https://other.example"
    r = await c.get("/system/status", headers={"Origin": "http://elsewhere.example"})
    assert "access-control-allow-origin" not in r.headers
    assert (
        "access-control-allow-origin"
        not in (await _preflight(c, "http://michael.example:9999")).headers
    )
    bad = await c.patch("/system/config", json={"network": {"api_website_list": ["not a site"]}})
    assert bad.status_code == 422


async def test_only_the_api(c: httpx.AsyncClient) -> None:
    await _set(c, "any")
    async with httpx.AsyncClient(transport=c._transport, base_url="http://test") as root:
        r = await root.get("/", headers={"Origin": SITE})
        assert "access-control-allow-origin" not in r.headers
