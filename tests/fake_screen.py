"""What is open on the screen of the fake Kodi, and what a text does there.

All of this was seen on a real Kodi 21.2 with PM4K, and on a 22.0 with a player made
from it.
"""

import asyncio
from functools import partial
from typing import Any, Final, override

# The seconds that Kodi can need for a key or a text after it has said OK.
MOMENT: Final = 0.05
# The seconds that a screensaver of an add-on can need to close its window.
CLOSING: Final = 0.5


def _active(name: str) -> str:
    return f"Window.IsActive({name})"


def _topmost(name: str) -> str:
    return f"Window.IsModalDialogTopmost({name})"


class Screen:
    """The home screen, where nothing takes a text."""

    # What Kodi answers with yes when it is asked what is open.
    windows: frozenset[str] = frozenset()
    # The number of the control that is selected, and of the one that takes a text.
    focus = "9000"
    text_box = ""
    text = ""

    def obey(self, method: str, params: dict[str, Any]) -> None:
        """Do what this order does here."""
        if method == "Input.SendText":
            _soon(self._take, params["text"])

    def label(self, name: str) -> str:
        """Return what Kodi tells about its controls; empty for most of them."""
        if name == "System.CurrentControlID":
            return self.focus
        # Kodi's settings have negative numbers, about which it tells nothing.
        is_told = self.text_box.isdigit()
        is_text = name == f"Control.GetLabel({self.text_box}).index(1)"
        return self.text if is_told and is_text else ""

    def _take(self, text: str) -> None:
        if self.focus == self.text_box:
            self.text = text


class TextBox(Screen):
    """A window or a page of settings with its text box selected."""

    def __init__(self, number: str) -> None:
        self.focus = self.text_box = number


class JumpingTextBox(TextBox):
    """A text box that selects the results as soon as it has a text."""

    @override
    def obey(self, method: str, params: dict[str, Any]) -> None:
        # Kodi can be this fast: the focus has moved before it has said OK.
        if method == "Input.SendText":
            self._take(params["text"])
            self.focus = "13"


class Keyboard(Screen):
    """Kodi's own keyboard or number box, with one of its keys selected."""

    focus = "300"

    def __init__(self, name: str) -> None:
        self.name = name
        self.windows = frozenset({_active(name), _topmost(name)})

    @override
    def obey(self, method: str, params: dict[str, Any]) -> None:
        if method == "Input.SendText" and params["done"]:
            _soon(self._close_with, params["text"])

    def _close_with(self, text: str) -> None:
        self.text = text
        self.windows = frozenset()


class Cover(Screen):
    """A dialog of an add-on that hides another window, like its screensaver does."""

    focus = ""

    def __init__(self, hidden: Screen) -> None:
        self.hidden = hidden
        if isinstance(hidden, Keyboard):
            self.windows = frozenset({_active(hidden.name)})

    @override
    def obey(self, method: str, params: dict[str, Any]) -> None:
        # Kodi gives a text to its keyboard wherever that is, but not to its number box.
        if _active("virtualkeyboard") in self.windows:
            self.hidden.obey(method, params)


class PlayerSearch(Screen):
    """The letters that PM4K draws, with the first one selected."""

    windows = frozenset({_topmost("script-plex-search.xml")})
    focus = "1001"
    text_box = "650"
    # What the player searches for.
    query = ""

    @override
    def obey(self, method: str, params: dict[str, Any]) -> None:
        if method == "Input.ButtonEvent" and params == {"button": "a", "keymap": "KB"}:
            _soon(self._type_a)
        elif method == "Input.ExecuteAction" and self.focus == self.text_box:
            # An action can overtake a text. The player then reads the old one.
            self.query = self.text
        else:
            super().obey(method, params)

    def _type_a(self) -> None:
        self.focus = self.text_box
        self.text += "a"
        self.query = self.text


def _soon(change: Any, *values: Any) -> None:
    asyncio.get_running_loop().call_later(MOMENT, partial(change, *values))
