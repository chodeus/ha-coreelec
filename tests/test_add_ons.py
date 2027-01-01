"""The add-ons in Kodi, and the pages that the user enters for them."""

from datetime import timedelta
from http import HTTPStatus
import logging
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
SERVICE = "update.ugoos_am9_pro_example_service_update"
COUNT = "sensor.ugoos_am9_pro_add_on_updates"
GPU = "sensor.ugoos_am9_pro_gpu_usage"
KODI = "media_player.ugoos_am9_pro"

PROJECT = "example/Player"
PAGE = f"https://github.com/{PROJECT}"
NEW = zip_release("v2.1.21", "2026-12-31T04:18:35Z", "script.example-2.1.21.zip")
OLD = zip_release("v2.1.20", "2026-12-27T09:00:30Z", "script.example-2.1.20.zip")
# Some projects keep one release for their betas, and change only its file.
BETA = zip_release(
    "2.x.x-dev",
    "2026-12-01T12:00:00Z",
    "script.example-2.2.0.beta10.zip",
    prerelease=True,
)
RC = zip_release(
    "v2.2.0-RC1", "2026-12-30T14:04:46Z", "script.example.zip", prerelease=True
)
FINAL = zip_release("v2.2.0", "2026-12-30T14:04:46Z", "script.example-2.2.0.zip")
# Others keep one release for all their files, in any order.
ALL = zip_release(
    "script.example",
    "2026-10-18T16:43:13Z",
    "script.example-2.1.21.zip",
    "script.example-2.1.22.zip",
    "script.example-2.1.20.zip",
)
BETAS = zip_release(
    "beta",
    "2026-10-18T16:43:13Z",
    "script.example-2.2.0.beta9.zip",
    "script.example-2.2.0.beta10.zip",
    prerelease=True,
)


def _for_two_kodis(
    tag: str, published_at: str, version: str, *, prerelease: bool = False
) -> dict[str, Any]:
    """Return a release with a file for each of two generations of Kodi."""
    files = [f"script.example-{version}+{kodi}.1.zip" for kodi in ("leia", "matrix")]
    return zip_release(tag, published_at, *files, prerelease=prerelease)


DEV = _for_two_kodis(
    "2.2.0-dev", "2026-12-30T14:04:46Z", "2.2.0.beta10", prerelease=True
)


@pytest.fixture(autouse=True)
def _in_kodi(box: FakeBox, github: FakeGitHub) -> None:
    """Install two add-ons in Kodi, and publish a release for one of them."""
    box.kodi.add_ons |= {
        "script.example": ("[COLOR orange]Example[/COLOR] Player", "2.1.20"),
        "skin.example": ("Example Skin", "1.0.0"),
    }
    github.projects[PROJECT] = [NEW, OLD]


async def _load(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def added(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    """Return the box, which is loaded and has told its add-ons."""
    await _load(hass, entry)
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
        (PAGE, {"status": HTTPStatus.UNAVAILABLE_FOR_LEGAL_REASONS}, "no_zip_file"),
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
    text = await _text(hass, "error", error)
    assert text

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
        ("script.example.2-2.1.21.zip",),
        ("script.example-extra-2.1.21.zip",),
        ("script.example-extra.zip",),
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


@pytest.mark.parametrize(
    "file",
    [
        "script.example.zip",
        "script.example-main.zip",
        "script.example-master.zip",
        "script.example_latest.zip",
        "script.example_2.1.21.zip",
        "script.example-v2.1.21.zip",
        "script.example-v.2.1.21.zip",
    ],
)
async def test_other_names_of_the_file(
    hass: HomeAssistant, added: MockConfigEntry, github: FakeGitHub, file: str
) -> None:
    github.projects[PROJECT] = [zip_release("v2.1.21", "2026-12-31T04:18:35Z", file)]

    await _submit(hass, await _open_form(hass, added))

    assert hass.states.get(PLAYER).attributes["latest_version"] == "2.1.21"


@pytest.mark.parametrize("tag", ["nightly", "main.2026.12.31", "extra-2.1.21"])
async def test_page_without_any_version(
    hass: HomeAssistant, added: MockConfigEntry, github: FakeGitHub, tag: str
) -> None:
    github.projects[PROJECT] = [
        zip_release(tag, "2026-12-31T04:18:35Z", "script.example.zip")
    ]

    form = await _submit(hass, await _open_form(hass, added))

    assert form["errors"] == {"base": "no_zip_file"}


async def test_same_page_again(
    hass: HomeAssistant, added: MockConfigEntry, box: FakeBox, github: FakeGitHub
) -> None:
    await _submit(hass, await _open_form(hass, added))
    connections = len(box.connections)

    github.projects["EXAMPLE/player"] = github.projects[PROJECT]
    result = await _submit(
        hass, await _open_form(hass, added), "https://github.com/EXAMPLE/player"
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    text = await _text(hass, "abort", "already_configured")
    assert text
    assert len(added.subentries) == 1
    # Nothing is new, so the box stayed connected.
    assert len(box.connections) == connections


async def test_add_on_that_is_installed_after_its_page_was_added(
    hass: HomeAssistant,
    added: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
) -> None:
    files = ("script.example-2.1.21.zip", "service.example-1.0.1.zip")
    github.projects[PROJECT] = [zip_release("v9", "2026-12-31T04:18:35Z", *files)]
    await _submit(hass, await _open_form(hass, added))
    others = {state.entity_id for state in hass.states.async_all()}
    form = await _open_form(hass, added)
    box.kodi.add_ons["service.example"] = ("Example Service", "1.0.0")

    result = await _submit(hass, form)

    assert result["reason"] == "already_configured"
    (page,) = added.subentries.values()
    assert page.title == "Example Player, Example Service"
    shown = {state.entity_id for state in hass.states.async_all()}
    assert shown - others == {SERVICE}
    assert others <= shown
    assert hass.states.get(PLAYER).state == STATE_ON
    assert hass.states.get(SERVICE).attributes["latest_version"] == "1.0.1"


async def test_form_while_kodi_is_off(
    hass: HomeAssistant, added: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()

    result = await _submit(hass, await _open_form(hass, added))

    # The add-ons that it had before are still on the box.
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(PLAYER).state == STATE_ON


async def test_add_on_whose_id_begins_like_another(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, github: FakeGitHub
) -> None:
    box.kodi.add_ons["script.example-tools"] = ("Example Tools", "1.0.0")
    github.projects[PROJECT] = [
        zip_release("v3.0.0", "2026-12-31T04:18:35Z", "script.example-tools-3.0.0.zip")
    ]
    await _load(hass, entry)

    result = await _submit(hass, await _open_form(hass, entry))

    assert result["title"] == "Example Tools"


@pytest.mark.parametrize(
    ("file", "title"),
    [
        ("repository.example.zip", "Example Player"),
        ("repository.example-1.0.1.zip", "Example Player, Example Repository"),
    ],
)
async def test_repository_next_to_an_add_on(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    file: str,
    title: str,
) -> None:
    """The release has the version of the add-on, which says nothing about it."""
    box.kodi.add_ons["repository.example"] = ("Example Repository", "1.0.1")
    files = ("script.example-2.1.21.zip", file)
    github.projects[PROJECT] = [zip_release("v2.1.21", "2026-12-31T04:18:35Z", *files)]
    await _load(hass, entry)

    result = await _submit(hass, await _open_form(hass, entry))

    assert result["title"] == title


async def test_add_ons_that_are_not_known_yet(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    box.kodi.is_on = False
    await _load(hass, entry)
    result = await _open_form(hass, entry)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "add_ons_unknown"
    text = await _text(hass, "abort", "add_ons_unknown")
    assert text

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
        *(
            ([zip_release(tag, "2026-12-26T01:40Z", "script.example.zip")], *versions)
            for tag in ("V1.17.13", "v.1.17.13", "release-1.17.13")
            for versions in (("1.17.12", "1.17.13"), ("1.17.13", None))
        ),
        # Zeros at the end make no difference, but 10 is not 1.
        (
            [zip_release("v2.1.0", "2026-12-26T01:40Z", "script.example.zip")],
            "2.1",
            None,
        ),
        (
            [zip_release("v9", "2026-12-26T01:40Z", "script.example-2.1.zip")],
            "2.1.0",
            None,
        ),
        (
            [zip_release("v9", "2026-12-26T01:40Z", "script.example-2.10.zip")],
            "2.1.0",
            "2.10",
        ),
        # One file for each generation of Kodi: neither name is right for everyone.
        *(
            ([_for_two_kodis(tag, "2026-10-23T23:20:44Z", "2.0.30")], *versions)
            for tag in ("v2.0.30", "release-2.0.30")
            for versions in (("2.0.29+matrix.1", "2.0.30"), ("2.0.30+matrix.1", None))
        ),
        *(
            ([_for_two_kodis(tag, "2026-10-23T23:20:44Z", "2.0.30")], *versions)
            for tag in ("nightly", "2.x.x-dev", "v77")
            for versions in (
                ("2.0.29+matrix.1", "2.0.30+leia.1"),
                ("2.0.30+matrix.1", None),
            )
        ),
        (
            [
                _for_two_kodis(
                    f"v8.0.0-beta{number}",
                    f"2026-12-{number}T14:04:46Z",
                    f"8.0.0.beta{number}",
                    prerelease=True,
                )
                for number in (21, 20)
            ],
            "8.0.0~beta20+matrix.1",
            "8.0.0-beta21",
        ),
        (
            [
                _for_two_kodis("v8.0.0", "2026-12-30T14:04:46Z", "8.0.0"),
                _for_two_kodis(
                    "v8.0.0-beta20",
                    "2026-12-20T14:04:46Z",
                    "8.0.0.beta20",
                    prerelease=True,
                ),
            ],
            "8.0.0~beta20+matrix.1",
            "8.0.0",
        ),
        # Only the files tell which beta this is.
        *(
            ([DEV], *versions)
            for versions in (
                ("2.2.0~alpha9+matrix.1", "2.2.0-dev"),
                ("2.2.0~beta9+matrix.1", "2.2.0-dev"),
                ("2.2.0~beta10+matrix.1", None),
                ("2.2.0~beta11+matrix.1", None),
                ("2.2.0+matrix.1", None),
            )
        ),
        # A second build of the same number, with its own files.
        (
            [
                zip_release(
                    "v2.0.30-2",
                    "2026-12-30T14:04:46Z",
                    "script.example-2.0.30+leia.2.zip",
                    "script.example-2.0.30+matrix.2.zip",
                ),
                _for_two_kodis("v2.0.30", "2026-12-20T14:04:46Z", "2.0.30"),
            ],
            "2.0.30+matrix.1",
            "2.0.30-2",
        ),
        ([ALL], "2.1.20", "2.1.22"),
        ([ALL], "2.1.21", "2.1.22"),
        ([ALL], "2.1.22", None),
        ([BETAS], "2.2.0~beta9", "2.2.0.beta10"),
        ([BETAS], "2.2.0~beta10", None),
        # An older beta that was published later.
        (
            [
                zip_release(
                    "v2.2.0-beta5",
                    "2026-12-15T14:04:46Z",
                    "script.example-2.2.0.beta5.zip",
                    prerelease=True,
                ),
                BETA,
            ],
            "2.2.0~beta10",
            None,
        ),
        # The beta that is installed is not on the page any more.
        ([BETA, OLD], "2.2.0~beta", "2.2.0.beta10"),
        ([BETA, OLD], "2.2.0~alpha11", "2.2.0.beta10"),
        ([BETA, OLD], "2.2.0~beta9", "2.2.0.beta10"),
        ([BETA, OLD], "2.2.0~beta10", None),
        ([BETA, OLD], "2.2.0~beta11", None),
        ([BETA, OLD], "2.2.0~rc1", None),
        ([BETA, OLD], "2.2.0", None),
        ([RC], "2.2.0~beta9", "2.2.0-RC1"),
        ([RC], "2.2.0~rc2", None),
        ([RC], "2.2.0+source.1", None),
        ([FINAL, BETA], "2.2.0~beta9", "2.2.0"),
        ([FINAL, BETA], "2.2.0~rc2", "2.2.0"),
        # The newest version is not always the last that was published.
        ([NEW, FINAL, OLD], "2.1.20", "2.2.0"),
        (
            [BETA | {"published_at": "2026-12-31T12:00:00Z"}, RC],
            "2.2.0~beta9",
            "2.2.0-RC1",
        ),
        # A beta that is on the page, in spite of how its file is named.
        (
            [
                zip_release(
                    "v2.3.0-beta1",
                    "2026-12-30T14:04:46Z",
                    "script.example-2.3.0.beta1.zip",
                    prerelease=True,
                ),
                zip_release(
                    "v2.2.0", "2026-12-25T14:04:46Z", "script.example-2.2.0.zip"
                ),
                zip_release(
                    "v2.2.0-beta.2",
                    "2026-12-20T14:04:46Z",
                    "script.example-2.2.0Beta2.zip",
                    prerelease=True,
                ),
            ],
            "2.2.0~beta2",
            "2.3.0.beta1",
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
    await _load(hass, entry)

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


async def test_names_that_run_together(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, github: FakeGitHub
) -> None:
    box.kodi.add_ons["script.tools_script.example"] = ("Example Tools", "1.0.0")
    file = "script.tools_script.example-1.0.0.zip"
    github.projects = {
        "example/player_script.tools": [NEW],
        "example/player": [zip_release("v1.0.0", "2026-12-31T04:18:35Z", file)],
    }
    await _load(hass, entry)

    for project in github.projects:
        page = f"https://github.com/{project}"
        await _submit(hass, await _open_form(hass, entry), page)

    assert set(hass.states.async_entity_ids("update")) == {
        PLAYER,
        "update.ugoos_am9_pro_example_tools_update",
    }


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
    await _load(hass, entry)
    connected = list(box.kodi.clients)

    box.kodi.play("film")
    await _wait(hass, freezer, timedelta(seconds=61))

    assert hass.states.get(KODI).attributes["media_title"] == "Test Movie"
    assert len(connected) == 1
    assert box.kodi.clients == connected
    result = await _open_form(hass, entry)
    assert result["reason"] == "add_ons_unknown"


@pytest.mark.parametrize(
    "question",
    ["Addons.GetAddons", "Settings.GetSettingValue", "XBMC.GetInfoLabels"],
)
async def test_kodi_that_answers_with_nothing_while_it_quits(
    hass: HomeAssistant,
    added: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    question: str,
) -> None:
    await _submit(hass, await _open_form(hass, added))
    box.kodi.ignores = {question}
    box.kodi.add_ons.clear()

    notice = await _wait(hass, freezer, timedelta(seconds=61))

    assert question in box.kodi.asked
    assert notice.state == STATE_ON
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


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
