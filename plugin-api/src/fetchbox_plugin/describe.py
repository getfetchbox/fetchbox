"""A plugin described as plain data, read in its own process and sent to Fetchbox: what it
is, what it may do, and what it contributes (add-ons and their handlers, media kinds and
their declarations, providers, settings forms, assistant tools). Fetchbox builds its view of
the plugin from this alone; it never imports the plugin's code.
"""

from __future__ import annotations

import inspect
import typing
from typing import Any

from pydantic import create_model

from fetchbox_plugin.addon import Addon
from fetchbox_plugin.kind import MediaKind
from fetchbox_plugin.manifest import HOST, PLUGIN_ID, SUPPORTED_APIS, Permission, Plugin
from fetchbox_plugin.settings import Settings

# A media kind's methods that may be left out (Fetchbox does without them)
OPTIONAL_KIND_METHODS = ("summary", "popular", "explore", "related", "browse", "queries",
                         "pictures", "claims", "pick")  # fmt: skip
KIND_ATTRS = ("id", "name", "levels", "grab_level", "categories", "popular_name",
              "popular_source", "popular_windows")  # fmt: skip


class DescribeError(Exception):
    """A plugin that can't be described (and so can't be loaded): the message says why."""


def _schema(model: type[Settings] | None) -> dict[str, Any] | None:
    """A settings form's schema; ``x-fetchbox-test``: it has a Test button."""
    if model is None:
        return None
    out = model.model_json_schema()
    out["x-fetchbox-test"] = model.test is not Settings.test
    return out


def _overrides(cls: type, base: type, name: str) -> bool:
    mine = getattr(cls, name, None)
    return mine is not None and mine is not getattr(base, name, None)


def tool_schema(fn: Any) -> dict[str, Any]:
    """An assistant tool's input schema, from its method's keyword arguments after ctx."""
    model: Any = create_model(f"{fn.__name__}_inputs", **tool_fields(fn))
    return dict(model.model_json_schema())


def tool_fields(fn: Any) -> dict[str, Any]:
    """A tool method's inputs as pydantic fields: (type, default) by name."""
    fn = getattr(fn, "__func__", fn)  # (bound or not: after self and ctx)
    sig = inspect.signature(fn)
    hints = typing.get_type_hints(fn, include_extras=True)
    fields: dict[str, Any] = {}
    for i, (name, p) in enumerate(sig.parameters.items()):
        if i < 2:  # (self, ctx)
            continue
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        hint = hints.get(name, Any)
        fields[name] = (hint, ... if p.default is p.empty else p.default)
    return fields


def describe_addon(cls: type[Addon]) -> dict[str, Any]:
    found = cls.handlers()
    handlers: dict[str, list[Any]] = {
        "on": [[n, {"events": list(s.events)}] for n, s in found["on"]],
        "every": [[n, {"seconds": s.interval.total_seconds()}] for n, s in found["every"]],
        "action": [[n, {"label": s.label, "level": s.level, "needs_file": s.needs_file}]
                   for n, s in found["action"]],
        "panel": [[n, {"level": s.level, "title": s.title}] for n, s in found["panel"]],
        "chooser": [[n, {"label": s.label, "level": s.level, "needs_file": s.needs_file,
                         "apply": s.apply}] for n, s in found["chooser"]],
        "tool": [[n, {"name": s.name, "description": s.description, "harmless": s.harmless,
                      "input_schema": tool_schema(getattr(cls, n))}] for n, s in found["tool"]],
    }  # fmt: skip
    return {
        "type": "addon",
        "id": cls.id,
        "name": cls.name,
        "applies_to": sorted(cls.applies_to) if cls.applies_to else None,
        "settings": _schema(cls.settings_model),
        "handlers": handlers,
    }


def describe_kind(cls: type[MediaKind]) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "kind", "settings": _schema(cls.settings_model)}
    for a in KIND_ATTRS:
        v = getattr(cls, a, None)
        out[a] = list(v) if isinstance(v, tuple) else v
    out["file_types"] = sorted(cls.file_types)
    out["qualities"] = {"names": list(cls.qualities.names),
                        "sizes": {k: list(v) for k, v in cls.qualities.sizes.items()}}  # fmt: skip
    out["naming"] = {"pattern": cls.naming.pattern, "tokens": sorted(cls.naming.tokens)}
    out["methods"] = [m for m in OPTIONAL_KIND_METHODS if _overrides(cls, MediaKind, m)]
    return out


def describe_provider(cls: type) -> dict[str, Any]:
    """A provider: the Fetchbox base it builds on, the methods it defines itself (each one
    called in its process) and its simple class attributes."""
    base = next((b for b in cls.__mro__[1:] if b.__module__.startswith("fetchbox.")), None)
    if base is None:
        raise DescribeError(f"{cls.__qualname__}: a provider builds on one of Fetchbox's")
    methods: set[str] = set()
    attrs: dict[str, Any] = {}
    for klass in cls.__mro__[: cls.__mro__.index(base)]:
        for name, v in vars(klass).items():
            if name.startswith("__") or name in ("category", "kind", "Settings"):
                continue
            if callable(v) or isinstance(v, (staticmethod, classmethod)):
                if not name.startswith("_"):
                    methods.add(name)
            elif name not in attrs and isinstance(v, (str, bool, int, float)):
                attrs[name] = v
            elif (
                name not in attrs
                and isinstance(v, (set, frozenset))
                and all(isinstance(x, str) for x in v)
            ):
                attrs[name] = {"$set": sorted(v)}
    return {
        "type": "provider",
        "class": cls.__qualname__,
        "base": f"{base.__module__}:{base.__qualname__}",
        "category": str(cls.category),  # type: ignore[attr-defined]
        "kind": str(cls.kind),  # type: ignore[attr-defined]
        "settings": cls.Settings.model_json_schema(),  # type: ignore[attr-defined]
        "methods": sorted(methods),
        "attrs": attrs,
    }


def describe(plugin: type[Plugin], version: str | None = None) -> dict[str, Any]:
    """The plugin as data; DescribeError when it breaks API 2's rules."""
    if not (isinstance(plugin, type) and issubclass(plugin, Plugin)):
        raise DescribeError(f"{plugin!r} isn't a Plugin class")
    pid = getattr(plugin, "id", "")
    if not isinstance(pid, str) or not PLUGIN_ID.match(pid):
        raise DescribeError(f"plugin id {pid!r}: 2 to 40 lowercase letters, digits, - or _, "
                            "starting with a letter")  # fmt: skip
    if plugin.fetchbox_api not in SUPPORTED_APIS:
        raise DescribeError(
            f"{pid} is written for plugin API {plugin.fetchbox_api}; this Fetchbox supports "
            f"API {', '.join(map(str, sorted(SUPPORTED_APIS)))}"
        )
    perms = {Permission(p) for p in plugin.permissions}
    hosts = sorted({h.strip().lower() for h in plugin.hosts})
    bad = [h for h in hosts if not HOST.match(h)]
    if bad:
        raise DescribeError(f"{pid}: not host names: {', '.join(bad)} (exact names, no wildcards)")
    if Permission.NETWORK in perms and not hosts:
        raise DescribeError(f"{pid}: Permission.NETWORK needs the hosts it talks to, in `hosts`")
    if hosts and Permission.NETWORK not in perms:
        raise DescribeError(f"{pid}: `hosts` without Permission.NETWORK")
    parts: list[dict[str, Any]] = []
    for part in plugin.contributes:
        if isinstance(part, type) and issubclass(part, MediaKind):
            parts.append(describe_kind(part))
        elif isinstance(part, type) and issubclass(part, Addon):
            d = describe_addon(part)
            if d["handlers"]["tool"] and Permission.ASSISTANT_TOOLS not in perms:
                raise DescribeError(f"{pid}: assistant tools need Permission.ASSISTANT_TOOLS")
            parts.append(d)
        elif isinstance(part, type) and all(
            hasattr(part, a) for a in ("category", "kind", "Settings")
        ):
            parts.append(describe_provider(part))
        else:
            raise DescribeError(f"{pid}: {part!r} isn't a media kind, an add-on or a provider")
    return {
        "id": pid,
        "name": plugin.name,
        "description": plugin.description,
        "fetchbox_api": plugin.fetchbox_api,
        "min_fetchbox": plugin.min_fetchbox,
        "homepage": plugin.homepage,
        "version": plugin.version or version,
        "permissions": sorted(p.value for p in perms),
        "hosts": hosts,
        "translations": plugin.translations,
        "contributes": parts,
    }
