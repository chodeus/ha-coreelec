"""The player, as Home Assistant shows it."""

import asyncio
from datetime import timedelta
import logging
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coreelec import client as client_module
from custom_components.coreelec.coordinator import MUTE_LAG
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceNotSupported
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from homeassistant.util.async_ import get_scheduled_timer_handles

from .fake_box import OUTPUT, FakeBox, with_line

PLAYER = "media_player.ugoos_am9_pro"

FILM = {
    "state": "playing",
    "media_content_type": "movie",
    "media_title": "Test Movie",
    "media_duration": 300,
    "media_position": 1,
}


def _shown(hass: HomeAssistant) -> dict[str, Any]:
    """Return the state of the player, and what it shows about what plays."""
    player = hass.states.get(PLAYER)
    assert player is not None
    media = {
        name: value
        for name, value in player.attributes.items()
        if name.startswith("media_") and name != "media_position_updated_at"
    }
    return {"state": player.state, **media}


def _sound(hass: HomeAssistant) -> dict[str, Any]:
    """Return what the player says about its sound."""
    player = hass.states.get(PLAYER)
    return {"is_volume_muted": player.attributes.get("is_volume_muted")}


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _wait(hass: HomeAssistant, seconds: int) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


def _states_from_now_on(hass: HomeAssistant) -> list[str]:
    """Return a list that gets each new state of the player."""
    states: list[str] = []
    async_track_state_change_event(
        hass,
        PLAYER,
        callback(lambda event: states.append(event.data["new_state"].state)),
    )
    return states


async def _until(hass: HomeAssistant, **expected: Any) -> None:
    """Wait until the player shows this; time out if it never does."""
    changed = asyncio.Event()
    stop = async_track_state_change_event(
        hass, PLAYER, callback(lambda _: changed.set())
    )
    async with asyncio.timeout(2):
        while not expected.items() <= (_shown(hass) | _sound(hass)).items():
            changed.clear()
            await changed.wait()
    stop()


async def _control(hass: HomeAssistant, action: str, **data: Any) -> None:
    await hass.services.async_call(
        "media_player", action, {ATTR_ENTITY_ID: PLAYER, **data}, blocking=True
    )


@pytest.mark.parametrize(
    ("what", "shown"),
    [
        ("theme", {"state": "idle"}),
        (
            "episode",
            {
                "state": "playing",
                "media_content_type": "tvshow",
                "media_title": "Die offene Tür",
                "media_series_title": "Test Series",
                "media_season": "0",
                "media_episode": "1",
                "media_duration": 300,
                "media_position": 1,
            },
        ),
        (
            "song",
            {
                "state": "playing",
                "media_content_type": "music",
                "media_title": "Öffnung",
                "media_artist": "Test Artist",
                "media_album_name": "Test Album",
                "media_duration": 200,
                "media_position": 1,
            },
        ),
        ("picture", {"state": "paused", "media_content_type": "image"}),
        ("slideshow", {"state": "playing", "media_content_type": "image"}),
    ],
)
async def test_what_plays(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    what: str,
    shown: dict[str, Any],
) -> None:
    box.kodi.play(what)

    await _set_up(hass, entry)

    assert _shown(hass) == shown


async def test_player_that_is_added_after_kodi_was_read(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    box.kodi.play("film")
    add_entities = hass.config_entries.async_forward_entry_setups

    async def add_entities_late(*args: Any) -> None:
        await hass.async_block_till_done(wait_background_tasks=True)
        await add_entities(*args)

    monkeypatch.setattr(
        hass.config_entries, "async_forward_entry_setups", add_entities_late
    )

    await hass.config_entries.async_setup(entry.entry_id)

    assert _shown(hass) == FILM


async def test_player_follows_kodi_at_once(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _set_up(hass, entry)

    box.kodi.play("film")
    await _until(hass, **FILM)

    box.kodi.answers["Player.GetProperties"]["speed"] = 0
    box.kodi.announce("Player.OnPause")
    await _until(hass, **{**FILM, "state": "paused"})

    box.kodi.end()
    await _until(hass, state="idle")
    assert _shown(hass) == {"state": "idle"}
    assert box.readings == 1


async def test_sensors_follow_the_player(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    def shown() -> list[str]:
        sensors = ("now_playing", "video_format", "audio_format")
        ids = (f"sensor.ugoos_am9_pro_{sensor}" for sensor in sensors)
        return [hass.states.get(sensor).state for sensor in ids]

    await _set_up(hass, entry)
    assert shown() == ["not_playing"] * 3

    box.kodi.play("film")
    await _until(hass, state="playing")
    assert shown() == ["Test Movie", "480p H.264", "Dolby Digital stereo"]

    box.kodi.quit()
    await _until(hass, state="off")
    assert shown() == ["not_playing"] * 3

    box.kodi.is_allowed = False
    await _wait(hass, 6)
    assert shown() == [STATE_UNAVAILABLE] * 3


async def test_news_during_a_read_is_not_lost(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _set_up(hass, entry)
    last_question = "Player.GetProperties"
    box.kodi.after[last_question] = lambda: box.kodi.play("film")

    box.kodi.play("episode")

    await _until(hass, media_title="Die offene Tür")
    await _until(hass, media_title="Test Movie")


async def test_film_that_ends_during_a_read(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    states = _states_from_now_on(hass)
    box.kodi.after["Player.GetActivePlayers"] = box.kodi.end

    box.kodi.announce("Player.OnSeek")

    await _until(hass, state="idle")
    assert states == ["idle"]


@pytest.mark.parametrize("question", ["Player.GetActivePlayers", "XBMC.GetInfoLabels"])
async def test_kodi_that_quits_during_a_read(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, question: str
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    states = _states_from_now_on(hass)
    box.kodi.after[question] = box.kodi.quit

    box.kodi.announce("Player.OnSeek")

    await _until(hass, state="off")
    assert states == ["off"]


async def test_title_that_changes_without_an_announcement(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    box.kodi.answers["XBMC.GetInfoLabels"]["VideoPlayer.Title"] = "Next Programme"

    await _wait(hass, 61)

    assert _shown(hass)["media_title"] == "Next Programme"


async def test_only_a_jump_gives_a_new_position(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    before = hass.states.get(PLAYER)
    time = box.kodi.answers["Player.GetProperties"]["time"]

    time["seconds"] = 2
    await _wait(hass, 61)
    assert hass.states.get(PLAYER) == before

    time["minutes"] = 2
    box.kodi.announce("Player.OnSeek")
    await _until(hass, media_position=122)


async def test_add_ons_are_read_with_the_box_and_not_with_the_player(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    await _set_up(hass, entry)
    await _wait(hass, 6)
    box.kodi.asked.clear()

    box.kodi.play("film")
    await _until(hass, state="playing")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "Addons.GetAddons" not in box.kodi.asked

    await _wait(hass, 61)
    assert "Addons.GetAddons" in box.kodi.asked


@pytest.mark.parametrize("another_reading_comes_first", [False, True])
async def test_picture_mode_is_read_soon_after_a_film_starts(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    another_reading_comes_first: bool,
) -> None:
    await _set_up(hass, entry)
    await _wait(hass, 6)

    box.kodi.play("film")
    await _until(hass, state="playing")
    if another_reading_comes_first:
        await entry.runtime_data.async_refresh()
    source = "/sys/class/amhdmitx/amhdmitx0/hdmi_hdr_status"
    box.output = with_line(OUTPUT, source, "HDR10-GAMMA_ST2084")
    assert hass.states.get("sensor.ugoos_am9_pro_hdr_type").state == "sdr"
    await _wait(hass, 6)

    assert hass.states.get("sensor.ugoos_am9_pro_hdr_type").state == "hdr10"


async def test_only_one_extra_reading_waits(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    def waiting() -> int:
        timers = get_scheduled_timer_handles(hass.loop)
        jobs = [job for timer in timers if not timer.cancelled() for job in timer._args]
        names = [job.name for job in jobs if isinstance(job, HassJob)]
        return names.count(f"{entry.title} - extra reading")

    await _set_up(hass, entry)
    assert waiting() == 1

    box.kodi.play("film")
    await _until(hass, state="playing")
    assert waiting() == 1

    box.kodi.end()
    await _until(hass, state="idle")
    assert waiting() == 1

    await hass.config_entries.async_unload(entry.entry_id)
    assert waiting() == 0


async def test_kodi_quits_and_starts_again(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    caplog: pytest.LogCaptureFixture,
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    await _wait(hass, 6)
    caplog.clear()

    box.kodi.quit()
    await _until(hass, state="off")
    assert _shown(hass) == {"state": "off"}

    box.kodi.start()
    await _wait(hass, 6)
    assert _shown(hass) == {"state": "idle"}
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


@pytest.mark.parametrize("is_polled", [True, False])
async def test_kodi_that_stays_off_is_looked_for_once_a_minute(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, is_polled: bool
) -> None:
    """The user can switch polling off in Home Assistant; the player needs none."""
    hass.config_entries.async_update_entry(entry, pref_disable_polling=not is_polled)
    box.kodi.quit()
    await _set_up(hass, entry)

    for _ in range(20):
        await _wait(hass, 6)
    assert _shown(hass) == {"state": "off"}
    assert box.readings == 13

    box.kodi.start()
    await _wait(hass, 61)
    assert _shown(hass) == {"state": "idle"}
    assert box.readings == 14
    await _wait(hass, 61)
    assert box.readings == (15 if is_polled else 14)

    box.kodi.quit()
    await _until(hass, state="off")
    box.kodi.start()
    await _wait(hass, 6)
    assert _shown(hass) == {"state": "idle"}


async def test_kodi_is_found_soon_after_the_box_restarted(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()
    await _set_up(hass, entry)
    for _ in range(20):
        await _wait(hass, 6)

    box.output = with_line(OUTPUT, "/proc/sys/kernel/random/boot_id", "another-boot")
    await _wait(hass, 61)
    await _wait(hass, 6)
    box.kodi.start()
    await _wait(hass, 6)

    assert _shown(hass) == {"state": "idle"}


async def test_lost_connection_is_back_within_seconds(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    await _wait(hass, 6)

    await box.restart()
    await _until(hass, state=STATE_UNAVAILABLE)
    await _wait(hass, 6)

    assert _shown(hass) == FILM


@pytest.mark.parametrize("is_polled", [True, False])
async def test_box_off_and_on_again(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, is_polled: bool
) -> None:
    hass.config_entries.async_update_entry(entry, pref_disable_polling=not is_polled)
    await _set_up(hass, entry)

    await box.stop()
    for _ in range(3):
        await _wait(hass, 61)
    assert _shown(hass) == {"state": STATE_UNAVAILABLE}

    await box.start()
    await _wait(hass, 61)
    assert _shown(hass) == {"state": "idle"}


@pytest.mark.parametrize("is_polled", [True, False])
async def test_refused_password_is_not_tried_again(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox, is_polled: bool
) -> None:
    hass.config_entries.async_update_entry(entry, pref_disable_polling=not is_polled)
    await _set_up(hass, entry)

    box.password = "changed"
    await box.restart()
    box.passwords_seen.clear()
    # An extra reading is still planned, as after each start.
    await entry.runtime_data.async_refresh()
    for _ in range(5):
        await _wait(hass, 61)

    assert len(box.passwords_seen) == 1
    assert _shown(hass) == {"state": STATE_UNAVAILABLE}
    (form,) = hass.config_entries.flow.async_progress()
    assert form["context"]["source"] == SOURCE_REAUTH


async def test_box_that_lets_nobody_in_to_kodi(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.is_allowed = False

    await _set_up(hass, entry)

    assert _shown(hass) == {"state": STATE_UNAVAILABLE}
    assert hass.states.get("sensor.ugoos_am9_pro_memory_usage").state == "32.1"


async def test_kodi_that_does_not_answer(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _set_up(hass, entry)
    await _wait(hass, 6)
    box.kodi.is_stuck = True
    with monkeypatch.context() as stuck:
        stuck.setattr(client_module, "TIMEOUT", 0.5)
        box.kodi.announce("Player.OnPlay")
        await _until(hass, state=STATE_UNAVAILABLE)

    box.kodi.is_stuck = False
    await _wait(hass, 6)
    assert _shown(hass) == {"state": "idle"}
    assert len(box.kodi.clients) == 1


@pytest.mark.parametrize("question_waits", [False, True])
async def test_unload_is_not_a_lost_kodi(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    caplog: pytest.LogCaptureFixture,
    question_waits: bool,
) -> None:
    await _set_up(hass, entry)
    if question_waits:
        asked = asyncio.Event()
        box.kodi.is_stuck = True
        box.kodi.after["Player.GetActivePlayers"] = asked.set
        box.kodi.announce("Player.OnPlay")
        await asked.wait()
    caplog.set_level(logging.DEBUG, "custom_components.coreelec")
    caplog.clear()

    await hass.config_entries.async_unload(entry.entry_id)

    await box.wait_until_all_left()
    assert _shown(hass) == {"state": STATE_UNAVAILABLE}
    assert "custom_components.coreelec" not in {
        record.name for record in caplog.records
    }


@pytest.mark.parametrize(
    ("action", "data", "order"),
    [
        ("media_pause", {}, ("Player.PlayPause", {"playerid": 1, "play": False})),
        ("media_play", {}, ("Player.PlayPause", {"playerid": 1, "play": True})),
        ("media_stop", {}, ("Player.Stop", {"playerid": 1})),
        ("media_next_track", {}, ("Player.GoTo", {"playerid": 1, "to": "next"})),
        (
            "media_previous_track",
            {},
            ("Player.GoTo", {"playerid": 1, "to": "previous"}),
        ),
        (
            "media_seek",
            {"seek_position": 3725.9},
            (
                "Player.Seek",
                {
                    "playerid": 1,
                    "value": {"time": {"hours": 1, "minutes": 2, "seconds": 5}},
                },
            ),
        ),
        ("volume_up", {}, ("Application.SetVolume", {"volume": "increment"})),
        ("volume_down", {}, ("Application.SetVolume", {"volume": "decrement"})),
        (
            "volume_mute",
            {"is_volume_muted": True},
            ("Application.SetMute", {"mute": True}),
        ),
    ],
)
async def test_control_gives_kodi_this_order(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    action: str,
    data: dict[str, Any],
    order: tuple[str, dict[str, Any]],
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)

    await _control(hass, action, **data)

    assert box.kodi.orders == [order]


async def test_player_shows_if_kodi_is_muted(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.mute(True)
    await _set_up(hass, entry)
    assert _sound(hass) == {"is_volume_muted": True}

    await _control(hass, "volume_mute", is_volume_muted=False)
    await _until(hass, is_volume_muted=False)

    # With the remote of the box.
    box.kodi.mute(True)
    await _until(hass, is_volume_muted=True)


async def test_mute_that_a_sound_system_takes_is_shown_at_once(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    """Otherwise a second press would ask for the same again."""
    box.kodi.has_sound_system = True
    await _set_up(hass, entry)

    await _control(hass, "volume_mute", is_volume_muted=True)
    assert _sound(hass) == {"is_volume_muted": True}

    # Kodi is read again while it is still behind.
    box.kodi.play("film")
    await _until(hass, state="playing")
    assert _sound(hass) == {"is_volume_muted": True}


async def test_mute_during_a_reading(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.has_sound_system = True
    await _set_up(hass, entry)
    box.kodi.asked.clear()
    orders: list[asyncio.Task[None]] = []
    # The first question of each reading. The one about the mute is almost the last.
    box.kodi.after["Player.GetActivePlayers"] = lambda: orders.append(
        hass.async_create_task(_control(hass, "volume_mute", is_volume_muted=True))
    )

    box.kodi.play("film")
    await _until(hass, state="playing")
    await orders[0]
    await hass.async_block_till_done(wait_background_tasks=True)

    sound = [method for method in box.kodi.asked if method.startswith("Application.")]
    assert sound[:2] == ["Application.SetMute", "Application.GetProperties"]
    assert _sound(hass) == {"is_volume_muted": True}


@pytest.mark.parametrize(
    ("key", "data"),
    [
        ("volume_up", {}),
        ("volume_down", {}),
        ("volume_mute", {"is_volume_muted": True}),
    ],
)
async def test_sound_system_that_ends_the_mute(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    key: str,
    data: dict[str, bool],
) -> None:
    """Kodi announces nothing then, and has to be asked."""
    box.kodi.has_sound_system = True
    box.kodi.mute(True)
    await _set_up(hass, entry)
    # The second reading of a box that was just added.
    await _wait(hass, 6)

    await _control(hass, key, **data)
    box.kodi.mute(False)
    await asyncio.sleep(MUTE_LAG)
    await _wait(hass, 6)

    assert _sound(hass) == {"is_volume_muted": False}


async def test_play_pause_follows_what_kodi_does(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)

    await _control(hass, "media_play_pause")
    box.kodi.answers["Player.GetProperties"]["speed"] = 0
    box.kodi.announce("Player.OnPause")
    await _until(hass, state="paused")
    await _control(hass, "media_play_pause")

    assert [params["play"] for _, params in box.kodi.orders] == [False, True]


async def test_pause_right_after_play(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    box.kodi.answers["Player.GetProperties"]["speed"] = 0
    await _set_up(hass, entry)

    await _control(hass, "media_play")
    # Here the film goes on, but Home Assistant still shows it as paused.
    assert _shown(hass)["state"] == "paused"
    await _control(hass, "media_pause")

    assert [params["play"] for _, params in box.kodi.orders] == [True, False]


async def test_controls_when_nothing_plays(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    box.kodi.end()
    await _until(hass, state="idle")

    for action in ("media_pause", "media_stop"):
        await _control(hass, action)
    for action in ("media_play", "media_next_track", "media_previous_track"):
        with pytest.raises(ServiceNotSupported):
            await _control(hass, action)
    with pytest.raises(ServiceNotSupported):
        await _control(hass, "media_seek", seek_position=1)
    assert box.kodi.orders == []

    await _control(hass, "volume_up")
    assert box.kodi.orders == [("Application.SetVolume", {"volume": "increment"})]


@pytest.mark.parametrize(
    ("action", "order"),
    [
        ("media_pause", ("Player.PlayPause", {"playerid": 0, "play": False})),
        ("media_stop", ("Player.Stop", {"playerid": 0})),
    ],
)
async def test_theme_music_can_be_silenced(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    box: FakeBox,
    action: str,
    order: tuple[str, dict[str, Any]],
) -> None:
    box.kodi.play("theme")
    await _set_up(hass, entry)

    with pytest.raises(ServiceNotSupported):
        await _control(hass, "media_next_track")
    await _control(hass, action)

    assert box.kodi.orders == [order]


async def test_only_play_starts_a_slideshow(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("picture")
    await _set_up(hass, entry)

    await _control(hass, "media_pause")
    assert box.kodi.orders == []

    await _control(hass, "media_play")
    # Kodi takes True only for a slideshow that is paused.
    assert box.kodi.orders == [("Player.PlayPause", {"playerid": 2, "play": "toggle"})]


async def test_slideshow_can_be_paused(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("slideshow")
    await _set_up(hass, entry)

    await _control(hass, "media_play")
    await _control(hass, "media_pause")

    assert [params["play"] for _, params in box.kodi.orders] == [True, False]


async def test_picture_has_no_position_to_go_to(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("picture")
    await _set_up(hass, entry)

    with pytest.raises(ServiceNotSupported):
        await _control(hass, "media_seek", seek_position=1)
    await _control(hass, "media_next_track")

    assert box.kodi.orders == [("Player.GoTo", {"playerid": 2, "to": "next"})]


async def test_user_sees_why_a_control_failed(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.play("film")
    await _set_up(hass, entry)
    box.kodi.is_obedient = False

    with pytest.raises(HomeAssistantError) as error:
        await _control(hass, "media_pause")

    assert str(error.value) == (
        "The box did not confirm this: Kodi said: Failed to execute method."
    )


async def test_controls_of_a_kodi_that_is_off(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeBox
) -> None:
    box.kodi.quit()
    await _set_up(hass, entry)

    await _control(hass, "media_stop")
    with pytest.raises(HomeAssistantError) as error:
        await _control(hass, "volume_down")

    assert str(error.value) == (
        "The box did not confirm this: There is no connection to Kodi"
    )
