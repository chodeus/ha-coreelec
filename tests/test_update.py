"""The update notices, as Home Assistant shows them."""

from datetime import timedelta
from http import HTTPStatus
import logging

from aiohttp import ClientTimeout
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components import coreelec
from custom_components.coreelec import releases as releases_module
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    EntityCategory,
    Platform,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .fake_box import OUTPUT, FakeBox, with_line, without
from .fake_github import COREELEC, FakeGitHub, release

SYSTEM = "update.ugoos_am9_pro_system_update"
OFFICIAL = "CoreELEC/CoreELEC"
CUSTOM = "example/CoreELEC"
ARM = "Amlogic-ng.arm"
ARM64 = "Amlogic-no.aarch64"
OLD_ARM = "Amlogic-ne.arm"

RC2 = release("22.0-Piers_rc2", "2026-11-10T19:53:20Z", prerelease=True)
OMEGA = release("21.3-Omega", "2025-11-04T20:11:40Z")
PIERS = release("22.0-Piers", "2027-02-01T12:00:00Z")
NEXT_RC = release("22.1-Piers_rc1", "2027-03-01T12:00:00Z", prerelease=True)
LATE_OMEGA = release("21.4-Omega", "2027-03-01T12:00:00Z")
FIX = release("22.0.1-fix", "2027-04-02T12:00:00Z")
# A builder can put more in the name of a file than in the version inside it.
BUILDS = [
    release(f"22.0-Piers-example-EXPERIMENTAL_{number}", published, prerelease=True)
    for number, published in (
        ("20261231102731", "2026-12-31T17:31:43Z"),
        ("20261225103141", "2026-12-25T16:13:08Z"),
    )
]
SAME_DAY = release(
    "22.0-Piers-example_20261231121500", "2026-12-31T15:00:00Z", prerelease=True
)
OTHER_BOX = release("22.0-Piers", "2027-02-01T12:00:00Z", kind="Amlogic-ng-dv.arm")
# Another builder only has the day, and counts on from the second build.
DAYS = [
    release("22.0-Example_20261228.2", "2026-12-28T21:09:18Z"),
    release("22.0-Example_20261228", "2026-12-28T09:41:02Z"),
]
# Nobody has done this yet: two files for the same type of box.
TWO_FILES = [
    BUILDS[0]
    | {
        "tag_name": "22.0-Piers",
        "assets": [
            {"name": f"CoreELEC-{ARM64}-22.0-Piers-{word}_20261231102731.tar"}
            for word in ("example", "other")
        ],
    }
]
MANY = [
    release(f"21.0-Omega_{number}", "2026-12-01T12:00:00Z", kind=ARM)
    for number in range(40)
]


def _runs(
    version: str, built: str, *, kind: str = ARM64, project: str = OFFICIAL
) -> str:
    """Return the output of a box with this system."""
    seconds = int(dt_util.parse_datetime(built).timestamp())
    is_old = int(version.partition(".")[0]) < 22
    return (
        with_line(OUTPUT, "built", str(seconds))
        .replace('VERSION="22.0-Piers"', f'VERSION="{version}"')
        .replace("DISTRO_ARCH", "COREELEC_ARCH" if is_old else "DISTRO_ARCH")
        .replace(ARM64, kind)
        .replace(OFFICIAL, project)
    )


async def _add(hass: HomeAssistant, entry: MockConfigEntry) -> State | None:
    """Add the box, and return its update notice."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.states.get(SYSTEM)


async def _wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, time: timedelta
) -> State | None:
    """Wait, and return the update notice."""
    freezer.tick(time)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.states.get(SYSTEM)


def _problems(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return every error, and the warnings of this integration."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.ERROR
        or (record.levelno == logging.WARNING and "coreelec" in record.name)
    ]


async def test_newer_system(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    hass_ws_client: WebSocketGenerator,
) -> None:
    github.projects[OFFICIAL] = COREELEC
    box.output = _runs("22.0-Piers_rc1", "2026-10-02T01:00Z")

    notice = await _add(hass, entry)

    assert notice.state == STATE_ON
    assert notice.attributes["installed_version"] == "22.0-Piers_rc1"
    assert notice.attributes["latest_version"] == "22.0-Piers_rc2"
    assert notice.attributes["release_url"] == (
        "https://github.com/CoreELEC/CoreELEC/releases/tag/22.0-Piers_rc2"
    )
    assert notice.attributes["title"] == "CoreELEC"
    assert notice.attributes["friendly_name"] == "Ugoos AM9 Pro System update"
    # Nothing can be set or installed here, so it is not under Configuration.
    saved = er.async_get(hass).async_get(SYSTEM)
    assert saved.entity_category is EntityCategory.DIAGNOSTIC
    websocket = await hass_ws_client(hass)
    await websocket.send_json_auto_id(
        {"type": "update/release_notes", "entity_id": SYSTEM}
    )
    answer = await websocket.receive_json()
    # Home Assistant 2026.12 packs the text in a dictionary.
    assert "CoreELEC 22.0-Piers_rc2 is now available." in str(answer["result"])


@pytest.mark.parametrize(
    ("releases", "installed", "built", "kind", "update"),
    [
        (COREELEC, "22.0-Piers_rc2", "2026-11-10T15:10Z", ARM64, None),
        (COREELEC, "22.0-Piers", "2026-12-25T15:32Z", ARM64, None),
        (COREELEC, "21.2-Omega", "2025-01-19T10:00Z", ARM, "21.3-Omega"),
        (COREELEC, "21.3-Omega", "2025-11-04T19:30Z", ARM, None),
        ([OTHER_BOX, *COREELEC], "21.3-Omega", "2025-11-04T19:30Z", ARM, None),
        (COREELEC, "20.5-Nexus", "2024-03-01T10:00Z", ARM, "21.3-Omega"),
        (COREELEC, "9.2.8", "2021-05-01T10:00Z", ARM, "21.3-Omega"),
        ([RC2, OMEGA], "21.3-Omega", "2025-11-04T19:30Z", ARM64, None),
        ([RC2, OMEGA], "21.2-Omega", "2025-01-19T10:00Z", ARM64, "21.3-Omega"),
        ([RC2, OMEGA], "22.0-Piers_rc1", "2026-10-01T21:00Z", ARM64, "22.0-Piers_rc2"),
        ([RC2, OMEGA], "22.0-devel", "2026-11-20T10:00Z", ARM64, None),
        ([RC2, OMEGA], "22.0-devel", "2026-11-01T10:00Z", ARM64, "22.0-Piers_rc2"),
        ([PIERS, RC2], "22.0-Piers_rc2", "2026-11-10T15:10Z", ARM64, "22.0-Piers"),
        ([NEXT_RC, PIERS], "22.0-Piers", "2027-02-01T10:00Z", ARM64, None),
        (
            [NEXT_RC, PIERS, RC2],
            "22.0-Piers_rc2",
            "2026-11-10T15:10Z",
            ARM64,
            "22.1-Piers_rc1",
        ),
        ([LATE_OMEGA, PIERS], "22.0-Piers", "2027-02-01T10:00Z", ARM64, None),
        ([LATE_OMEGA, PIERS], "21.3-Omega", "2025-11-04T19:30Z", ARM64, "21.4-Omega"),
        ([LATE_OMEGA, PIERS], "21.4-Omega", "2027-03-01T10:00Z", ARM64, "22.0-Piers"),
        ([FIX], "22.0.1", "2027-04-01T12:00Z", ARM64, "22.0.1-fix"),
        ([*MANY, FIX], "22.0", "2027-01-01T12:00Z", ARM64, "22.0.1-fix"),
        # This one changes the box from 32-bit to 64-bit programs.
        (COREELEC, "20.2-Nexus", "2023-07-01T10:00Z", OLD_ARM, "21.3-Omega"),
        (
            DAYS,
            "22.0-Example_20261228",
            "2026-12-28T08:30Z",
            ARM64,
            "22.0-Example_20261228.2",
        ),
        (DAYS, "22.0-Example_20261228.2", "2026-12-28T20:10Z", ARM64, None),
        # The first build of the day was taken off the page.
        (
            DAYS[:1],
            "22.0-Example_20261228",
            "2026-12-28T08:30Z",
            ARM64,
            "22.0-Example_20261228.2",
        ),
        (
            BUILDS,
            "22.0-Piers-example_20261225103141",
            "2026-12-25T15:32Z",
            ARM64,
            "22.0-Piers-example-EXPERIMENTAL_20261231102731",
        ),
        (
            BUILDS,
            "22.0-Piers-example_20261231102731",
            "2026-12-31T16:30Z",
            ARM64,
            None,
        ),
        (
            TWO_FILES,
            "22.0-Piers-own_20261231102731",
            "2026-12-31T16:30Z",
            ARM64,
            None,
        ),
        (
            [*BUILDS, SAME_DAY],
            "22.0-Piers-example_20261231102731",
            "2026-12-31T12:30Z",
            ARM64,
            None,
        ),
    ],
)
async def test_which_release_is_an_update(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    releases: list[dict[str, object]],
    installed: str,
    built: str,
    kind: str,
    update: str | None,
) -> None:
    github.projects[CUSTOM] = releases
    box.output = _runs(installed, built, kind=kind, project=CUSTOM)

    notice = await _add(hass, entry)

    assert notice.state == (STATE_ON if update else STATE_OFF)
    assert notice.attributes["installed_version"] == installed
    assert notice.attributes["latest_version"] == (update or installed)


async def test_release_that_comes_later(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    github.projects[CUSTOM] = [RC2]
    box.output = _runs("22.0-Piers_rc2", "2026-11-10T15:10Z", project=CUSTOM)
    notice = await _add(hass, entry)
    assert notice.state == STATE_OFF

    github.projects[CUSTOM] = [PIERS, RC2]
    notice = await _wait(hass, freezer, timedelta(hours=13))

    assert notice.state == STATE_ON
    assert notice.attributes["latest_version"] == "22.0-Piers"
    assert _problems(caplog) == []


async def test_user_who_checks_for_updates(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    github.projects[CUSTOM] = [RC2]
    box.output = _runs("22.0-Piers_rc2", "2026-11-10T15:10Z", project=CUSTOM)
    assert (await _add(hass, entry)).state == STATE_OFF
    github.projects[CUSTOM] = [PIERS, RC2]

    # What the button "Check for updates" of Home Assistant does.
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": SYSTEM}, blocking=True
    )

    assert hass.states.get(SYSTEM).state == STATE_ON


async def test_page_that_is_gone(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    github.projects[CUSTOM] = [RC2]
    box.output = _runs("22.0-Piers_rc2", "2026-11-10T15:10Z", project=CUSTOM)
    assert (await _add(hass, entry)).state == STATE_OFF

    del github.projects[CUSTOM]
    notice = await _wait(hass, freezer, timedelta(hours=13))

    assert notice.state == STATE_UNAVAILABLE
    assert _problems(caplog) == []


async def test_github_that_cannot_be_reached(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    github.projects[OFFICIAL] = COREELEC
    github.status = HTTPStatus.FORBIDDEN
    box.output = _runs("22.0-Piers_rc1", "2026-10-02T01:00Z")
    assert await _add(hass, entry) is None
    assert hass.states.get("sensor.ugoos_am9_pro_gpu_usage").state == "11"
    assert len(_problems(caplog)) == 1
    assert "403" in _problems(caplog)[0]

    github.status = HTTPStatus.OK
    notice = await _wait(hass, freezer, timedelta(minutes=61))
    assert notice.state == STATE_ON

    github.status = HTTPStatus.BAD_GATEWAY
    asked = len(github.asked)
    notice = await _wait(hass, freezer, timedelta(hours=13))
    assert len(github.asked) == asked + 1
    assert notice.state == STATE_ON
    assert notice.attributes["latest_version"] == "22.0-Piers_rc2"


async def test_github_that_does_not_answer(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(releases_module, "TIMEOUT", ClientTimeout(total=0.3))
    github.projects[OFFICIAL] = COREELEC
    github.takes = 1

    await hass.config_entries.async_setup(entry.entry_id)

    assert hass.states.get("sensor.ugoos_am9_pro_gpu_usage").state == "11"
    assert _problems(caplog) == []
    await hass.async_block_till_done(wait_background_tasks=True)
    (problem,) = _problems(caplog)
    assert "TimeoutError" in problem


async def test_box_that_is_off(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects[OFFICIAL] = COREELEC
    box.output = _runs("22.0-Piers_rc1", "2026-10-02T01:00Z")
    await _add(hass, entry)
    await box.stop()

    notice = await _wait(hass, freezer, timedelta(seconds=61))

    gpu = hass.states.get("sensor.ugoos_am9_pro_gpu_usage")
    assert (notice.state, gpu.state) == (STATE_ON, STATE_UNAVAILABLE)

    github.projects[OFFICIAL] = [PIERS, RC2]
    notice = await _wait(hass, freezer, timedelta(hours=13))
    assert notice.attributes["latest_version"] == "22.0-Piers"


async def test_update_that_was_installed(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects |= {OFFICIAL: COREELEC, CUSTOM: BUILDS}
    box.output = _runs("22.0-Piers_rc1", "2026-10-02T01:00Z")
    await _add(hass, entry)

    box.output = _runs("22.0-Piers_rc2", "2026-11-10T15:10Z")
    notice = await _wait(hass, freezer, timedelta(seconds=61))
    assert notice.state == STATE_OFF
    assert notice.attributes["installed_version"] == "22.0-Piers_rc2"

    old = BUILDS[1]["assets"][2]["name"].removesuffix(".tar").partition("64-")[2]
    box.output = _runs(old, "2026-12-25T15:32Z", project=CUSTOM)
    notice = await _wait(hass, freezer, timedelta(seconds=61))
    assert notice.state == STATE_ON
    assert notice.attributes["latest_version"].endswith("_20261231102731")
    assert github.asked == [OFFICIAL, OFFICIAL, CUSTOM]


@pytest.mark.parametrize(
    "site",
    ["https://github.com/", "https://git.example.org/"],
    ids=["from GitHub", "from elsewhere"],
)
async def test_version_in_the_device_info(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
    site: str,
) -> None:
    old = _runs("22.0-Piers_rc1", "2026-10-02T01:00Z")
    box.output = old.replace("https://github.com/", site)
    await _add(hass, entry)
    devices = dr.async_get(hass)
    (device,) = dr.async_entries_for_config_entry(devices, entry.entry_id)
    assert device.sw_version == "22.0-Piers_rc1"

    box.output = box.output.replace("Piers_rc1", "Piers_rc2")
    await _wait(hass, freezer, timedelta(seconds=61))

    assert devices.async_get(device.id).sw_version == "22.0-Piers_rc2"


@pytest.mark.parametrize(
    "platforms",
    [[Platform.SENSOR, Platform.UPDATE], [Platform.UPDATE, Platform.SENSOR]],
    ids=["sensors are ready first", "updates are ready first"],
)
async def test_sensor_that_comes_with_a_new_system(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    platforms: list[Platform],
) -> None:
    for platform in platforms:
        assert await async_setup_component(hass, platform, {})
    monkeypatch.setattr(coreelec, "PLATFORMS", platforms)
    github.projects[OFFICIAL] = COREELEC
    source = "/sys/class/display/mode"
    picture = "sensor.ugoos_am9_pro_picture_output"
    box.output = without(_runs("22.0-Piers_rc1", "2026-10-02T01:00Z"), source)
    await _add(hass, entry)
    assert hass.states.get(picture) is None

    box.output = _runs("22.0-Piers_rc2", "2026-11-10T15:10Z")
    await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(picture).state == "2160p60hz"

    box.output = with_line(box.output, source, "1080p24hz")
    await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(picture).state == "1080p24hz"
    assert _problems(caplog) == []


@pytest.mark.parametrize(
    "releases",
    [None, [RC2 | {"assets": []}], []],
    ids=["no such page", "releases without files", "no releases"],
)
async def test_project_without_a_release_for_this_box(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    caplog: pytest.LogCaptureFixture,
    releases: list[dict[str, object]] | None,
) -> None:
    if releases is not None:
        github.projects[CUSTOM] = releases
    box.output = OUTPUT.replace(OFFICIAL, CUSTOM)

    notice = await _add(hass, entry)

    assert notice is None
    assert github.asked == [CUSTOM]
    assert _problems(caplog) == []


async def test_system_that_is_not_from_github(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    caplog: pytest.LogCaptureFixture,
) -> None:
    box.output = OUTPUT.replace("https://github.com/", "https://git.example.org/")

    notice = await _add(hass, entry)

    assert notice is None
    assert github.asked == []
    assert _problems(caplog) == []
