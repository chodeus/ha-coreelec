"""Sensors for a CoreELEC box."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfDataRate,
    UnitOfRatio,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .probe import Reading

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoreElecSensorDescription(SensorEntityDescription):
    """A sensor, its value in a reading, and whether the box has it."""

    value_fn: Callable[[Reading], StateType | datetime]
    exists_fn: Callable[[Reading], bool] = lambda _: True


SENSORS = (
    CoreElecSensorDescription(
        key="cpu_usage",
        translation_key="cpu_usage",
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.cpu_usage,
    ),
    CoreElecSensorDescription(
        key="gpu_usage",
        translation_key="gpu_usage",
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda reading: reading.gpu_usage,
        exists_fn=lambda reading: reading.gpu_usage is not None,
    ),
    CoreElecSensorDescription(
        key="memory_usage",
        translation_key="memory_usage",
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.memory_usage,
    ),
    CoreElecSensorDescription(
        key="swap_usage",
        translation_key="swap_usage",
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.swap_usage,
        exists_fn=lambda reading: reading.swap_usage is not None,
    ),
    CoreElecSensorDescription(
        key="storage_usage",
        translation_key="storage_usage",
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.storage_usage,
    ),
    CoreElecSensorDescription(
        key="load_1m",
        translation_key="load_1m",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda reading: reading.load_1m,
    ),
    CoreElecSensorDescription(
        key="load_5m",
        translation_key="load_5m",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda reading: reading.load_5m,
    ),
    CoreElecSensorDescription(
        key="load_15m",
        translation_key="load_15m",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda reading: reading.load_15m,
    ),
    CoreElecSensorDescription(
        key="network_in",
        translation_key="network_in",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.BYTES_PER_SECOND,
        suggested_unit_of_measurement=UnitOfDataRate.KILOBYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.network_in,
    ),
    CoreElecSensorDescription(
        key="network_out",
        translation_key="network_out",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.BYTES_PER_SECOND,
        suggested_unit_of_measurement=UnitOfDataRate.KILOBYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.network_out,
    ),
    CoreElecSensorDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda reading: reading.temperature,
    ),
    CoreElecSensorDescription(
        key="running_services",
        translation_key="running_services",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda reading: reading.running_services,
    ),
    CoreElecSensorDescription(
        key="failed_services",
        translation_key="failed_services",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda reading: reading.failed_services,
    ),
    CoreElecSensorDescription(
        key="uptime",
        device_class=SensorDeviceClass.UPTIME,
        value_fn=lambda reading: reading.booted_at,
    ),
    CoreElecSensorDescription(
        key="version",
        translation_key="version",
        value_fn=lambda reading: reading.version,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a sensor for everything this box can report."""
    coordinator = entry.runtime_data
    async_add_entities(
        CoreElecSensor(coordinator, description)
        for description in SENSORS
        if description.exists_fn(coordinator.data)
    )


class CoreElecSensor(CoordinatorEntity[CoreElecCoordinator], SensorEntity):
    """One value from the latest reading."""

    # Diagnostic, so Home Assistant leaves the chip's temperature out of the room's.
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    entity_description: CoreElecSensorDescription

    def __init__(
        self, coordinator: CoreElecCoordinator, description: CoreElecSensorDescription
    ) -> None:
        """Tie the sensor to its box."""
        super().__init__(coordinator)
        self.entity_description = description
        mac = str(coordinator.config_entry.unique_id)
        self._attr_unique_id = f"{mac}_{description.key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_NETWORK_MAC, mac)},
            identifiers={(DOMAIN, mac)},
            model=coordinator.data.model,
            name=coordinator.config_entry.title,
        )

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the value from the latest reading."""
        return self.entity_description.value_fn(self.coordinator.data)
