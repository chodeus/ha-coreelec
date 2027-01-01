"""Buttons that restart Kodi or the box, and the keys of a remote control."""

from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Final, override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.components.button.const import ButtonDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, ServiceResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import CoreElecError, CoreElecInterruptedError
from .const import DOMAIN
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity, action_errors
from .keys import KEYS, async_hold_key, async_press_key

# The box runs one command at a time anyway, and Kodi takes one key at a time.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoreElecButtonDescription(ButtonEntityDescription):
    """A button and the one thing that it does."""

    press: Callable[[CoreElecCoordinator], Awaitable[Any]]
    # Errors that come although the button did its work.
    expected_errors: tuple[type[CoreElecError], ...] = ()
    # Returns True if it was only pressed once, because a remote repeats it here.
    hold: Callable[[CoreElecCoordinator], Awaitable[bool]] | None = None


def _key(name: str) -> CoreElecButtonDescription:
    """Return the button for a key of the remote."""
    return CoreElecButtonDescription(
        key=name,
        translation_key=name,
        press=lambda box: async_press_key(box.kodi, name),
        hold=lambda box: async_hold_key(box.kodi, name),
    )


BUTTONS: Final = (
    CoreElecButtonDescription(
        key="restart_kodi",
        translation_key="restart_kodi",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        # Kodi may take 30 seconds to stop, which is longer than we wait.
        press=lambda box: box.client.async_run("systemctl restart --no-block kodi"),
    ),
    CoreElecButtonDescription(
        key="reboot",
        translation_key="reboot",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        press=lambda box: box.client.async_run("systemctl reboot"),
        # The restart can end the SSH server before it reports that the command ran.
        expected_errors=(CoreElecInterruptedError,),
    ),
    *(_key(name) for name in KEYS),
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
    """Does one thing on the box."""

    entity_description: CoreElecButtonDescription

    @override
    async def async_press(self) -> None:
        """Do it, and tell the user if it failed."""
        description = self.entity_description
        with action_errors(), suppress(*description.expected_errors):
            await description.press(self.coordinator)

    async def async_hold_key(self) -> ServiceResponse:
        """Hold the key, and tell if it is one to press again and again instead."""
        if (hold := self.entity_description.hold) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_a_key"
            )
        with action_errors():
            return {"repeat": await hold(self.coordinator)}
