"""A message on Kodi's screen."""

from typing import override

from homeassistant.components.notify import (
    ATTR_TITLE_DEFAULT,
    NotifyEntity,
    NotifyEntityDescription,
)
from homeassistant.components.notify.const import NotifyEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import KodiEntity, action_errors

# Kodi takes requests one by one anyway.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the entity that shows messages on the box."""
    async_add_entities([CoreElecNotifier(entry.runtime_data)])


class CoreElecNotifier(KodiEntity, NotifyEntity):
    """Shows a message in a corner of Kodi's screen for some seconds."""

    _attr_name = None
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, coordinator: CoreElecCoordinator) -> None:
        """Belong to this box."""
        super().__init__(coordinator, NotifyEntityDescription(key="message"))

    @override
    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Show the message; Kodi shows none without a title."""
        with action_errors():
            await self.coordinator.kodi.async_request(
                "GUI.ShowNotification",
                title=title or ATTR_TITLE_DEFAULT,
                # Kodi draws a third line over the title, but scrolls a long one.
                message=" ".join(message.split()),
            )
