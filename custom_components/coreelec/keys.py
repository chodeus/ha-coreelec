"""The keys of a remote, pressed and held as Kodi knows them."""

from typing import Final

from .coordinator import Kodi
from .kodi import kodi_errors

ARROWS: Final = ("up", "down", "left", "right")
KEYS: Final = (*ARROWS, "select", "back", "home", "menu", "info")

# Kodi has long presses only for a keyboard, which has names of its own for some keys.
LONG_PRESSES: Final = {
    **{name: name for name in ARROWS},
    "select": "return",
    "back": "browser_back",
    "menu": "menu",
}
# The arrows that act only once when held, in full screen: of a film, and of music.
UNREPEATED: Final = {12005: ("up", "down"), 12006: ARROWS}


async def async_press_key(kodi: Kodi, name: str) -> None:
    """Press a key once."""
    if name == "home":
        # Kodi has no such key on a remote.
        await kodi.async_request("Input.Home")
    else:
        # Like a real remote: Kodi's own Input.Select does nothing during a film.
        await kodi.async_request("Input.ButtonEvent", button=name, keymap="R1")


async def async_hold_key(kodi: Kodi, name: str) -> bool:
    """Hold a key; where a remote repeats it, press it once and return True."""
    is_repeated = name in ARROWS and name not in await _async_unrepeated(kodi)
    if is_repeated or name not in LONG_PRESSES:
        await async_press_key(kodi, name)
    else:
        await kodi.async_request(
            "Input.ButtonEvent", button=LONG_PRESSES[name], keymap="KB", holdtime=1000
        )
    return is_repeated


async def _async_unrepeated(kodi: Kodi) -> tuple[str, ...]:
    """Return the arrows that act only once when held in the window that is open."""
    answer = await kodi.async_request("GUI.GetProperties", properties=["currentwindow"])
    with kodi_errors():
        return UNREPEATED.get(answer["currentwindow"]["id"], ())
