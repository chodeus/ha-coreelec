"""The player: what Kodi plays, and the controls for it."""

import asyncio
from typing import Any, Final, override

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityDescription,
)
from homeassistant.components.media_player.const import (
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoredExtraData, RestoreEntity

from .const import SOON
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import KodiEntity, action_errors
from .kodi import kodi_errors
from .picture import async_fetch_picture
from .sound_system import SoundSystem

# Kodi takes requests one by one anyway.
PARALLEL_UPDATES = 0

# A bedtime automation may pause or stop a box that plays nothing.
ALWAYS: Final = (
    MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.VOLUME_STEP
)
WHILE_PLAYING: Final = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
)
# Kept over a restart of Home Assistant: Kodi cannot be asked if a mute is its own.
HAS_KODI_MUTED_ITSELF: Final = "has_kodi_muted_itself"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the player of the box."""
    sound_system = SoundSystem(hass, entry)
    async_add_entities([CoreElecPlayer(entry.runtime_data, sound_system)])


class CoreElecPlayer(KodiEntity, MediaPlayerEntity, RestoreEntity):
    """What Kodi on the box plays."""

    _attr_name = None
    _attr_supported_features = ALWAYS

    def __init__(
        self, coordinator: CoreElecCoordinator, sound_system: SoundSystem
    ) -> None:
        """Belong to this box."""
        super().__init__(coordinator, MediaPlayerEntityDescription(key="player"))
        self._kodi = coordinator.kodi
        self._sound_system = sound_system
        self._has_kodi_muted_itself = False
        # A mute decides from what Kodi and the sound system say: one at a time.
        self._one_mute = asyncio.Lock()

    @override
    async def async_added_to_hass(self) -> None:
        """Start with what is known about Kodi now."""
        await super().async_added_to_hass()
        kept = await self.async_get_last_extra_data()
        if kept is not None and kept.as_dict().get(HAS_KODI_MUTED_ITSELF) is True:
            self._kodi.async_recall_own_mute()
        self._async_take_over()
        follow = self._sound_system.async_on_change(self.async_write_ha_state)
        self.async_on_remove(follow)

    @property
    @override
    def extra_restore_state_data(self) -> RestoredExtraData:
        """Return what a restart of Home Assistant must not lose."""
        return RestoredExtraData({HAS_KODI_MUTED_ITSELF: self._has_kodi_muted_itself})

    @property
    @override
    def is_volume_muted(self) -> bool | None:
        """Tell if the sound system is muted, or Kodi by itself."""
        heard = self._sound_system.is_muted
        if heard is None:
            # What Kodi believes, as without a sound system.
            return self._attr_is_volume_muted
        return heard or self._has_kodi_muted_itself

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        self._async_take_over()
        super()._handle_coordinator_update()

    @callback
    def _async_take_over(self) -> None:
        if (playback := self._kodi.playback) is None:
            return
        self._attr_state = playback.state
        self._attr_is_volume_muted = playback.is_muted
        self._has_kodi_muted_itself = playback.has_muted_itself
        self._attr_supported_features = ALWAYS
        if playback.state in {MediaPlayerState.PLAYING, MediaPlayerState.PAUSED}:
            self._attr_supported_features |= WHILE_PLAYING
        if playback.can_seek:
            self._attr_supported_features |= MediaPlayerEntityFeature.SEEK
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
        picture = playback.picture
        self._attr_media_image_hash = picture.name if picture else None

    @override
    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Return the picture of what plays now, and its type."""
        playback = self._kodi.playback
        if playback is None or playback.picture is None:
            return None, None
        client = self.coordinator.client
        return await async_fetch_picture(self.hass, client, playback.picture)

    @override
    async def async_media_play(self) -> None:
        """Go on after a pause, or start a slideshow at the picture that is open."""
        play = "toggle" if self._is_still_picture else True
        await self._async_ask_player("Player.PlayPause", play=play)

    @override
    async def async_media_pause(self) -> None:
        """Pause."""
        # With one picture open, this would start a slideshow.
        if not self._is_still_picture:
            await self._async_ask_player("Player.PlayPause", play=False)

    @override
    async def async_media_stop(self) -> None:
        """Stop."""
        await self._async_ask_player("Player.Stop")

    @override
    async def async_media_next_track(self) -> None:
        """Go to the next chapter, episode or track."""
        await self._async_ask_player("Player.GoTo", to="next")

    @override
    async def async_media_previous_track(self) -> None:
        """Go to the previous chapter, episode or track."""
        await self._async_ask_player("Player.GoTo", to="previous")

    @override
    async def async_media_seek(self, position: float) -> None:
        """Go to a position, in seconds."""
        minutes, seconds = divmod(int(position), 60)
        hours, minutes = divmod(minutes, 60)
        time = {"hours": hours, "minutes": minutes, "seconds": seconds}
        await self._async_ask_player("Player.Seek", value={"time": time})

    @override
    async def async_volume_up(self) -> None:
        """Turn the volume up by one step."""
        await self._async_change_sound("Application.SetVolume", volume="increment")

    @override
    async def async_volume_down(self) -> None:
        """Turn the volume down by one step."""
        await self._async_change_sound("Application.SetVolume", volume="decrement")

    @override
    async def async_mute_volume(self, mute: bool) -> None:
        """Mute the sound, or bring it back."""
        async with self._one_mute:
            await self._async_mute(mute)

    @property
    def _is_still_picture(self) -> bool:
        is_still = self.state is MediaPlayerState.PAUSED
        return is_still and self.media_content_type is MediaType.IMAGE

    async def _async_mute(self, mute: bool) -> None:
        if self._sound_system.is_muted is not None:
            # Right after a mute, what Kodi says about it can still be the old state.
            await self._kodi.async_catch_up()
            if self.is_volume_muted is mute:
                # Kodi can have this the other way round, and would then toggle it.
                return
            if await self._async_is_kodi_muted() is mute:
                # Kodi would do nothing, so only the sound system has to change.
                await self._sound_system.async_mute(mute, self._context)
                return
        done = await self._async_change_sound("Application.SetMute", mute=mute)
        self._kodi.async_expect_mute(mute)
        if done is not mute:
            # Kodi answers the old mute when it passes the order on over HDMI;
            # the player of the sound system can show the new one seconds later.
            self._sound_system.async_expect(mute)

    async def _async_is_kodi_muted(self) -> Any:
        with action_errors(), kodi_errors():
            sound = await self._kodi.async_request(
                "Application.GetProperties", properties=["muted"]
            )
            return sound["muted"]

    async def _async_change_sound(self, method: str, **params: Any) -> Any:
        answer = await self._async_ask(method, **params)
        # Kodi announces nothing if a sound system on HDMI takes the order.
        self.coordinator.async_read_after(SOON)
        return answer

    async def _async_ask_player(self, method: str, **params: Any) -> None:
        playback = self._kodi.playback
        if playback is not None and playback.player is not None:
            await self._async_ask(method, playerid=playback.player, **params)

    async def _async_ask(self, method: str, **params: Any) -> Any:
        with action_errors():
            return await self._kodi.async_request(method, **params)
