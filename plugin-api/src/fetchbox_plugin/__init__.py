"""The Fetchbox plugin API, version 2.

Everything exported here is the API: within API 2 it only grows; nothing is removed,
renamed or changes meaning. Each plugin runs in its own process and reaches Fetchbox only
through ``ctx``, which Fetchbox checks against the plugin's permissions. Install
``fetchbox-plugin-api`` to write, type-check and test a plugin; Fetchbox itself includes it
(``fetchbox.plugin`` is the same thing).
"""

from fetchbox_plugin.addon import (
    Addon,
    Choice,
    Choices,
    Panel,
    action,
    assistant_tool,
    chooser,
    every,
    on,
    panel,
)
from fetchbox_plugin.context import Context
from fetchbox_plugin.errors import NotFound, PermissionDenied, Refused
from fetchbox_plugin.events import PUBLIC_EVENTS, PublicEvent
from fetchbox_plugin.kind import (
    MOODS,
    File,
    Group,
    Hit,
    Item,
    KindDeclarationError,
    MediaKind,
    Naming,
    Parsed,
    Picture,
    Qualities,
    Query,
    Shelf,
    Shelves,
    Tile,
    TitleDetails,
)
from fetchbox_plugin.manifest import PERMISSION_WORDS, Permission, Plugin
from fetchbox_plugin.settings import Field, Folder, Secret, Settings, Url
from fetchbox_plugin.types import FileInfo, ItemInfo, SidecarInfo, TitleInfo

API_VERSION = 2

__all__ = [
    "API_VERSION",
    "MOODS",
    "PERMISSION_WORDS",
    "PUBLIC_EVENTS",
    "Addon",
    "Choice",
    "Choices",
    "Context",
    "Field",
    "File",
    "FileInfo",
    "Folder",
    "Group",
    "Hit",
    "Item",
    "ItemInfo",
    "KindDeclarationError",
    "MediaKind",
    "Naming",
    "NotFound",
    "Panel",
    "Parsed",
    "Permission",
    "PermissionDenied",
    "Picture",
    "Plugin",
    "PublicEvent",
    "Qualities",
    "Query",
    "Refused",
    "Secret",
    "Settings",
    "Shelf",
    "Shelves",
    "SidecarInfo",
    "Tile",
    "TitleDetails",
    "TitleInfo",
    "Url",
    "action",
    "assistant_tool",
    "chooser",
    "every",
    "on",
    "panel",
]
