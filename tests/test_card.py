"""The card with the remote, as a person uses it in a browser."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from hashlib import sha256
from itertools import chain, groupby
from operator import itemgetter
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.coreelec.client import async_get_host_key
from custom_components.coreelec.const import CONF_HOST_KEY, DOMAIN
from homeassistant.components import frontend
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from .chrome import Page, open_page, running_chrome
from .fake_box import OTHER_MAC, FakeBox

PLAYER = "media_player.ugoos_am9_pro"

type Order = tuple[str, dict[str, Any]]


def _pressed(name: str) -> Order:
    return "Input.ButtonEvent", {"button": name, "keymap": "R1"}


def _volume(change: str) -> Order:
    return "Application.SetVolume", {"volume": change}


def _mute(is_muted: bool) -> Order:
    return "Application.SetMute", {"mute": is_muted}


@pytest.fixture(scope="session")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Return the address of a Chrome that runs as long as the tests."""
    with running_chrome(tmp_path_factory.mktemp("chrome")) as address:
        yield address


@pytest.fixture
async def script(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    tmp_path: Path,
    hass_client_no_auth: Callable[[], Awaitable[TestClient]],
) -> str:
    """Return the address that the web page has for the card."""
    (tmp_path / "hass_frontend").mkdir()
    config = {"development_repo": str(tmp_path)}
    ready = await async_setup_component(hass, "frontend", {"frontend": config})
    assert ready
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    (script,) = hass.data[frontend.DATA_EXTRA_MODULE_URL].urls
    client = await hass_client_no_auth()
    return str(client.make_url(script))


@pytest.fixture
async def page(hass: HomeAssistant, chrome: str, script: str) -> AsyncIterator[Page]:
    """Return a page with the card of the box."""
    async with open_page(hass, chrome, script) as page:
        await page.add(entity=PLAYER)
        yield page


async def _tap(page: Page, key: str, how: str = "finger") -> None:
    await page.press(key, how)
    await page.release()


async def _until(is_true: Callable[[], bool]) -> None:
    for _ in range(500):
        if is_true():
            return
        await asyncio.sleep(0.01)
    raise TimeoutError


async def test_keys_and_their_places(page: Page, box: FakeBox) -> None:
    keys = await page.run(
        "[...card.shadowRoot.querySelectorAll('button')].map((key) =>"
        " [middle(key.title).y, middle(key.title).x, key.title])"
    )
    rows = [
        [name for *_, name in row] for _, row in groupby(sorted(keys), itemgetter(0))
    ]
    assert rows == [
        ["Back", "Up", "Home"],
        ["Left", "OK", "Right"],
        ["Menu", "Down", "Info"],
        ["Volume down", "Volume mute", "Volume up"],
    ]

    for name in chain(*rows):
        await _tap(page, name)

    assert box.kodi.orders == [
        *(_pressed("back"), _pressed("up"), ("Input.Home", {})),
        *(_pressed("left"), _pressed("select"), _pressed("right")),
        *(_pressed("menu"), _pressed("down"), _pressed("info")),
        *(_volume("decrement"), _mute(True), _volume("increment")),
    ]


async def test_page_that_loads_the_card_last(
    hass: HomeAssistant, box: FakeBox, chrome: str, script: str
) -> None:
    """Home Assistant 2026.10 loads it first, and a later version after the app."""
    async with open_page(hass, chrome, script, is_app_first=True) as page:
        await page.add(entity=PLAYER)
        await _tap(page, "Up")

    assert box.kodi.orders == [_pressed("up")]


@pytest.mark.parametrize("how", ["finger", "mouse", "Enter", "Space"])
async def test_one_press(page: Page, box: FakeBox, how: str) -> None:
    await _tap(page, "Up", how)

    assert box.kodi.orders == [_pressed("up")]


async def test_press_from_a_screen_reader(page: Page, box: FakeBox) -> None:
    """It clicks, without a finger or a mouse that goes down before."""
    await page.run("key('Up').click()")
    await _until(lambda: bool(box.kodi.orders))

    assert box.kodi.orders == [_pressed("up")]


@pytest.mark.parametrize(
    ("key", "how", "order"),
    [
        ("Up", "finger", _pressed("up")),
        ("Up", "mouse", _pressed("up")),
        ("Up", "Enter", _pressed("up")),
        ("Volume up", "finger", _volume("increment")),
    ],
)
async def test_held_key_goes_on_until_it_is_released(
    page: Page, box: FakeBox, key: str, how: str, order: Order
) -> None:
    await page.press(key, how)
    await asyncio.sleep(0.4)
    assert box.kodi.orders == []
    await _until(lambda: len(box.kodi.orders) == 4)
    await page.release()
    sent = len(box.kodi.orders)
    await asyncio.sleep(0.4)

    assert box.kodi.orders == [order] * sent


@pytest.mark.parametrize(("key", "name"), [("OK", "return"), ("Back", "browser_back")])
async def test_held_key_is_one_long_press(
    page: Page, box: FakeBox, key: str, name: str
) -> None:
    await page.press(key)
    await _until(lambda: bool(box.kodi.orders))
    await asyncio.sleep(0.4)
    await page.release()

    long_press = {"button": name, "keymap": "KB", "holdtime": 1000}
    assert box.kodi.orders == [("Input.ButtonEvent", long_press)]


async def test_mute_key(hass: HomeAssistant, page: Page, box: FakeBox) -> None:
    """Held, it must not go on: the sound would come and go."""
    await page.press("Volume mute")
    await _until(lambda: hass.states.get(PLAYER).attributes["is_volume_muted"])
    await page.update()
    await asyncio.sleep(0.4)
    await page.release()
    is_on = await page.run("key('Volume mute').getAttribute('aria-pressed')")
    assert is_on == "true"

    await _tap(page, "Volume mute")

    assert box.kodi.orders == [_mute(True), _mute(False)]


async def test_held_key_after_a_click_on_another(page: Page, box: FakeBox) -> None:
    """The other key loses the focus, just after this one is pressed."""
    await _tap(page, "OK", "mouse")
    await page.press("Up", "mouse")
    await _until(lambda: len(box.kodi.orders) == 4)
    await page.release()

    assert box.kodi.orders[:4] == [_pressed("select"), *[_pressed("up")] * 3]


async def test_second_finger_does_nothing(page: Page, box: FakeBox) -> None:
    places = [await page.run(f"middle('{key}')") for key in ("Up", "OK")]
    await page.press("Up")
    await page.order("Input.dispatchTouchEvent", type="touchStart", touchPoints=places)
    await page.release()

    assert box.kodi.orders == [_pressed("up")]


async def test_right_mouse_button_does_nothing(page: Page, box: FakeBox) -> None:
    click = {"button": "right", "clickCount": 1, **await page.run("middle('Up')")}
    await page.order("Input.dispatchMouseEvent", type="mousePressed", **click)
    await asyncio.sleep(0.6)
    await page.order("Input.dispatchMouseEvent", type="mouseReleased", **click)
    await asyncio.sleep(0.1)

    assert box.kodi.orders == []


async def _slide_off(page: Page) -> None:
    await page.move(0, 300)


async def _leave_the_window(page: Page) -> None:
    await page.run("window.dispatchEvent(new Event('blur'))")


async def _open_another_tab(page: Page) -> None:
    await page.run("document.dispatchEvent(new Event('visibilitychange'))")


async def _open_another_dashboard(page: Page) -> None:
    await page.run("card.remove()")


@pytest.mark.parametrize(
    "stop",
    [_slide_off, _leave_the_window, _open_another_tab, _open_another_dashboard],
)
async def test_what_else_ends_a_held_key(
    page: Page, box: FakeBox, stop: Callable[[Page], Awaitable[None]]
) -> None:
    await page.press("Up")
    await _until(lambda: len(box.kodi.orders) == 2)

    await stop(page)
    await asyncio.sleep(0.1)
    sent = len(box.kodi.orders)
    await asyncio.sleep(0.5)

    assert len(box.kodi.orders) == sent


async def test_command_key_of_a_mac(page: Page, box: FakeBox) -> None:
    """As long as it is down, a Mac does not tell that another key is released."""
    await page.press("Up", "Enter")
    await _until(lambda: len(box.kodi.orders) == 2)

    sent = []
    # With its text, like a browser that makes a click of Enter also then.
    for key, text in (("Meta", ""), ("Enter", "\r")):
        await page.order(
            "Input.dispatchKeyEvent", type="keyDown", key=key, text=text, modifiers=4
        )
        await asyncio.sleep(0.1)
        sent.append(len(box.kodi.orders))
        await asyncio.sleep(0.7)
        sent.append(len(box.kodi.orders))
    await page.release()

    assert sent == [sent[0]] * 4


async def test_swipe_that_begins_on_a_key_scrolls_the_page(
    page: Page, box: FakeBox
) -> None:
    await page.press("Down")
    for _ in range(10):
        await page.move(0, -20)
    await page.release()

    scrolled = await page.run("scrollY")
    assert scrolled > 0
    assert box.kodi.orders == []


async def test_page_stays_in_place_under_a_held_key(page: Page, box: FakeBox) -> None:
    await page.press("Down")
    await _until(lambda: len(box.kodi.orders) == 2)
    for _ in range(4):
        await page.move(0, -6)
    sent = len(box.kodi.orders)
    await _until(lambda: len(box.kodi.orders) == sent + 2)
    await page.release()

    scrolled = await page.run("scrollY")
    assert scrolled == 0


async def test_keys_are_grey_while_kodi_is_off(
    hass: HomeAssistant, page: Page, box: FakeBox
) -> None:
    await page.press("Up")
    await _until(lambda: len(box.kodi.orders) == 2)
    box.kodi.quit()
    await _until(lambda: hass.states.get(PLAYER).state == "off")
    await page.update()
    await page.release()
    sent = len(box.kodi.orders)
    page.errors.clear()

    await _tap(page, "Up")

    keys = "[...card.shadowRoot.querySelectorAll('button')]"
    are_grey = await page.run(f"{keys}.every((key) => key.disabled)")
    assert are_grey
    assert (len(box.kodi.orders), page.errors) == (sent, [])


async def test_held_key_while_the_integration_reloads(
    hass: HomeAssistant, entry: MockConfigEntry, page: Page, box: FakeBox
) -> None:
    """Home Assistant takes the orders for a missing entity without an error."""
    await page.press("Up")
    await _until(lambda: len(box.kodi.orders) == 2)
    await hass.config_entries.async_unload(entry.entry_id)
    await page.update()
    sent = await page.run("calls.length")
    await asyncio.sleep(0.5)

    sent_later = await page.run("calls.length")
    assert sent_later == sent


async def test_error_ends_a_held_key(page: Page, box: FakeBox) -> None:
    """The user gets one message, not one for each step."""
    await page.press("Volume up")
    await _until(lambda: len(box.kodi.orders) == 2)
    box.kodi.is_obedient = False
    await asyncio.sleep(0.6)
    await page.release()

    (error,) = page.errors
    assert error.startswith("The box did not confirm this: ")


async def test_key_whose_entity_is_disabled(
    hass: HomeAssistant, page: Page, box: FakeBox
) -> None:
    er.async_get(hass).async_update_entity(
        "button.ugoos_am9_pro_info", disabled_by=er.RegistryEntryDisabler.USER
    )
    await hass.async_block_till_done()
    await page.update()

    await _tap(page, "Info")
    await _tap(page, "Down")

    visibility = await page.run("getComputedStyle(key('Info')).visibility")
    assert visibility == "hidden"
    assert box.kodi.orders == [_pressed("down")]


async def test_box_whose_player_is_disabled(
    hass: HomeAssistant, page: Page, box: FakeBox
) -> None:
    """Any other entity of the box leads to its keys; the volume is the player's."""
    er.async_get(hass).async_update_entity(
        PLAYER, disabled_by=er.RegistryEntryDisabler.USER
    )
    await hass.async_block_till_done()
    await page.run("card.remove()")
    await page.add(entity="button.ugoos_am9_pro_up")

    await _tap(page, "Down")

    keys = await page.run(
        "[...card.shadowRoot.querySelectorAll('button')]"
        ".filter((key) => key.checkVisibility()).map((key) => key.title)"
    )
    corners = ["Back", "Home", "Menu", "Info"]
    assert sorted(keys) == sorted(["Up", "Left", "OK", "Right", "Down", *corners])
    assert box.kodi.orders == [_pressed("down")]


async def test_card_for_each_of_two_boxes(
    hass: HomeAssistant, page: Page, box: FakeBox, other: FakeBox, saved: dict[str, Any]
) -> None:
    other.port = 0
    await other.start()
    login = {**saved, CONF_PORT: other.port}
    login[CONF_HOST_KEY] = await async_get_host_key(login[CONF_HOST], other.port)
    second = MockConfigEntry(
        domain=DOMAIN, title="Bedroom", unique_id=OTHER_MAC, data=login
    )
    second.add_to_hass(hass)
    await hass.config_entries.async_setup(second.entry_id)
    await _until(lambda: hass.states.get("media_player.bedroom").state == "idle")
    await page.update()
    await _tap(page, "Up")
    await page.run("card.remove()")
    await page.add(entity="media_player.bedroom")
    await _tap(page, "Down")
    await _tap(page, "Volume up")

    assert box.kodi.orders == [_pressed("up")]
    assert other.kodi.orders == [_pressed("down"), _volume("increment")]


async def test_player_that_does_not_exist(page: Page) -> None:
    visible = (
        "[...card.shadowRoot.querySelectorAll('hui-warning, ha-card')]"
        ".filter((part) => part.checkVisibility()).map((part) => part.localName)"
    )
    before = await page.run(visible)
    await page.run("card.remove()")
    await page.add(entity="media_player.gone")
    after = await page.run(visible)
    warning = await page.run("card.shadowRoot.querySelector('hui-warning').textContent")

    assert (before, after) == (["ha-card"], ["hui-warning"])
    assert warning == "Entity not found"


async def test_card_in_the_card_picker(hass: HomeAssistant, page: Page) -> None:
    er.async_get(hass).async_get_or_create("media_player", "demo", "tv")
    await page.update()
    (offer,) = await page.run("window.customCards")
    last_first = "Object.fromEntries(Object.entries(card._hass.entities).reverse())"
    stub = await page.run(f"card.constructor.getStubConfig({{entities: {last_first}}})")

    assert (offer["type"], offer["name"]) == ("coreelec-remote", "CoreELEC remote")
    assert stub == {"entity": PLAYER}

    config = {"type": "custom:coreelec-remote", "entity": PLAYER}
    for entity, suggestion in (
        (PLAYER, {"config": config}),
        ("button.ugoos_am9_pro_up", None),
        ("media_player.demo_tv", None),
        ("media_player.gone", None),
    ):
        suggested = await page.run(
            f"window.customCards[0].getEntitySuggestion(card._hass, '{entity}')"
        )
        assert suggested == suggestion, entity


async def test_address_changes_with_the_card(hass: HomeAssistant, page: Page) -> None:
    """Browsers keep what they got from an address for a month."""
    (address,) = hass.data[frontend.DATA_EXTRA_MODULE_URL].urls
    content = await page.run("fetch(location).then((answer) => answer.text())")
    kept = await page.run(
        "fetch(location).then((answer) => answer.headers.get('Cache-Control'))"
    )

    digest = sha256(content.encode()).hexdigest()
    assert address == f"/coreelec/remote.js?v={digest[:8]}"
    assert kept == "public, max-age=2678400"


async def test_update_while_a_page_is_open(page: Page, box: FakeBox) -> None:
    """Home Assistant then gives the new file to a page that has the old one."""
    await page.run("import('/coreelec/remote.js?v=other').then(() => null)")

    await _tap(page, "Up")
    offers = await page.run("window.customCards")

    assert (len(offers), page.errors) == (1, [])
    assert box.kodi.orders == [_pressed("up")]
