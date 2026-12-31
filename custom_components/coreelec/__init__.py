"""CoreELEC box stats for Home Assistant, read over SSH."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .client import CoreElecClient
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: CoreElecConfigEntry) -> bool:
    """Connect to the box and create its sensors."""
    client = CoreElecClient(entry.data)
    entry.async_on_unload(client.async_close)

    entry.runtime_data = CoreElecCoordinator(hass, entry, client)
    await entry.runtime_data.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CoreElecConfigEntry) -> bool:
    """Remove the sensors; the connection closes after them."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
