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
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import CoreElecConfigEntry
from .entity import CoreElecEntity
from .probe import HDR_TYPES, Reading

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoreElecSensorDescription(SensorEntityDescription):
    """A sensor and its value in a reading."""

    value_fn: Callable[[Reading], StateType | datetime]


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
        key="cable_speed",
        translation_key="cable_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        suggested_display_precision=0,
        value_fn=lambda reading: reading.cable_speed,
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
        key="picture_mode",
        translation_key="picture_mode",
        value_fn=lambda reading: reading.picture_mode,
    ),
    CoreElecSensorDescription(
        key="hdr_type",
        translation_key="hdr_type",
        device_class=SensorDeviceClass.ENUM,
        options=list(HDR_TYPES.values()),
        value_fn=lambda reading: reading.hdr_type,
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
        key="last_crash",
        translation_key="last_crash",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda reading: reading.last_crash,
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
    """Create each sensor as soon as the box has given its first value."""
    coordinator = entry.runtime_data
    created: set[str] = set()

    @callback
    def _create() -> None:
        new = [
            sensor
            for sensor in SENSORS
            if sensor.key not in created
            and sensor.value_fn(coordinator.data) is not None
        ]
        if new:
            created.update(sensor.key for sensor in new)
            async_add_entities(CoreElecSensor(coordinator, sensor) for sensor in new)

    _create()
    entry.async_on_unload(coordinator.async_add_listener(_create))


class CoreElecSensor(CoreElecEntity, SensorEntity):
    """One value from the latest reading."""

    # Diagnostic, so Home Assistant leaves the chip's temperature out of the room's.
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    entity_description: CoreElecSensorDescription

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the value from the latest reading."""
        return self.entity_description.value_fn(self.coordinator.data)
