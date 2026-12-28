"""This computer: a notification from Fetchbox's tray icon (the desktop app).

The server can't show anything on the desktop itself: messages wait here, and the tray
takes them each time it checks in (every few seconds) and shows them as the system's
notifications. Offered only when the desktop tray started this server."""

from __future__ import annotations

import os
import time
from collections import deque
from typing import Any, ClassVar

from pydantic import BaseModel

from fetchbox.core.providers import TestResult, registry
from fetchbox.providers.notifiers import Notification, NotifierError, NotifierProvider

# the variable the tray starts its server with (fetchbox.modules.auth.deps.TRAY_ENV; a
# provider doesn't import modules)
TRAY_ENV = "FETCHBOX_SUPERVISOR_TOKEN"
WAITING: deque[dict[str, Any]] = deque(maxlen=20)  # (the oldest go when the tray's away)
_last_seen = 0.0  # when the tray last took its messages (monotonic)
AWAY_AFTER = 60.0  # seconds without the tray checking in: it isn't running


def tray_started() -> bool:
    """This server was started by the desktop tray."""
    return bool(os.environ.get(TRAY_ENV))


def take() -> list[dict[str, Any]]:
    """For the tray: the messages waiting for it, taken once."""
    global _last_seen
    _last_seen = time.monotonic()
    out = list(WAITING)
    WAITING.clear()
    return out


def tray_here() -> bool:
    return tray_started() and time.monotonic() - _last_seen < AWAY_AFTER


class DesktopSettings(BaseModel):
    pass


class DesktopNotifier(NotifierProvider):
    kind: ClassVar[str] = "desktop"
    Settings: ClassVar[type[BaseModel]] = DesktopSettings

    async def send(self, n: Notification) -> None:
        if not tray_started():
            raise NotifierError("only the desktop app shows these: Fetchbox's tray isn't running")
        WAITING.append({"event": n.event, "title": n.title, "body": n.body})

    async def test(self) -> TestResult:
        from fetchbox.core.db import utcnow

        if not tray_here():
            return TestResult(ok=False, message="Only the desktop app shows these: Fetchbox's "
                              "tray icon isn't running on this computer")  # fmt: skip
        await self.send(Notification(event="test", title="Fetchbox test",
                                     body="Notifications work.", level="success",
                                     occurred_at=utcnow()))  # fmt: skip
        return TestResult(ok=True, message="Sent: it pops up on this computer in a moment")


registry.register(DesktopNotifier)
