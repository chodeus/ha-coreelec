"""A CoreELEC box in Home Assistant, over SSH."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.importlib import async_import_module
from homeassistant.helpers.service import async_register_platform_entity_service
from homeassistant.helpers.typing import ConfigType

from .card import async_add_card
from .client import CoreElecClient
from .const import CONF_REMOTE, DOMAIN, LOGGER
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .sound_system import async_follow_new_ids

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.NOTIFY,
    Platform.SENSOR,
    Platform.TEXT,
    Platform.UPDATE,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer the card and the action that holds a key; follow renamed players."""
    await async_add_card(hass)
    async_follow_new_ids(hass)
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        "hold_key",
        entity_domain=Platform.BUTTON,
        func="async_hold_key",
        schema=None,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CoreElecConfigEntry) -> bool:
    """Connect to the box and create its entities."""
    client = CoreElecClient(entry.data)
    entry.async_on_unload(client.async_close)

    entry.runtime_data = CoreElecCoordinator(hass, entry, client)
    await entry.runtime_data.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if entry.options.get(CONF_REMOTE):
        await _async_add_remote_page(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CoreElecConfigEntry) -> bool:
    """Remove the entities; the connection closes after them."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_add_remote_page(
    hass: HomeAssistant, entry: CoreElecConfigEntry
) -> None:
    """Show the page with the remote; the box also works without it."""
    try:
        # It uses inner parts of the dashboards, which can move in any new version.
        page = await async_import_module(hass, f"{__package__}.remote_page")
    except ImportError as err:
        LOGGER.warning(
            "The remote dashboard of %s is missing, because this version of the "
            "integration cannot make it in this version of Home Assistant: %s",
            entry.title,
            err,
        )
        return
    page.async_add_remote_page(hass, entry)
