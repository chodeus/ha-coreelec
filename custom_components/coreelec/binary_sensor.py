"""What Kodi on the box does, as on or off."""

from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import KodiEntity

# Nothing is asked for these: they show what the coordinator has read.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the binary sensors of the box."""
    async_add_entities([CoreElecScreensaver(entry.runtime_data)])


class CoreElecScreensaver(KodiEntity, BinarySensorEntity):
    """Tells if Kodi shows its screensaver."""

    def __init__(self, coordinator: CoreElecCoordinator) -> None:
        """Belong to this box."""
        description = BinarySensorEntityDescription(
            key="screensaver", translation_key="screensaver"
        )
        super().__init__(coordinator, description)

    @property
    @override
    def is_on(self) -> bool | None:
        """Return if the screensaver is on; a Kodi that is off does not say."""
        playback = self.coordinator.kodi.playback
        return playback.is_screensaver_on if playback else None
