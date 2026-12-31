"""CoreELEC box stats for Home Assistant, read over SSH."""

from homeassistant.core import HomeAssistant

from .client import CoreElecClient
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: CoreElecConfigEntry) -> bool:
    """Connect to the box and read it once."""
    client = CoreElecClient(entry.data)
    entry.async_on_unload(client.async_close)

    entry.runtime_data = CoreElecCoordinator(hass, entry, client)
    await entry.runtime_data.async_config_entry_first_refresh()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CoreElecConfigEntry) -> bool:
    """Let go of the box; the connection closes by itself."""
    return True
