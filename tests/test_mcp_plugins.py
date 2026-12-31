"""fetchbox-mcp offers the tools Fetchbox's plugins offer (plugin API 1.12), each as a tool of its
own with the plugin's inputs: a harmless one is used at once; any other needs the person's
yes, asked by fetchbox-mcp where the assistant can show it; a plugin turned off takes its
tools with it."""

from __future__ import annotations

import json

import httpx

from tests.conftest import Running
from tests.test_mcp import _key
from tests.test_mcp_general import _assistant, _call
from tests.test_plugin_isolation import ProberPlugin


async def test_a_plugins_tools(server: Running, c: httpx.AsyncClient) -> None:
    host = server.app.state.plugins.host
    await host.load(ProberPlugin)
    try:
        key = await _key(c, ["*"])
        asked: list[str] = []
        async with _assistant(server, key, answer="accept", asked=asked) as a:
            tools = {t.name: t for t in (await a.list_tools()).tools}
            count, forget = tools["prober_count_words"], tools["prober_forget_all"]
            assert count.annotations.read_only_hint is True
            assert forget.annotations.destructive_hint is True
            schema = count.input_schema
            assert schema["required"] == ["text"] and set(schema["properties"]) == {
                "text", "at_least"}  # fmt: skip
            assert schema["properties"]["text"]["type"] == "string"  # (the plugin's own)
            assert "How many words a text has" in (count.description or "")
            assert {"what_will_happen", "user_agreed"} <= set(forget.input_schema["properties"])
            assert "confirmation" not in json.dumps(forget.input_schema)
            # harmless: at once
            err, got = await _call(a, "prober_count_words", text="one two three", at_least=5)
            assert not err and got == {"words": 3, "enough": False}, got
            err, got = await _call(a, "prober_count_words", at_least=1)  # no text
            assert err
            # not harmless: only with a yes
            err, got = await _call(a, "prober_forget_all", what_will_happen="Forget everything",
                                   user_agreed=False)  # fmt: skip
            assert err and "ask the person first" in str(got)
            assert asked == []
            err, got = await _call(a, "prober_forget_all",
                                   what_will_happen="Forget everything it stored",
                                   user_agreed=True)  # fmt: skip
            assert not err and got == {"forgotten": 0}, got
            assert len(asked) == 1 and "Forget everything it stored" in asked[0]
            # the list read again: the plugin's tools gone with it
            await host.unload("prober")
            err, listed = await _call(a, "plugin_tools")
            assert not err and listed == {"tools": []}, listed
            names = {t.name for t in (await a.list_tools()).tools}
            assert "prober_count_words" not in names and "plugin_tools" in names
        async with _assistant(server, key, answer="decline") as a:
            await host.load(ProberPlugin)
            err, listed = await _call(a, "plugin_tools")
            assert not err, listed
            assert [t["tool"] for t in listed["tools"]] == ["prober_count_words",
                                                            "prober_forget_all"]  # fmt: skip
            assert [t["asks_first"] for t in listed["tools"]] == [False, True]
            err, got = await _call(a, "prober_forget_all", what_will_happen="Forget everything",
                                   user_agreed=True)  # fmt: skip
            assert err and "didn't confirm" in str(got)
    finally:
        if "prober" in host.loaded:
            await host.unload("prober")
