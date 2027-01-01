"""The session with Kodi, through a real SSH connection to the fake box."""

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest

from custom_components.coreelec import client as client_module
from custom_components.coreelec.client import (
    CoreElecClient,
    CoreElecError,
    KodiOffError,
)
from custom_components.coreelec.kodi import KodiError, KodiSession
from custom_components.coreelec.playback import Playback, Position, async_get_playback
from homeassistant.components.media_player.const import MediaPlayerState, MediaType
from homeassistant.util import dt as dt_util
from homeassistant.util.async_ import create_eager_task

from .fake_box import FakeBox


@pytest.fixture
def announced() -> asyncio.Queue[str]:
    """Return the names of the announcements that the session passed on."""
    return asyncio.Queue()


@pytest.fixture
def lost() -> asyncio.Queue[KodiSession]:
    """Return the session, once it is lost."""
    return asyncio.Queue()


@pytest.fixture
def session(
    announced: asyncio.Queue[str], lost: asyncio.Queue[KodiSession]
) -> KodiSession:
    """Return a session that is not connected yet."""
    return KodiSession(announced.put_nowait, lost.put_nowait)


@pytest.fixture
async def kodi(client: CoreElecClient, session: KodiSession) -> KodiSession:
    """Return the session, connected to Kodi."""
    await client.async_run("read")
    await client.async_connect_kodi(session)
    return session


@pytest.mark.parametrize(
    ("what", "playback", "seconds"),
    [
        ("nothing", Playback(state=MediaPlayerState.IDLE), None),
        ("theme", Playback(state=MediaPlayerState.IDLE, player=0), None),
        (
            "film",
            Playback(
                state=MediaPlayerState.PLAYING,
                player=1,
                content_type=MediaType.MOVIE,
                title="Test Movie",
                can_seek=True,
                duration=300,
            ),
            1,
        ),
        (
            "episode",
            Playback(
                state=MediaPlayerState.PLAYING,
                player=1,
                content_type=MediaType.TVSHOW,
                title="Die offene Tür",
                series="Test Series",
                season="0",
                episode="1",
                can_seek=True,
                duration=300,
            ),
            1,
        ),
        (
            "file",
            Playback(
                state=MediaPlayerState.PLAYING,
                player=1,
                content_type=MediaType.VIDEO,
                title="Test Movie (2024).mkv",
                can_seek=True,
                duration=300,
            ),
            1,
        ),
        (
            "song",
            Playback(
                state=MediaPlayerState.PLAYING,
                player=0,
                content_type=MediaType.MUSIC,
                title="Öffnung",
                artist="Test Artist",
                album="Test Album",
                can_seek=True,
                duration=200,
            ),
            1,
        ),
        (
            "picture",
            Playback(
                state=MediaPlayerState.PAUSED,
                player=2,
                content_type=MediaType.IMAGE,
            ),
            None,
        ),
        (
            "slideshow",
            Playback(
                state=MediaPlayerState.PLAYING,
                player=2,
                content_type=MediaType.IMAGE,
            ),
            None,
        ),
    ],
)
async def test_what_plays(
    kodi: KodiSession, box: FakeBox, what: str, playback: Playback, seconds: int | None
) -> None:
    box.kodi.play(what)

    found = await async_get_playback(kodi.async_request)

    assert found == replace(playback, position=found.position)
    assert (found.position and found.position.seconds) == seconds


async def test_pause(kodi: KodiSession, box: FakeBox) -> None:
    box.kodi.play("film")
    box.kodi.answers["Player.GetProperties"]["speed"] = 0

    playback = await async_get_playback(kodi.async_request)

    assert (playback.state, playback.title) == (MediaPlayerState.PAUSED, "Test Movie")


async def test_music_counts_while_pictures_are_shown_too(
    kodi: KodiSession, box: FakeBox
) -> None:
    box.kodi.play("song")
    picture = {"playerid": 2, "playertype": "internal", "type": "picture"}
    box.kodi.answers["Player.GetActivePlayers"].insert(0, picture)

    playback = await async_get_playback(kodi.async_request)

    assert playback.title == "Öffnung"


@pytest.mark.parametrize(
    ("state", "position", "only_went_on"),
    [
        (MediaPlayerState.PLAYING, 160, True),
        (MediaPlayerState.PLAYING, 162, True),
        (MediaPlayerState.PLAYING, 163, False),
        (MediaPlayerState.PLAYING, 100, False),
        (MediaPlayerState.PAUSED, 100, True),
        (MediaPlayerState.PAUSED, 160, False),
    ],
)
def test_position_a_minute_later(
    state: MediaPlayerState, position: int, only_went_on: bool
) -> None:
    now = dt_util.utcnow()
    old = Playback(state=state, title="Test Movie", position=Position(100, now))
    later = Position(position, now + timedelta(seconds=60))

    assert replace(old, position=later).only_went_on_since(old) is only_went_on
    assert not replace(old, title="Other", position=later).only_went_on_since(old)


async def test_announcements(
    kodi: KodiSession, announced: asyncio.Queue[str], box: FakeBox
) -> None:
    """They come several at once, also while a question waits."""
    names = ["Player.OnPlay", "Player.OnAVChange", "Player.OnAVStart"]
    box.kodi.announce(*names)
    async with asyncio.timeout(2):
        heard = [await announced.get() for _ in names]
    assert heard == names

    box.kodi.announce(*names)
    answer = await kodi.async_request("Player.GetActivePlayers")
    heard = [announced.get_nowait() for _ in names]
    assert (answer, heard) == ([], names)


async def test_refused_question(kodi: KodiSession) -> None:
    with pytest.raises(KodiError, match="Kodi said: Failed to execute method"):
        await kodi.async_request("Player.GetProperties", playerid=1)


@pytest.mark.parametrize(
    "question",
    [
        "Player.GetActivePlayers",
        "XBMC.GetInfoLabels",
        "XBMC.GetInfoBooleans",
        "Player.GetProperties",
    ],
)
async def test_empty_answer(kodi: KodiSession, box: FakeBox, question: str) -> None:
    box.kodi.play("film")
    box.kodi.answers[question] = None

    with pytest.raises(KodiError, match="Kodi gave an incomplete answer"):
        await async_get_playback(kodi.async_request)


async def test_kodi_that_quits_before_it_answers(
    kodi: KodiSession, lost: asyncio.Queue[KodiSession], box: FakeBox
) -> None:
    box.kodi.quit()

    with pytest.raises(CoreElecError, match="The connection to Kodi was closed"):
        await kodi.async_request("Player.GetActivePlayers")

    assert lost.get_nowait() is kodi


async def test_kodi_that_answers_too_late(
    kodi: KodiSession, box: FakeBox, monkeypatch: pytest.MonkeyPatch
) -> None:
    box.kodi.is_stuck = True
    with monkeypatch.context() as stuck:
        stuck.setattr(client_module, "TIMEOUT", 0.5)
        with pytest.raises(CoreElecError, match=r"No answer within 0\.5 seconds"):
            await kodi.async_request("Player.GetActivePlayers")

    box.kodi.is_stuck = False
    box.kodi.clients[0].send({"id": 1, "result": "too late"})
    answer = await kodi.async_request("Player.GetActivePlayers")
    assert answer == []


async def test_kodi_that_is_off(
    client: CoreElecClient, session: KodiSession, box: FakeBox
) -> None:
    await client.async_run("read")
    box.kodi.quit()

    with pytest.raises(KodiOffError):
        await client.async_connect_kodi(session)


async def test_box_that_lets_nobody_through_to_kodi(
    client: CoreElecClient, session: KodiSession, box: FakeBox
) -> None:
    await client.async_run("read")
    box.kodi.is_allowed = False

    with pytest.raises(CoreElecError) as error:
        await client.async_connect_kodi(session)

    assert error.type is CoreElecError


async def test_box_that_is_lost_is_not_a_kodi_that_is_off(
    client: CoreElecClient,
    session: KodiSession,
    box: FakeBox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing is open at first, then the box goes while Kodi is asked for."""
    for lose_box in (lambda *_: None, lambda *_: box.connections[-1].abort()):
        monkeypatch.setattr(box.kodi, "connect", lose_box)
        with pytest.raises(CoreElecError) as error:
            await client.async_connect_kodi(session)
        assert error.type is CoreElecError
        await client.async_run("read")


async def test_box_that_is_lost_right_now_is_not_a_kodi_that_is_off(
    client: CoreElecClient, session: KodiSession, box: FakeBox
) -> None:
    """The session hears that it is lost before the connection counts as closed."""
    attempts: asyncio.Queue[asyncio.Task[None]] = asyncio.Queue()

    def connect_again(_: KodiSession) -> None:
        attempts.put_nowait(create_eager_task(client.async_connect_kodi(session)))

    await client.async_run("read")
    await client.async_connect_kodi(KodiSession(lambda _: None, connect_again))

    box.connections[-1].abort()

    with pytest.raises(CoreElecError) as error:
        await (await attempts.get())
    assert error.type is CoreElecError
