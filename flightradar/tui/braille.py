"""A braille dot canvas: each terminal cell holds 2 x 4 dots.

Pure Python, no Textual or Rich import, so it can be tested and reused anywhere.
Dot (x, y) inside a cell (x 0-1, y 0-3) maps to the Unicode braille bits:

    (0,0)=0x01 (1,0)=0x08
    (0,1)=0x02 (1,1)=0x10
    (0,2)=0x04 (1,2)=0x20
    (0,3)=0x40 (1,3)=0x80

and the cell character is ``chr(0x2800 + bits)``. A terminal cell is about twice
as tall as it is wide, so the dots are close to square and circles look round.
"""

from __future__ import annotations

import math

BRAILLE_BASE = 0x2800
_BITS = ((0x01, 0x02, 0x04, 0x40), (0x08, 0x10, 0x20, 0x80))  # [x][y]


class BrailleCanvas:
    def __init__(self, cols: int, rows: int) -> None:
        self.cols = max(0, int(cols))
        self.rows = max(0, int(rows))
        self.width = self.cols * 2
        self.height = self.rows * 4
        self.clear()

    # -- state -----------------------------------------------------------------

    def clear(self) -> None:
        self._bits = [[0] * self.cols for _ in range(self.rows)]
        self._colors: list[list[str | None]] = [[None] * self.cols for _ in range(self.rows)]
        self._text: list[list[tuple[str, str | None] | None]] = [
            [None] * self.cols for _ in range(self.rows)]

    # -- drawing ---------------------------------------------------------------

    def set(self, x: float, y: float, color: str | None = None) -> None:
        """Light the dot at (x, y); points outside the canvas are ignored."""
        xi = int(math.floor(x + 0.5))
        yi = int(math.floor(y + 0.5))
        if xi < 0 or yi < 0 or xi >= self.width or yi >= self.height:
            return
        row, col = yi >> 2, xi >> 1
        self._bits[row][col] |= _BITS[xi & 1][yi & 3]
        if color is not None:
            self._colors[row][col] = color

    def is_set(self, x: int, y: int) -> bool:
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return False
        return bool(self._bits[y >> 2][x >> 1] & _BITS[x & 1][y & 3])

    def line(self, x0: float, y0: float, x1: float, y1: float, color: str | None = None,
             dash: int = 0) -> None:
        """Bresenham line; ``dash > 0`` draws ``dash`` dots on, ``dash`` dots off."""
        xa, ya = int(math.floor(x0 + 0.5)), int(math.floor(y0 + 0.5))
        xb, yb = int(math.floor(x1 + 0.5)), int(math.floor(y1 + 0.5))
        dx, dy = abs(xb - xa), -abs(yb - ya)
        sx = 1 if xa < xb else -1
        sy = 1 if ya < yb else -1
        err = dx + dy
        i = 0
        while True:
            if dash <= 0 or (i // dash) % 2 == 0:
                self.set(xa, ya, color)
            if xa == xb and ya == yb:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                xa += sx
            if e2 <= dx:
                err += dx
                ya += sy
            i += 1

    def circle(self, cx: float, cy: float, r: float, color: str | None = None, dash: int = 0) -> None:
        """Circle outline, symmetric about its centre; ``dash > 0`` makes it dashed."""
        for i, (x, y) in enumerate(circle_points(cx, cy, r, ordered=dash > 0)):
            if dash <= 0 or (i // dash) % 2 == 0:
                self.set(x, y, color)

    def text(self, col: int, row: int, s: str, color: str | None = None) -> None:
        """Overlay characters on cells starting at (col, row); clipped at the edges."""
        if row < 0 or row >= self.rows:
            return
        for i, ch in enumerate(s):
            c = col + i
            if 0 <= c < self.cols:
                self._text[row][c] = (ch, color)

    def has_text(self, col: int, row: int) -> bool:
        return 0 <= row < self.rows and 0 <= col < self.cols and self._text[row][col] is not None

    # -- output ----------------------------------------------------------------

    def cells(self) -> list[list[tuple[str, str | None]]]:
        """Character and colour of every cell; text overrides dots, empty cells are spaces."""
        out: list[list[tuple[str, str | None]]] = []
        for r in range(self.rows):
            bits_row, color_row, text_row = self._bits[r], self._colors[r], self._text[r]
            line: list[tuple[str, str | None]] = []
            for c in range(self.cols):
                txt = text_row[c]
                if txt is not None:
                    line.append(txt)
                elif bits_row[c]:
                    line.append((chr(BRAILLE_BASE + bits_row[c]), color_row[c]))
                else:
                    line.append((" ", None))
            out.append(line)
        return out

    def lines(self) -> list[str]:
        return ["".join(ch for ch, _ in row) for row in self.cells()]


def circle_points(cx: float, cy: float, r: float, ordered: bool = False) -> list[tuple[int, int]]:
    """Dots of a circle outline, mirrored from one octant so the result is symmetric.

    With ``ordered`` the points are sorted by angle (clockwise from the top), which
    dashed outlines need.
    """
    if r <= 0:
        return [(int(math.floor(cx + 0.5)), int(math.floor(cy + 0.5)))]
    pts: set[tuple[float, float]] = set()
    limit = int(math.ceil(r / math.sqrt(2))) + 1
    for d in range(limit + 1):
        if d > r:
            break
        e = round(math.sqrt(max(r * r - d * d, 0.0)))
        if e < d - 1:
            break
        for a, b in ((d, e), (e, d)):
            for sa in (1, -1):
                for sb in (1, -1):
                    pts.add((sa * a, sb * b))
    ox, oy = math.floor(cx + 0.5), math.floor(cy + 0.5)
    points = [(int(ox + px), int(oy + py)) for px, py in pts]
    if ordered:
        points.sort(key=lambda p: math.atan2(p[0] - ox, -(p[1] - oy)) % (2 * math.pi))
    return points
