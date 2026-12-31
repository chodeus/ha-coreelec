"""The forms, as the user goes through them."""

import _socket
from datetime import timedelta
import socket
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coreelec.const import CONF_HOST_KEY, DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState, ConfigFlowResult
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from .fake_box import MAC, OTHER_MAC, OUTPUT, WIFI_MAC, FakeBox, with_line, without

MEMORY = "sensor.ugoos_am9_pro_memory_usage"


async def _open_add_form(hass: HomeAssistant) -> ConfigFlowResult:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def _submit(
    hass: HomeAssistant, form: ConfigFlowResult, user_input: dict[str, Any]
) -> ConfigFlowResult:
    result = await hass.config_entries.flow.async_configure(form["flow_id"], user_input)
    await hass.async_block_till_done()
    return result


async def _wait_a_minute(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _form_opened_after_a_minute(hass: HomeAssistant) -> ConfigFlowResult:
    """Return the form that opened by itself because the box cannot be read."""
    await _wait_a_minute(hass)
    assert hass.states.get(MEMORY).state == STATE_UNAVAILABLE
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    return flow


async def test_add_a_box(
    hass: HomeAssistant, login: dict[str, Any], saved: dict[str, Any]
) -> None:
    form = await _open_add_form(hass)
    assert form["type"] is FlowResultType.FORM
    assert not form["errors"]

    result = await _submit(hass, form, login)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Ugoos AM9 Pro"
    assert result["data"] == saved
    assert result["result"].unique_id == MAC
    assert hass.states.get(MEMORY).state == "32.1"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"password": "changed"}, "invalid_auth"),
        ({"output": OUTPUT.replace('"coreelec"', "debian")}, "not_coreelec"),
        ({"status": 1}, "cannot_connect"),
        ({"output": without(OUTPUT, "/proc/uptime")}, "unknown"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
async def test_form_says_what_is_wrong_and_can_be_sent_again(
    hass: HomeAssistant,
    box: FakeBox,
    login: dict[str, Any],
    change: dict[str, Any],
    error: str,
) -> None:
    works = {name: getattr(box, name) for name in change}
    for name, value in change.items():
        setattr(box, name, value)
    form = await _submit(hass, await _open_add_form(hass), login)
    assert form["type"] is FlowResultType.FORM
    assert form["errors"] == {"base": error}

    for name, value in works.items():
        setattr(box, name, value)
    result = await _submit(hass, form, login)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_box_that_is_off_cannot_be_added(
    hass: HomeAssistant, box: FakeBox, login: dict[str, Any]
) -> None:
    await box.stop()

    form = await _submit(hass, await _open_add_form(hass), login)

    assert form["errors"] == {"base": "cannot_connect"}


async def test_address_with_a_typing_error(
    hass: HomeAssistant, login: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The test package blocks lookups; the real one fails here without any network.
    monkeypatch.setattr(socket, "getaddrinfo", _socket.getaddrinfo)
    typed = {**login, CONF_HOST: "192.168.1..20"}

    form = await _submit(hass, await _open_add_form(hass), typed)

    assert form["errors"] == {"base": "cannot_connect"}


async def test_adding_a_saved_box_again_updates_it(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    login: dict[str, Any],
    saved: dict[str, Any],
) -> None:
    hass.config_entries.async_update_entry(entry, data={**saved, CONF_PASSWORD: "old"})
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR

    result = await _submit(hass, await _open_add_form(hass), login)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data == saved
    assert hass.states.get(MEMORY).state == "32.1"
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
async def test_adding_a_reinstalled_box_again_warns_before_it_logs_in(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    login: dict[str, Any],
    saved: dict[str, Any],
    host: str,
) -> None:
    box.reinstall()
    await box.restart()
    box.passwords_seen.clear()

    typed = {**login, CONF_HOST: host}
    form = await _submit(hass, await _open_add_form(hass), typed)
    assert form["step_id"] == "new_identity"
    assert box.passwords_seen == []

    result = await _submit(hass, form, {CONF_PASSWORD: login[CONF_PASSWORD]})
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST_KEY] != saved[CONF_HOST_KEY]
    assert hass.states.get(MEMORY).state == "32.1"


async def test_new_box_at_the_address_of_a_saved_one(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    login: dict[str, Any],
    saved: dict[str, Any],
) -> None:
    await box.stop()
    await other.start()

    form = await _submit(hass, await _open_add_form(hass), login)
    assert form["step_id"] == "new_identity"
    assert other.passwords_seen == []

    result = await _submit(hass, form, {CONF_PASSWORD: other.password})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == OTHER_MAC
    assert entry.data == saved

    # Both are saved with this address now, and the box that answers is known.
    again = await _submit(hass, await _open_add_form(hass), login)
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "already_configured"


async def test_second_box_after_typing_the_address_of_the_first(
    hass: HomeAssistant, entry: MockConfigEntry, other: FakeBox, login: dict[str, Any]
) -> None:
    other.port = 0
    other.password = "Zt9-other"
    await other.start()
    typed = {**login, CONF_PASSWORD: other.password}
    form = await _submit(hass, await _open_add_form(hass), typed)
    assert form["errors"] == {"base": "invalid_auth"}

    result = await _submit(hass, form, {**typed, CONF_PORT: other.port})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == OTHER_MAC


async def test_new_password_on_the_box(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.password = "new"
    await box.restart()
    form = await _form_opened_after_a_minute(hass)
    assert form["step_id"] == "reauth_confirm"

    form = await _submit(hass, form, {CONF_PASSWORD: "typo"})
    assert form["errors"] == {"base": "invalid_auth"}

    result = await _submit(hass, form, {CONF_PASSWORD: "new"})
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"
    assert hass.states.get(MEMORY).state == "32.1"


async def test_reinstalled_box(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    saved: dict[str, Any],
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.reinstall()
    box.password = "coreelec"
    await box.restart()
    box.passwords_seen.clear()
    form = await _form_opened_after_a_minute(hass)
    assert form["step_id"] == "new_identity"
    assert box.passwords_seen == []

    result = await _submit(hass, form, {CONF_PASSWORD: "coreelec"})

    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_HOST_KEY] != saved[CONF_HOST_KEY]
    assert hass.states.get(MEMORY).state == "32.1"


async def test_box_reinstalled_while_the_password_form_is_open(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.password = "new"
    await box.restart()
    form = await _form_opened_after_a_minute(hass)
    box.reinstall()
    await box.restart()
    box.passwords_seen.clear()

    form = await _submit(hass, form, {CONF_PASSWORD: "new"})
    assert form["step_id"] == "new_identity"
    assert box.passwords_seen == []

    result = await _submit(hass, form, {CONF_PASSWORD: "new"})
    assert result["reason"] == "reauth_successful"
    assert hass.states.get(MEMORY).state == "32.1"


async def test_other_installation_started_for_a_while(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, other: FakeBox
) -> None:
    """Like a second CoreELEC on a memory card, to try something out."""
    await hass.config_entries.async_setup(entry.entry_id)
    await box.stop()
    await other.start()
    form = await _form_opened_after_a_minute(hass)
    assert form["step_id"] == "new_identity"
    assert other.passwords_seen == []

    await other.stop()
    await box.start()
    await _wait_a_minute(hass)

    assert hass.states.get(MEMORY).state == "32.1"
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []


async def test_box_moved_to_another_address(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, login: dict[str, Any]
) -> None:
    await box.stop()
    box.port = 0
    await box.start()
    form = await entry.start_reconfigure_flow(hass)
    assert form["step_id"] == "reconfigure"

    result = await _submit(hass, form, {**login, CONF_PORT: box.port})

    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_PORT] == box.port
    assert hass.states.get(MEMORY).state == "32.1"


async def test_reconfigure_refuses_a_different_box(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    login: dict[str, Any],
    saved: dict[str, Any],
) -> None:
    box.output = with_line(OUTPUT, "/sys/class/net/eth0/address", OTHER_MAC)

    result = await _submit(hass, await entry.start_reconfigure_flow(hass), login)

    assert result["reason"] == "different_box"
    assert entry.data == saved


async def test_reconfigure_warns_before_it_logs_in_with_a_new_host_key(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, login: dict[str, Any]
) -> None:
    await box.stop()
    box.port = 0
    box.reinstall()
    await box.start()

    form = await entry.start_reconfigure_flow(hass)
    form = await _submit(hass, form, {**login, CONF_PORT: box.port})
    assert form["step_id"] == "new_identity"
    assert box.passwords_seen == []

    result = await _submit(hass, form, {CONF_PASSWORD: login[CONF_PASSWORD]})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_PORT] == box.port
    assert hass.states.get(MEMORY).state == "32.1"


@pytest.mark.parametrize(
    ("source", "reason"),
    [("add", "already_configured"), ("reconfigure", "reconfigure_successful")],
)
async def test_box_stays_the_same_with_another_network_adapter(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    login: dict[str, Any],
    source: str,
    reason: str,
) -> None:
    """Saved while it only had Wi-Fi; its new cable adapter now comes first."""
    hass.config_entries.async_update_entry(entry, unique_id=WIFI_MAC)
    form = await (
        _open_add_form(hass) if source == "add" else entry.start_reconfigure_flow(hass)
    )

    result = await _submit(hass, form, login)

    assert result["reason"] == reason
    assert entry.unique_id == WIFI_MAC
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
