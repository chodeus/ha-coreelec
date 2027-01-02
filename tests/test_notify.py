"""The message on Kodi's screen, as the user sends it."""

from collections.abc import Callable
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .fake_box import FakeBox
from .fake_kodi import FakeKodi

NOTIFIER = "notify.ugoos_am9_pro"
MESSAGE = "The washing is done"


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _send(hass: HomeAssistant, **data: Any) -> None:
    await hass.services.async_call(
        "notify", "send_message", {ATTR_ENTITY_ID: NOTIFIER, **data}, blocking=True
    )


@pytest.mark.parametrize(
    ("data", "title", "message"),
    [
        ({"title": "Laundry"}, "Laundry", MESSAGE),
        ({}, "Home Assistant", MESSAGE),
        ({"title": " "}, "Home Assistant", MESSAGE),
        # Kodi draws one line over another.
        (
            {"title": "Laundry\nroom", "message": "Done:\n- washing\n\n- dryer\n"},
            "Laundry room",
            "Done: - washing - dryer",
        ),
        ({"message": "a" * 300}, "Home Assistant", "a" * 300),
        (
            {"title": "t" * 301, "message": "a" * 301},
            "t" * 299 + "…",
            "a" * 299 + "…",
        ),
    ],
)
async def test_message_is_shown_on_the_screen(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    data: dict[str, str],
    title: str,
    message: str,
) -> None:
    await _set_up(hass, entry)
    assert hass.states.get(NOTIFIER).state == STATE_UNKNOWN

    await _send(hass, **{"message": MESSAGE, **data})

    shown = {"title": title, "message": message}
    assert box.kodi.orders == [("GUI.ShowNotification", shown)]
    assert hass.states.get(NOTIFIER).state != STATE_UNKNOWN


def _let_nobody_in(kodi: FakeKodi) -> None:
    kodi.is_allowed = False


@pytest.mark.parametrize("make_unreachable", [FakeKodi.quit, _let_nobody_in])
async def test_user_sees_that_a_message_did_not_reach_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    make_unreachable: Callable[[FakeKodi], None],
) -> None:
    make_unreachable(box.kodi)
    await _set_up(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await _send(hass, message=MESSAGE)

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )
    assert hass.states.get(NOTIFIER).state == STATE_UNKNOWN
