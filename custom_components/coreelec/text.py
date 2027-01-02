"""A field for text that Kodi asks for, such as the name of a film."""

from asyncio import sleep
from typing import Final, override

from homeassistant.components.text import TextEntity, TextEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity, action_errors
from .keyboard import async_type

# Typing takes several steps, which must not mix with those of the next text.
PARALLEL_UPDATES = 1

# In seconds. Home Assistant sends changes of the same moment to a browser as one.
MOMENT: Final = 0.1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the field of the box."""
    async_add_entities([CoreElecKeyboard(entry.runtime_data)])


class CoreElecKeyboard(CoreElecEntity, TextEntity):
    """Types into the keyboard or the text field that is open in Kodi."""

    # Never the text itself, because Home Assistant keeps a history of the states.
    _attr_native_value = ""

    def __init__(self, coordinator: CoreElecCoordinator) -> None:
        """Belong to this box."""
        description = TextEntityDescription(key="keyboard", translation_key="keyboard")
        super().__init__(coordinator, description)

    @override
    async def async_set_value(self, value: str) -> None:
        """Type this text and confirm it."""
        # A web page clears its field only when it sees the state change. Until then it
        # does not send the same text again.
        self._show("…")
        try:
            await sleep(MOMENT)
            with action_errors():
                is_typed = await async_type(self.coordinator.kodi, value)
        finally:
            self._show("")
        if not is_typed:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_text_box"
            )

    def _show(self, state: str) -> None:
        self._attr_native_value = state
        self.async_write_ha_state()
