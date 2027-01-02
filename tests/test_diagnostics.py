"""The file that a user can add to a bug report."""

from datetime import timedelta
from http import HTTPStatus
import json
import re
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .fake_box import MAC, WIFI_MAC, FakeBox, a_minute_later
from .fake_github import FakeGitHub, zip_release


@pytest.fixture(autouse=True)
def _time(freezer: FrozenDateTimeFactory) -> None:
    """Make the start of the box a time that the tests know."""
    freezer.move_to("2027-01-01T12:00:00+00:00")


async def _load(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await _wait(hass, freezer, 6)


async def _wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int = 61
) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _enter_skin(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Enter the page of the skin by hand."""
    form = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "add_on"), context={"source": SOURCE_USER}
    )
    await hass.config_entries.subentries.async_configure(
        form["flow_id"], {CONF_URL: "https://github.com/example/Skin"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_everything_that_is_in_the_file(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Something new in it must also fit what the README says about it."""
    box.kodi.play("film")
    box.kodi.update_mode = 1
    box.kodi.add_ons |= {
        "script.example": ("Example Player", "2.1.20"),
        "skin.example": ("Example Skin", "1.0.0"),
        "plugin.example": ("Example Plugin", "3.0.0"),
    }
    box.origins = "script.example\nskin.example\nplugin.example\n"
    github.projects = {
        "someone/script.example": [
            zip_release("v2.1.20", "2026-12-30T09:00:30Z", "script.example-2.1.20.zip"),
            zip_release("v2.1.21", "2026-12-29T09:00:30Z", "script.example-2.1.21.zip"),
        ],
        "example/Skin": [
            zip_release("v1.0.1", "2026-12-30T09:00:30Z", "skin.example-1.0.1.zip")
        ],
    }
    await _load(hass, entry, freezer)
    await _enter_skin(hass, entry)
    box.output = a_minute_later(box.output)
    await _wait(hass, freezer)

    file = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    assert file == {
        "box": {
            "model": "Ugoos AM9 Pro",
            "project": "CoreELEC/CoreELEC",
            "cpu_usage": 25.0,
            "gpu_usage": 11,
            "memory_usage": 32.1,
            "swap_usage": None,
            "storage_usage": 0.6,
            "load_1m": 1.86,
            "load_5m": 1.89,
            "load_15m": 1.91,
            "network_in": 2000,
            "network_out": 100,
            "cable_speed": 1000,
            "temperature": 39.3,
            "picture_mode": "2160p60hz",
            "hdr_type": "sdr",
            "color_format": "ycbcr_422",
            "color_depth": 10,
            "storage_wear": 10,
            "running_services": 25,
            "failed_services": 0,
            "last_crash": "2026-12-29T00:47:43+00:00",
            "uptime": "2026-12-28T17:10:17.660000+00:00",
            "version": "22.0-Piers",
            "add_on_updates": 0,
        },
        "kodi": {
            "is_connected": True,
            "state": "playing",
            "video_format": "480p H.264",
            "audio_format": "Dolby Digital stereo",
        },
        "add_ons_from_zip_files": [
            {
                "id": "skin.example",
                "name": "Example Skin",
                "version": "1.0.0",
                "project": "example/Skin",
                "newest_release": "1.0.1",
            },
            {
                "id": "script.example",
                "name": "Example Player",
                "version": "2.1.20",
                "project": "someone/script.example",
                "newest_release": "2.1.21",
            },
            {
                "id": "plugin.example",
                "name": "Example Plugin",
                "version": "3.0.0",
                "project": None,
                "newest_release": None,
            },
        ],
    }


async def test_add_on_whose_page_is_not_looked_for_yet(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """GitHub limits how often it answers, so a search can take hours."""
    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.20")
    box.origins = "script.example\n"
    github.status = HTTPStatus.FORBIDDEN
    await _load(hass, entry, freezer)

    file = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    assert file["add_ons_from_zip_files"] == [
        {
            "id": "script.example",
            "name": "Example Player",
            "version": "2.1.20",
            "project": None,
            "newest_release": None,
        }
    ]


async def test_page_that_is_entered_after_a_search_without_result(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The add-on is then in the file with this page, and not without one too."""
    box.kodi.add_ons["skin.example"] = ("Example Skin", "1.0.0")
    box.origins = "skin.example\n"
    github.projects["example/Skin"] = [
        zip_release("v1.0.1", "2026-12-30T09:00:30Z", "skin.example-1.0.1.zip")
    ]
    await _load(hass, entry, freezer)
    await _enter_skin(hass, entry)

    file = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    (add_on,) = file["add_ons_from_zip_files"]
    assert add_on["project"] == "example/Skin"


async def test_box_that_is_off(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    entry: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _load(hass, entry, freezer)
    await box.stop()
    await _wait(hass, freezer)

    file = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    assert file["box"]["temperature"] == 39.3
    assert file["kodi"]["is_connected"] is False


async def test_what_is_left_out(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    entry: MockConfigEntry,
    box: FakeBox,
    login: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    box.kodi.play("film")
    await _load(hass, entry, freezer)
    ready = await async_setup_component(hass, "diagnostics", {})
    assert ready
    client = await hass_client()
    answer = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert answer.status == HTTPStatus.OK
    parts = await answer.json()
    # It finds boxes by their word "root", and is in the file of every integration.
    del parts["integration_manifest"]
    file = json.dumps(parts)

    secrets = [
        login["host"],
        login["password"],
        f'"{login["username"]}"',
        entry.data["host_key"],
        MAC,
        WIFI_MAC,
        "Test Movie",
        "poster",
        "Plex",
    ]
    assert [secret for secret in secrets if secret in file] == []
    # These digits can be a part of another number.
    assert not re.search(rf"\b{login['port']}\b", file)
