"""What ``ctx`` raises that a plugin may want to catch."""

from __future__ import annotations


class NotFound(LookupError):
    """There's no such title, item or file (any more): ``except NotFound``."""


class Refused(PermissionError):
    """Something a plugin may not do, such as changing another plugin's sidecar."""


class PermissionDenied(Refused):
    """A ``ctx`` call outside the plugin's permissions (or a host it didn't list): from
    Fetchbox 0.22.0 plugins run in their own process, and Fetchbox checks every call. Shown
    on the plugin's card and in Health."""
