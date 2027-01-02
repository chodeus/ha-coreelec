"""The page with the remote, as Home Assistant shows it."""

import asyncio
import logging
from pathlib import Path
import sys
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import (
    MockHAClientWebSocket,
    WebSocketGenerator,
)

from custom_components.coreelec import client as client_module
from custom_components.coreelec.client import async_get_host_key
from custom_components.coreelec.const import CONF_HOST_KEY, DOMAIN
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import parse_yaml

from .fake_box import OTHER_MAC, FakeBox

PLAYER = "media_player.ugoos_am9_pro"
README = (Path(__file__).parents[1] / "README.md").read_text("utf-8")


@pytest.fixture
async def browser(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> MockHAClientWebSocket:
    """Return a user who has dashboards, like everyone who uses the web page."""
    # The web server of the tests takes no new addresses once it runs.
    for component in ("lovelace", "media_player"):
        ready = await async_setup_component(hass, component, {})
        assert ready
    return await hass_ws_client(hass)


async def _ask(browser: MockHAClientWebSocket, **question: Any) -> Any:
    await browser.send_json_auto_id(question)
    answer = await browser.receive_json()
    assert answer["success"], answer
    return answer["result"]


async def _switch(hass: HomeAssistant, entry: MockConfigEntry, *, on: bool) -> None:
    """Change the setting of this box."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(form["flow_id"], {"remote": on})
    await hass.async_block_till_done(wait_background_tasks=True)


def _sidebar(hass: HomeAssistant) -> dict[str, str | None]:
    """Return the titles of the pages that this integration has in the sidebar."""
    panels = hass.data.get(frontend.DATA_PANELS, {})
    return {
        path: panel.sidebar_title
        for path, panel in panels.items()
        if path.startswith(DOMAIN)
    }


async def _cards(hass: HomeAssistant, browser: MockHAClientWebSocket) -> list[Any]:
    """Return the cards of the only page."""
    (path,) = _sidebar(hass)
    page = await _ask(browser, type="lovelace/config", url_path=path)
    (view,) = page["views"]
    (section,) = view["sections"]
    return section["cards"]


def _names(hass: HomeAssistant, card: dict[str, Any]) -> list[str | None]:
    """Return the names in the rows of a card, as the web page shows them."""
    rows = card["entities"]
    assert all(row["name"] == {"type": "entity"} for row in rows)
    entities = er.async_get(hass)
    return [entities.async_get(row["entity"]).original_name for row in rows]


async def test_page_is_only_there_if_the_user_wants_it(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    assert _sidebar(hass) == {}

    await _switch(hass, entry, on=True)
    assert list(_sidebar(hass).values()) == ["Ugoos AM9 Pro"]
    (path,) = _sidebar(hass)
    (dashboard,) = await _ask(browser, type="lovelace/dashboards/list")
    assert (dashboard["url_path"], dashboard["title"]) == (path, "Ugoos AM9 Pro")

    await _switch(hass, entry, on=False)
    dashboards = await _ask(browser, type="lovelace/dashboards/list")
    assert _sidebar(hass) == {}
    assert dashboards == []
    assert hass.states.get("button.ugoos_am9_pro_up") is not None


async def test_what_is_on_the_page(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)
    remote, restart, keyboard, player, formats = await _cards(hass, browser)

    assert remote == {"type": "custom:coreelec-remote", "entity": PLAYER}
    assert player == {"type": "media-control", "entity": PLAYER}
    assert _names(hass, restart) == ["Restart Kodi"]
    assert _names(hass, keyboard) == ["Keyboard"]
    assert _names(hass, formats) == ["Video format", "Audio format"]
    (condition,) = restart["visibility"]
    states = ["off", "unavailable"]
    assert condition == {"condition": "state", "entity": PLAYER, "state": states}


async def test_restart_for_a_kodi_that_hangs(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)
    _, restart, *_ = await _cards(hass, browser)
    (condition,) = restart["visibility"]
    (row,) = restart["entities"]

    def is_shown() -> bool:
        return hass.states.get(condition["entity"]).state in condition["state"]

    assert not is_shown()

    changed = asyncio.Event()
    async_track_state_change_event(hass, PLAYER, callback(lambda _: changed.set()))
    box.kodi.is_stuck = True
    monkeypatch.setattr(client_module, "TIMEOUT", 0.5)
    box.kodi.announce("Player.OnPlay")
    async with asyncio.timeout(5):
        await changed.wait()
    assert is_shown()
    assert hass.states.get(row["entity"]).state != "unavailable"


async def test_card_in_the_readme(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    """Who pastes it into a dashboard gets the same remote as on the page."""
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)

    text = README.partition("```yaml\n")[2].partition("```")[0]
    card = parse_yaml(text.replace("media_player.coreelec", PLAYER))
    remote, *_ = await _cards(hass, browser)

    assert card == remote


async def test_entity_with_another_name(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)

    entities = er.async_get(hass)
    entities.async_update_entity(PLAYER, new_entity_id="media_player.tv")
    entities.async_update_entity(
        "button.ugoos_am9_pro_restart_kodi", new_entity_id="button.tv_restart"
    )

    remote, restart, *_ = await _cards(hass, browser)
    assert remote["entity"] == "media_player.tv"
    assert restart["entities"][0]["entity"] == "button.tv_restart"
    assert restart["visibility"][0]["entity"] == "media_player.tv"


async def test_entity_that_the_user_disabled(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    """Its row would only warn, and nobody can take it off this page."""
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)
    for entity in ("text.ugoos_am9_pro_keyboard", "sensor.ugoos_am9_pro_audio_format"):
        er.async_get(hass).async_update_entity(
            entity, disabled_by=er.RegistryEntryDisabler.USER
        )

    cards = await _cards(hass, browser)

    rows = [_names(hass, card) for card in cards if card["type"] == "entities"]
    assert rows == [["Restart Kodi"], ["Video format"]]
    assert len(cards) == 4


async def test_page_without_the_player(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    """Who disabled it still has the keys, and nothing tells if Kodi is off."""
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)
    entities = er.async_get(hass)
    for entity in (PLAYER, "button.ugoos_am9_pro_up"):
        entities.async_update_entity(entity, disabled_by=er.RegistryEntryDisabler.USER)

    remote, restart, keyboard, formats = await _cards(hass, browser)

    down = "button.ugoos_am9_pro_down"
    assert remote == {"type": "custom:coreelec-remote", "entity": down}
    assert "visibility" not in restart
    rows = [_names(hass, card) for card in (restart, keyboard, formats)]
    assert rows == [["Restart Kodi"], ["Keyboard"], ["Video format", "Audio format"]]


async def test_page_without_any_entity(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)
    entities = er.async_get(hass)
    for one in er.async_entries_for_config_entry(entities, entry.entry_id):
        entities.async_update_entity(
            one.entity_id, disabled_by=er.RegistryEntryDisabler.USER
        )

    cards = await _cards(hass, browser)

    assert cards == []


async def test_page_for_each_of_two_boxes(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    other: FakeBox,
    saved: dict[str, Any],
    browser: MockHAClientWebSocket,
) -> None:
    other.port = 0
    await other.start()
    login = {**saved, CONF_PORT: other.port}
    login[CONF_HOST_KEY] = await async_get_host_key(login[CONF_HOST], other.port)
    second = MockConfigEntry(
        domain=DOMAIN, title="Bedroom", unique_id=OTHER_MAC, data=login
    )
    second.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)
    await _switch(hass, second, on=True)
    assert sorted(_sidebar(hass).values()) == ["Bedroom", "Ugoos AM9 Pro"]

    await _switch(hass, entry, on=False)

    remote, *_ = await _cards(hass, browser)
    assert remote["entity"] == "media_player.bedroom"


async def test_home_assistant_whose_dashboards_have_changed(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The box still works, and the log tells why the page is missing."""
    monkeypatch.delitem(sys.modules, "custom_components.coreelec.remote_page", False)
    monkeypatch.delattr("homeassistant.components.lovelace.dashboard.LovelaceConfig")
    await hass.config_entries.async_setup(entry.entry_id)

    await _switch(hass, entry, on=True)

    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(PLAYER).state == "idle"
    assert _sidebar(hass) == {}
    warnings = [one.message for one in caplog.records if one.levelno == logging.WARNING]
    assert any("dashboard of Ugoos AM9 Pro is missing" in one for one in warnings)


async def test_home_assistant_without_dashboards(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    """Dashboards are an integration of their own, which can be left out."""
    await hass.config_entries.async_setup(entry.entry_id)

    await _switch(hass, entry, on=True)

    assert entry.state is ConfigEntryState.LOADED
    assert _sidebar(hass) == {}
