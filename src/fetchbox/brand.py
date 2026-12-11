"""The Fetchbox mark, drawn with Pillow for the tray and the app icons (no image files).

A solid 3D box on a blue rounded square: a play button on the left side, a music note on
the right and a TV lying on the lid. Small icons (under 32 px) use the simple mark, the
same box with just the play button, since three symbols blur together there.

The same drawing is in ``web/static/logo.svg`` (full) and ``web/static/favicon.svg``
(simple); the coordinates here match those files (a 64 x 64 square).
"""

from __future__ import annotations

import math
from typing import Any

ACCENT = (37, 99, 235)  # the web UI's --accent
WARNING = (217, 119, 6)
WHITE = (255, 255, 255)
LEFT_SIDE = (233, 238, 248)
RIGHT_SIDE = (205, 214, 230)

Matrix = tuple[float, float, float, float, float, float]  # SVG's matrix(a b c d e f)
Point = tuple[float, float]


def _mul(m: Matrix, n: Matrix) -> Matrix:
    """m after n (SVG nesting: an outer transform m around an inner n)."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D,
            a * E + c * F + e, b * E + d * F + f)  # fmt: skip


def _apply(m: Matrix, pts: list[Point]) -> list[Point]:
    a, b, c, d, e, f = m
    return [(a * x + c * y + e, b * x + d * y + f) for x, y in pts]


def _translate(x: float, y: float) -> Matrix:
    return (1, 0, 0, 1, x, y)


def _scale(s: float) -> Matrix:
    return (s, 0, 0, s, 0, 0)


def _rotate(deg: float) -> Matrix:
    r = math.radians(deg)
    return (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)


def _ellipse(cx: float, cy: float, rx: float, ry: float, n: int = 72) -> list[Point]:
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
            for i in range(n)]  # fmt: skip


def _rrect(x: float, y: float, w: float, h: float, r: float) -> list[Point]:
    pts: list[Point] = []
    for cx, cy, start in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                          (x + r, y + h - r, 90), (x + r, y + r, 180)):  # fmt: skip
        for i in range(9):
            t = math.radians(start + 90 * i / 8)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return pts


def _quad(p0: Point, p1: Point, p2: Point, n: int = 12) -> list[Point]:
    out = []
    for i in range(1, n + 1):
        t = i / n
        out.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))  # fmt: skip
    return out


# The cube's sides, and the matrices that put a 20 x 20 symbol on each.
TOP: list[Point] = [(32, 8), (53, 18.5), (32, 29), (11, 18.5)]
LEFT: list[Point] = [(11, 18.5), (32, 29), (32, 56), (11, 45.5)]
RIGHT: list[Point] = [(32, 29), (53, 18.5), (53, 45.5), (32, 56)]
ON_LEFT: Matrix = (1.05, 0.525, 0, 1.35, 11, 18.5)
ON_RIGHT: Matrix = (1.05, -0.525, 0, 1.35, 32, 29)
ON_TOP: Matrix = _mul(
    (1.05, -0.525, 1.05, 0.525, 11, 18.5),
    _mul(_translate(10, 10), _mul(_rotate(90), _mul(_scale(0.9), _translate(-10, -10)))),
)
SIMPLE_ZOOM: Matrix = _mul(_translate(32, 32), _mul(_scale(1.14), _translate(-32, -32)))


def _play(hole: tuple[int, int, int]) -> list[tuple[list[Point], tuple[int, int, int]]]:
    return [(_ellipse(10, 10, 7.4, 7.4), ACCENT), ([(7.4, 5.6), (15, 10), (7.4, 14.4)], hole)]


def _note() -> list[tuple[list[Point], tuple[int, int, int]]]:
    flag = [(11.2, 4.2), *_quad((11.2, 4.2), (15.5, 5.4), (15.3, 9.8)),
            *_quad((15.3, 9.8), (14.3, 7.2), (11.2, 6.8))]  # fmt: skip
    stem = [(9.4, 4.2), (11.3, 4.2), (11.3, 14.2), (9.4, 14.2)]
    return [(_ellipse(7.6, 14, 3.1, 2.4), ACCENT), (stem, ACCENT), (flag, ACCENT)]


def _tv(hole: tuple[int, int, int]) -> list[tuple[list[Point], tuple[int, int, int]]]:
    return [(_rrect(3, 4, 14, 10.4, 2), ACCENT), (_rrect(5, 6, 10, 6.4, 1), hole),
            (_rrect(7.5, 14.6, 5, 1.7, 0.8), ACCENT)]  # fmt: skip


def shapes(simple: bool = False) -> list[tuple[list[Point], tuple[int, int, int]]]:
    """The mark as filled polygons in a 64 x 64 square, back to front (ground excluded)."""
    out: list[tuple[list[Point], tuple[int, int, int]]] = [
        (TOP, WHITE), (LEFT, LEFT_SIDE), (RIGHT, RIGHT_SIDE)]  # fmt: skip
    out += [(_apply(ON_LEFT, p), c) for p, c in _play(LEFT_SIDE)]
    if simple:
        return [(_apply(SIMPLE_ZOOM, p), c) for p, c in out]
    out += [(_apply(ON_RIGHT, p), c) for p, c in _note()]
    out += [(_apply(ON_TOP, p), c) for p, c in _tv(WHITE)]
    return out


def mark(size: int = 64, *, simple: bool | None = None, warning: bool = False) -> Any:
    """The mark as a ``size`` x ``size`` RGBA image. ``simple`` defaults to sizes under 32 px.
    ``warning`` adds the amber dot (top right) the tray shows when something needs a look."""
    from PIL import Image, ImageDraw

    if simple is None:
        simple = size < 32
    ss = 4  # drawn 4x larger, then reduced: smooth edges
    k = size * ss / 64
    img = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size * ss - 1, size * ss - 1), radius=round(14 * k), fill=ACCENT)
    for pts, colour in shapes(simple):
        d.polygon([(x * k, y * k) for x, y in pts], fill=colour)
    if warning:
        d.ellipse((size * ss * 0.62, 0, size * ss - 1, size * ss * 0.38), fill=WARNING)
    return img.reduce(ss)
