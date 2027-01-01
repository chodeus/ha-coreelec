"""Fixtures shared by all tests."""

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest_socket

from custom_components.coreelec import releases
from custom_components.coreelec.client import CoreElecClient, async_get_host_key
from custom_components.coreelec.const import CONF_HOST_KEY, DOMAIN
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .fake_box import MAC, OUTPUT, FakeBox
from .fake_github import FakeGitHub


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load this integration."""


@pytest.fixture
async def github(
    socket_enabled: None,
    aiohttp_server: Callable[[web.Application], Awaitable[TestServer]],
    monkeypatch: pytest.MonkeyPatch,
) -> FakeGitHub:
    """Return the GitHub that is asked in this test; it has no projects yet."""
    github = FakeGitHub()
    server = await aiohttp_server(github.app, access_log=None)
    host = str(server.make_url("/")).removesuffix("/")
    address = releases.RELEASES.replace("https://api.github.com", host)
    monkeypatch.setattr(releases, "RELEASES", address)
    return github


@pytest.fixture
async def box(
    socket_enabled: None, tmp_path: Path, github: FakeGitHub
) -> AsyncIterator[FakeBox]:
    """Return a box that is switched on; ::1 can be another address of it."""
    pytest_socket.socket_allow_hosts(["127.0.0.1", "::1"])
    box = FakeBox(tmp_path)
    await box.start()
    yield box
    await box.stop()


@pytest.fixture
def login(box: FakeBox) -> dict[str, Any]:
    """Return what the user types in to add the box."""
    return {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: box.port,
        CONF_USERNAME: "root",
        CONF_PASSWORD: box.password,
    }


@pytest.fixture
async def saved(login: dict[str, Any]) -> dict[str, Any]:
    """Return what Home Assistant keeps after the box was added."""
    host_key = await async_get_host_key(login[CONF_HOST], login[CONF_PORT])
    return {**login, CONF_HOST_KEY: host_key}


@pytest.fixture
async def client(saved: dict[str, Any]) -> AsyncIterator[CoreElecClient]:
    """Return a client for the box, not connected yet."""
    client = CoreElecClient(saved)
    yield client
    await client.async_close()


@pytest.fixture
def entry(hass: HomeAssistant, saved: dict[str, Any]) -> MockConfigEntry:
    """Return the added box, not loaded yet."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Ugoos AM9 Pro", unique_id=MAC, data=saved
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def other(box: FakeBox, tmp_path: Path) -> AsyncIterator[FakeBox]:
    """Return a second box, at the same port and still switched off."""
    other = FakeBox(tmp_path)
    other.output = OUTPUT.replace("02:00:00:00:00:", "02:00:00:00:01:")
    other.port = box.port
    yield other
    await other.stop()
