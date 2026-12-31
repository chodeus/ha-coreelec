"""Reads the box once a minute."""

from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import CoreElecClient, CoreElecError
from .const import LOGGER, UPDATE_INTERVAL
from .probe import COMMAND, Reading, parse

type CoreElecConfigEntry = ConfigEntry[CoreElecCoordinator]


class CoreElecCoordinator(DataUpdateCoordinator[Reading]):
    """Keeps the latest reading of one box."""

    config_entry: CoreElecConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: CoreElecConfigEntry, client: CoreElecClient
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=UPDATE_INTERVAL,
        )
        self._client = client

    @override
    async def _async_update_data(self) -> Reading:
        """Read the box; self.data still holds the last good reading."""
        try:
            return parse(await self._client.async_run(COMMAND), self.data)
        except CoreElecError as err:
            raise UpdateFailed(str(err)) from err
