"""Pixel-art flags drawn with the upper half block, one cell = two pixels."""

from rich.text import Text

FLAG_W, FLAG_H = 9, 6

PALETTE: dict[str, str] = {
    "W": "#FFFFFF",
    "K": "#000000",
    "R": "#D52B1E",
    "Y": "#FFCE00",
    "G": "#009246",
    "B": "#0055A4",
    "N": "#012169",
    "S": "#0A6EBD",
}

FLAGS: dict[str, tuple[str, ...]] = {
    "en": ("WNNWRWNNW", "NWNWRWNWN", "RRRRRRRRR", "RRRRRRRRR", "NWNWRWNWN", "WNNWRWNNW"),
    "tr": ("RRRRRRRRR", "RRWWWRRRR", "RWWRRRWRR", "RWWRRWWWR", "RRWWWRWRR", "RRRRRRRRR"),
    "de": ("KKKKKKKKK", "KKKKKKKKK", "RRRRRRRRR", "RRRRRRRRR", "YYYYYYYYY", "YYYYYYYYY"),
    "fr": ("BBBWWWRRR", "BBBWWWRRR", "BBBWWWRRR", "BBBWWWRRR", "BBBWWWRRR", "BBBWWWRRR"),
    "es": ("RRRRRRRRR", "YYYYYYYYY", "YYYYYYYYY", "YYYYYYYYY", "YYYYYYYYY", "RRRRRRRRR"),
    "it": ("GGGWWWRRR", "GGGWWWRRR", "GGGWWWRRR", "GGGWWWRRR", "GGGWWWRRR", "GGGWWWRRR"),
    "pt": ("GGGGRRRRR", "GGGGRRRRR", "GGGYYRRRR", "GGGYYRRRR", "GGGGRRRRR", "GGGGRRRRR"),
    "nl": ("RRRRRRRRR", "RRRRRRRRR", "WWWWWWWWW", "WWWWWWWWW", "BBBBBBBBB", "BBBBBBBBB"),
    "pl": ("WWWWWWWWW", "WWWWWWWWW", "WWWWWWWWW", "RRRRRRRRR", "RRRRRRRRR", "RRRRRRRRR"),
    "sv": ("SSSYSSSSS", "SSSYSSSSS", "YYYYYYYYY", "YYYYYYYYY", "SSSYSSSSS", "SSSYSSSSS"),
    "fi": ("WWWNWWWWW", "WWWNWWWWW", "NNNNNNNNN", "NNNNNNNNN", "WWWNWWWWW", "WWWNWWWWW"),
    "el": ("SWSSSSSSS", "WWWWWWWWW", "SWSSSSSSS", "WWWWWWWWW", "SSSSSSSSS", "WWWWWWWWW"),
    "cs": ("BWWWWWWWW", "BBWWWWWWW", "BBBWWWWWW", "BBBRRRRRR", "BBRRRRRRR", "BRRRRRRRR"),
    "ro": ("BBBYYYRRR", "BBBYYYRRR", "BBBYYYRRR", "BBBYYYRRR", "BBBYYYRRR", "BBBYYYRRR"),
    "hu": ("RRRRRRRRR", "RRRRRRRRR", "WWWWWWWWW", "WWWWWWWWW", "GGGGGGGGG", "GGGGGGGGG"),
    "uk": ("SSSSSSSSS", "SSSSSSSSS", "SSSSSSSSS", "YYYYYYYYY", "YYYYYYYYY", "YYYYYYYYY"),
    "ru": ("WWWWWWWWW", "WWWWWWWWW", "BBBBBBBBB", "BBBBBBBBB", "RRRRRRRRR", "RRRRRRRRR"),
    "zh": ("RRRYRRRRR", "RYRRYRRRR", "YYYRRRRRR", "RYRYRRRRR", "RRRRRRRRR", "RRRRRRRRR"),
    "ja": ("WWWWWWWWW", "WWWWRWWWW", "WWWRRRWWW", "WWWRRRWWW", "WWWWRWWWW", "WWWWWWWWW"),
    "ko": ("WKWWWWWKW", "WWWRRRWWW", "WWRRRRRWW", "WWNNNNNWW", "WWWNNNWWW", "WKWWWWWKW"),
}

_HALF = "▀"


def _rows(code: str) -> tuple[str, ...]:
    return FLAGS.get(code, FLAGS["en"])


def flag_text(code: str) -> Text:
    """3 lines; line i draws pixel rows 2i (top) and 2i+1 (bottom). Unknown code gives "en"."""
    rows = _rows(code)
    text = Text()
    for i in range(FLAG_H // 2):
        if i:
            text.append("\n")
        top, bottom = rows[2 * i], rows[2 * i + 1]
        for t, b in zip(top, bottom):
            text.append(_HALF, style=f"{PALETTE[t]} on {PALETTE[b]}")
    return text


def flag_mini(code: str) -> Text:
    """One line of 3 cells: pixel columns 1, 4, 7; top = row 1, bottom = row 4."""
    rows = _rows(code)
    text = Text()
    for col in (1, 4, 7):
        text.append(_HALF, style=f"{PALETTE[rows[1][col]]} on {PALETTE[rows[4][col]]}")
    return text
