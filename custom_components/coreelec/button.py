"""Buttons that restart Kodi or the box, and the keys of a remote control."""

from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Final, override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.components.button.const import ButtonDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import CoreElecError, CoreElecInterruptedError
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity, action_errors

# The box runs one command at a time anyway, and Kodi takes one key at a time.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoreElecButtonDescription(ButtonEntityDescription):
    """A button and the one thing that it does."""

    press: Callable[[CoreElecCoordinator], Awaitable[Any]]
    # Errors that come although the button did its work.
    expected_errors: tuple[type[CoreElecError], ...] = ()


def _key(name: str) -> CoreElecButtonDescription:
    """Return the button for a key that Kodi knows by this name."""
    return CoreElecButtonDescription(
        key=name,
        translation_key=name,
        # Like a real remote: Kodi's own Input.Select does nothing during a film.
        press=lambda box: box.kodi.async_request(
            "Input.ButtonEvent", button=name, keymap="R1"
        ),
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
    *(_key(name) for name in ("up", "down", "left", "right", "select", "back")),
    CoreElecButtonDescription(
        key="home",
        translation_key="home",
        press=lambda box: box.kodi.async_request("Input.Home"),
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
    """Does one thing on the box."""

    entity_description: CoreElecButtonDescription

    @override
    async def async_press(self) -> None:
        """Do it, and tell the user if it failed."""
        description = self.entity_description
        with action_errors(), suppress(*description.expected_errors):
            await description.press(self.coordinator)
