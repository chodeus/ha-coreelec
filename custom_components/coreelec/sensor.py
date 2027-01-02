"""Sensors for a CoreELEC box."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    MAX_LENGTH_STATE_STATE,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfRatio,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import CoreElecConfigEntry
from .entity import CoreElecEntity, KodiEntity
from .playback import Playback
from .probe import COLOR_FORMATS, HDR_TYPES, Reading

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoreElecSensorDescription(SensorEntityDescription):
    """A sensor and its value in a reading."""

    value_fn: Callable[[Reading], StateType | datetime]
    # What the sensor shows next to its value, if anything.
    more_fn: Callable[[Reading], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class PlaybackSensorDescription(SensorEntityDescription):
    """A sensor for something that Kodi tells about what it plays."""

    value_fn: Callable[[Playback], str | None]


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
        entity_registry_enabled_default=False,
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
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda reading: reading.load_5m,
    ),
    CoreElecSensorDescription(
        key="load_15m",
        translation_key="load_15m",
        entity_registry_enabled_default=False,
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
        entity_registry_enabled_default=False,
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
        key="color_format",
        translation_key="color_format",
        device_class=SensorDeviceClass.ENUM,
        options=list(COLOR_FORMATS.values()),
        value_fn=lambda reading: reading.color_format,
    ),
    CoreElecSensorDescription(
        key="color_depth",
        translation_key="color_depth",
        native_unit_of_measurement=UnitOfInformation.BITS,
        value_fn=lambda reading: reading.color_depth,
    ),
    CoreElecSensorDescription(
        key="storage_wear",
        translation_key="storage_wear",
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda reading: reading.storage_wear,
    ),
    CoreElecSensorDescription(
        key="running_services",
        translation_key="running_services",
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda reading: reading.running_services,
    ),
    CoreElecSensorDescription(
        key="failed_services",
        translation_key="failed_services",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda reading: reading.failed_services,
        more_fn=lambda reading: {"services": reading.failed_service_names},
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

PLAYBACK_SENSORS = (
    PlaybackSensorDescription(
        key="now_playing",
        translation_key="now_playing",
        value_fn=lambda playback: playback.name,
    ),
    PlaybackSensorDescription(
        key="video_format",
        translation_key="video_format",
        value_fn=lambda playback: playback.video,
    ),
    PlaybackSensorDescription(
        key="audio_format",
        translation_key="audio_format",
        value_fn=lambda playback: playback.audio,
    ),
)

ADD_ON_UPDATES = SensorEntityDescription(
    key="add_on_updates",
    translation_key="add_on_updates",
    state_class=SensorStateClass.MEASUREMENT,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create playback sensors and known ones now, others with their first value."""
    async_add_entities(
        PlaybackSensor(entry.runtime_data, sensor) for sensor in PLAYBACK_SENSORS
    )
    waiting: list[SensorEntity] = [
        *(CoreElecSensor(entry.runtime_data, sensor) for sensor in SENSORS),
        AddOnUpdates(entry.runtime_data, ADD_ON_UPDATES),
    ]
    registry = er.async_get(hass)
    known = {
        old.unique_id
        for old in er.async_entries_for_config_entry(registry, entry.entry_id)
    }

    @callback
    def _create() -> None:
        if entry.state is ConfigEntryState.UNLOAD_IN_PROGRESS:
            # Added now, a sensor would outlive the reload with its first value.
            return
        # One that the user already has stays, also while it has no value.
        ready = [
            sensor
            for sensor in waiting
            if sensor.native_value is not None or sensor.unique_id in known
        ]
        if ready:
            waiting[:] = [sensor for sensor in waiting if sensor not in ready]
            async_add_entities(ready)

    _create()
    entry.async_on_unload(entry.runtime_data.async_add_listener(_create))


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

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return what the sensor shows next to its value, if anything."""
        more_fn = self.entity_description.more_fn
        return more_fn(self.coordinator.data) if more_fn else None


class AddOnUpdates(CoreElecEntity, SensorEntity):
    """How many add-ons wait for an update."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    @override
    def available(self) -> bool:
        """Tell if Kodi has a number that is right."""
        return super().available and self.native_value is not None

    @property
    @override
    def native_value(self) -> int | None:
        """Return the number, if Kodi leaves the updates to the user."""
        add_ons = self.coordinator.kodi.add_ons
        return add_ons.waiting if add_ons else None


class PlaybackSensor(KodiEntity, SensorEntity):
    """The name or a format of what Kodi plays now."""

    entity_description: PlaybackSensorDescription

    @property
    @override
    def native_value(self) -> str | None:
        """Return the value, or that there is nothing that has one."""
        if (playback := self.coordinator.kodi.playback) is None:
            return None
        found = self.entity_description.value_fn(playback)
        # A film without sound has an empty format, and a picture an empty name.
        return (
            "not_playing" if found is None else found[:MAX_LENGTH_STATE_STATE] or None
        )
