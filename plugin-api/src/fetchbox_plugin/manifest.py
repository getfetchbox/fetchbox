"""The Plugin class: everything Fetchbox needs to know about a plugin, declared on one class,
so ``fetchbox plugin check`` can read it without running the plugin.

    class Comics(Plugin):
        id = "comics"
        name = "Comics"
        description = "Comic series and issues from ComicVine, filed as CBZ."
        fetchbox_api = 1
        permissions = {Permission.NETWORK, Permission.LIBRARY_FILES}
        hosts = {"comicvine.gamespot.com"}
        contributes = [ComicsKind, Komga]
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, ClassVar

# A plugin id is permanent (its settings, data and URLs hang off it): 2 to 40 lowercase
# letters, digits, - or _, starting with a letter.
PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
SUPPORTED_APIS = frozenset({1})  # the plugin API versions this package describes


class Permission(StrEnum):
    """What a plugin may do, shown in plain words before it's installed and enforced while it
    runs: each plugin runs in its own process, and Fetchbox checks every ``ctx`` call."""

    NETWORK = "network"  # "Uses the network": the hosts in ``hosts`` (none listed: any)
    LIBRARY_FILES = "library_files"  # "Reads and writes files in your library folders"
    LIBRARY = "library"  # "Changes what's wanted and searches for it"
    NOTIFY = "notify"  # "Sends messages through your notification targets"
    ASSISTANT_TOOLS = "assistant_tools"  # "Offers tools to AI assistants"


PERMISSION_WORDS: dict[Permission, str] = {
    Permission.NETWORK: "Uses the network",
    Permission.LIBRARY_FILES: "Reads and writes files in your library folders",
    Permission.LIBRARY: "Changes what's wanted and searches for it",
    Permission.NOTIFY: "Sends messages through your notification targets",
    Permission.ASSISTANT_TOOLS: "Offers tools to AI assistants",
}
HOST = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class Plugin:
    """Subclass once per plugin package and point the ``fetchbox.plugins`` entry point at it."""

    id: ClassVar[str]  # permanent: settings, stored data and URLs hang off it
    name: ClassVar[str]
    description: ClassVar[str] = ""
    fetchbox_api: ClassVar[int] = 1  # the plugin API version it was written for
    min_fetchbox: ClassVar[str | None] = None  # when it needs an API 1 addition
    homepage: ClassVar[str | None] = None
    version: ClassVar[str | None] = None  # from the package's metadata when not set
    permissions: ClassVar[frozenset[Permission] | set[Permission]] = frozenset()
    # With NETWORK: the hosts it talks to ("api.opensubtitles.com"); listed, a request to any
    # other is refused (none listed: any host, as before API 1.12). Exact names, no
    # wildcards: each one is shown before it's installed. (API 1.12, Fetchbox 0.22.0)
    hosts: ClassVar[frozenset[str] | set[str]] = frozenset()
    contributes: ClassVar[list[type[Any]]] = []  # media kinds, add-ons and providers
    # Its words in other languages, for people who read Fetchbox in one (API 1.4, Fetchbox
    # 0.11.0): {"ja": {"Find missing subtitles": "ない字幕を探す", "{n} added": "{n} 件追加"}}.
    # Each English text exactly as the plugin shows it (its settings' titles and help, its
    # buttons, panels and messages); {name} stands for a value. Anything left out shows in
    # English.
    translations: ClassVar[dict[str, dict[str, str]]] = {}
