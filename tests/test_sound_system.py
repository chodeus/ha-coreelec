"""The sound system that the user chose for a box, as the player of the box shows it."""

from typing import Any, override

import pytest

from homeassistant.components.media_player import (
    DATA_COMPONENT,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import InvalidData
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from .fake_box import FakeBox
from .ha_helpers import MockConfigEntry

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

    def __init__(self) -> None:
        # Each mute that Home Assistant gave it, not those of its own remote.
        self.orders: list[bool] = []

    @override
    async def async_mute_volume(self, mute: bool) -> None:
        if self.failure is not None:
            raise HomeAssistantError(self.failure)
        self.orders.append(mute)
        self.show(is_volume_muted=mute)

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


def _is_muted(hass: HomeAssistant) -> bool | None:
    """Return what the player of the box says about the mute."""
    return hass.states.get(PLAYER).attributes.get("is_volume_muted")


async def _mute(hass: HomeAssistant, is_muted: bool) -> None:
    """Ask the player of the box for a mute, like its card does."""
    data = {ATTR_ENTITY_ID: PLAYER, "is_volume_muted": is_muted}
    await hass.services.async_call("media_player", "volume_mute", data, blocking=True)
    await hass.async_block_till_done()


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
