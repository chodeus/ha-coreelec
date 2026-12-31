"""The forms, as the user goes through them."""

import _socket
import socket
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.coreelec.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .fake_box import MAC, OUTPUT, WIFI_MAC, FakeBox, without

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
    assert entry.state is ConfigEntryState.SETUP_RETRY

    result = await _submit(hass, await _open_add_form(hass), login)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data == saved
    assert hass.states.get(MEMORY).state == "32.1"
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []


async def test_box_stays_the_same_with_another_network_adapter(
    hass: HomeAssistant, entry: MockConfigEntry, login: dict[str, Any]
) -> None:
    """Saved while it only had Wi-Fi; its new cable adapter now comes first."""
    hass.config_entries.async_update_entry(entry, unique_id=WIFI_MAC)

    result = await _submit(hass, await _open_add_form(hass), login)

    assert result["reason"] == "already_configured"
    assert entry.unique_id == WIFI_MAC
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
