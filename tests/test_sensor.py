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
from homeassistant.config_entries import RELOAD_AFTER_UPDATE_DELAY, ConfigEntryState
from homeassistant.const import (
    CONF_PORT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.icon import async_get_icons
from homeassistant.helpers.translation import async_translate_state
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
# The sensors that few people need, and what each shows on a box with swap.
OFF_AT_FIRST = {
    "load_5_min": ("1.89", None),
    "load_15_min": ("1.91", None),
    "network_cable_speed": ("1000", "Mbit/s"),
    "running_services": ("25", None),
    "swap_usage": ("100.0", "%"),
}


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


async def _wait(hass: HomeAssistant, seconds: int = 61) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_icons(hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox) -> None:
    """Without one, an entity looks like every other of its kind."""
    box.kodi.update_mode = 1
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    icons = (await async_get_icons(hass, "entity", {DOMAIN}))[DOMAIN]
    registry = er.async_get(hass)

    without_icon = [
        entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.domain in {"button", "sensor", "text"}
        and entity.original_device_class is None
        and not icons[entity.domain].get(entity.translation_key, {}).get("default")
    ]

    assert "sensor.ugoos_am9_pro_add_on_updates" in registry.entities
    assert without_icon == []


async def test_all_sensors(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    shown = _shown(hass)
    started = dt_util.parse_datetime(shown.pop("uptime")[0])
    assert abs(dt_util.utcnow() - timedelta(seconds=326989) - started) < timedelta(
        seconds=10
    )
    assert shown == {
        "gpu_usage": ("11", "%"),
        "memory_usage": ("32.1", "%"),
        "storage_usage": ("0.6", "%"),
        "load_1_min": ("1.86", None),
        "temperature": ("39.3", "°C"),
        "picture_output": ("2160p60hz", None),
        "hdr_type": ("sdr", None),
        "color_format": ("ycbcr_422", None),
        "color_depth": ("10", "bit"),
        "internal_storage_life_used": ("10", "%"),
        "failed_services": ("0", None),
        "last_kodi_crash": ("2026-12-29T00:47:43+00:00", None),
        "system_version": ("22.0-Piers", None),
        "now_playing": ("not_playing", None),
        "video_format": ("not_playing", None),
        "audio_format": ("not_playing", None),
    }

    box.output = a_minute_later(OUTPUT)
    await _wait(hass, 6)

    shown = _shown(hass)
    assert shown["cpu_usage"] == ("25.0", "%")
    assert shown["network_in"] == ("2.0", "kB/s")
    assert shown["network_out"] == ("0.1", "kB/s")


async def test_box_is_read_twice_at_first_and_then_once_a_minute(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    readings = []

    for seconds in (3, 6, 50, 61):
        await _wait(hass, seconds)
        readings.append(box.readings)

    assert readings == [1, 2, 2, 3]


async def test_usage_is_back_a_few_seconds_after_a_restart_was_seen(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.output = a_minute_later(OUTPUT)
    await _wait(hass, 6)
    box.output = with_line(OUTPUT, "/proc/sys/kernel/random/boot_id", "another-boot")
    await _wait(hass)
    assert _shown(hass)["cpu_usage"] == (STATE_UNKNOWN, "%")

    box.output = a_minute_later(box.output)
    await _wait(hass, 6)

    assert _shown(hass)["cpu_usage"] == ("25.0", "%")


async def test_box_that_is_off_is_asked_once_a_minute(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await box.stop()
    # The lost connection itself can ask for one more reading.
    for _ in range(2):
        await _wait(hass, 6)
    await box.start()

    await _wait(hass, 6)
    assert _shown(hass)["memory_usage"][0] == STATE_UNAVAILABLE

    await _wait(hass)
    assert _shown(hass)["memory_usage"][0] == "32.1"


async def test_chip_temperature_is_not_the_rooms(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)

    assert {(entity.domain, entity.entity_category) for entity in entities} == {
        ("binary_sensor", None),
        ("button", EntityCategory.CONFIG),
        ("button", None),
        ("media_player", None),
        ("notify", None),
        ("sensor", None),
        ("sensor", EntityCategory.DIAGNOSTIC),
        ("text", None),
    }


@pytest.mark.parametrize(
    ("status", "text"),
    [
        # All that the HDMI driver of CoreELEC 22 can say.
        ("SDR", "SDR"),
        ("HDR10-GAMMA_ST2084", "HDR10"),
        ("HDR10Plus-VSIF", "HDR10+"),
        ("HDR10-GAMMA_HLG", "HLG"),
        ("HDR10-others", "Other HDR"),
        ("DolbyVision-Std", "Dolby Vision"),
        ("DolbyVision-Lowlatency", "Dolby Vision (low latency)"),
    ],
)
async def test_hdr_type_in_words(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, status: str, text: str
) -> None:
    source = "/sys/class/amhdmitx/amhdmitx0/hdmi_hdr_status"
    box.output = with_line(OUTPUT, source, status)

    await hass.config_entries.async_setup(entry.entry_id)

    state = _shown(hass)["hdr_type"][0]
    shown = async_translate_state(
        hass, state, "sensor", DOMAIN, translation_key="hdr_type", device_class=None
    )
    assert shown == text


@pytest.mark.parametrize(
    ("number", "text"),
    [("0", "RGB"), ("1", "YCbCr 4:2:2"), ("2", "YCbCr 4:4:4"), ("3", "YCbCr 4:2:0")],
)
async def test_color_format_in_words(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, number: str, text: str
) -> None:
    box.output = with_line(OUTPUT, "/sys/class/amhdmitx/amhdmitx0/cs", number)

    await hass.config_entries.async_setup(entry.entry_id)

    state = _shown(hass)["color_format"][0]
    shown = async_translate_state(
        hass, state, "sensor", DOMAIN, translation_key="color_format", device_class=None
    )
    assert shown == text


async def test_failed_services_are_named(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    failed = hass.states.get(f"{PREFIX}failed_services")
    assert (failed.state, failed.attributes["services"]) == ("0", ())

    box.output = (
        OUTPUT
        + "service:smbd.service loaded failed failed Samba SMB Daemon\n"
        + "service:kodi.service loaded failed failed Kodi Media Center\n"
    )
    await _wait(hass)

    failed = hass.states.get(f"{PREFIX}failed_services")
    assert failed.state == "2"
    assert failed.attributes["services"] == ("smbd.service", "kodi.service")
    assert "services" not in hass.states.get(f"{PREFIX}memory_usage").attributes

    box.output = without(OUTPUT, "service:")
    await _wait(hass)

    failed = hass.states.get(f"{PREFIX}failed_services")
    assert (failed.state, failed.attributes["services"]) == (STATE_UNKNOWN, None)


@pytest.mark.parametrize(
    ("what", "name", "video", "audio"),
    [
        ("film", "Test Movie", "480p H.264", "Dolby Digital stereo"),
        ("song", "Test Artist - Öffnung", "Not playing", "MP3 mono"),
        ("picture", "unknown", "Not playing", "Not playing"),
        ("theme", "Not playing", "Not playing", "Not playing"),
        ("nothing", "Not playing", "Not playing", "Not playing"),
    ],
)
async def test_what_plays_in_words(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    what: str,
    name: str,
    video: str,
    audio: str,
) -> None:
    box.kodi.play(what)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    shown = [
        async_translate_state(
            hass, _shown(hass)[key][0], "sensor", DOMAIN, key, device_class=None
        )
        for key in ("now_playing", "video_format", "audio_format")
    ]
    assert shown == [name, video, audio]


@pytest.mark.parametrize(
    ("labels", "name"),
    [
        ({}, "Test Series S0E1: Die offene Tür"),
        ({"VideoPlayer.Season": ""}, "Test Series E1: Die offene Tür"),
        (
            {"VideoPlayer.Season": "", "VideoPlayer.Episode": ""},
            "Test Series: Die offene Tür",
        ),
        ({"VideoPlayer.Title": ""}, "Test Series S0E1"),
        ({"VideoPlayer.Title": "x" * 300}, f"Test Series S0E1: {'x' * 237}"),
    ],
    ids=["all", "no season", "no numbers", "no title", "too long"],
)
async def test_name_of_an_episode(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    labels: dict[str, str],
    name: str,
) -> None:
    box.kodi.play("episode")
    box.kodi.answers["XBMC.GetInfoLabels"].update(labels)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _shown(hass)["now_playing"] == (name, None)


async def test_film_without_sound(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    labels = box.kodi.answers["XBMC.GetInfoLabels"]
    labels["VideoPlayer.AudioCodec"] = labels["VideoPlayer.AudioChannels"] = ""

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _shown(hass)["audio_format"] == ("unknown", None)


async def test_sensors_that_few_need_start_disabled(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.output = with_line(OUTPUT, "/proc/meminfo:SwapTotal", " 1000 kB")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    registry = er.async_get(hass)

    disabled = {
        entity.entity_id.removeprefix(PREFIX)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    }
    assert disabled == set(OFF_AT_FIRST)
    assert not set(OFF_AT_FIRST) & set(_shown(hass))

    for sensor in OFF_AT_FIRST:
        registry.async_update_entity(f"{PREFIX}{sensor}", disabled_by=None)
    await _wait(hass, RELOAD_AFTER_UPDATE_DELAY + 1)

    shown = _shown(hass)
    assert {sensor: shown.get(sensor) for sensor in OFF_AT_FIRST} == OFF_AT_FIRST


@pytest.mark.parametrize(
    ("source", "sensor"),
    [
        ("/sys/class/mpgpu/", "gpu_usage"),
        ("/sys/class/display/", "picture_output"),
        ("/sys/class/amhdmitx/", "hdr_type"),
        ("/sys/class/amhdmitx/", "color_depth"),
        ("/sys/block/", "internal_storage_life_used"),
        ("crash:", "last_kodi_crash"),
    ],
)
async def test_sensor_appears_with_its_first_value(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    caplog: pytest.LogCaptureFixture,
    source: str,
    sensor: str,
) -> None:
    box.output = without(OUTPUT, source)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "memory_usage" in _shown(hass)
    assert sensor not in _shown(hass)

    box.output = OUTPUT
    await _wait(hass)
    await _wait(hass)

    assert _shown(hass)[sensor][0] not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


async def test_sensor_stays_while_it_has_no_value(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    box.output = without(OUTPUT, "/sys/class/mpgpu/")

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert _shown(hass)["gpu_usage"] == (STATE_UNKNOWN, "%")
    # Not even one that is off: the box has never had swap.
    assert er.async_get(hass).async_get(f"{PREFIX}swap_usage") is None


async def test_box_off_and_on_again(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)

    await box.stop()
    await _wait(hass)
    assert {state for state, _ in _shown(hass).values()} == {STATE_UNAVAILABLE}
    await _wait(hass)
    assert caplog.text.count("Error fetching Ugoos AM9 Pro data") == 1
    assert _stack_traces(caplog) == []

    await box.start()
    await _wait(hass)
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

    await _wait(hass)

    assert other.commands != []
    assert {state.state for state in hass.states.async_all()} == {STATE_UNAVAILABLE}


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
    await _wait(hass)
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
