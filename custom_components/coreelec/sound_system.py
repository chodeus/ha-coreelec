"""The sound system of a box, if Home Assistant has a player for it."""

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from typing import Final

from homeassistant.components.media_player.const import MediaPlayerEntityStateAttribute
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_VOLUME_MUTE, Platform
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HassJob,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_component import async_update_entity
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig
from homeassistant.helpers.update_coordinator import REQUEST_REFRESH_DEFAULT_COOLDOWN

from .const import CONF_SOUND_SYSTEM, DOMAIN, SOON
from .coordinator import CoreElecConfigEntry

MUTED: Final = MediaPlayerEntityStateAttribute.MEDIA_VOLUME_MUTED
# Not shorter: a coordinator that was asked before reads only when its wait is over.
LOOK_TIME: Final = timedelta(seconds=REQUEST_REFRESH_DEFAULT_COOLDOWN) + SOON


class SoundSystem:
    """The player of another integration that the user chose for a box, if any."""

    def __init__(self, hass: HomeAssistant, entry: CoreElecConfigEntry) -> None:
        """Take the choice of the user for this box."""
        self._hass = hass
        self._entity_id: str | None = entry.options.get(CONF_SOUND_SYSTEM)
        # A mute that it was sent, until its player shows it or has had time to look.
        self._expected: bool | None = None
        self._cancel_look: CALLBACK_TYPE = lambda: None
        self._tell: Callable[[], None] = lambda: None

    @property
    def is_muted(self) -> bool | None:
        """Tell its mute, or the one it was just sent; None while it does not say."""
        if (said := self._said) is None or self._expected is None:
            return said
        return self._expected

    @property
    def _said(self) -> bool | None:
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
        self.async_expect(mute)

    @callback
    def async_expect(self, is_muted: bool) -> None:
        """Show a mute that it was sent, until its player does or had time to look."""
        self._async_forget()
        if (entity_id := self._entity_id) is not None and self._said is (not is_muted):
            self._expected = is_muted
            job = HassJob(partial(self._async_look, entity_id), cancel_on_shutdown=True)
            self._cancel_look = async_call_later(self._hass, SOON, job)
        self._tell()

    @callback
    def _async_look(self, entity_id: str, _: datetime) -> None:
        # Before the update, which can show the mute at once and so ends this wait.
        job = HassJob(self._async_give_up, cancel_on_shutdown=True)
        self._cancel_look = async_call_later(self._hass, LOOK_TIME, job)
        update = async_update_entity(self._hass, entity_id)
        # Its end tells nothing: a coordinator that was asked before reads later.
        self._hass.async_create_background_task(update, f"Update {entity_id}")

    @callback
    def _async_give_up(self, _: datetime) -> None:
        self._async_forget()
        self._tell()

    @callback
    def async_on_change(self, action: Callable[[], None]) -> CALLBACK_TYPE:
        """Call this each time it shows something new; the result ends that."""
        if self._entity_id is None:
            return lambda: None
        self._tell = action

        @callback
        def changed(_: Event[EventStateChangedData]) -> None:
            if self._said is self._expected:
                self._async_forget()
            action()

        stop = async_track_state_change_event(self._hass, self._entity_id, changed)

        @callback
        def end() -> None:
            stop()
            self._async_forget()

        return end

    @callback
    def _async_forget(self) -> None:
        self._cancel_look()
        self._expected = None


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
def async_follow_new_ids(hass: HomeAssistant) -> None:
    """Keep the choice of each box when its player gets another entity ID."""

    @callback
    def renamed(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        if event.data["action"] != "update" or "old_entity_id" not in event.data:
            return
        old, new = event.data["old_entity_id"], event.data["entity_id"]
        entries = hass.config_entries.async_entries(DOMAIN)
        for entry in (e for e in entries if e.options.get(CONF_SOUND_SYSTEM) == old):
            options = {**entry.options, CONF_SOUND_SYSTEM: new}
            hass.config_entries.async_update_entry(entry, options=options)
            hass.config_entries.async_schedule_reload(entry.entry_id)

    hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, renamed)
