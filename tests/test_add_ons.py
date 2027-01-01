"""The add-ons in Kodi, and the pages that the user enters for them."""

from datetime import timedelta
from http import HTTPStatus
from typing import Any

from aiohttp import ClientTimeout
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coreelec import releases as releases_module
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntryDisabler,
    ConfigEntryState,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_URL,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    EntityCategory,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_translations

from .fake_box import FakeBox
from .fake_github import FakeGitHub, zip_release

PLAYER = "update.ugoos_am9_pro_example_player_update"
SKIN = "update.ugoos_am9_pro_example_skin_update"
COUNT = "sensor.ugoos_am9_pro_add_on_updates"
GPU = "sensor.ugoos_am9_pro_gpu_usage"
KODI = "media_player.ugoos_am9_pro"

PROJECT = "example/Player"
PAGE = f"https://github.com/{PROJECT}"
NEW = zip_release("v2.1.21", "2026-12-31T04:18:35Z", "script.example-2.1.21.zip")
OLD = zip_release("v2.1.20", "2026-12-27T09:00:30Z", "script.example-2.1.20.zip")


@pytest.fixture(autouse=True)
def _in_kodi(box: FakeBox, github: FakeGitHub) -> None:
    """Install two add-ons in Kodi, and publish a release for one of them."""
    box.kodi.add_ons |= {
        "script.example": ("[COLOR orange]Example[/COLOR] Player", "2.1.20"),
        "skin.example": ("Example Skin", "1.0.0"),
    }
    github.projects[PROJECT] = [NEW, OLD]


@pytest.fixture
async def added(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    """Return the box, which is loaded and has told its add-ons."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _open_form(hass: HomeAssistant, entry: MockConfigEntry) -> SubentryFlowResult:
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "add_on"), context={"source": SOURCE_USER}
    )


async def _submit(
    hass: HomeAssistant, form: SubentryFlowResult, page: str = PAGE
) -> SubentryFlowResult:
    """Enter this page in the form, and return what comes after it."""
    result = await hass.config_entries.subentries.async_configure(
        form["flow_id"], {CONF_URL: page}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def _wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, time: timedelta
) -> State | None:
    """Wait, and return the notice of the player."""
    freezer.tick(time)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.states.get(PLAYER)


async def _text(hass: HomeAssistant, kind: str, key: str) -> str:
    """Return what the user reads for an error, or for the end of the form."""
    texts = await async_get_translations(hass, "en", "config_subentries", ["coreelec"])
    return texts[f"component.coreelec.config_subentries.add_on.{kind}.{key}"]


async def test_page_of_an_add_on(
    hass: HomeAssistant, added: MockConfigEntry, box: FakeBox, github: FakeGitHub
) -> None:
    others = {state.entity_id for state in hass.states.async_all()}
    connections = len(box.connections)
    form = await _open_form(hass, added)
    assert form["type"] is FlowResultType.FORM
    assert not form["errors"]

    result = await _submit(hass, form)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Example Player"
    # Nothing else changed: the box and its other entities went on.
    shown = {state.entity_id for state in hass.states.async_all()}
    assert shown - others == {PLAYER}
    assert others <= shown
    assert len(box.connections) == connections
    notice = hass.states.get(PLAYER)
    assert notice.state == STATE_ON
    assert notice.attributes["installed_version"] == "2.1.20"
    assert notice.attributes["latest_version"] == "2.1.21"
    assert notice.attributes["title"] == "Example Player"
    assert notice.attributes["friendly_name"] == "Ugoos AM9 Pro Example Player update"
    assert notice.attributes["release_url"].endswith("/releases/tag/v2.1.21")
    saved = er.async_get(hass).async_get(PLAYER)
    assert saved.entity_category is EntityCategory.DIAGNOSTIC
    assert saved.device_id == er.async_get(hass).async_get(KODI).device_id


@pytest.mark.parametrize(
    "page",
    [
        f"{PAGE}/releases/tag/v2.1.21",
        f" {PAGE}/ ",
        f"{PAGE}.git",
        "Github.com/example/Player",
        "http://www.github.com/example/Player?tab=readme",
    ],
)
async def test_other_ways_to_write_the_address(
    hass: HomeAssistant, added: MockConfigEntry, page: str
) -> None:
    result = await _submit(hass, await _open_form(hass, added), page)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(PLAYER).state == STATE_ON


@pytest.mark.parametrize(
    ("page", "change", "error"),
    [
        ("example/Player", {}, "not_github"),
        ("https://example.org/example/Player", {}, "not_github"),
        ("https://github.com/example", {}, "not_github"),
        (PAGE, {"projects": {}}, "no_zip_file"),
        (PAGE, {"projects": {PROJECT: []}}, "no_zip_file"),
        (PAGE, {"status": HTTPStatus.FORBIDDEN}, "no_answer"),
        (PAGE, {"status": HTTPStatus.BAD_GATEWAY}, "no_answer"),
    ],
)
async def test_form_says_what_is_wrong_and_can_be_sent_again(
    hass: HomeAssistant,
    added: MockConfigEntry,
    github: FakeGitHub,
    page: str,
    change: dict[str, Any],
    error: str,
) -> None:
    works = {name: getattr(github, name) for name in change}
    for name, value in change.items():
        setattr(github, name, value)
    form = await _submit(hass, await _open_form(hass, added), page)
    assert form["type"] is FlowResultType.FORM
    assert form["errors"] == {"base": error}
    assert await _text(hass, "error", error)

    for name, value in works.items():
        setattr(github, name, value)
    result = await _submit(hass, form)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_github_that_does_not_answer(
    hass: HomeAssistant,
    added: MockConfigEntry,
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(releases_module, "TIMEOUT", ClientTimeout(total=0.3))
    github.takes = 1

    form = await _submit(hass, await _open_form(hass, added))

    assert form["errors"] == {"base": "no_answer"}


@pytest.mark.parametrize(
    "files",
    [
        ("script.example.extra-2.1.21.zip",),
        ("plugin.script.example-2.1.21.zip",),
        ("script-example-2.1.21.zip",),
        ("script.example-2.1.21.tar.gz",),
        (),
    ],
)
async def test_file_that_is_not_for_an_add_on_on_the_box(
    hass: HomeAssistant,
    added: MockConfigEntry,
    github: FakeGitHub,
    files: tuple[str, ...],
) -> None:
    github.projects[PROJECT] = [zip_release("v2.1.21", "2026-12-31T04:18:35Z", *files)]

    form = await _submit(hass, await _open_form(hass, added))

    assert form["errors"] == {"base": "no_zip_file"}


async def test_page_without_any_version(
    hass: HomeAssistant, added: MockConfigEntry, github: FakeGitHub
) -> None:
    github.projects[PROJECT] = [
        zip_release("nightly", "2026-12-31T04:18:35Z", "script.example.zip")
    ]

    form = await _submit(hass, await _open_form(hass, added))

    assert form["errors"] == {"base": "no_zip_file"}


async def test_same_page_again(
    hass: HomeAssistant, added: MockConfigEntry, github: FakeGitHub
) -> None:
    await _submit(hass, await _open_form(hass, added))

    github.projects["EXAMPLE/player"] = github.projects[PROJECT]
    result = await _submit(
        hass, await _open_form(hass, added), "https://github.com/EXAMPLE/player"
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert await _text(hass, "abort", "already_configured")
    assert len(added.subentries) == 1


async def test_add_ons_that_are_not_known_yet(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    box.kodi.is_on = False
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await _open_form(hass, entry)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "add_ons_unknown"
    assert await _text(hass, "abort", "add_ons_unknown")

    box.kodi.start()
    await _wait(hass, freezer, timedelta(seconds=61))
    form = await _open_form(hass, entry)
    assert form["type"] is FlowResultType.FORM

    # The box is switched off while the form is open.
    await box.stop()
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    result = await _submit(hass, form)
    assert result["reason"] == "add_ons_unknown"


@pytest.mark.parametrize(
    ("releases", "installed", "update"),
    [
        ([NEW, OLD], "2.1.21", None),
        ([NEW, OLD], "2.1.22", None),
        ([NEW, OLD], "2.1.9", "2.1.21"),
        ([NEW, OLD], "1.17.13", "2.1.21"),
        # Without the release that is installed, an equal number tells nothing.
        ([NEW], "2.1.21+own.1", None),
        # The file has no version in its name, so the release tells it.
        (
            [zip_release("v1.17.13", "2026-12-26T01:40:53Z", "script.example.zip")],
            "1.17.12",
            "1.17.13",
        ),
        (
            [zip_release("1.17.13", "2026-12-26T01:40Z", "script.example-latest.zip")],
            "1.17.13",
            None,
        ),
        # One file for each generation of Kodi: neither name is right for everyone.
        (
            [
                zip_release(
                    "v2.0.30",
                    "2026-10-23T23:20:44Z",
                    "script.example-2.0.30+leia.1.zip",
                    "script.example-2.0.30+matrix.1.zip",
                )
            ],
            "2.0.29+matrix.1",
            "2.0.30",
        ),
        (
            [
                zip_release(
                    "v2.0.30",
                    "2026-10-23T23:20:44Z",
                    "script.example-2.0.30+leia.1.zip",
                    "script.example-2.0.30+matrix.1.zip",
                )
            ],
            "2.0.30+matrix.1",
            None,
        ),
        # GitHub turned the ~ of these versions into a dot.
        (
            [
                zip_release(
                    f"v8.0.0-beta{number}",
                    f"2026-12-{number}T14:04:46Z",
                    f"script.example-8.0.0.beta{number}.zip",
                    prerelease=True,
                )
                for number in (21, 20)
            ],
            "8.0.0~beta20",
            "8.0.0.beta21",
        ),
        (
            [
                zip_release(
                    "v8.0.0-beta21",
                    "2026-12-20T14:04:46Z",
                    "script.example-8.0.0.beta21.zip",
                    prerelease=True,
                )
            ],
            "8.0.0~beta21",
            None,
        ),
        (
            [
                zip_release(
                    "v2.2.0-rc1",
                    "2027-01-02T12:00:00Z",
                    "script.example-2.2.0~rc1.zip",
                    prerelease=True,
                ),
                OLD,
            ],
            "2.1.20",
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
    update: str | None,
) -> None:
    github.projects[PROJECT] = releases
    box.kodi.add_ons["script.example"] = ("Example Player", installed)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    await _submit(hass, await _open_form(hass, entry))

    notice = hass.states.get(PLAYER)
    assert notice.state == (STATE_ON if update else STATE_OFF)
    assert notice.attributes["installed_version"] == installed
    assert notice.attributes["latest_version"] == (update or installed)


async def test_page_with_two_add_ons(
    hass: HomeAssistant, added: MockConfigEntry, github: FakeGitHub
) -> None:
    files = ("script.example-2.1.21.zip", "skin.example-1.0.0.zip")
    github.projects[PROJECT] = [zip_release("v9", "2026-12-31T04:18:35Z", *files)]

    result = await _submit(hass, await _open_form(hass, added))

    assert result["title"] == "Example Player, Example Skin"
    assert hass.states.get(PLAYER).state == STATE_ON
    assert hass.states.get(SKIN).state == STATE_OFF


async def test_update_that_was_installed(
    hass: HomeAssistant,
    added: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _submit(hass, await _open_form(hass, added))

    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.21")
    notice = await _wait(hass, freezer, timedelta(seconds=61))
    assert notice.state == STATE_OFF
    assert notice.attributes["installed_version"] == "2.1.21"

    del box.kodi.add_ons["script.example"]
    notice = await _wait(hass, freezer, timedelta(seconds=61))
    assert notice.state == STATE_UNAVAILABLE


async def test_release_that_comes_later(
    hass: HomeAssistant,
    added: MockConfigEntry,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects[PROJECT] = [OLD]
    await _submit(hass, await _open_form(hass, added))
    assert hass.states.get(PLAYER).state == STATE_OFF

    github.projects[PROJECT] = [NEW, OLD]
    notice = await _wait(hass, freezer, timedelta(hours=13))

    assert notice.state == STATE_ON


async def test_kodi_or_box_that_is_off(
    hass: HomeAssistant,
    added: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _submit(hass, await _open_form(hass, added))

    box.kodi.quit()
    notice = await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(KODI).state == STATE_OFF
    assert notice.state == STATE_ON

    await box.stop()
    notice = await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(GPU).state == STATE_UNAVAILABLE
    assert notice.state == STATE_ON


async def test_start_without_github(
    hass: HomeAssistant,
    added: MockConfigEntry,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _submit(hass, await _open_form(hass, added))

    github.status = HTTPStatus.BAD_GATEWAY
    await hass.config_entries.async_reload(added.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(PLAYER).state == STATE_UNAVAILABLE
    assert hass.states.get(GPU).state == "11"

    github.status = HTTPStatus.OK
    notice = await _wait(hass, freezer, timedelta(minutes=61))
    assert notice.state == STATE_ON


async def test_box_that_the_user_disables(
    hass: HomeAssistant, added: MockConfigEntry
) -> None:
    form = await _open_form(hass, added)
    await hass.config_entries.async_set_disabled_by(
        added.entry_id, ConfigEntryDisabler.USER
    )

    result = await _submit(hass, form)

    assert result["reason"] == "add_ons_unknown"


async def test_box_that_the_user_renames(
    hass: HomeAssistant, added: MockConfigEntry, github: FakeGitHub
) -> None:
    await _submit(hass, await _open_form(hass, added))
    asked = list(github.asked)

    hass.config_entries.async_update_entry(added, title="Living room")
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(PLAYER).state == STATE_ON
    assert github.asked == asked


async def test_page_that_the_user_removes(
    hass: HomeAssistant,
    added: MockConfigEntry,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    others = {state.entity_id for state in hass.states.async_all()}
    await _submit(hass, await _open_form(hass, added))
    (page,) = added.subentries
    asked = github.asked.count(PROJECT)

    hass.config_entries.async_remove_subentry(added, page)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert {state.entity_id for state in hass.states.async_all()} == others
    assert er.async_get(hass).async_get(PLAYER) is None

    await _wait(hass, freezer, timedelta(hours=13))
    await _wait(hass, freezer, timedelta(hours=13))
    assert github.asked.count(PROJECT) == asked

    result = await _submit(hass, await _open_form(hass, added))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(PLAYER).state == STATE_ON


async def test_kodi_that_does_not_tell_its_add_ons(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    box.kodi.refuses = {"Addons.GetAddons"}
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    connected = list(box.kodi.clients)

    box.kodi.play("film")
    await _wait(hass, freezer, timedelta(seconds=61))

    assert hass.states.get(KODI).attributes["media_title"] == "Test Movie"
    assert len(connected) == 1
    assert box.kodi.clients == connected
    assert (await _open_form(hass, entry))["reason"] == "add_ons_unknown"


async def test_number_of_updates_in_kodi(
    hass: HomeAssistant,
    added: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    # Kodi counts updates that it installed itself until its next check.
    box.kodi.outdated = "2"
    await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(COUNT) is None

    box.kodi.update_mode = 1
    await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(COUNT).state == "2"

    box.kodi.outdated = "0"
    await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(COUNT).state == "0"

    box.kodi.update_mode = 0
    await _wait(hass, freezer, timedelta(seconds=61))
    assert hass.states.get(COUNT).state == STATE_UNAVAILABLE
