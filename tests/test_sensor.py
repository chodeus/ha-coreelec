"""The sensors, as Home Assistant shows them."""

from datetime import timedelta
import logging
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coreelec.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_PORT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .fake_box import (
    OTHER_MAC,
    OUTPUT,
    FakeBox,
    a_minute_later,
    with_line,
    without,
)

PREFIX = "sensor.ugoos_am9_pro_"


def _shown(hass: HomeAssistant) -> dict[str, tuple[str, str | None]]:
    """Return the state and unit of every sensor of the box."""
    return {
        state.entity_id.removeprefix(PREFIX): (
            state.state,
            state.attributes.get("unit_of_measurement"),
        )
        for state in hass.states.async_all("sensor")
    }


def _stack_traces(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the messages with a stack trace that a normal log shows."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING and record.exc_info
    ]


async def _wait(hass: HomeAssistant, minutes: int) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_all_sensors(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)

    shown = _shown(hass)
    started = dt_util.parse_datetime(shown.pop("uptime")[0])
    assert abs(dt_util.utcnow() - timedelta(seconds=326989) - started) < timedelta(
        seconds=10
    )
    assert shown == {
        "cpu_usage": (STATE_UNKNOWN, "%"),
        "gpu_usage": ("11", "%"),
        "memory_usage": ("32.1", "%"),
        "storage_usage": ("0.6", "%"),
        "load_1_min": ("1.86", None),
        "load_5_min": ("1.89", None),
        "load_15_min": ("1.91", None),
        "network_in": (STATE_UNKNOWN, "kB/s"),
        "network_out": (STATE_UNKNOWN, "kB/s"),
        "temperature": ("39.3", "°C"),
        "running_services": ("25", None),
        "failed_services": ("0", None),
        "system_version": ("22.0-Piers", None),
    }

    box.output = a_minute_later(OUTPUT)
    await _wait(hass, 1)

    shown = _shown(hass)
    assert shown["cpu_usage"] == ("25.0", "%")
    assert shown["network_in"] == ("2.0", "kB/s")
    assert shown["network_out"] == ("0.1", "kB/s")


async def test_chip_temperature_is_not_the_rooms(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)

    sensors = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)

    assert len(sensors) == 14
    assert {sensor.entity_category for sensor in sensors} == {EntityCategory.DIAGNOSTIC}


async def test_swap_sensor_only_with_swap(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.output = with_line(OUTPUT, "/proc/meminfo:SwapTotal", " 1000 kB")

    await hass.config_entries.async_setup(entry.entry_id)

    assert _shown(hass)["swap_usage"] == ("100.0", "%")


async def test_gpu_sensor_only_if_the_box_reports_it(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.output = without(OUTPUT, "/sys/class/mpgpu/")

    await hass.config_entries.async_setup(entry.entry_id)

    assert "cpu_usage" in _shown(hass)
    assert "gpu_usage" not in _shown(hass)


async def test_box_off_and_on_again(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)

    await box.stop()
    await _wait(hass, 1)
    assert {state for state, _ in _shown(hass).values()} == {STATE_UNAVAILABLE}
    await _wait(hass, 2)
    assert caplog.text.count("Error fetching Ugoos AM9 Pro data") == 1
    assert _stack_traces(caplog) == []

    await box.start()
    await _wait(hass, 3)
    assert _shown(hass)["memory_usage"] == ("32.1", "%")


async def test_another_saved_box_at_the_address_is_not_shown_as_this_one(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
) -> None:
    """Both run from one backup, so the login works on both."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=OTHER_MAC, data={**saved, CONF_PORT: 1}
    ).add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    other.restore_backup_of(box)
    await box.stop()
    await other.start()

    await _wait(hass, 1)

    assert other.commands != []
    assert {state for state, _ in _shown(hass).values()} == {STATE_UNAVAILABLE}


async def test_box_off_when_home_assistant_starts(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await box.stop()
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert _stack_traces(caplog) == []

    await box.start()
    await _wait(hass, 1)
    assert entry.state is ConfigEntryState.LOADED
    assert _shown(hass)["memory_usage"] == ("32.1", "%")


async def test_unload_closes_the_connection(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED

    await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is ConfigEntryState.NOT_LOADED
    await box.wait_until_all_left()
