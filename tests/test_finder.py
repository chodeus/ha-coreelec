"""The pages of add-ons that Home Assistant finds without being told."""

from datetime import timedelta
from http import HTTPStatus
import logging
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coreelec import finder
from custom_components.coreelec.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_URL, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .fake_box import FakeBox
from .fake_github import FakeGitHub, copy, zip_release

PLAYER = "update.ugoos_am9_pro_example_player_update"
SKIN = "update.ugoos_am9_pro_example_skin_update"
KODI = "media_player.ugoos_am9_pro"

PROJECT = "example/Player"
COPY = "someone/Player"
NAMESAKE = "someone/script.example"

# What a Ugoos AM9 Pro printed for COMMAND in finder.py, with other names.
ORIGINS = """\
/storage/.kodi/addons/plugin.example/addon.xml:<website>https://www.example.org
/storage/.kodi/addons/plugin.example/addon.xml:<source>https://github.com/example/Plugin
/storage/.kodi/addons/script.example/addon.xml:<website>https://www.example.org
/storage/.kodi/addons/script.example/addon.xml:<source>https://github.com/example/Player
script.example
"""
LATER = timedelta(minutes=61)
NEXT_DAY = timedelta(hours=13)


def _releases(
    *versions: str, add_on_id: str = "script.example"
) -> list[dict[str, Any]]:
    """Return a release for each version, the newest one first."""
    return [
        zip_release(
            f"v{version}", f"2026-12-{day}T09:00:30Z", f"{add_on_id}-{version}.zip"
        )
        for day, version in zip(range(30, 10, -1), versions, strict=False)
    ]


@pytest.fixture(autouse=True)
def _in_kodi(box: FakeBox) -> None:
    """Install one add-on from a zip file, and one from a repository."""
    box.origins = ORIGINS
    box.kodi.add_ons |= {
        "plugin.example": ("Example Plugin", "3.0.0"),
        "script.example": ("Example Player", "2.1.20"),
    }


async def _load(hass: HomeAssistant, entry: MockConfigEntry) -> State | None:
    """Start, and return the notice of the player."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.states.get(PLAYER)


async def _wait(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    time: timedelta = timedelta(seconds=61),
) -> State | None:
    """Wait, and return the notice of the player."""
    freezer.tick(time)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.states.get(PLAYER)


async def _enter(hass: HomeAssistant, entry: MockConfigEntry, project: str) -> None:
    """Enter a page by hand."""
    form = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "add_on"), context={"source": SOURCE_USER}
    )
    await hass.config_entries.subentries.async_configure(
        form["flow_id"], {CONF_URL: f"https://github.com/{project}"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)


def _notices(hass: HomeAssistant) -> set[str]:
    return set(hass.states.async_entity_ids("update"))


def _crashes(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.exc_info and record.levelno >= logging.ERROR
    ]


@pytest.mark.parametrize("generation", ["", "+matrix.1"])
async def test_page_that_the_add_on_names(
    hass: HomeAssistant, entry: MockConfigEntry, github: FakeGitHub, generation: str
) -> None:
    newest = f"2.1.21{generation}"
    github.projects[PROJECT] = _releases(newest, f"2.1.20{generation}")

    notice = await _load(hass, entry)

    assert notice.state == STATE_ON
    assert notice.attributes["installed_version"] == "2.1.20"
    assert notice.attributes["latest_version"] == newest
    assert notice.attributes["title"] == "Example Player"
    entities = er.async_get(hass)
    assert entities.async_get(PLAYER).device_id == entities.async_get(KODI).device_id
    # Kodi looks for the updates of the other one itself.
    assert _notices(hass) == {PLAYER}
    assert "example/Plugin" not in github.asked


async def test_project_with_the_name_of_the_add_on(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, github: FakeGitHub
) -> None:
    box.origins = "script.example\n"
    github.projects = {
        NAMESAKE: _releases("2.1.21", "2.1.20"),
        "someone/script.example.tools": _releases("2.1.22", "2.1.20"),
    }

    notice = await _load(hass, entry)

    assert notice.attributes["latest_version"] == "2.1.21"


async def test_copy_of_the_page_that_the_add_on_names(
    hass: HomeAssistant, entry: MockConfigEntry, github: FakeGitHub
) -> None:
    github.projects = {
        PROJECT: _releases("1.18.0", "1.17.13"),
        COPY: _releases("2.1.21", "2.1.20"),
        "other/Player": _releases("2.0.1", "2.0.0"),
        "unchanged/Player": _releases("2.1.22", "2.1.20"),
    }
    github.copies[PROJECT] = [
        copy("unchanged/Player", is_changed=False),
        copy("other/Player"),
        copy(COPY),
    ]

    notice = await _load(hass, entry)

    assert notice.attributes["latest_version"] == "2.1.21"


@pytest.mark.parametrize(
    "projects",
    [
        {},
        {PROJECT: []},
        {PROJECT: _releases("2.1.21")},
        {PROJECT: _releases("2.1.21", "2.1.20", add_on_id="script.example.extra")},
        # Somebody else's build of the same version has the next versions of its own.
        {PROJECT: [], COPY: _releases("2.1.21-own", "2.1.20-own")},
        {NAMESAKE: _releases("2.1.21-own", "2.1.20-own")},
        # Either of them can be the one that it came from.
        {
            PROJECT: [],
            COPY: _releases("2.1.21", "2.1.20"),
            "other/Player": _releases("2.1.22", "2.1.20"),
        },
        {
            NAMESAKE: _releases("2.1.21", "2.1.20"),
            "other/script.example": _releases("2.1.22", "2.1.20"),
        },
        {NAMESAKE: _releases("2.1.22", "2.1.20"), COPY: _releases("2.1.21", "2.1.20")},
    ],
)
async def test_no_page_is_certain(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    github: FakeGitHub,
    projects: dict[str, Any],
) -> None:
    github.projects = projects
    github.copies[PROJECT] = [copy(COPY), copy("other/Player")]

    notice = await _load(hass, entry)
    assert notice is None
    assert _notices(hass) == set()


async def test_version_that_a_page_gets_later(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    notice = await _load(hass, entry)
    assert notice is None
    github.projects[PROJECT] = _releases("2.1.21", "2.1.20")

    # A restart alone asks nothing: GitHub limits how often it answers.
    github.asked.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert PROJECT not in github.asked

    notice = await _wait(hass, freezer, NEXT_DAY)
    assert notice.state == STATE_ON


@pytest.mark.parametrize("way", ["restart", "reconfigure", "add again"])
async def test_page_is_kept(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    github: FakeGitHub,
    login: dict[str, Any],
    way: str,
) -> None:
    github.projects = {PROJECT: [], COPY: _releases("2.1.21", "2.1.20")}
    github.copies[PROJECT] = [copy(COPY)]
    await _load(hass, entry)
    github.asked.clear()
    # The box tells its add-ons before this answer is there.
    github.takes = 0.2

    if way == "restart":
        await hass.config_entries.async_reload(entry.entry_id)
    elif way == "reconfigure":
        form = await entry.start_reconfigure_flow(hass)
        await hass.config_entries.flow.async_configure(form["flow_id"], login)
    else:
        await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=login
        )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(PLAYER).state == STATE_ON
    assert sorted(github.asked) == ["CoreELEC/CoreELEC", COPY]


@pytest.mark.parametrize("name", ["Example Player", "New Example"])
async def test_update_that_was_installed(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    name: str,
) -> None:
    github.projects[PROJECT] = _releases("2.1.21", "2.1.20")
    notice = await _load(hass, entry)
    assert notice.state == STATE_ON

    box.kodi.add_ons["script.example"] = (name, "2.1.21")
    notice = await _wait(hass, freezer)

    assert notice.state == STATE_OFF
    assert notice.attributes["title"] == name


@pytest.mark.parametrize("is_published_later", [False, True])
async def test_other_variant_of_an_add_on(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    is_published_later: bool,
) -> None:
    """Variants have the same ID, but each one has its own page."""
    box.kodi.add_ons["script.example"] = ("Example Player", "1.17.13")
    github.projects = {PROJECT: _releases("1.18.0", "1.17.13"), COPY: []}
    github.copies[PROJECT] = [copy(COPY)]
    notice = await _load(hass, entry)
    assert notice.attributes["latest_version"] == "1.18.0"

    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.20")
    if is_published_later:
        notice = await _wait(hass, freezer)
        assert notice.state == STATE_OFF
    github.projects[COPY] = _releases("2.1.21", "2.1.20")
    wait = NEXT_DAY if is_published_later else timedelta(seconds=61)
    notice = await _wait(hass, freezer, wait)

    assert notice.attributes["latest_version"] == "2.1.21"
    assert _notices(hass) == {PLAYER}


@pytest.mark.parametrize("generation", ["", "+matrix.1"])
@pytest.mark.parametrize("own", ["-own", "-1", "+20261201"])
async def test_variants_that_count_alike(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    own: str,
    generation: str,
) -> None:
    box.kodi.add_ons["script.example"] = ("Example Player", f"2.1.20{own}")
    github.projects = {
        PROJECT: _releases(f"2.1.21{generation}", f"2.1.20{generation}"),
        COPY: _releases(f"2.1.22{own}", f"2.1.21{own}", f"2.1.20{own}"),
    }
    github.copies[PROJECT] = [copy(COPY)]
    notice = await _load(hass, entry)
    assert notice.attributes["latest_version"] == f"2.1.22{own}"

    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.21")
    notice = await _wait(hass, freezer)

    assert notice.state == STATE_OFF
    assert notice.attributes["latest_version"] == "2.1.21"


async def test_older_version_of_a_copy(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Another copy has it too, but this is the one that it came from before."""
    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.21")
    github.projects = {
        COPY: _releases("2.1.21", "2.1.20"),
        "other/Player": _releases("2.1.20"),
    }
    github.copies[PROJECT] = [copy(COPY), copy("other/Player")]
    notice = await _load(hass, entry)
    assert notice.state == STATE_OFF

    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.20")
    notice = await _wait(hass, freezer)

    assert notice.attributes["latest_version"] == "2.1.21"


async def test_newer_version_that_two_copies_have(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """It is not from the page from before, and nobody knows from which copy."""
    github.projects = {
        PROJECT: _releases("2.1.21", "2.1.20"),
        COPY: _releases("2.2.1", "2.2.0"),
        "other/Player": _releases("2.2.0"),
    }
    github.copies[PROJECT] = [copy(COPY), copy("other/Player")]
    notice = await _load(hass, entry)
    assert notice.attributes["latest_version"] == "2.1.21"

    box.kodi.add_ons["script.example"] = ("Example Player", "2.2.0")
    await _wait(hass, freezer)

    assert _notices(hass) == set()


async def test_older_variant_that_is_on_no_page(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The newer versions of the page are those of another variant."""
    github.projects[PROJECT] = _releases("2.1.21", "2.1.20")
    await _load(hass, entry)

    box.kodi.add_ons["script.example"] = ("Example Player", "1.17.13")
    await _wait(hass, freezer)
    assert _notices(hass) == set()

    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.20")
    notice = await _wait(hass, freezer)
    assert notice.attributes["latest_version"] == "2.1.21"


async def test_page_that_is_gone(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects[PROJECT] = _releases("2.1.20")
    await _load(hass, entry)

    del github.projects[PROJECT]
    github.projects[NAMESAKE] = _releases("2.1.21", "2.1.20")
    await _wait(hass, freezer, NEXT_DAY)
    notice = await _wait(hass, freezer, NEXT_DAY)

    assert notice.state == STATE_ON
    assert notice.attributes["latest_version"] == "2.1.21"


@pytest.mark.parametrize("is_read_meanwhile", [False, True])
@pytest.mark.parametrize("build", ["2.2.0~beta1+test.3", "2.1.20+test.3"])
async def test_test_build_that_is_on_no_page(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    build: str,
    is_read_meanwhile: bool,
) -> None:
    """Kodi does not list an add-on while it installs another version of it."""
    github.projects[PROJECT] = _releases("2.1.20")
    await _load(hass, entry)

    if is_read_meanwhile:
        del box.kodi.add_ons["script.example"]
        await _wait(hass, freezer)
    box.kodi.add_ons["script.example"] = ("Example Player", build)
    notice = await _wait(hass, freezer)
    assert notice.state == STATE_OFF

    github.projects[PROJECT] = _releases("2.2.0", "2.1.20")
    notice = await _wait(hass, freezer, NEXT_DAY)
    assert notice.attributes["latest_version"] == "2.2.0"


async def test_page_that_the_user_enters_instead(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects = {
        PROJECT: _releases("2.1.21", "2.1.20"),
        COPY: _releases("2.1.22", "2.1.20"),
    }
    await _load(hass, entry)

    await _enter(hass, entry, COPY)
    # It started again, but only once.
    assert len(box.passwords_seen) == 2
    assert _notices(hass) == {PLAYER}
    assert hass.states.get(PLAYER).attributes["latest_version"] == "2.1.22"

    (page,) = entry.subentries
    hass.config_entries.async_remove_subentry(entry, page)
    notice = await _wait(hass, freezer)
    assert _notices(hass) == {PLAYER}
    assert notice.attributes["latest_version"] == "2.1.21"


async def test_add_on_whose_page_the_user_entered_is_not_looked_for(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects[COPY] = _releases("2.1.21", "2.1.20")
    await _load(hass, entry)
    await _enter(hass, entry, COPY)
    github.asked.clear()

    box.kodi.add_ons["script.example"] = ("Example Player", "2.1.19")
    notice = await _wait(hass, freezer)

    assert notice.attributes["installed_version"] == "2.1.19"
    assert github.asked == []


@pytest.mark.parametrize("is_installed", [False, True])
async def test_add_on_that_is_not_from_a_zip_file_any_more(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    is_installed: bool,
) -> None:
    """It was removed, or a repository has updated it."""
    github.projects[PROJECT] = _releases("2.1.21", "2.1.20")
    await _load(hass, entry)
    assert _notices(hass) == {PLAYER}

    box.origins = ""
    if is_installed:
        box.kodi.add_ons["script.example"] = ("Example Player", "2.1.21")
    else:
        del box.kodi.add_ons["script.example"]
    await _wait(hass, freezer)

    assert _notices(hass) == set()
    assert er.async_get(hass).async_get(PLAYER) is None


async def test_box_that_cannot_tell_where_add_ons_came_from(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    github.projects[PROJECT] = _releases("2.1.21", "2.1.20")
    box.origins, box.origins_status = "", 1
    notice = await _load(hass, entry)
    assert notice is None

    box.origins, box.origins_status = ORIGINS, 0
    notice = await _wait(hass, freezer, LATER)
    assert notice.state == STATE_ON

    box.origins, box.origins_status = "", 1
    box.kodi.add_ons["skin.example"] = ("Example Skin", "1.0.0")
    notice = await _wait(hass, freezer)
    assert notice.state == STATE_ON
    assert _crashes(caplog) == []


async def test_box_is_asked_only_when_its_add_ons_change(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _load(hass, entry)
    for _ in range(3):
        await _wait(hass, freezer)
    assert box.commands.count(finder.COMMAND) == 1

    github.projects["example/skin.example"] = _releases(
        "1.0.1", "1.0.0", add_on_id="skin.example"
    )
    box.kodi.add_ons["skin.example"] = ("Example Skin", "1.0.0")
    box.origins += "skin.example\n"
    await _wait(hass, freezer)
    assert box.commands.count(finder.COMMAND) == 2
    notice = hass.states.get(SKIN)
    assert notice.attributes["installed_version"] == "1.0.0"
    assert notice.attributes["latest_version"] == "1.0.1"


async def test_github_that_gives_no_answer(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One project that never gives an answer does not hold up the other add-ons."""
    box.kodi.add_ons["skin.example"] = ("Example Skin", "1.0.0")
    box.origins += "skin.example\n"
    github.projects = {
        PROJECT: _releases("2.1.21", "2.1.20"),
        "example/skin.example": _releases("1.0.1", "1.0.0", add_on_id="skin.example"),
    }
    github.status = HTTPStatus.BAD_GATEWAY
    await _load(hass, entry)
    asked = len(github.asked)
    await _wait(hass, freezer)
    assert len(github.asked) == asked
    await _wait(hass, freezer, LATER)

    github.status = HTTPStatus.OK
    github.statuses[PROJECT] = HTTPStatus.FORBIDDEN
    await _wait(hass, freezer, LATER)
    await _wait(hass, freezer, LATER)
    assert _notices(hass) >= {SKIN}
    assert PLAYER not in _notices(hass)

    github.statuses.clear()
    notice = await _wait(hass, freezer, LATER)
    assert notice.state == STATE_ON
    assert _crashes(caplog) == []


async def test_named_page_that_github_has_blocked(
    hass: HomeAssistant, entry: MockConfigEntry, github: FakeGitHub
) -> None:
    gone = HTTPStatus.UNAVAILABLE_FOR_LEGAL_REASONS
    github.statuses = {PROJECT: gone, f"copies of {PROJECT}": gone}
    github.projects[NAMESAKE] = _releases("2.1.21", "2.1.20")

    notice = await _load(hass, entry)

    assert notice.state == STATE_ON


async def test_hundreds_of_add_ons(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """GitHub answers 60 questions an hour, and the other notices need some too."""
    for number in range(50):
        add_on_id = f"script.example{number}"
        box.kodi.add_ons[add_on_id] = (f"Example {number}", "1.0.0")
        box.origins += f"{add_on_id}\n"
        github.projects[f"example/{add_on_id}"] = _releases(
            "1.0.1", "1.0.0", add_on_id=add_on_id
        )
    await _load(hass, entry)
    questions = [len(github.asked)]

    while len(_notices(hass)) < 50:
        github.asked.clear()
        await _wait(hass, freezer, LATER)
        questions.append(len(github.asked))

    assert max(questions) < 50


async def test_add_ons_that_are_on_no_page(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Each one takes an hour, and after twelve hours the first one has its turn."""
    box.origins = ""
    for number in range(13):
        add_on_id = f"script.lost{number}"
        box.kodi.add_ons[add_on_id] = (f"Lost {number}", "1.0.0")
        source = f"{add_on_id}/addon.xml:<source>https://github.com/lost/{number}"
        box.origins = f"/storage/.kodi/addons/{source}\n{box.origins}{add_on_id}\n"
        for owner in range(10):
            github.projects[f"owner{owner}/{add_on_id}"] = []
        github.copies[f"lost/{number}"] = [
            copy(f"own{one}/{number}") for one in range(10)
        ]
    box.origins += "script.example\n"
    github.projects[NAMESAKE] = _releases("2.1.21", "2.1.20")

    await _load(hass, entry)
    for _ in range(13):
        notice = await _wait(hass, freezer, LATER)

    assert notice.state == STATE_ON


async def test_page_with_two_add_ons_is_asked_once(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, github: FakeGitHub
) -> None:
    box.kodi.add_ons["skin.example"] = ("Example Skin", "1.0.0")
    source = "skin.example/addon.xml:<source>https://github.com/example/Player"
    box.origins = f"/storage/.kodi/addons/{source}\n{ORIGINS}skin.example\n"
    github.projects[PROJECT] = [
        *_releases("2.1.21", "2.1.20"),
        *_releases("1.0.1", "1.0.0", add_on_id="skin.example"),
    ]
    await _load(hass, entry)
    assert _notices(hass) == {PLAYER, SKIN}
    # Once to find it, and once to follow it.
    assert github.asked.count(PROJECT) == 2

    github.asked.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(SKIN).state == STATE_ON
    assert github.asked.count(PROJECT) == 1


async def test_page_that_the_user_entered_has_another_add_on(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    github: FakeGitHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    github.projects["example/skin.example"] = [
        *_releases("2.1.21", "2.1.20"),
        *_releases("1.0.1", "1.0.0", add_on_id="skin.example"),
    ]
    await _load(hass, entry)
    await _enter(hass, entry, "example/skin.example")
    await _wait(hass, freezer)
    github.asked.clear()

    box.kodi.add_ons["skin.example"] = ("Example Skin", "1.0.0")
    box.origins += "skin.example\n"
    await _wait(hass, freezer)

    assert _notices(hass) == {PLAYER, SKIN}
    # Only to find it: its releases are followed already.
    assert github.asked.count("example/skin.example") == 1


async def test_refused_password_is_not_tried_again(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    freezer: FrozenDateTimeFactory,
) -> None:
    # Without the reading of each minute, which can begin at the same moment.
    hass.config_entries.async_update_entry(entry, pref_disable_polling=True)
    await _load(hass, entry)
    box.password = "Qm4-other"
    await box.restart()
    box.passwords_seen.clear()

    await _wait(hass, freezer, NEXT_DAY)

    assert len(box.passwords_seen) == 1
