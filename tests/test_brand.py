"""The Fetchbox mark drawn for the tray and the app icons (fetchbox.brand)."""

from __future__ import annotations

import pytest

pytest.importorskip("PIL")

from fetchbox.brand import ACCENT, LEFT_SIDE, WARNING, WHITE, mark


def test_the_full_mark_has_the_box_and_its_three_symbols() -> None:
    img = mark(256)
    assert img.size == (256, 256) and img.mode == "RGBA"
    px = lambda x, y: img.getpixel((x * 4, y * 4))[:3]  # noqa: E731 (64-unit coordinates)
    assert px(32, 3) == ACCENT  # the blue ground above the box
    assert px(0, 0)[:3] == (0, 0, 0) and img.getpixel((0, 0))[3] == 0  # rounded corner
    assert px(30, 52) == LEFT_SIDE  # the left side, below the play button
    assert px(21, 32) == ACCENT  # the play button
    assert px(42, 38) == ACCENT  # the music note's stem
    assert px(32, 18.5) == WHITE  # the TV's screen on the lid


def test_small_icons_get_the_simple_mark() -> None:
    """Under 32 px, three symbols blur together: just the box and the play button."""
    assert mark(16).tobytes() == mark(16, simple=True).tobytes()
    assert mark(32).tobytes() != mark(32, simple=True).tobytes()
    simple = mark(256, simple=True)
    assert simple.getpixel((42 * 4, 38 * 4))[:3] != ACCENT  # no music note


def test_the_warning_dot() -> None:
    assert mark(64, warning=True).getpixel((54, 10))[:3] == WARNING
    assert mark(64).getpixel((54, 10))[:3] != WARNING
