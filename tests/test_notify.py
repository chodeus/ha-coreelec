"""The message on Kodi's screen, as the user sends it."""

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .fake_box import FakeBox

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
    ("data", "title"),
    [
        ({"message": MESSAGE, "title": "Laundry"}, "Laundry"),
        ({"message": MESSAGE}, "Home Assistant"),
    ],
)
async def test_message_is_shown_on_the_screen(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    data: dict[str, str],
    title: str,
) -> None:
    await _set_up(hass, entry)
    assert hass.states.get(NOTIFIER).state == STATE_UNKNOWN

    await _send(hass, **data)

    shown = {"title": title, "message": MESSAGE}
    assert box.kodi.orders == [("GUI.ShowNotification", shown)]
    assert hass.states.get(NOTIFIER).state != STATE_UNKNOWN


async def test_message_with_line_breaks_stays_below_its_title(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _set_up(hass, entry)

    await _send(hass, message="Done:\n- washing\n\n- dryer\n")

    # The third line would be drawn over the title.
    shown = {"title": "Home Assistant", "message": "Done: - washing - dryer"}
    assert box.kodi.orders == [("GUI.ShowNotification", shown)]


async def test_user_sees_that_a_message_did_not_reach_kodi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()
    await _set_up(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await _send(hass, message=MESSAGE)

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )
    assert hass.states.get(NOTIFIER).state == STATE_UNKNOWN
