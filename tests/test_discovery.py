"""Boxes that announce themselves on the network."""

from ipaddress import ip_address
import socket
from typing import Any
from unittest.mock import Mock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from zeroconf import DNSCache, ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceInfo

from custom_components.coreelec.client import async_get_host_key
from custom_components.coreelec.const import CONF_HOST_KEY, DOMAIN
from homeassistant.components.zeroconf.discovery import ZeroconfDiscovery
from homeassistant.config_entries import (
    SOURCE_IGNORE,
    SOURCE_USER,
    ConfigEntryState,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.loader import async_get_zeroconf

from .fake_box import MAC, OTHER_MAC, WIFI_MAC, FakeBox

MEMORY = "sensor.ugoos_am9_pro_memory_usage"
SFTP = "_sftp-ssh._tcp.local."

# What CoreELEC and LibreELEC announce, also while their SSH is off.
BOX = {"path": "/storage", "u": "root"}


async def _announce(
    hass: HomeAssistant,
    box: FakeBox,
    host: str = "127.0.0.1",
    properties: dict[str, str] = BOX,
) -> list[ConfigFlowResult]:
    """Announce the box to Home Assistant and return what it then offers."""
    service = AsyncServiceInfo(
        SFTP,
        f"LivingRoom.{SFTP}",
        port=box.port,
        properties=properties,
        server="LivingRoom.local.",
        addresses=[ip_address(host).packed],
    )
    network = Mock(spec=Zeroconf, cache=DNSCache())
    network.cache.async_add_records(
        [service.dns_service(), service.dns_text(), *service.dns_addresses()]
    )
    discovery = ZeroconfDiscovery(
        hass,
        network,
        await async_get_zeroconf(hass),
        {},
        {},
        AsyncServiceInfo(SFTP, SFTP),
    )

    discovery.async_service_update(
        network, SFTP, service.name, ServiceStateChange.Added
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_new_box_is_offered(
    hass: HomeAssistant, box: FakeBox, saved: dict[str, Any]
) -> None:
    (offer,) = await _announce(hass, box)
    assert offer["context"]["title_placeholders"] == {"name": "LivingRoom (127.0.0.1)"}
    assert box.passwords_seen == []

    form = await hass.config_entries.flow.async_configure(offer["flow_id"])
    assert form["step_id"] == "zeroconf_confirm"
    (password,) = form["data_schema"].schema
    assert password.description == {"suggested_value": "coreelec"}
    assert form["description_placeholders"]["name"] == "LivingRoom (127.0.0.1)"

    form = await hass.config_entries.flow.async_configure(
        offer["flow_id"], {CONF_PASSWORD: "coreelec"}
    )
    assert form["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        offer["flow_id"], {CONF_PASSWORD: box.password}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Ugoos AM9 Pro"
    assert result["data"] == saved
    assert result["result"].unique_id == MAC
    assert hass.states.get(MEMORY).state == "32.1"


@pytest.mark.parametrize("properties", [{}, {"path": "/home", "u": "root"}])
async def test_other_computers_are_not_offered(
    hass: HomeAssistant, box: FakeBox, properties: dict[str, str]
) -> None:
    offers = await _announce(hass, box, properties=properties)
    assert offers == []


async def test_box_with_ssh_off_is_not_offered(
    hass: HomeAssistant, box: FakeBox
) -> None:
    await box.stop()

    offers = await _announce(hass, box)
    assert offers == []


async def test_ignored_box_is_not_offered_again(
    hass: HomeAssistant, box: FakeBox
) -> None:
    (offer,) = await _announce(hass, box)
    await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IGNORE},
        data={"unique_id": offer["context"]["unique_id"], "title": "LivingRoom"},
    )

    offers = await _announce(hass, box)
    assert offers == []


async def test_offer_goes_away_when_the_box_is_added_by_hand(
    hass: HomeAssistant, box: FakeBox, login: dict[str, Any]
) -> None:
    offers = await _announce(hass, box)
    assert len(offers) == 1

    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=login
    )

    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []


async def test_saved_box_is_not_offered(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, saved: dict[str, Any]
) -> None:
    offers = await _announce(hass, box)
    assert offers == []
    assert entry.data == saved
    assert box.passwords_seen == [box.password]


@pytest.mark.parametrize("saved_as", ["127.0.0.1", "localhost"])
async def test_reinstalled_box_warns_and_is_not_offered_as_a_new_one(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    saved: dict[str, Any],
    saved_as: str,
) -> None:
    data = {**saved, CONF_HOST: saved_as}
    hass.config_entries.async_update_entry(entry, data=data)
    box.reinstall()
    await box.restart()
    await hass.config_entries.async_setup(entry.entry_id)

    (form,) = await _announce(hass, box)

    assert form["step_id"] == "new_identity"
    assert box.passwords_seen == []


async def test_new_box_is_offered_while_the_name_of_a_saved_one_is_unknown(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The name of a box that is off can be unknown, such as one in .local."""
    look_up = socket.getaddrinfo

    def look_up_without_the_box(host: str, *args: Any, **kwargs: Any) -> Any:
        if host == "bedroom.local":
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return look_up(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", look_up_without_the_box)
    data = {**saved, CONF_HOST: "bedroom.local"}
    hass.config_entries.async_update_entry(entry, data=data)
    await box.stop()
    await other.start()

    (offer,) = await _announce(hass, other)
    assert offer["context"]["title_placeholders"] == {"name": "LivingRoom (127.0.0.1)"}


async def test_saved_box_with_a_second_address_keeps_the_first(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, saved: dict[str, Any]
) -> None:
    box.addresses = ["127.0.0.1", "::1"]
    await box.restart()

    offers = await _announce(hass, box, "::1")
    assert offers == []
    assert entry.data == saved


@pytest.mark.parametrize("old_address", ["free", "taken", "taken by a restored box"])
async def test_saved_box_is_followed_to_its_new_address(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
    old_address: str,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.addresses = ["::1"]
    await box.restart()
    if old_address == "taken by a restored box":
        other.restore_backup_of(box)
    if old_address != "free":
        await other.start()

    offers = await _announce(hass, box, "::1")

    assert offers == []
    assert entry.data == {**saved, CONF_HOST: "::1"}
    assert hass.states.get(MEMORY).state == "32.1"
    if old_address == "taken":
        assert other.passwords_seen == []


@pytest.mark.parametrize("first_box_is_on", [True, False])
async def test_second_box_restored_from_the_same_backup_is_offered(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
    first_box_is_on: bool,
) -> None:
    other.restore_backup_of(box)
    other.addresses = ["::1"]
    await other.start()
    if not first_box_is_on:
        await box.stop()

    (offer,) = await _announce(hass, other, "::1")

    assert offer["context"]["title_placeholders"] == {"name": "LivingRoom (::1)"}
    assert entry.data == saved


async def test_box_is_followed_after_home_assistant_was_restarted(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
) -> None:
    box.addresses = ["::1"]
    await box.restart()
    await other.start()
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY

    offers = await _announce(hass, box, "::1")

    assert offers == []
    assert entry.data == {**saved, CONF_HOST: "::1"}
    assert hass.states.get(MEMORY).state == "32.1"


async def test_box_is_followed_with_another_network_adapter(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    hass.config_entries.async_update_entry(entry, unique_id=WIFI_MAC)
    box.addresses = ["::1"]
    await box.restart()

    offers = await _announce(hass, box, "::1")
    assert offers == []
    assert entry.data[CONF_HOST] == "::1"


@pytest.mark.parametrize("same_backup", [False, True])
async def test_boxes_that_swapped_addresses_are_followed(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
    same_backup: bool,
) -> None:
    if same_backup:
        other.restore_backup_of(box)
    other.addresses = ["::1"]
    await other.start()
    host_key = await async_get_host_key("::1", other.port)
    other_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Bedroom",
        unique_id=OTHER_MAC,
        data={**saved, CONF_HOST: "::1", CONF_HOST_KEY: host_key},
    )
    other_entry.add_to_hass(hass)
    await box.stop()
    await other.stop()
    box.addresses, other.addresses = other.addresses, box.addresses
    await box.start()
    await other.start()

    await _announce(hass, box, "::1")
    offers = await _announce(hass, other)

    assert offers == []
    assert entry.data[CONF_HOST] == "::1"
    assert other_entry.data[CONF_HOST] == "127.0.0.1"


async def test_box_switched_on_after_home_assistant_is_read_at_once(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await box.stop()
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await box.start()

    offers = await _announce(hass, box)

    assert offers == []
    assert hass.states.get(MEMORY).state == "32.1"


async def test_offered_box_that_was_reinstalled_since(
    hass: HomeAssistant, box: FakeBox
) -> None:
    (offer,) = await _announce(hass, box)
    box.reinstall()
    await box.restart()

    login = {CONF_PASSWORD: box.password}
    flow_id = offer["flow_id"]
    form = await hass.config_entries.flow.async_configure(flow_id, login)
    assert form["step_id"] == "new_identity"
    assert form["description_placeholders"]["host"] == "127.0.0.1"
    assert box.passwords_seen == []

    result = await hass.config_entries.flow.async_configure(flow_id, login)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_open_offer_warns_when_another_box_was_added_at_its_address(
    hass: HomeAssistant, box: FakeBox, other: FakeBox, login: dict[str, Any]
) -> None:
    (offer,) = await _announce(hass, box)
    await box.stop()
    await other.start()
    added = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=login
    )
    assert added["type"] is FlowResultType.CREATE_ENTRY
    await other.stop()
    await box.start()

    form = await hass.config_entries.flow.async_configure(
        offer["flow_id"], {CONF_PASSWORD: box.password}
    )

    assert box.passwords_seen == []
    assert form["step_id"] == "new_identity"


async def test_saved_box_that_is_offered_after_a_reinstall(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    """It also has a new address, so only the login shows that it is known."""
    box.reinstall()
    box.addresses = ["::1"]
    await box.restart()
    (offer,) = await _announce(hass, box, "::1")

    result = await hass.config_entries.flow.async_configure(
        offer["flow_id"], {CONF_PASSWORD: box.password}
    )
    await hass.async_block_till_done()

    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "::1"
    assert hass.states.get(MEMORY).state == "32.1"
