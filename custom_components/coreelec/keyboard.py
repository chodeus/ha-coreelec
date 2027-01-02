"""Types a text where Kodi takes one: its keyboard, a text box or a player's search."""

from asyncio import sleep
from typing import Final

from .coordinator import Kodi
from .kodi import kodi_errors
from .playback import IS_SCREENSAVER_ON

# Kodi's own keyboard and number box. Both take a text from any place on them, and only
# the keyboard also takes it when something hides it.
KEYBOARDS: Final = (
    "Window.IsActive(virtualkeyboard)",
    "Window.IsModalDialogTopmost(numericinput)",
)
# PM4K and the players made from it draw their own letters here, which take no text.
PLAYER_SEARCH: Final = "Window.IsModalDialogTopmost(script-plex-search.xml)"
PLAYER_TEXT_BOX: Final = "650"
FOCUS: Final = "System.CurrentControlID"

# How often to look if Kodi has done something, and the seconds in between.
LOOKS: Final = 20
PAUSE: Final = 0.1
# Seconds. A screensaver of an add-on needs some time to close its own window.
WAKE_TIME: Final = 2.0


async def async_type(kodi: Kodi, text: str) -> bool:
    """Type this text and confirm it. False means that nothing on the screen took it."""
    if await _async_is(kodi, IS_SCREENSAVER_ON):
        # It swallows the first key or action, and can hide what takes the text.
        await _async_do_nothing(kodi)
        await sleep(WAKE_TIME)
    has_keyboard = await _async_is(kodi, *KEYBOARDS)
    has_player_search = await _async_is(kodi, PLAYER_SEARCH)
    if has_player_search:
        await _async_select_text_box(kodi)
    # Before the text, which can move the focus.
    focus = await _async_label(kodi, FOCUS)
    await kodi.async_request("Input.SendText", text=text, done=True)
    if has_keyboard or focus.startswith("-"):
        # A negative number is a setting of Kodi, which tells nothing about these.
        return True
    is_typed = await _async_becomes(kodi, f"Control.GetLabel({focus}).index(1)", text)
    if is_typed and has_player_search:
        # The player reads its text box at the next action, which can overtake the text.
        await _async_do_nothing(kodi)
    return is_typed


async def _async_select_text_box(kodi: Kodi) -> None:
    """Give the text box of the player's search the focus."""
    if await _async_label(kodi, FOCUS) != PLAYER_TEXT_BOX:
        # Only a letter from a keyboard leads there. The text then replaces it.
        await kodi.async_request("Input.ButtonEvent", button="a", keymap="KB")
        await _async_becomes(kodi, FOCUS, PLAYER_TEXT_BOX)


async def _async_do_nothing(kodi: Kodi) -> None:
    """Send an action that does nothing by itself."""
    await kodi.async_request("Input.ExecuteAction", action="noop")


async def _async_becomes(kodi: Kodi, name: str, wanted: str) -> bool:
    """Wait until this label of Kodi is the wanted one, and tell if it is."""
    for _ in range(LOOKS):
        if await _async_label(kodi, name) == wanted:
            return True
        await sleep(PAUSE)
    return False


async def _async_is(kodi: Kodi, *names: str) -> bool:
    """Tell if Kodi says yes to one of these."""
    answer = await kodi.async_request("XBMC.GetInfoBooleans", booleans=names)
    with kodi_errors():
        return any(answer[name] for name in names)


async def _async_label(kodi: Kodi, name: str) -> str:
    """Return a label of Kodi."""
    answer = await kodi.async_request("XBMC.GetInfoLabels", labels=[name])
    with kodi_errors():
        label: str = answer[name]
        return label
