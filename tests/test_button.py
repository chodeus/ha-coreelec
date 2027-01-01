"""The buttons, as the user presses them."""

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .fake_box import FakeBox

REBOOT = "button.ugoos_am9_pro_reboot"
RESTART_KODI = "button.ugoos_am9_pro_restart_kodi"


async def _press(hass: HomeAssistant, button: str) -> None:
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: button}, blocking=True
    )


@pytest.mark.parametrize(
    ("button", "command"),
    [
        (REBOOT, "systemctl reboot"),
        (RESTART_KODI, "systemctl restart --no-block kodi"),
    ],
)
async def test_button_runs_its_command(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    button: str,
    command: str,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.commands.clear()

    await _press(hass, button)

    assert box.commands == [command]


@pytest.mark.parametrize(
    ("button", "order"),
    [
        ("up", ("Input.ButtonEvent", {"button": "up", "keymap": "R1"})),
        ("down", ("Input.ButtonEvent", {"button": "down", "keymap": "R1"})),
        ("left", ("Input.ButtonEvent", {"button": "left", "keymap": "R1"})),
        ("right", ("Input.ButtonEvent", {"button": "right", "keymap": "R1"})),
        ("ok", ("Input.ButtonEvent", {"button": "select", "keymap": "R1"})),
        ("back", ("Input.ButtonEvent", {"button": "back", "keymap": "R1"})),
        ("home", ("Input.Home", {})),
    ],
)
async def test_key_is_pressed_in_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    button: str,
    order: tuple[str, dict[str, str]],
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    await _press(hass, f"button.ugoos_am9_pro_{button}")

    assert box.kodi.orders == [order]


@pytest.mark.parametrize("cut_off", ["loses_connection", "kills_commands"])
async def test_only_a_reboot_may_cut_off_its_own_command(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, cut_off: str
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    setattr(box, cut_off, True)

    await _press(hass, REBOOT)
    assert box.commands[-1] == "systemctl reboot"

    with pytest.raises(HomeAssistantError, match="The command was cut off"):
        await _press(hass, RESTART_KODI)


async def test_user_sees_why_a_button_failed(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.status = 1

    with pytest.raises(HomeAssistantError) as error:
        await _press(hass, RESTART_KODI)

    assert str(error.value) == (
        "The box did not confirm this: The command ended with status 1"
    )


async def test_user_sees_that_a_key_did_not_reach_kodi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    with pytest.raises(HomeAssistantError) as error:
        await _press(hass, "button.ugoos_am9_pro_up")

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )


async def test_buttons_of_a_box_that_is_off(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await box.stop()

    with pytest.raises(HomeAssistantError, match="The box did not confirm this: "):
        await _press(hass, REBOOT)

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)
    for button in (REBOOT, RESTART_KODI):
        assert hass.states.get(button).state == STATE_UNAVAILABLE
