"""The page with the remote, as Home Assistant shows it."""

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

from custom_components.coreelec.client import async_get_host_key
from custom_components.coreelec.const import CONF_HOST_KEY, DOMAIN
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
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


async def _press(hass: HomeAssistant, card: dict[str, Any]) -> None:
    """Do what the web page does when the user presses this button."""
    match card["tap_action"]:
        case {"action": "toggle"}:
            action, target = "button.press", {"entity_id": card["entity"]}
        case {"action": "perform-action", "perform_action": action, "target": target}:
            pass
    await hass.services.async_call(*action.split("."), target, blocking=True)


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
    keys, more, player = await _cards(hass, browser)

    assert hass.states.get(player["entity"]).name == "Ugoos AM9 Pro"
    (keyboard,) = more["entities"]
    assert hass.states.get(keyboard).name == "Ugoos AM9 Pro Keyboard"
    for card in keys["cards"]:
        await _press(hass, card)
    rows = [box.kodi.orders[start : start + 3] for start in range(0, 9, 3)]

    def _key(name: str) -> tuple[str, dict[str, str]]:
        return "Input.ButtonEvent", {"button": name, "keymap": "R1"}

    def _volume(change: str) -> tuple[str, dict[str, str]]:
        return "Application.SetVolume", {"volume": change}

    assert keys["columns"] == 3
    assert rows == [
        [_key("back"), _key("up"), ("Input.Home", {})],
        [_key("left"), _key("select"), _key("right")],
        [_volume("decrement"), _key("down"), _volume("increment")],
    ]


async def test_card_in_the_readme(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    browser: MockHAClientWebSocket,
) -> None:
    """Who pastes it into a dashboard gets the same as on the page."""
    await hass.config_entries.async_setup(entry.entry_id)
    await _switch(hass, entry, on=True)

    text = README.partition("```yaml\n")[2].partition("```")[0]
    card = parse_yaml(text.replace("coreelec", "ugoos_am9_pro"))
    page = await _cards(hass, browser)

    assert card["cards"] == page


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
        "button.ugoos_am9_pro_back", new_entity_id="button.tv_back"
    )

    keys, _, player = await _cards(hass, browser)
    assert player["entity"] == "media_player.tv"
    assert keys["cards"][0]["entity"] == "button.tv_back"
    assert keys["cards"][6]["tap_action"]["target"] == {"entity_id": "media_player.tv"}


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

    *_, player = await _cards(hass, browser)
    assert player["entity"] == "media_player.bedroom"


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
