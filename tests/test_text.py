"""The field for text, as the user types into it."""

import asyncio
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import (
    MockHAClientWebSocket,
    WebSocketGenerator,
)

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component

from .fake_box import FakeBox
from .fake_screen import (
    MOMENT,
    Cover,
    JumpingTextBox,
    Keyboard,
    PlayerSearch,
    Screen,
    TextBox,
)

KEYBOARD = "text.ugoos_am9_pro_keyboard"


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _type(hass: HomeAssistant, text: str) -> None:
    await hass.services.async_call(
        "text", "set_value", {ATTR_ENTITY_ID: KEYBOARD, "value": text}, blocking=True
    )


def _watch(hass: HomeAssistant) -> list[str]:
    """Return the states that the field will have, as the history gets them."""
    states: list[str] = []

    @callback
    def _remember(event: Event[EventStateChangedData]) -> None:
        states.append(event.data["new_state"].state)

    async_track_state_change_event(hass, KEYBOARD, _remember)
    return states


async def _shown(browser: MockHAClientWebSocket, order: dict[str, Any]) -> list[str]:
    """Return what the field shows in a browser until this order is answered."""
    await browser.send_json_auto_id(order)
    shown: list[str] = []
    done = False
    while not done:
        got = await browser.receive_json()
        # Several messages can come as one. A browser draws only after the last of them.
        messages = got if isinstance(got, list) else [got]
        done = any(message["type"] == "result" for message in messages)
        changes = [message.get("event", {}).get("c") for message in messages]
        shown += [change[KEYBOARD]["+"]["s"] for change in changes if change][-1:]
    return shown


@pytest.mark.parametrize(
    ("window", "is_covered", "text"),
    [
        ("virtualkeyboard", False, 'Amélie 2 "Où"'),
        ("virtualkeyboard", True, "Dune"),
        ("numericinput", False, "1234"),
    ],
)
async def test_text_goes_to_the_keyboard_of_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    window: str,
    is_covered: bool,
    text: str,
) -> None:
    screen = Keyboard(window)
    box.kodi.screen = Cover(screen) if is_covered else screen
    await _set_up(hass, entry)
    assert hass.states.get(KEYBOARD).state == ""
    states = _watch(hass)

    await _type(hass, text)
    await asyncio.sleep(2 * MOMENT)

    assert (screen.text, screen.windows) == (text, frozenset())
    assert states == ["…", ""]


@pytest.mark.parametrize(
    "screen",
    [TextBox("12"), TextBox("-179"), JumpingTextBox("12")],
    ids=["window", "setting", "search"],
)
async def test_text_goes_into_a_text_box(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, screen: TextBox
) -> None:
    box.kodi.screen = screen
    await _set_up(hass, entry)

    await _type(hass, "Evening films")
    await asyncio.sleep(2 * MOMENT)

    assert screen.text == "Evening films"


@pytest.mark.parametrize("screensaver", ["none", "of Kodi", "of an add-on"])
async def test_player_searches_for_the_text(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, screensaver: str
) -> None:
    box.kodi.screen = screen = PlayerSearch()
    await _set_up(hass, entry)

    for text in ("Dune", "Alien"):
        if screensaver != "none":
            box.kodi.rest(True)
        if screensaver == "of an add-on":
            box.kodi.screen = Cover(screen)
        await _type(hass, text)
        assert screen.query == text
    # It shows in the text box, so only the first text needs it to get there.
    letter = ("Input.ButtonEvent", {"button": "a", "keymap": "KB"})
    assert box.kodi.orders.count(letter) == 1


async def test_two_texts_at_once(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.screen = screen = PlayerSearch()
    await _set_up(hass, entry)

    await asyncio.gather(_type(hass, "Dune"), _type(hass, "Alien"))

    assert screen.query == "Alien"


@pytest.mark.parametrize(
    "screen", [Screen(), Cover(Keyboard("numericinput"))], ids=["home", "covered"]
)
async def test_nothing_takes_the_text(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, screen: Screen
) -> None:
    box.kodi.screen = screen
    await _set_up(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await _type(hass, "Dune")

    assert str(error.value) == (
        "Nothing on Kodi's screen took the text. "
        "Open a search or select a text box there first"
    )
    assert hass.states.get(KEYBOARD).state == ""


@pytest.mark.parametrize("question", ["XBMC.GetInfoBooleans", "XBMC.GetInfoLabels"])
async def test_kodi_that_quits_while_it_is_asked(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, question: str
) -> None:
    box.kodi.screen = PlayerSearch()
    await _set_up(hass, entry)
    box.kodi.ignores.add(question)

    with pytest.raises(HomeAssistantError) as error:
        await _type(hass, "Dune")

    assert str(error.value).startswith(
        "The box did not confirm this: Kodi gave an incomplete answer"
    )
    assert hass.states.get(KEYBOARD).state == ""


async def test_text_that_cannot_reach_kodi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()
    await _set_up(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await _type(hass, "Dune")

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )
    assert hass.states.get(KEYBOARD).state == ""


async def test_script_that_is_stopped_while_it_types(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _set_up(hass, entry)
    types = {
        "action": "text.set_value",
        "target": {"entity_id": KEYBOARD},
        "data": {"value": "Dune"},
    }
    ready = await async_setup_component(
        hass, "script", {"script": {"search": {"sequence": [types]}}}
    )
    assert ready
    has_begun = asyncio.Event()
    async_track_state_change_event(
        hass, KEYBOARD, callback(lambda _event: has_begun.set())
    )

    script = {ATTR_ENTITY_ID: "script.search"}
    await hass.services.async_call("script", "turn_on", script)
    await has_begun.wait()
    await hass.services.async_call("script", "turn_off", script, blocking=True)
    await hass.async_block_till_done()

    assert box.kodi.orders == []
    assert hass.states.get(KEYBOARD).state == ""


async def test_field_empties_in_the_browser_without_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    hass_ws_client: WebSocketGenerator,
) -> None:
    box.kodi.quit()
    await _set_up(hass, entry)
    browser = await hass_ws_client(hass)
    features = {"coalesce_messages": 1}
    await _shown(browser, {"type": "supported_features", "features": features})
    await _shown(browser, {"type": "subscribe_entities", "entity_ids": [KEYBOARD]})

    shown = await _shown(
        browser,
        {
            "type": "call_service",
            "domain": "text",
            "service": "set_value",
            "target": {"entity_id": KEYBOARD},
            "service_data": {"value": "Dune"},
        },
    )

    assert shown == ["…", ""]
