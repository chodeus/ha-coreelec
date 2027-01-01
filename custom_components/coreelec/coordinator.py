"""Reads the box once a minute."""

from typing import override

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    CoreElecAuthError,
    CoreElecClient,
    CoreElecError,
    CoreElecHostKeyError,
)
from .const import (
    CONF_HOST_KEY,
    DOMAIN,
    LOGGER,
    SECOND_READING_AFTER,
    UPDATE_INTERVAL,
)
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
        self.client = client

    @override
    async def _async_update_data(self) -> Reading:
        """Read the box; self.data still holds the last good reading."""
        self.update_interval = UPDATE_INTERVAL
        try:
            reading = parse(await self.client.async_run(COMMAND), self.data)
        except CoreElecAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CoreElecHostKeyError as err:
            # Warn the user but keep trying: the box can come back by itself.
            self.config_entry.async_start_reauth(self.hass, data={CONF_HOST_KEY: None})
            raise UpdateFailed(str(err)) from err
        except CoreElecError as err:
            raise UpdateFailed(str(err)) from err
        # Boxes restored from the same backup accept each other's login.
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other is not self.config_entry and other.unique_id in reading.macs:
                raise UpdateFailed("Another of your boxes answers at this address")
        self._close_login_form()
        if self.data is None or self.data.boot_id != reading.boot_id:
            self.update_interval = SECOND_READING_AFTER
        return reading

    def _close_login_form(self) -> None:
        """Stop asking for a login, because the saved one works."""
        flows = self.hass.config_entries.flow
        context = {"source": SOURCE_REAUTH, "entry_id": self.config_entry.entry_id}
        for form in flows.async_progress_by_handler(DOMAIN, match_context=context):
            flows.async_abort(form["flow_id"])
