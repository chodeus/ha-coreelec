"""The buttons, as the user presses them."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coreelec.const import DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from .fake_box import FakeBox

REBOOT = "button.ugoos_am9_pro_reboot"
RESTART_KODI = "button.ugoos_am9_pro_restart_kodi"

# What a real Kodi 21.2 calls its windows.
MENU = {"id": 10000, "label": "Home"}
FILM = {"id": 12005, "label": "Fullscreen video"}
FILM_CONTROLS = {"id": 12901, "label": "Fullscreen OSD"}
MUSIC = {"id": 12006, "label": "Audio visualisation"}

type Order = tuple[str, dict[str, Any]]


def _pressed(name: str) -> Order:
    return "Input.ButtonEvent", {"button": name, "keymap": "R1"}


def _held(name: str) -> Order:
    params = {"button": name, "keymap": "KB", "holdtime": 1000}
    return "Input.ButtonEvent", params


async def _press(hass: HomeAssistant, button: str) -> None:
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: button}, blocking=True
    )


async def _hold(hass: HomeAssistant, button: str) -> dict[str, Any]:
    """Hold a key, and return what the action tells whoever asks."""
    answers = await hass.services.async_call(
        DOMAIN,
        "hold_key",
        {ATTR_ENTITY_ID: button},
        blocking=True,
        return_response=True,
    )
    return answers[button]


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
    await hass.async_block_till_done(wait_background_tasks=True)
    box.commands.clear()

    await _press(hass, button)

    assert box.commands == [command]


@pytest.mark.parametrize(
    ("button", "order"),
    [
        ("up", _pressed("up")),
        ("down", _pressed("down")),
        ("left", _pressed("left")),
        ("right", _pressed("right")),
        ("ok", _pressed("select")),
        ("back", _pressed("back")),
        ("menu", _pressed("menu")),
        ("info", _pressed("info")),
        ("home", ("Input.Home", {})),
    ],
)
async def test_key_is_pressed_in_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    button: str,
    order: Order,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    await _press(hass, f"button.ugoos_am9_pro_{button}")

    assert box.kodi.orders == [order]


@pytest.mark.parametrize(
    ("window", "button", "order"),
    [
        (MENU, "ok", _held("return")),
        (MENU, "back", _held("browser_back")),
        (MENU, "menu", _held("menu")),
        (MENU, "info", _pressed("info")),
        (MENU, "home", ("Input.Home", {})),
        (FILM, "ok", _held("return")),
        (FILM, "back", _held("browser_back")),
        (FILM, "up", _held("up")),
        (FILM, "down", _held("down")),
        (MUSIC, "up", _held("up")),
        (MUSIC, "down", _held("down")),
        (MUSIC, "left", _held("left")),
        (MUSIC, "right", _held("right")),
    ],
)
async def test_held_key_is_one_long_press(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    window: dict[str, Any],
    button: str,
    order: Order,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    box.kodi.window = window

    answer = await _hold(hass, f"button.ugoos_am9_pro_{button}")

    assert box.kodi.orders == [order]
    assert answer == {"repeat": False}


@pytest.mark.parametrize(
    ("window", "button"),
    [
        *((MENU, arrow) for arrow in ("up", "down", "left", "right")),
        *((FILM_CONTROLS, arrow) for arrow in ("up", "down", "left", "right")),
        (FILM, "left"),
        (FILM, "right"),
    ],
)
async def test_held_key_that_a_remote_repeats(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    window: dict[str, Any],
    button: str,
) -> None:
    """It counts as one press, and whoever holds it is told to go on."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    box.kodi.window = window

    answer = await _hold(hass, f"button.ugoos_am9_pro_{button}")

    assert box.kodi.orders == [_pressed(button)]
    assert answer == {"repeat": True}


async def test_automation_holds_a_key(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    """It does not have to take the answer."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    await hass.services.async_call(
        DOMAIN, "hold_key", {ATTR_ENTITY_ID: "button.ugoos_am9_pro_ok"}, blocking=True
    )

    assert box.kodi.orders == [_held("return")]


@pytest.mark.parametrize("button", [REBOOT, RESTART_KODI])
async def test_restart_cannot_be_held(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, button: str
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    box.commands.clear()

    with pytest.raises(ServiceValidationError) as error:
        await _hold(hass, button)

    assert str(error.value) == "Only the keys of the remote can be held"
    assert box.commands == []


@pytest.mark.parametrize("cut_off", ["loses_connection", "kills_commands"])
async def test_only_a_reboot_may_cut_off_its_own_command(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, cut_off: str
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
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


@pytest.mark.parametrize("use", [_press, _hold])
async def test_user_sees_that_a_key_did_not_reach_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    use: Callable[[HomeAssistant, str], Awaitable[Any]],
) -> None:
    box.kodi.quit()
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    with pytest.raises(HomeAssistantError) as error:
        await use(hass, "button.ugoos_am9_pro_up")

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )


async def test_held_arrow_while_kodi_quits(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    """It tells no window then, so nobody knows what the arrow would do."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    box.kodi.ignores = {"GUI.GetProperties"}

    with pytest.raises(HomeAssistantError, match="Kodi gave an incomplete answer"):
        await _hold(hass, "button.ugoos_am9_pro_up")

    assert box.kodi.orders == []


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
