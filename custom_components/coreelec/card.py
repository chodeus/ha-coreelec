"""The card with the keys of the remote, for every dashboard."""

from hashlib import sha256
from pathlib import Path
from typing import Final

from homeassistant.components import frontend
from homeassistant.components.http import (  # type: ignore[attr-defined]
    StaticPathConfig,
)
from homeassistant.core import HomeAssistant

from .const import DOMAIN

FILE: Final = Path(__file__).with_name("remote.js")
URL: Final = f"/{DOMAIN}/{FILE.name}"


async def async_add_card(hass: HomeAssistant) -> None:
    """Let every page of Home Assistant load the card."""
    if "frontend" not in hass.config.components:
        return
    await hass.http.async_register_static_paths(
        [StaticPathConfig(URL, str(FILE), cache_headers=True)]
    )
    # Browsers keep the file for a month, so each change needs an address of its own.
    content = await hass.async_add_executor_job(FILE.read_bytes)
    frontend.add_extra_js_url(hass, f"{URL}?v={sha256(content).hexdigest()[:8]}")
