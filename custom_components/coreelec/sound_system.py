"""The sound system of a box, if Home Assistant has a player for it."""

from collections.abc import Callable
from typing import Final

from homeassistant.components.media_player.const import MediaPlayerEntityStateAttribute
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_VOLUME_MUTE, Platform
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .const import CONF_SOUND_SYSTEM, DOMAIN
from .coordinator import CoreElecConfigEntry

MUTED: Final = MediaPlayerEntityStateAttribute.MEDIA_VOLUME_MUTED


class SoundSystem:
    """The player of another integration that the user chose for a box, if any."""

    def __init__(self, hass: HomeAssistant, entry: CoreElecConfigEntry) -> None:
        """Take the choice of the user for this box."""
        self._hass = hass
        self._entity_id: str | None = entry.options.get(CONF_SOUND_SYSTEM)

    @property
    def is_muted(self) -> bool | None:
        """Tell if it is muted; None while it does not say, as when it is off."""
        if self._entity_id is None:
            return None
        state = self._hass.states.get(self._entity_id)
        muted = state.attributes.get(MUTED) if state else None
        return muted if isinstance(muted, bool) else None

    async def async_mute(self, mute: bool, context: Context | None) -> None:
        """Mute it or bring its sound back; its own error tells why it did not."""
        data = {ATTR_ENTITY_ID: self._entity_id, MUTED: mute}
        await self._hass.services.async_call(
            Platform.MEDIA_PLAYER,
            SERVICE_VOLUME_MUTE,
            data,
            blocking=True,
            context=context,
        )

    @callback
    def async_on_change(self, action: Callable[[], None]) -> CALLBACK_TYPE:
        """Call this each time it shows something new; the result ends that."""
        if self._entity_id is None:
            return lambda: None

        @callback
        def changed(_: Event[EventStateChangedData]) -> None:
            action()

        return async_track_state_change_event(self._hass, self._entity_id, changed)


@callback
def async_get_selector(hass: HomeAssistant) -> EntitySelector:
    """Offer the media players of other integrations; a box is no sound system."""
    boxes = [
        entity.entity_id
        for entity in er.async_get(hass).entities.values()
        if (entity.platform, entity.domain) == (DOMAIN, Platform.MEDIA_PLAYER)
    ]
    return EntitySelector(
        EntitySelectorConfig(domain=Platform.MEDIA_PLAYER, exclude_entities=boxes)
    )


@callback
def async_follow_new_id(hass: HomeAssistant, entry: CoreElecConfigEntry) -> None:
    """Keep the choice of the user when their player gets another entity ID."""
    if (entity_id := entry.options.get(CONF_SOUND_SYSTEM)) is None:
        return

    @callback
    def renamed(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        if "old_entity_id" not in event.data:
            return
        options = {**entry.options, CONF_SOUND_SYSTEM: event.data["entity_id"]}
        hass.config_entries.async_update_entry(entry, options=options)
        hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(
        async_track_entity_registry_updated_event(hass, entity_id, renamed)
    )
