"""The picture of what plays, as a dashboard gets it from Home Assistant."""

import asyncio
from collections.abc import Awaitable, Callable
import logging
from urllib.parse import quote

from aiohttp import ClientTimeout, web
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.coreelec import picture as picture_module
from homeassistant.core import HomeAssistant

from .fake_box import FakeBox

type Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
type Fetch = Callable[[], Awaitable[tuple[int, str, bytes]]]

PLAYER = "media_player.ugoos_am9_pro"
POSTER = "Player.Art(poster)"
JPEG = b"\xff\xd8\xff the picture"
TOKEN = "NOT-A-REAL-TOKEN"


@pytest.fixture
def fetch(hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator) -> Fetch:
    """Return a way to fetch what the state of the player points to."""

    async def fetch() -> tuple[int, str, bytes]:
        dashboard = await hass_client_no_auth()
        address = hass.states.get(PLAYER).attributes["entity_picture"]
        response = await dashboard.get(address)
        return response.status, response.content_type, await response.read()

    return fetch


@pytest.fixture
def add_on(
    box: FakeBox, aiohttp_server: Callable[[web.Application], Awaitable[TestServer]]
) -> Callable[[Handler], Awaitable[None]]:
    """Return a way to play something whose poster is on this web server."""

    async def add_on(handler: Handler) -> None:
        app = web.Application()
        app.router.add_get("/poster.jpg", handler)
        # Its log would show the address, which the other logs must not.
        server = await aiohttp_server(app, access_log=None)
        box.kodi.play("film")
        address = f"{server.make_url('/poster.jpg')}?X-Plex-Token={TOKEN}"
        box.kodi.answers["XBMC.GetInfoLabels"][POSTER] = address

    return add_on


def _store(box: FakeBox, name: str, content: bytes) -> None:
    """Put a picture where Kodi keeps its copies."""
    file = box.disk / "storage/.kodi/userdata/Thumbnails" / name
    file.parent.mkdir(parents=True)
    file.write_bytes(content)


def _list_copy(box: FakeBox, name: str) -> None:
    """Let Kodi say that it has a copy of the poster under this name."""
    address = box.kodi.answers["XBMC.GetInfoLabels"][POSTER]
    copy = {"url": f"image://{quote(address, safe='')}/", "cachedurl": name}
    box.kodi.answers["Textures.GetTextures"] = {"textures": [copy]}


def _picture(hass: HomeAssistant) -> str | None:
    return hass.states.get(PLAYER).attributes.get("entity_picture")


async def _read_again(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Read the box, and wait until Kodi has been read after it."""
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_copy_that_kodi_has(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    fetch: Fetch,
) -> None:
    _store(box, "0/0c32edb5.jpg", JPEG)
    box.kodi.play("library")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert await fetch() == (200, "image/jpeg", JPEG)


async def test_address_that_an_add_on_gave(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fetch: Fetch,
    add_on: Callable[[Handler], Awaitable[None]],
) -> None:
    async def poster(request: web.Request) -> web.Response:
        assert request.query["X-Plex-Token"] == TOKEN
        return web.Response(body=JPEG, content_type="image/webp")

    await add_on(poster)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert await fetch() == (200, "image/webp", JPEG)
    assert TOKEN not in str(hass.states.get(PLAYER).as_dict())


async def _poster(request: web.Request) -> web.Response:
    assert request.query["X-Plex-Token"] == TOKEN
    return web.Response(body=JPEG, content_type="image/jpeg")


async def _web_page(request: web.Request) -> web.Response:
    return web.Response(text="<script></script>", content_type="text/html")


async def _not_found(request: web.Request) -> web.Response:
    return web.Response(status=404, body=JPEG, content_type="image/jpeg")


async def _cut_off(request: web.Request) -> web.StreamResponse:
    response = web.StreamResponse(headers={"Content-Type": "image/jpeg"})
    response.content_length = 1000
    await response.prepare(request)
    await response.write(JPEG)
    request.transport.close()
    return response


async def _too_slow(request: web.Request) -> web.Response:
    await asyncio.sleep(2)
    return web.Response(body=JPEG, content_type="image/jpeg")


@pytest.mark.parametrize("answer", [_web_page, _not_found, _cut_off, _too_slow])
async def test_address_that_gives_no_picture(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fetch: Fetch,
    add_on: Callable[[Handler], Awaitable[None]],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    answer: Handler,
) -> None:
    monkeypatch.setattr(picture_module, "TIMEOUT", ClientTimeout(total=0.5))
    caplog.set_level(logging.DEBUG, "custom_components.coreelec")
    await add_on(answer)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    status, _, content = await fetch()

    assert (status, content) == (404, b"")
    assert hass.states.get(PLAYER).state == "playing"
    assert TOKEN not in caplog.text


async def test_copy_that_kodi_has_just_deleted(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    fetch: Fetch,
) -> None:
    box.kodi.play("library")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    status, _, _ = await fetch()

    assert status == 404


async def test_address_of_a_copy_that_cannot_be_read(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    fetch: Fetch,
    add_on: Callable[[Handler], Awaitable[None]],
) -> None:
    """Kodi can keep its copies somewhere else, such as on another disk."""
    await add_on(_poster)
    _list_copy(box, "0/0123abcd.png")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert await fetch() == (200, "image/jpeg", JPEG)


async def test_address_with_headers_for_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    fetch: Fetch,
    add_on: Callable[[Handler], Awaitable[None]],
) -> None:
    await add_on(_poster)
    labels = box.kodi.answers["XBMC.GetInfoLabels"]
    labels[POSTER] += "|User-Agent=Mozilla/5.0"
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert await fetch() == (200, "image/jpeg", JPEG)


@pytest.mark.parametrize("what", ["nothing", "file", "theme", "picture"])
async def test_no_picture(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, what: str
) -> None:
    box.kodi.play(what)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _picture(hass) is None


async def test_each_film_has_its_own_picture(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    """A browser keeps a picture for an hour, by its address."""
    box.kodi.play("library")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    first = _picture(hass)

    await _read_again(hass, entry)
    assert _picture(hass) == first

    box.kodi.play("film")
    await _read_again(hass, entry)
    assert _picture(hass) not in (first, None)


async def test_picture_that_kodi_gets_later(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    fetch: Fetch,
    add_on: Callable[[Handler], Awaitable[None]],
) -> None:
    """A dashboard asks again only when the address in the state changes."""
    await add_on(_not_found)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    before = _picture(hass)
    assert (await fetch())[0] == 404

    _store(box, "0/0123abcd.jpg", JPEG)
    _list_copy(box, "0/0123abcd.jpg")
    await _read_again(hass, entry)

    assert _picture(hass) != before
    assert await fetch() == (200, "image/jpeg", JPEG)
