"""Fixtures shared by all tests."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from custom_components.coreelec.client import async_get_host_key
from custom_components.coreelec.const import CONF_HOST_KEY
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME

from .fake_box import FakeBox


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load this integration."""


@pytest.fixture
async def box(socket_enabled: None) -> AsyncIterator[FakeBox]:
    """Return a box that is switched on."""
    box = FakeBox()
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
