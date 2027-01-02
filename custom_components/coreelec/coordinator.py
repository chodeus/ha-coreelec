"""Reads the box on a timer, and follows what Kodi on it plays."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from time import monotonic
from typing import Any, Final, override

from homeassistant.components.media_player.const import MediaPlayerState
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .add_ons import AddOns, async_get_add_ons
from .client import (
    CoreElecAuthError,
    CoreElecClient,
    CoreElecError,
    CoreElecHostKeyError,
    KodiOffError,
)
from .const import CONF_HOST_KEY, DOMAIN, LOGGER, SOON, UPDATE_INTERVAL
from .kodi import KodiError, KodiSession
from .playback import Playback, async_get_playback
from .probe import COMMAND, Reading, parse
from .releases import ReleaseCoordinator

# Kodi needs some time to start. After this many quick looks, once a minute is enough.
QUICK_LOOKS: Final = 12
# Kodi is read again after an announcement with a name that starts like one of these.
NEWS: Final = ("Player.", "Application.OnVolumeChanged", "GUI.OnScreensaver")
# Seconds. If a sound system takes a mute, Kodi itself is behind for a moment.
MUTE_LAG: Final = 1.0

type CoreElecConfigEntry = ConfigEntry[CoreElecCoordinator]


class CoreElecCoordinator(DataUpdateCoordinator[Reading]):
    """Keeps the latest reading of one box."""

    config_entry: CoreElecConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: CoreElecConfigEntry, client: CoreElecClient
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.kodi = Kodi(self)
        # What is known about each project on GitHub, see update.py.
        self.releases: dict[str, ReleaseCoordinator] = {}
        self._cancel_extra_reading: CALLBACK_TYPE = lambda: None

    @callback
    def async_read_after(self, wait: timedelta) -> None:
        """Read the box after this time, also if the user switched polling off."""
        self._cancel_extra_reading()
        name = f"{self.name} - extra reading"

        @callback
        def read(_: datetime) -> None:
            self.config_entry.async_create_background_task(
                self.hass, self.async_refresh(), name
            )

        self._cancel_extra_reading = async_call_later(
            self.hass, wait, HassJob(read, name, cancel_on_shutdown=True)
        )

    @callback
    @override
    def _async_refresh_finished(self) -> None:
        """Look at Kodi too, also after a reading that failed."""
        self.kodi.async_read()
        self.kodi.async_read_add_ons()

    @override
    async def async_shutdown(self) -> None:
        """Stop reading, and leave Kodi."""
        await super().async_shutdown()
        self._cancel_extra_reading()
        self.kodi.async_leave()

    @override
    async def _async_update_data(self) -> Reading:
        """Read the box; self.data still holds the last good reading."""
        try:
            reading = parse(await self.client.async_run(COMMAND), self.data)
        except CoreElecAuthError as err:
            # A refused password is not tried again.
            self._cancel_extra_reading()
            raise ConfigEntryAuthFailed(str(err)) from err
        except CoreElecHostKeyError as err:
            # Warn the user but keep trying: the box can come back by itself.
            self.config_entry.async_start_reauth(self.hass, data={CONF_HOST_KEY: None})
            raise UpdateFailed(str(err)) from err
        except CoreElecError as err:
            raise UpdateFailed(str(err)) from err
        # Boxes restored from the same backup accept each other's login.
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other is not self.config_entry and other.unique_id in reading.macs:
                raise UpdateFailed("Another of your boxes answers at this address")
        self._close_login_form()
        # Usage and speed come from two readings, so the second one follows soon.
        if self.data is None or self.data.boot_id != reading.boot_id:
            self.async_read_after(SOON)
            self.kodi.async_expect_start()
        return reading

    def _close_login_form(self) -> None:
        """Stop asking for a login, because the saved one works."""
        flows = self.hass.config_entries.flow
        context = {"source": SOURCE_REAUTH, "entry_id": self.config_entry.entry_id}
        for form in flows.async_progress_by_handler(DOMAIN, match_context=context):
            flows.async_abort(form["flow_id"])


class Kodi:
    """Follows what Kodi on the box plays, and passes on what the user wants."""

    def __init__(self, box: CoreElecCoordinator) -> None:
        """Belong to this box."""
        # None means not known; a Kodi that is off or plays nothing is known.
        self.playback: Playback | None = None
        self.add_ons: AddOns | None = None
        self._box = box
        self._session: KodiSession | None = None
        self._reading = False
        self._outdated = False
        self._looks = 0
        # An answer about the mute counts only if it was asked for after this.
        self._mute_is_known_at = 0.0
        self._has_muted_itself = False

    @property
    def is_connected(self) -> bool:
        """Tell if there is a session with Kodi now."""
        return self._session is not None

    def installed_version(self, add_on_id: str) -> str | None:
        """Return the version of an add-on, or None if it is not known to be there."""
        add_on = self.add_ons.installed.get(add_on_id) if self.add_ons else None
        return add_on.version if add_on else None

    async def async_request(self, method: str, **params: Any) -> Any:
        """Ask Kodi something, or to do something, and return its result."""
        if self._session is None:
            raise CoreElecError("There is no connection to Kodi")
        return await self._session.async_request(method, **params)

    @callback
    def async_read(self) -> None:
        """Read what Kodi plays; a read that runs now is followed by another."""
        self._outdated = True
        if self._reading:
            return
        self._reading = True
        self._box.config_entry.async_create_background_task(
            self._box.hass,
            self._async_read_until_current(),
            f"{self._box.name} - Kodi",
        )

    @callback
    def async_read_add_ons(self) -> None:
        """Read the add-ons, next to what Kodi plays."""
        self._box.config_entry.async_create_background_task(
            self._box.hass, self.async_update_add_ons(), f"{self._box.name} - add-ons"
        )

    async def async_update_add_ons(self) -> None:
        """Read the add-ons, if there is a session."""
        if self._session is None:
            return
        try:
            add_ons = await async_get_add_ons(self._session.async_request)
        except CoreElecError as err:
            LOGGER.debug("No add-ons from Kodi on %s: %s", self._box.name, err)
            return
        if add_ons != self.add_ons:
            self.add_ons = add_ons
            self._box.async_update_listeners()

    @callback
    def async_expect_start(self) -> None:
        """Look for Kodi often again, because the box has just started."""
        self._looks = 0

    @callback
    def async_expect_mute(self, is_muted: bool) -> None:
        """Show this at once, and as long as Kodi itself can be behind."""
        if self.playback is not None:
            self._mute_is_known_at = monotonic() + MUTE_LAG
            self._async_show(replace(self.playback, is_muted=is_muted))

    async def async_catch_up(self) -> None:
        """Wait as long as Kodi can be behind after a mute that it was asked for."""
        await asyncio.sleep(max(0.0, self._mute_is_known_at - monotonic()))

    @callback
    def async_recall_own_mute(self) -> None:
        """Take a mute of Kodi itself that was stored; it shows while Kodi is muted."""
        self._has_muted_itself = True
        self._async_show(self.playback)

    @callback
    def async_leave(self) -> None:
        """Close the session, if there is one."""
        if self._session is not None:
            session, self._session = self._session, None
            session.close()

    async def _async_read_until_current(self) -> None:
        try:
            while self._outdated:
                self._outdated = False
                had_session = self._session is not None
                playback = await self._async_read_once()
                if had_session and self._session is None:
                    # Lost during the read: only a new one tells if Kodi is off.
                    self._outdated = True
                    continue
                self._async_show(playback)
                if self._session is None:
                    self._async_look_again()
                    return
            self._looks = 0
        finally:
            self._reading = False

    async def _async_read_once(self) -> Playback | None:
        """Return what Kodi plays; there is no session after this if it is gone."""
        try:
            if self._session is None:
                session = KodiSession(self._async_announced, self._async_lost)
                await self._box.client.async_connect_kodi(session)
                self._session = session
                self.async_read_add_ons()
            asked_at = monotonic()
            playback = await async_get_playback(self._session.async_request)
            if asked_at < self._mute_is_known_at:
                # This answer does not count for the mute: what was known stays.
                known = self.playback.is_muted if self.playback else None
                return replace(playback, is_muted=known)
            if playback.is_muted is False:
                # Then its own mute is over too, also if Kodi did not announce that.
                self._has_muted_itself = False
            return playback
        except KodiOffError:
            # Kodi starts without the mute that it made itself.
            self._has_muted_itself = False
            return Playback(state=MediaPlayerState.OFF)
        except KodiError as err:
            # It can end or quit while it is read. Then the next read follows at once.
            LOGGER.debug("No full answer from Kodi on %s: %s", self._box.name, err)
            return self.playback
        except CoreElecError as err:
            LOGGER.debug("Kodi on %s cannot be read: %s", self._box.name, err)
            self.async_leave()
            return None

    @callback
    def _async_show(self, playback: Playback | None) -> None:
        old = self.playback
        if playback is not None:
            # With a new volume Kodi can announce a mute that it no longer has.
            is_own = self._has_muted_itself and playback.is_muted is True
            playback = replace(playback, has_muted_itself=is_own)
        if playback == old or (playback and old and playback.only_went_on_since(old)):
            return
        self.playback = playback
        self._box.async_update_listeners()

    @callback
    def _async_look_again(self) -> None:
        box = self._box
        if box.last_update_success and self._looks < QUICK_LOOKS:
            self._looks += 1
            box.async_read_after(SOON)
        elif box.config_entry.pref_disable_polling and not isinstance(
            box.last_exception, ConfigEntryAuthFailed
        ):
            # Nothing else reads the box then. A refused password is not tried again.
            box.async_read_after(UPDATE_INTERVAL)

    @callback
    def _async_announced(self, method: str, params: Any) -> None:
        if method in {"Player.OnAVStart", "Player.OnStop"}:
            # The TV needs some seconds to change its picture mode.
            self._box.async_read_after(SOON)
        if method == "Application.OnVolumeChanged":
            # What Kodi answered before this is outdated.
            self._mute_is_known_at = monotonic()
            # This tells of the mute of Kodi itself, never of that of a sound system.
            match params:
                case {"data": {"muted": True}}:
                    self._has_muted_itself = True
                case _:
                    self._has_muted_itself = False
            self._async_show(self.playback)
        if method.startswith(NEWS):
            self.async_read()

    @callback
    def _async_lost(self, session: KodiSession) -> None:
        if session is self._session:
            self._session = None
            self.async_read()
