"""Buttons that restart Kodi or the whole box."""

from contextlib import suppress
from dataclasses import dataclass
from typing import Final, override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.components.button.const import ButtonDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import CoreElecError, CoreElecInterruptedError
from .coordinator import CoreElecConfigEntry
from .entity import CoreElecEntity, action_errors

# The client already runs one command at a time.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoreElecButtonDescription(ButtonEntityDescription):
    """A button and the fixed command it runs on the box."""

    command: str
    # Errors that come although the command did its work.
    expected_errors: tuple[type[CoreElecError], ...] = ()


BUTTONS: Final = (
    CoreElecButtonDescription(
        key="restart_kodi",
        translation_key="restart_kodi",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        # Kodi may take 30 seconds to stop, which is longer than we wait.
        command="systemctl restart --no-block kodi",
    ),
    CoreElecButtonDescription(
        key="reboot",
        translation_key="reboot",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        command="systemctl reboot",
        # The restart can end the SSH server before it reports that the command ran.
        expected_errors=(CoreElecInterruptedError,),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the buttons of the box."""
    async_add_entities(
        CoreElecButton(entry.runtime_data, description) for description in BUTTONS
    )


class CoreElecButton(CoreElecEntity, ButtonEntity):
    """Runs one command on the box."""

    entity_description: CoreElecButtonDescription

    @override
    async def async_press(self) -> None:
        """Run the command."""
        description = self.entity_description
        with action_errors(), suppress(*description.expected_errors):
            await self.coordinator.client.async_run(description.command)
