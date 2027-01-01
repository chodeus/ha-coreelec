"""The player: what Kodi plays."""

from typing import override

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityDescription,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the player of the box."""
    async_add_entities([CoreElecPlayer(entry.runtime_data)])


class CoreElecPlayer(CoreElecEntity, MediaPlayerEntity):
    """What Kodi on the box plays."""

    _attr_name = None

    def __init__(self, coordinator: CoreElecCoordinator) -> None:
        """Belong to this box."""
        super().__init__(coordinator, MediaPlayerEntityDescription(key="player"))
        self._kodi = coordinator.kodi

    @override
    async def async_added_to_hass(self) -> None:
        """Start with what is known about Kodi now."""
        await super().async_added_to_hass()
        self._async_take_over()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        self._async_take_over()
        super()._handle_coordinator_update()

    @property
    @override
    def available(self) -> bool:
        """Tell if the box answers and it is known what Kodi does."""
        return super().available and self._kodi.playback is not None

    @callback
    def _async_take_over(self) -> None:
        if (playback := self._kodi.playback) is None:
            return
        self._attr_state = playback.state
        self._attr_media_content_type = playback.content_type
        self._attr_media_title = playback.title
        self._attr_media_series_title = playback.series
        self._attr_media_season = playback.season
        self._attr_media_episode = playback.episode
        self._attr_media_artist = playback.artist
        self._attr_media_album_name = playback.album
        self._attr_media_duration = playback.duration
        position = playback.position
        self._attr_media_position = position.seconds if position else None
        self._attr_media_position_updated_at = position.at if position else None
