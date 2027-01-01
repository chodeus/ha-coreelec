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

KEYBOARD = "text.ugoos_am9_pro_keyboard"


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


async def test_text_goes_to_kodi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(KEYBOARD).state == ""
    states = _watch(hass)

    await _type(hass, 'Amélie 2 "Où"')
    await hass.async_block_till_done()

    text = {"text": 'Amélie 2 "Où"', "done": True}
    assert box.kodi.orders == [("Input.SendText", text)]
    assert states == ["…", ""]


async def test_text_that_cannot_reach_kodi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    with pytest.raises(HomeAssistantError) as error:
        await _type(hass, "Dune")

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )
    assert hass.states.get(KEYBOARD).state == ""


async def test_script_that_is_stopped_while_it_types(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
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
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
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
