"""The sound system that the user chose for a box, as the player of the box shows it."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from functools import partial
import logging
from typing import Any, override

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.components.media_player import (
    DATA_COMPONENT,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.data_entry_flow import InvalidData
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .fake_box import FakeBox
from .ha_helpers import MockConfigEntry, async_fire_time_changed

PLAYER = "media_player.ugoos_am9_pro"
SOUNDBAR = "media_player.soundbar"


class Soundbar(MediaPlayerEntity):
    """The player that another integration has for a sound system."""

    _attr_should_poll = False
    _attr_name = "Soundbar"
    _attr_unique_id = "soundbar"
    _attr_supported_features = MediaPlayerEntityFeature.VOLUME_MUTE
    _attr_state = MediaPlayerState.ON
    _attr_is_volume_muted = False
    failure: str | None = None
    # A slow one shows a mute from Home Assistant only when it is asked to look.
    is_slow = False
    # A mute of the device that its player shows only when it is asked to look.
    unseen: bool | None = None

    def __init__(self) -> None:
        # Each mute that Home Assistant gave it, not those of its own remote.
        self.orders: list[bool] = []
        # Set once its player was asked to look, and while the device answers that.
        self.is_asked_to_look = asyncio.Event()
        self.device_answers = asyncio.Event()
        self.device_answers.set()

    @override
    async def async_mute_volume(self, mute: bool) -> None:
        if self.failure is not None:
            raise HomeAssistantError(self.failure)
        self.orders.append(mute)
        if self.is_slow:
            self.unseen = mute
        else:
            self.show(is_volume_muted=mute)

    async def async_update(self) -> None:
        """Ask the device; Home Assistant calls this when the player has to look."""
        self.is_asked_to_look.set()
        await self.device_answers.wait()
        if self.unseen is not None:
            self._attr_is_volume_muted = self.unseen

    def show(self, **changes: Any) -> None:
        """Change what it shows, as its own remote and its power key do."""
        for name, value in changes.items():
            setattr(self, f"_attr_{name}", value)
        self.async_write_ha_state()


@pytest.fixture
async def soundbar(hass: HomeAssistant) -> Soundbar:
    """Return a sound system that is on and not muted."""
    assert await async_setup_component(hass, "media_player", {})
    soundbar = Soundbar()
    await hass.data[DATA_COMPONENT].async_add_entities([soundbar])
    return soundbar


class PolledSoundbar(CoordinatorEntity[DataUpdateCoordinator[bool]], MediaPlayerEntity):
    """A player that asks its device through a coordinator of Home Assistant."""

    _attr_name = "Soundbar"
    _attr_unique_id = "soundbar"
    _attr_state = MediaPlayerState.ON

    def __init__(self, hass: HomeAssistant) -> None:
        # What the device answers when the coordinator asks it.
        self.device_is_muted = False
        super().__init__(
            DataUpdateCoordinator(
                hass,
                logging.getLogger(__name__),
                config_entry=None,
                name="soundbar",
                update_method=self._async_ask,
            )
        )

    async def _async_ask(self) -> bool:
        return self.device_is_muted

    @property
    @override
    def is_volume_muted(self) -> bool | None:
        return self.coordinator.data


@pytest.fixture
async def polled_soundbar(hass: HomeAssistant) -> AsyncIterator[PolledSoundbar]:
    """Return a sound system that is not muted; its coordinator has asked it once."""
    assert await async_setup_component(hass, "media_player", {})
    soundbar = PolledSoundbar(hass)
    await soundbar.coordinator.async_refresh()
    await hass.data[DATA_COMPONENT].async_add_entities([soundbar])
    yield soundbar
    await soundbar.coordinator.async_shutdown()


@pytest.fixture
def kodi_that_believes_in_a_mute(box: FakeBox) -> None:
    """Let Kodi start like Kodi 22 can: sure of a mute that there is not."""
    box.kodi.has_sound_system = True
    box.kodi.mute(True)


async def _add_box(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _choose(
    hass: HomeAssistant, entry: MockConfigEntry, sound_system: str | None
) -> None:
    """Change the settings of the box, like the user does in their form."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    choice = {"sound_system": sound_system} if sound_system else {}
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"remote": False, **choice}
    )
    await hass.async_block_till_done(wait_background_tasks=True)


def _is_muted(hass: HomeAssistant, player: str = PLAYER) -> bool | None:
    """Return what the player of the box says about the mute."""
    return hass.states.get(player).attributes.get("is_volume_muted")


async def _mute(hass: HomeAssistant, is_muted: bool) -> None:
    """Ask the player of the box for a mute, like its card does."""
    data = {ATTR_ENTITY_ID: PLAYER, "is_volume_muted": is_muted}
    await hass.services.async_call("media_player", "volume_mute", data, blocking=True)
    await hass.async_block_till_done()


async def _start_to_mute(hass: HomeAssistant, *wanted: bool) -> asyncio.Future[Any]:
    """Ask for these mutes at the same time, and return a moment later."""
    asked = asyncio.gather(*(_mute(hass, is_muted) for is_muted in wanted))
    await asyncio.wait([asked], timeout=0.1)
    return asked


async def _let_kodi_catch_up(hass: HomeAssistant, asked: asyncio.Future[Any]) -> None:
    """Let the time pass that a mute waits after another one, and let them finish."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await asked


async def _until_muted(
    hass: HomeAssistant, is_muted: bool | None, player: str = PLAYER
) -> None:
    """Wait until the player of the box says this; time out if it never does."""
    changed = asyncio.Event()
    stop = async_track_state_change_event(
        hass, player, callback(lambda _: changed.set())
    )
    async with asyncio.timeout(2):
        while _is_muted(hass, player) is not is_muted:
            changed.clear()
            await changed.wait()
    stop()


async def _wait_some_seconds(hass: HomeAssistant) -> None:
    """Let the time pass after which the integration looks again."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _wait_the_time_to_look(hass: HomeAssistant) -> None:
    """Let the time pass that the player of the sound system has after it was asked."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _until_kodi_is_read(hass: HomeAssistant, box: FakeBox) -> None:
    """Wait for the next reading of Kodi, and until the player has taken it."""
    is_asked = asyncio.Event()
    box.kodi.after["Player.GetActivePlayers"] = is_asked.set
    async with asyncio.timeout(2):
        await is_asked.wait()
    await hass.async_block_till_done(wait_background_tasks=True)


async def _until_asked_to_look(hass: HomeAssistant, soundbar: Soundbar) -> None:
    """Let the time pass after which the player of the sound system has to look."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    async with asyncio.timeout(2):
        await soundbar.is_asked_to_look.wait()


def _kodi_was_asked_for(box: FakeBox) -> list[bool]:
    """Return each mute that Kodi was asked for."""
    assert {method for method, _ in box.kodi.orders} <= {"Application.SetMute"}
    return [params["mute"] for _, params in box.kodi.orders]


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute")
async def test_player_shows_the_mute_of_the_sound_system(
    hass: HomeAssistant, entry: MockConfigEntry, soundbar: Soundbar
) -> None:
    await _add_box(hass, entry)
    assert _is_muted(hass) is True

    await _choose(hass, entry, SOUNDBAR)
    assert _is_muted(hass) is False

    # With the remote of the sound system.
    soundbar.show(is_volume_muted=True)
    await hass.async_block_till_done()
    assert _is_muted(hass) is True
    soundbar.show(is_volume_muted=False)
    await hass.async_block_till_done()
    assert _is_muted(hass) is False


async def test_mute_goes_through_kodi_to_a_sound_system_on_hdmi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi has the mute right: only a mute through Kodi keeps it that way."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    await _mute(hass, True)

    assert _kodi_was_asked_for(box) == [True]
    assert soundbar.orders == []
    # The key that Kodi sends over HDMI arrives.
    box.kodi.mute(True)
    soundbar.show(is_volume_muted=True)
    await hass.async_block_till_done()
    assert _is_muted(hass) is True
    # From then on the remote of the sound system counts again.
    soundbar.show(is_volume_muted=False)
    await hass.async_block_till_done()
    assert _is_muted(hass) is False


@pytest.mark.parametrize("is_muted", [True, False], ids=["mute", "no_mute"])
async def test_sound_system_gets_the_mute_that_kodi_believes_it_has_already(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    soundbar: Soundbar,
    is_muted: bool,
) -> None:
    """Kodi would send no key over HDMI for what it believes in already."""
    box.kodi.has_sound_system = True
    box.kodi.mute(is_muted)
    soundbar.show(is_volume_muted=not is_muted)
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    await _mute(hass, is_muted)

    assert _kodi_was_asked_for(box) == []
    assert soundbar.orders == [is_muted]
    assert _is_muted(hass) is is_muted
    # Its player shows that mute already, so its own remote counts at once.
    soundbar.show(is_volume_muted=not is_muted)
    await hass.async_block_till_done()
    assert _is_muted(hass) is (not is_muted)


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute")
async def test_nothing_is_asked_for_what_the_player_shows_already(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi would send the key that mutes the sound system."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    await _mute(hass, False)

    assert _kodi_was_asked_for(box) == []
    assert soundbar.orders == []
    assert _is_muted(hass) is False


async def test_sound_system_gets_no_mute_that_kodi_takes_itself(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Nothing on HDMI takes the mute here: Kodi mutes itself."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    await _mute(hass, True)

    assert _kodi_was_asked_for(box) == [True]
    assert soundbar.orders == []


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute")
async def test_nothing_is_sent_while_kodi_does_not_say_what_it_believes(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Without that, nobody knows whether Kodi would pass the mute on."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.ignores.add("Application.GetProperties")

    with pytest.raises(HomeAssistantError, match="Kodi gave an incomplete answer"):
        await _mute(hass, True)

    assert _kodi_was_asked_for(box) == []
    assert soundbar.orders == []


async def test_mute_right_after_another_waits_until_kodi_knows_of_the_first(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi sends the key over HDMI, and counts on it, a moment after its answer."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)

    asked = await _start_to_mute(hass, False)
    # Only now has Kodi sent the key, and the sound system taken it.
    box.kodi.mute(True)
    soundbar.show(is_volume_muted=True)
    await _let_kodi_catch_up(hass, asked)

    assert _kodi_was_asked_for(box) == [True, False]
    assert soundbar.orders == []


async def test_two_equal_mutes_at_the_same_time_send_one_key(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi does not yet know of the first one when the second one comes."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    # Kodi sends the key over HDMI and counts on it.
    box.kodi.after["Application.SetMute"] = partial(box.kodi.mute, True)

    asked = await _start_to_mute(hass, True, True)
    soundbar.show(is_volume_muted=True)
    await _let_kodi_catch_up(hass, asked)

    assert _kodi_was_asked_for(box) == [True]
    assert soundbar.orders == []


async def test_mute_that_kodi_passes_on_shows_before_the_sound_system_shows_it(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """The player of the sound system can be seconds behind the sound system."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    await _mute(hass, True)
    assert _is_muted(hass) is True

    # Kodi has sent the key over HDMI and counts on it.
    box.kodi.mute(True)
    asked = await _start_to_mute(hass, False)
    await _let_kodi_catch_up(hass, asked)
    assert _kodi_was_asked_for(box) == [True, False]
    assert soundbar.orders == []
    assert _is_muted(hass) is False


@pytest.mark.parametrize("has_arrived", [True, False], ids=["arrived", "lost_on_hdmi"])
async def test_sound_system_that_shows_no_new_mute_is_asked_to_look(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    soundbar: Soundbar,
    has_arrived: bool,
) -> None:
    """Its player can be one that asks the device only from time to time."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)
    # Kodi has sent the key over HDMI and counts on it.
    box.kodi.mute(True)
    soundbar.unseen = has_arrived

    await _wait_some_seconds(hass)
    assert _is_muted(hass) is True

    await _wait_the_time_to_look(hass)
    assert _is_muted(hass, SOUNDBAR) is has_arrived
    assert _is_muted(hass) is has_arrived


async def test_mute_stays_shown_while_the_sound_system_looks(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Its player can need a moment for that, and show other things meanwhile."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)
    # Kodi has sent the key over HDMI and counts on it.
    box.kodi.mute(True)
    soundbar.unseen = True
    soundbar.device_answers.clear()

    await _until_asked_to_look(hass, soundbar)
    soundbar.show(state=MediaPlayerState.PLAYING)
    assert _is_muted(hass) is True

    soundbar.device_answers.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _is_muted(hass) is True


async def test_sound_system_gets_some_seconds_to_look(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """After those its player counts again, and shows what the device answers late."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)
    soundbar.unseen = True
    soundbar.device_answers.clear()
    await _until_asked_to_look(hass, soundbar)

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await _until_muted(hass, False)

    soundbar.device_answers.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _is_muted(hass) is True


async def test_sound_system_is_not_asked_to_look_for_a_box_that_is_unloaded(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)
    soundbar.unseen = True

    await hass.config_entries.async_unload(entry.entry_id)
    await _wait_some_seconds(hass)

    assert hass.states.get(SOUNDBAR).attributes["is_volume_muted"] is False


async def test_mute_stays_shown_while_the_sound_system_puts_the_look_off(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    polled_soundbar: PolledSoundbar,
) -> None:
    """A coordinator that asked its device some seconds ago asks it again only later."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)
    # The key that Kodi sends over HDMI arrives.
    box.kodi.mute(True)
    polled_soundbar.device_is_muted = True
    await _wait_some_seconds(hass)
    assert _is_muted(hass, SOUNDBAR) is True

    asked = await _start_to_mute(hass, False)
    await _let_kodi_catch_up(hass, asked)
    box.kodi.mute(False)
    polled_soundbar.device_is_muted = False
    # Its player is asked to look, and some seconds later still shows the old mute.
    await _wait_some_seconds(hass)
    await _wait_some_seconds(hass)
    assert _is_muted(hass, SOUNDBAR) is True
    assert _is_muted(hass) is False

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _is_muted(hass, SOUNDBAR) is False
    assert _is_muted(hass) is False


@pytest.mark.parametrize("is_still_muted", [True, False], ids=["kept", "ended"])
@pytest.mark.usefixtures("kodi_that_believes_in_a_mute")
async def test_mute_of_a_slow_sound_system_is_shown_until_it_had_time_to_look(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    soundbar: Soundbar,
    is_still_muted: bool,
) -> None:
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    # The reading that follows a load is over: below, nothing else shows a change.
    await _wait_some_seconds(hass)
    soundbar.is_slow = True

    await _mute(hass, True)
    assert soundbar.orders == [True]
    assert _is_muted(hass) is True

    # Its own remote can have ended the mute meanwhile.
    soundbar.unseen = is_still_muted
    await _wait_some_seconds(hass)
    await _wait_the_time_to_look(hass)
    assert _is_muted(hass) is is_still_muted


async def test_mute_that_kodi_takes_itself_is_not_expected_of_the_sound_system(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Nothing on HDMI takes the mute here, so the sound system never shows it."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)
    await _until_muted(hass, True)

    # With the remote of the box.
    box.kodi.mute(False)
    await _until_muted(hass, False)


async def test_player_shows_the_mute_that_kodi_made_itself(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Nothing on HDMI takes the mute here, and the sound system knows of none."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    # With the remote of the box.
    box.kodi.mute(True)
    await _until_muted(hass, True)

    await _mute(hass, False)
    await _until_muted(hass, False)
    assert _kodi_was_asked_for(box) == [False]
    assert soundbar.orders == []


async def test_mute_that_kodi_made_itself_can_end_right_after(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi can announce its own mute a moment after it has answered."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.announces_after = 0.05
    await _mute(hass, True)

    asked = await _start_to_mute(hass, False)
    await _until_muted(hass, True)
    await _let_kodi_catch_up(hass, asked)

    assert _kodi_was_asked_for(box) == [True, False]
    assert soundbar.orders == []
    await _until_muted(hass, False)
    # Kodi announces that a moment later too.
    await asyncio.sleep(box.kodi.announces_after)


async def test_player_shows_the_mute_that_kodi_made_itself_during_a_reading(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """The reading then still says that Kodi is not muted."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    # With the remote of the box, right after Kodi has answered about its mute.
    box.kodi.after["Application.GetProperties"] = partial(box.kodi.mute, True)

    box.kodi.play("film")
    await _until_muted(hass, True)

    await hass.async_block_till_done(wait_background_tasks=True)
    assert _is_muted(hass) is True


async def test_player_shows_the_mute_that_kodi_made_itself_during_the_first_reading(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Nothing is known of Kodi yet when that reading ends."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    # With the remote of the box, right after Kodi has answered about its mute.
    box.kodi.after["Application.GetProperties"] = partial(box.kodi.mute, True)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _is_muted(hass) is True


async def test_mute_that_kodi_announced_can_end_before_kodi_is_read_again(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """The reading that follows what Kodi announces can take long."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.announces_after = 0.05
    is_read = asyncio.Event()

    def lose_one_answer() -> None:
        box.kodi.is_stuck = True
        box.kodi.after["Application.GetProperties"] = answer_again

    def answer_again() -> None:
        box.kodi.is_stuck = False
        is_read.set()

    # The reading after the mute never gets to know what Kodi says about it.
    box.kodi.after["Player.GetActivePlayers"] = lose_one_answer
    await _mute(hass, True)
    async with asyncio.timeout(2):
        await is_read.wait()
    assert _is_muted(hass) is True

    await _mute(hass, False)

    assert _kodi_was_asked_for(box) == [True, False]
    assert soundbar.orders == []
    assert _is_muted(hass) is False
    # Kodi announces that a moment later too.
    await asyncio.sleep(box.kodi.announces_after)


async def test_mute_that_kodi_announces_but_does_not_have_is_never_shown(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """After a start that ended a mute, Kodi 21 and 22 do so with a new volume."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    shown: list[bool | None] = []
    async_track_state_change_event(
        hass, PLAYER, callback(lambda _: shown.append(_is_muted(hass)))
    )

    sound = {"muted": True, "volume": 60}
    box.kodi.announce("Application.OnVolumeChanged", data=sound)
    await _until_kodi_is_read(hass, box)
    assert True not in shown

    # Later Kodi comes to believe in a mute of the sound system, and a film starts.
    box.kodi.has_sound_system = True
    box.kodi.mute(True)
    box.kodi.play("film")
    await _until_kodi_is_read(hass, box)
    assert shown
    assert True not in shown


async def test_kodi_that_started_again_has_no_mute_of_its_own(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """What Kodi says of a mute after its start, it believes of the sound system."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.mute(True)
    await _until_muted(hass, True)

    box.kodi.quit()
    # A player that is off says nothing about its sound.
    await _until_muted(hass, None)
    box.kodi.start()
    # Like Kodi 22 can start: sure of a mute of the sound system that there is not.
    box.kodi.has_sound_system = True
    box.kodi.is_muted = True
    await _wait_some_seconds(hass)

    assert _is_muted(hass) is False


async def test_mute_of_kodi_itself_stays_when_the_connection_was_lost(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi went on meanwhile, and cannot be asked if a mute is its own."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.mute(True)
    await _until_muted(hass, True)

    await box.restart()
    # A player that is not available says nothing about its sound.
    await _until_muted(hass, None)
    await _wait_some_seconds(hass)

    assert _is_muted(hass) is True


@pytest.mark.parametrize(
    "is_still_muted", [True, False], ids=["still_muted", "muted_no_more"]
)
async def test_mute_of_kodi_itself_after_the_box_was_loaded_again(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    soundbar: Soundbar,
    is_still_muted: bool,
) -> None:
    """Kodi cannot be asked if a mute is its own, so Home Assistant has to keep it."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.mute(True)
    await _until_muted(hass, True)

    # Kodi can end it while nobody hears what it announces.
    box.kodi.is_muted = is_still_muted
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _is_muted(hass) is is_still_muted


async def test_old_entity_id_brings_no_ended_mute_of_kodi_itself_back(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Older versions of Home Assistant keep what a player had under each entity ID."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.mute(True)
    await _until_muted(hass, True)
    registry = er.async_get(hass)
    registry.async_update_entity(PLAYER, new_entity_id="media_player.box")
    await hass.async_block_till_done(wait_background_tasks=True)
    box.kodi.mute(False)
    await _until_kodi_is_read(hass, box)
    assert _is_muted(hass, "media_player.box") is False

    registry.async_update_entity("media_player.box", new_entity_id=PLAYER)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _is_muted(hass) is False


async def test_mute_of_kodi_itself_ends_when_a_sound_system_takes_over(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, soundbar: Soundbar
) -> None:
    """Kodi then ends its own mute and says so, whatever it believes from then on."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    box.kodi.mute(True)
    await _until_muted(hass, True)

    # The sound system comes on, and tells Kodi of a mute that it does not have.
    box.kodi.has_sound_system = True
    sound = {"muted": False, "volume": 100}
    box.kodi.announce("Application.OnVolumeChanged", data=sound)

    await _until_muted(hass, False)


@pytest.mark.parametrize(
    "shown",
    [
        {"state": MediaPlayerState.OFF},
        {"available": False},
        {"is_volume_muted": None},
    ],
    ids=["off", "unavailable", "on_without_a_mute"],
)
async def test_kodi_has_the_mute_while_the_sound_system_does_not_say(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    soundbar: Soundbar,
    shown: dict[str, Any],
) -> None:
    box.kodi.mute(True)
    soundbar.show(**shown)
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    assert _is_muted(hass) is True

    # As without a sound system: what the player shows of Kodi can be a minute old.
    await _mute(hass, True)
    await _mute(hass, False)
    assert _kodi_was_asked_for(box) == [True, False]
    assert soundbar.orders == []
    assert _is_muted(hass) is False

    soundbar.show(state=MediaPlayerState.ON, available=True, is_volume_muted=True)
    await hass.async_block_till_done()
    assert _is_muted(hass) is True


async def test_mute_that_was_sent_is_not_shown_once_the_sound_system_stops_saying(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    soundbar: Soundbar,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Kodi has the mute then, as without a sound system; here it kept the old one."""
    box.kodi.has_sound_system = True
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await _mute(hass, True)

    soundbar.show(is_volume_muted=None)
    # Long enough for a reading of Kodi that counts after that mute.
    freezer.tick(timedelta(seconds=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _is_muted(hass) is False


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute")
async def test_user_sees_why_the_sound_system_took_no_mute(
    hass: HomeAssistant, entry: MockConfigEntry, soundbar: Soundbar
) -> None:
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    soundbar.failure = "The soundbar does not answer"

    with pytest.raises(HomeAssistantError, match="The soundbar does not answer"):
        await _mute(hass, True)

    assert _is_muted(hass) is False


async def test_form_offers_every_player_but_the_box(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _add_box(hass, entry)

    form = await hass.config_entries.options.async_init(entry.entry_id)

    picker = form["data_schema"].schema["sound_system"]
    assert picker.config["domain"] == ["media_player"]
    assert picker.config["exclude_entities"] == [PLAYER]
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            form["flow_id"], {"remote": False, "sound_system": PLAYER}
        )


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute", "soundbar")
async def test_sound_system_can_be_taken_out_again(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    assert _is_muted(hass) is False

    form = await hass.config_entries.options.async_init(entry.entry_id)
    (field,) = (name for name in form["data_schema"].schema if name == "sound_system")
    assert field.description == {"suggested_value": SOUNDBAR}
    hass.config_entries.options.async_abort(form["flow_id"])
    await _choose(hass, entry, None)

    assert _is_muted(hass) is True


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute", "soundbar")
async def test_sound_system_that_gets_other_entity_ids(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)

    registry = er.async_get(hass)
    registry.async_update_entity(SOUNDBAR, new_entity_id="media_player.tv")
    # The box is not yet loaded again with the first one.
    registry.async_update_entity("media_player.tv", new_entity_id="media_player.amp")
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options["sound_system"] == "media_player.amp"
    assert _is_muted(hass) is False


@pytest.mark.usefixtures("kodi_that_believes_in_a_mute", "soundbar")
async def test_sound_system_that_gets_another_entity_id_while_the_box_is_off(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    await box.stop()
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY

    er.async_get(hass).async_update_entity(SOUNDBAR, new_entity_id="media_player.tv")
    await hass.async_block_till_done(wait_background_tasks=True)
    await box.start()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options["sound_system"] == "media_player.tv"
    assert _is_muted(hass) is False


@pytest.mark.usefixtures("soundbar")
async def test_player_stays_when_the_sound_system_gets_another_name(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """A new name is no new entity ID, so the box is not loaded again."""
    await _add_box(hass, entry)
    await _choose(hass, entry, SOUNDBAR)
    shown: list[State | None] = []
    note = callback(lambda event: shown.append(event.data["new_state"]))
    async_track_state_change_event(hass, PLAYER, note)

    er.async_get(hass).async_update_entity(SOUNDBAR, name="Cinema")
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(SOUNDBAR).name == "Cinema"
    assert shown == []
