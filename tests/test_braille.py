from flightradar.tui.braille import BrailleCanvas

# (x, y) inside one cell -> bit, spec section 11
DOT_BITS = {
    (0, 0): 0x01,
    (0, 1): 0x02,
    (0, 2): 0x04,
    (1, 0): 0x08,
    (1, 1): 0x10,
    (1, 2): 0x20,
    (0, 3): 0x40,
    (1, 3): 0x80,
}


def test_dimensions():
    c = BrailleCanvas(7, 3)
    assert c.cols == 7 and c.rows == 3
    assert c.width == 14 and c.height == 12


def test_each_dot_alone_gives_expected_character():
    for (x, y), bit in DOT_BITS.items():
        c = BrailleCanvas(2, 2)
        c.set(x, y)
        assert c.lines()[0][0] == chr(0x2800 + bit), (x, y)
        # the same dot in the second cell of the second row
        c2 = BrailleCanvas(2, 2)
        c2.set(x + 2, y + 4)
        assert c2.lines()[1][1] == chr(0x2800 + bit), (x, y)
        assert c2.lines()[0] == "  "


def test_all_dots_give_full_cell():
    c = BrailleCanvas(1, 1)
    for x, y in DOT_BITS:
        c.set(x, y)
    assert c.lines() == ["⣿"]


def test_empty_cells_are_spaces():
    c = BrailleCanvas(3, 2)
    assert c.lines() == ["   ", "   "]
    assert c.cells()[0][0] == (" ", None)


def test_out_of_range_points_are_ignored():
    c = BrailleCanvas(2, 2)
    for x, y in [(-1, 0), (0, -1), (4, 0), (0, 8), (100, 100), (-5, -5)]:
        c.set(x, y, "#ff0000")
    assert c.lines() == ["  ", "  "]
    c.line(-10, -10, 20, 20)  # partly outside: no error, inside part drawn
    assert any(ch != " " for row in c.lines() for ch in row)


def test_last_colour_wins_and_clear():
    c = BrailleCanvas(1, 1)
    c.set(0, 0, "#111111")
    c.set(1, 1, "#222222")
    assert c.cells()[0][0] == (chr(0x2800 + 0x01 + 0x10), "#222222")
    c.clear()
    assert c.lines() == [" "]


def _dots(canvas):
    """Set of lit dot coordinates, decoded from the characters."""
    out = set()
    for row, line in enumerate(canvas.lines()):
        for col, ch in enumerate(line):
            if ch == " ":
                continue
            bits = ord(ch) - 0x2800
            for (x, y), bit in DOT_BITS.items():
                if bits & bit:
                    out.add((col * 2 + x, row * 4 + y))
    return out


def test_circle_is_symmetric_about_centre():
    c = BrailleCanvas(20, 10)  # 40 x 40 dots
    cx, cy, r = 20, 20, 13
    c.circle(cx, cy, r)
    dots = _dots(c)
    assert dots
    for x, y in dots:
        assert (2 * cx - x, y) in dots
        assert (x, 2 * cy - y) in dots
        assert (2 * cx - x, 2 * cy - y) in dots
        d2 = (x - cx) ** 2 + (y - cy) ** 2
        assert (r - 1) ** 2 <= d2 <= (r + 1) ** 2


def test_dashed_circle_has_fewer_dots():
    solid = BrailleCanvas(20, 10)
    solid.circle(20, 20, 15)
    dashed = BrailleCanvas(20, 10)
    dashed.circle(20, 20, 15, dash=3)
    assert 0 < len(_dots(dashed)) < len(_dots(solid))


def test_line_endpoints_and_dash():
    c = BrailleCanvas(10, 1)
    c.line(0, 0, 19, 0)
    assert _dots(c) == {(x, 0) for x in range(20)}
    d = BrailleCanvas(10, 1)
    d.line(0, 0, 19, 0, dash=2)
    assert _dots(d) == {(x, 0) for x in range(20) if (x // 2) % 2 == 0}


def test_text_overrides_dots():
    c = BrailleCanvas(6, 2)
    c.line(0, 1, 11, 1, "#00ff00")
    c.text(1, 0, "ab", "#ff0000")
    cells = c.cells()
    assert cells[0][1] == ("a", "#ff0000")
    assert cells[0][2] == ("b", "#ff0000")
    assert cells[0][0][0] != " " and cells[0][0][1] == "#00ff00"
    assert c.lines()[0][1:3] == "ab"
    # dots set after the text do not replace it
    c.set(2, 0, "#0000ff")
    assert c.cells()[0][1] == ("a", "#ff0000")
    # text beyond the right edge is clipped
    c.text(5, 1, "xyz")
    assert c.lines()[1][5] == "x"
    assert all(len(line) == 6 for line in c.lines())


def test_lines_shape():
    c = BrailleCanvas(13, 5)
    c.circle(13, 10, 8)
    c.text(0, 0, "N")
    lines = c.lines()
    assert len(lines) == 5
    assert all(len(line) == 13 for line in lines)
    cells = c.cells()
    assert len(cells) == 5 and all(len(row) == 13 for row in cells)
