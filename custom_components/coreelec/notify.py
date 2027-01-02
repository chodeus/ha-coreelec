"""A message on Kodi's screen."""

from typing import Final, override

from homeassistant.components.notify import (
    ATTR_TITLE_DEFAULT,
    NotifyEntity,
    NotifyEntityDescription,
)
from homeassistant.components.notify.const import NotifyEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity, action_errors

# Kodi takes requests one by one anyway.
PARALLEL_UPDATES = 0

# Kodi's own skin lets a long text go by, and only then takes the message away.
LONGEST: Final = 300


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the entity that shows messages on the box."""
    async_add_entities([CoreElecNotifier(entry.runtime_data)])


class CoreElecNotifier(CoreElecEntity, NotifyEntity):
    """Shows a message in a corner of Kodi's screen for some seconds."""

    _attr_name = None
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, coordinator: CoreElecCoordinator) -> None:
        """Belong to this box."""
        super().__init__(coordinator, NotifyEntityDescription(key="message"))

    @override
    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Show the message, or tell the user why it is not on the screen."""
        with action_errors():
            await self.coordinator.kodi.async_request(
                "GUI.ShowNotification",
                # Kodi refuses a message that has no title.
                title=_one_line(title or "") or ATTR_TITLE_DEFAULT,
                message=_one_line(message),
            )


def _one_line(text: str) -> str:
    """Return the text on one line, and not too long for a corner of the screen."""
    # Kodi's own skin draws a third line over the title.
    line = " ".join(text.split())
    return line if len(line) <= LONGEST else f"{line[: LONGEST - 1]}…"
