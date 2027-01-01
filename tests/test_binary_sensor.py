"""The screensaver, as Home Assistant shows it."""

import asyncio

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .fake_box import FakeBox

SCREENSAVER = "binary_sensor.ugoos_am9_pro_screensaver"


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _until(hass: HomeAssistant, expected: str) -> None:
    """Wait until the sensor shows this; time out if it never does."""
    changed = asyncio.Event()
    stop = async_track_state_change_event(
        hass, SCREENSAVER, callback(lambda _: changed.set())
    )
    async with asyncio.timeout(2):
        while hass.states.get(SCREENSAVER).state != expected:
            changed.clear()
            await changed.wait()
    stop()


async def test_screensaver_is_followed_at_once(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.rest(True)
    await _set_up(hass, entry)
    assert hass.states.get(SCREENSAVER).state == STATE_ON

    box.kodi.rest(False)
    await _until(hass, STATE_OFF)

    box.kodi.rest(True)
    await _until(hass, STATE_ON)


async def test_screensaver_of_a_kodi_that_is_off(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()

    await _set_up(hass, entry)

    assert hass.states.get(SCREENSAVER).state == STATE_UNKNOWN
