"""What all entities of a box have in common."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import override

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import CoreElecError
from .const import DOMAIN
from .coordinator import CoreElecCoordinator


class CoreElecEntity(CoordinatorEntity[CoreElecCoordinator]):
    """One entity on the page of its box."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: CoreElecCoordinator, description: EntityDescription
    ) -> None:
        """Tie the entity to its box."""
        super().__init__(coordinator)
        self.entity_description = description
        mac = str(coordinator.config_entry.unique_id)
        self._attr_unique_id = f"{mac}_{description.key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_NETWORK_MAC, mac)},
            identifiers={(DOMAIN, mac)},
            model=coordinator.data.model,
            name=coordinator.config_entry.title,
            sw_version=coordinator.data.version,
        )


class KodiEntity(CoreElecEntity):
    """An entity that shows something about what Kodi plays."""

    @property
    @override
    def available(self) -> bool:
        """Tell if the box answers and it is known what Kodi does."""
        return super().available and self.coordinator.kodi.playback is not None


@contextmanager
def action_errors() -> Iterator[None]:
    """Show the user why something they asked for did not happen."""
    try:
        yield
    except CoreElecError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_confirmed",
            translation_placeholders={"error": str(err)},
        ) from err
