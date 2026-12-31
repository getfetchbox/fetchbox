"""A plugin's parts as Fetchbox sees them, built from its description: classes that look like
the plugin's own add-ons, media kinds and providers (the same declarations and decorated
methods), whose methods call the plugin's process. Fetchbox never imports a plugin's code.

A media kind's quick methods (``parse``, ``claims``, ``queries``, ``pick``,
``name_tokens``) are synchronous in the plugin; here, like every call across, they're
awaited.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any, ClassVar, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, create_model

from fetchbox_plugin import Addon, MediaKind, Permission
from fetchbox_plugin.addon import ActionSpec, ChooserSpec, EverySpec, OnSpec, PanelSpec, ToolSpec
from fetchbox_plugin.kind import File, Item, Naming, Parsed, Qualities, Query, TitleDetails

REQUIRED_KIND = ("search", "title", "parse", "name_tokens")
SYNC_KIND = ("queries", "parse", "claims", "pick", "name_tokens")  # sync in the plugin


class Caller(Protocol):
    """What the proxies call: the plugin's process (``PluginProcess.call``)."""

    async def call(self, method: str, seconds: float | None = None, /, **params: Any) -> Any: ...


class PluginInfo:
    """The plugin itself, as its description says (what ``type[Plugin]`` was)."""

    def __init__(self, manifest: dict[str, Any], contributes: list[type[Any]]) -> None:
        self.manifest = manifest
        self.id: str = manifest["id"]
        self.name: str = manifest.get("name") or self.id
        self.__name__ = self.name
        self.description: str = manifest.get("description") or ""
        self.fetchbox_api: int = int(manifest.get("fetchbox_api") or 0)
        self.min_fetchbox: str | None = manifest.get("min_fetchbox")
        self.homepage: str | None = manifest.get("homepage")
        self.version: str | None = manifest.get("version")
        self.permissions = frozenset(Permission(p) for p in manifest.get("permissions") or [])
        self.hosts = frozenset(manifest.get("hosts") or [])
        self.translations: dict[str, dict[str, str]] = manifest.get("translations") or {}
        self.contributes = contributes


class SchemaSettings(BaseModel):
    """A part's settings as Fetchbox holds them: checked by the plugin's process (its own
    model), with the form drawn from the schema it sent."""

    model_config = ConfigDict(extra="allow")
    schema_: ClassVar[dict[str, Any]] = {}

    @classmethod
    def model_json_schema(cls, *a: Any, **kw: Any) -> dict[str, Any]:
        return dict(cls.schema_)


def settings_class(name: str, schema: dict[str, Any] | None) -> type[SchemaSettings] | None:
    """A stand-in model for a part's settings, from the schema its process sent."""
    if schema is None:
        return None
    fields: dict[str, Any] = {}
    for key, prop in (schema.get("properties") or {}).items():
        fields[key] = (Any, Field(prop.get("default")) if "default" in prop else None)
    model = create_model(f"{name}Settings", __base__=SchemaSettings, **fields)
    model.schema_ = schema
    return model


def secret_names(schema: dict[str, Any] | None) -> list[str]:
    """The part's Secret fields (password fields, never shown back)."""
    props = (schema or {}).get("properties") or {}
    return [k for k, v in props.items() if v.get("format") == "password" and v.get("writeOnly")]


def required_names(schema: dict[str, Any] | None) -> list[str]:
    return list((schema or {}).get("required") or [])


# ---- add-ons ----------------------------------------------------------------------------------

_SPECS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "on": lambda d: OnSpec(tuple(d["events"])),
    "every": lambda d: EverySpec(timedelta(seconds=float(d["seconds"]))),
    "action": lambda d: ActionSpec(d["label"], d["level"], bool(d.get("needs_file"))),
    "panel": lambda d: PanelSpec(d["level"], d["title"]),
    "chooser": lambda d: ChooserSpec(d["label"], d["level"], bool(d.get("needs_file")), d["apply"]),
    "tool": lambda d: ToolSpec(d["name"], d["description"], bool(d.get("harmless"))),
}


def _forward(caller: Caller, verb: str, part: str, method: str, seconds: float | None) -> Any:
    async def fn(self: Any, ctx: Any = None, *args: Any) -> Any:
        return await caller.call(verb, seconds, part=part, method=method, args=list(args))

    fn.__name__ = method
    fn.__qualname__ = method
    return fn


def addon_class(caller: Caller, d: dict[str, Any], job_seconds: float) -> type[Addon]:
    """An add-on's stand-in: its decorated methods (with their specs) call the process. Jobs
    (events, schedules, actions, a chooser's apply) get the job time limit; panels and
    choosers' lists, the usual call limit."""
    attrs: dict[str, Any] = {
        "id": d["id"],
        "name": d["name"],
        "applies_to": frozenset(d["applies_to"]) if d.get("applies_to") else None,
        "settings_model": settings_class(d["id"], d.get("settings")),
        "settings_schema": d.get("settings"),
        "tools": {},
    }
    jobs = {"on", "every", "action"}
    for what, rows in (d.get("handlers") or {}).items():
        for method, spec in rows:
            seconds = job_seconds if what in jobs else None
            if what == "tool":
                attrs["tools"][spec["name"]] = (method, spec)
                fn = _tool(caller, d["id"], method, job_seconds)
            else:
                fn = _forward(caller, "addon.call", d["id"], method, seconds)
            setattr(fn, f"__fetchbox_{what}__", _SPECS[what](spec))
            attrs[method] = fn
            if what == "chooser" and spec["apply"] not in attrs:
                attrs[spec["apply"]] = _forward(caller, "addon.call", d["id"], spec["apply"],
                                                job_seconds)  # fmt: skip
    return cast(type[Addon], type(f"{d['id']}_addon", (Addon,), attrs))


def _tool(caller: Caller, part: str, method: str, seconds: float) -> Any:
    async def fn(self: Any, ctx: Any = None, **inputs: Any) -> Any:
        return await caller.call("tool.call", seconds, part=part, method=method, inputs=inputs)

    fn.__name__ = method
    return fn


# ---- media kinds ------------------------------------------------------------------------------


class RunningKind(MediaKind):
    """A running plugin's media kind as Fetchbox calls it: every method awaited."""

    async def queries(self, title: TitleDetails, items: list[Item]) -> list[Query]:  # type: ignore[override]
        raise NotImplementedError

    async def parse(self, release_name: str) -> Parsed | None:  # type: ignore[override]
        raise NotImplementedError

    async def claims(self, release_name: str) -> bool:  # type: ignore[override]
        raise NotImplementedError

    async def pick(self, files: list[File], items: list[Item]) -> dict[str, str]:  # type: ignore[override]
        raise NotImplementedError

    async def name_tokens(self, title: TitleDetails, item: Item) -> dict[str, object]:  # type: ignore[override]
        raise NotImplementedError


def kind_class(caller: Caller, d: dict[str, Any]) -> type[RunningKind]:
    """A media kind's stand-in: its declarations as class attributes, its methods calling the
    process. Optional methods it doesn't have stay MediaKind's (so ``type(k).explore is
    MediaKind.explore`` still says it has none); the quick ones are awaited all the same."""
    q = d["qualities"]
    attrs: dict[str, Any] = {
        "id": d["id"],
        "name": d["name"],
        "levels": tuple(d["levels"]),
        "file_types": frozenset(d["file_types"]),
        "grab_level": d.get("grab_level") or "item",
        "qualities": Qualities(
            list(q["names"]), {k: (v[0], v[1]) for k, v in (q.get("sizes") or {}).items()}
        ),
        "naming": Naming(d["naming"]["pattern"], tokens=set(d["naming"]["tokens"])),
        "categories": tuple(d.get("categories") or ()),
        "popular_name": d.get("popular_name") or "",
        "popular_source": d.get("popular_source") or "",
        "popular_windows": bool(d.get("popular_windows", True)),
        "settings_model": settings_class(d["id"], d.get("settings")),
        "settings_schema": d.get("settings"),
        "__module__": __name__,
    }
    has = set(REQUIRED_KIND) | set(d.get("methods") or [])
    for method in has:
        if method in SYNC_KIND:
            attrs[method] = _sync(caller, d["id"], method)
        else:
            attrs[method] = _forward(caller, "kind.call", d["id"], method, None)
    for method in set(SYNC_KIND) - has:  # MediaKind's own, awaited like the rest
        attrs[method] = _base(method)
    return cast(type[RunningKind], type(f"{d['id']}_kind", (RunningKind,), attrs))


def _sync(caller: Caller, part: str, method: str) -> Any:
    async def fn(self: Any, *args: Any) -> Any:
        return await caller.call("kind.call", None, part=part, method=method, args=list(args),
                                 with_ctx=False)  # fmt: skip

    fn.__name__ = method
    return fn


def _base(method: str) -> Any:
    own = getattr(MediaKind, method)

    async def fn(self: Any, *args: Any) -> Any:
        return own(self, *args)

    fn.__name__ = method
    return fn


# ---- providers --------------------------------------------------------------------------------


def provider_class(caller: Caller, d: dict[str, Any]) -> type:
    """A provider's stand-in (an indexer, notifier or download client), on the same Fetchbox
    base as the plugin's: made with its settings like any provider; each method the plugin
    defines goes to an instance in the process, made there with the same settings the first
    time it's needed."""
    from fetchbox_plugin.wire import _class

    parent = _class(d["base"])
    settings_model = settings_class(d["class"], d.get("settings")) or SchemaSettings
    attrs: dict[str, Any] = {"Settings": settings_model, "category": d["category"],
                             "kind": d["kind"], "__module__": __name__}  # fmt: skip
    for k, v in (d.get("attrs") or {}).items():
        attrs[k] = frozenset(v["$set"]) if isinstance(v, dict) and "$set" in v else v

    def init(self: Any, settings: Any, **kw: Any) -> None:
        base: Any = parent
        base.__init__(self, settings, **kw)  # (the base's own set-up, here)
        self.settings = settings
        self._handle = None
        # its plain options go to the plugin's instance too (a transport can't cross)
        self._kw = {k: v for k, v in kw.items() if isinstance(v, (str, int, float, bool))}

    async def remote(self: Any, name: str, *args: Any, **kwargs: Any) -> Any:
        if self._handle is None:
            s = self.settings
            values = s.model_dump(mode="json") if hasattr(s, "model_dump") else dict(s or {})
            self._handle = int(await caller.call("provider.new", None, cls=d["class"],
                                                 settings=values, kwargs=self._kw))  # fmt: skip
        return await caller.call("provider.call", None, handle=self._handle, method=name,
                                 args=list(args), kwargs=kwargs)  # fmt: skip

    def make(n: str) -> Any:
        async def m(self: Any, *args: Any, **kwargs: Any) -> Any:
            return await remote(self, n, *args, **kwargs)

        m.__name__ = n
        return m

    attrs["__init__"] = init
    for name in d.get("methods") or []:
        attrs[name] = make(name)
    return type(d["class"], (parent,), attrs)
