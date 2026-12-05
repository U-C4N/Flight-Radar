"""LanguageScreen: the interface language picker (spec section 7).

A centred panel with a 5-column grid of 20 cards, one per language in
``languages.LANGUAGES``: the pixel-art flag, the native name and the code. Arrow
keys move the focus (left/right one card, up/down one row of 5, clamped), Enter or
a click picks the focused card and dismisses the screen with its code, Esc closes
it with ``None``.

``LanguagePickerApp`` shows the same screen on its own for ``flightradar lang``.
"""

from __future__ import annotations

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget

from ..flags import flag_text
from ..i18n import t
from ..languages import LANGUAGES, Language, normalize_lang
from .radar import MUTED, PHOSPHOR, TEXT

COLUMNS = 5

_MOVES = {"left": -1, "right": 1, "up": -COLUMNS, "down": COLUMNS}


class LanguageCard(Widget, can_focus=True):
    """One language: flag, native name, code (and ``current`` on the active one)."""

    def __init__(self, language: Language, current: bool, ui_lang: str) -> None:
        super().__init__(id=f"lang-{language.code}", classes="-current" if current else None)
        self.language = language
        self.code = language.code
        self.current = current
        self.ui_lang = ui_lang

    def render(self) -> Text:
        out = Text(justify="center", no_wrap=True, overflow="ellipsis", end="")
        out.append_text(flag_text(self.code))
        out.append("\n")
        out.append(self.language.native, style=f"bold {TEXT}")
        out.append("\n")
        out.append(self.code, style=MUTED)
        if self.current:
            out.append(" · ", style=MUTED)
            out.append(t("lang.current", self.ui_lang), style=f"bold {PHOSPHOR}")
        return out

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.screen.dismiss(self.code)


class LanguageScreen(ModalScreen[str | None]):
    """Pick one of the 20 interface languages; dismisses with its code or ``None``."""

    def __init__(self, lang: str = "en") -> None:
        super().__init__()
        self.lang = normalize_lang(lang)

    def compose(self) -> ComposeResult:
        lang = self.lang
        panel = Vertical(id="lang-panel")
        panel.border_title = t("lang.title", lang)
        panel.border_subtitle = t("lang.hint", lang)
        with panel:
            with Grid(id="lang-grid"):
                for language in LANGUAGES:
                    yield LanguageCard(language, language.code == lang, lang)

    def on_mount(self) -> None:
        self.query_one(f"#lang-{self.lang}", LanguageCard).focus(scroll_visible=False)

    @property
    def cards(self) -> list[LanguageCard]:
        return list(self.query(LanguageCard))

    def _focused_index(self) -> int:
        cards = self.cards
        focused = self.focused
        if isinstance(focused, LanguageCard) and focused in cards:
            return cards.index(focused)
        return next((i for i, c in enumerate(cards) if c.code == self.lang), 0)

    def move(self, delta: int) -> None:
        cards = self.cards
        if not cards:
            return
        index = max(0, min(len(cards) - 1, self._focused_index() + delta))
        cards[index].focus()

    def on_key(self, event: events.Key) -> None:
        # Handle every key here so the radar's own keys do not act behind the picker
        # (``q`` is a priority binding of the app, which closes this screen).
        event.stop()
        event.prevent_default()
        key = event.key
        if key in _MOVES:
            self.move(_MOVES[key])
        elif key == "enter":
            cards = self.cards
            if cards:
                self.dismiss(cards[self._focused_index()].code)
        elif key == "escape":
            self.dismiss(None)


class LanguagePickerApp(App[str | None]):
    """The flag picker on its own; ``run()`` returns the chosen code, or None when closed."""

    CSS_PATH = "app.tcss"
    TITLE = "Flight-Radar"
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [Binding("q", "close", show=False, priority=True)]

    def __init__(self, lang: str = "en") -> None:
        super().__init__()
        self.lang = normalize_lang(lang)

    def on_mount(self) -> None:
        self.push_screen(LanguageScreen(self.lang), self.exit)

    def action_close(self) -> None:
        self.exit(None)


def pick_language(current: str = "en") -> str | None:
    """Open the picker full screen and return the chosen code (None: closed without a choice)."""
    return LanguagePickerApp(current).run()
