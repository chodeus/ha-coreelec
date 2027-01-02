"""What Kodi plays, as its own screens show it."""

from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final

from homeassistant.components.media_player.const import MediaPlayerState, MediaType
from homeassistant.util import dt as dt_util

from .formats import audio_format, video_format
from .kodi import KodiError, kodi_errors
from .picture import Picture, async_find_picture

# Kodi can show pictures while it plays music: the first of these players counts.
PLAYERS: Final = ("video", "audio", "picture")

# None for a picture: Kodi announces the first one before it knows the name.
TITLES: Final = {"video": "VideoPlayer.Title", "audio": "MusicPlayer.Title"}
SOUND: Final = {
    "video": ("VideoPlayer.AudioCodec", "VideoPlayer.AudioChannels"),
    "audio": ("MusicPlayer.Codec", "MusicPlayer.Channels"),
}
VIDEO: Final = (
    "VideoPlayer.VideoResolution",
    "Player.Process(videoscantype)",
    "VideoPlayer.VideoCodec",
    "VideoPlayer.HdrType",
    "VideoPlayer.HdrDetail",
)
# The best one comes first. The last one is a scene of an episode, or an album cover.
ART: Final = (
    "Player.Art(poster)",
    "Player.Art(season.poster)",
    "Player.Art(tvshow.poster)",
    "Player.Art(thumb)",
)
SERIES: Final = "VideoPlayer.TVShowTitle"
SEASON: Final = "VideoPlayer.Season"
EPISODE: Final = "VideoPlayer.Episode"
ARTIST: Final = "MusicPlayer.Artist"
ALBUM: Final = "MusicPlayer.Album"
# PM4K and the players made from it set this while their theme music plays.
THEME_MUSIC: Final = "Window(10000).Property(script.plex.theme_playing)"
TEXTS: Final = (
    *TITLES.values(),
    *SOUND["video"],
    *SOUND["audio"],
    *VIDEO,
    *ART,
    SERIES,
    SEASON,
    EPISODE,
    ARTIST,
    ALBUM,
    THEME_MUSIC,
)
IS_FILM: Final = "VideoPlayer.Content(movies)"
# Kodi calls one open picture playing too, but only a slideshow goes on.
IS_SLIDESHOW: Final = "Slideshow.IsActive"
IS_PASSTHROUGH: Final = "Player.Passthrough"
IS_SCREENSAVER_ON: Final = "System.ScreenSaverActive"
FACTS: Final = (IS_FILM, IS_SLIDESHOW, IS_PASSTHROUGH)
PROGRESS: Final = ("speed", "time", "totaltime", "canseek")

# Kodi's clock and ours may differ by this many seconds without a jump.
TOLERANCE: Final = 2


@dataclass(frozen=True, slots=True)
class Position:
    """How far something has played, and when that was read."""

    seconds: int
    at: datetime


@dataclass(frozen=True, kw_only=True, slots=True)
class Playback:
    """What Kodi plays; None is something that it did not say."""

    state: MediaPlayerState
    player: int | None = None
    content_type: MediaType | None = None
    title: str | None = None
    series: str | None = None
    season: str | None = None
    episode: str | None = None
    artist: str | None = None
    album: str | None = None
    can_seek: bool = False
    duration: int | None = None
    position: Position | None = None
    # None without a picture or sound to have a format, empty if Kodi gives none.
    video: str | None = None
    audio: str | None = None
    picture: Picture | None = None
    # Not about what plays, but read with it: Kodi knows these at any time.
    is_muted: bool | None = None
    is_screensaver_on: bool | None = None
    # Kodi announced this mute and still has it: no TV or sound system took it.
    has_muted_itself: bool = False

    @property
    def name(self) -> str | None:
        """Return the title and whose it is; empty if it has none, None for nothing."""
        if self.content_type is None:
            return None
        if self.series is None:
            return " - ".join(filter(None, (self.artist, self.title)))
        season = f"S{self.season}" if self.season else ""
        episode = f"E{self.episode}" if self.episode else ""
        series = f"{self.series} {season}{episode}".rstrip()
        return ": ".join(filter(None, (series, self.title)))

    def only_went_on_since(self, old: Playback) -> bool:
        """Tell if nothing but the time has changed, as a user expects it to."""
        if replace(self, position=old.position) != old:
            return False
        if self.position is None or old.position is None:
            return True
        expected = float(old.position.seconds)
        if self.state is MediaPlayerState.PLAYING:
            expected += (self.position.at - old.position.at).total_seconds()
        return abs(self.position.seconds - expected) <= TOLERANCE


async def async_get_playback(ask: Callable[..., Awaitable[Any]]) -> Playback:
    """Ask Kodi what it plays, and what it knows at any time."""
    with kodi_errors():
        playback = await _async_get_playback(ask)
    # The player can do without these two.
    with suppress(KodiError), kodi_errors():
        sound = await ask("Application.GetProperties", properties=["muted"])
        screen = await ask("XBMC.GetInfoBooleans", booleans=[IS_SCREENSAVER_ON])
        return replace(
            playback,
            is_muted=sound["muted"],
            is_screensaver_on=screen[IS_SCREENSAVER_ON],
        )
    return playback


async def _async_get_playback(ask: Callable[..., Awaitable[Any]]) -> Playback:
    active = await ask("Player.GetActivePlayers")
    players = {player["type"]: player["playerid"] for player in active}
    kind = next((kind for kind in PLAYERS if kind in players), None)
    if kind is None:
        return Playback(state=MediaPlayerState.IDLE)
    # Not Player.GetItem: it has no title for what an add-on plays a second time.
    label = await ask("XBMC.GetInfoLabels", labels=TEXTS)
    if kind == "audio" and label[THEME_MUSIC]:
        return Playback(state=MediaPlayerState.IDLE, player=players[kind])
    fact = await ask("XBMC.GetInfoBooleans", booleans=FACTS)
    progress = await ask(
        "Player.GetProperties", playerid=players[kind], properties=PROGRESS
    )
    playback = _playback(kind, players[kind], label, fact, progress)
    if kind not in SOUND:
        return playback
    picture = await async_find_picture(ask, (label[text] for text in ART))
    return replace(playback, picture=picture)


def _playback(
    kind: str,
    player: int,
    label: Mapping[str, str],
    fact: Mapping[str, bool],
    progress: Mapping[str, Any],
) -> Playback:
    """Put together what Kodi has just said about this player."""
    duration = _seconds(progress["totaltime"])
    now = Position(_seconds(progress["time"]), dt_util.utcnow())
    goes_on = progress["speed"] and (kind != "picture" or fact[IS_SLIDESHOW])
    video = audio = None
    if kind == "video":
        video = video_format(*(label[text] for text in VIDEO))
    if kind in SOUND:
        codec, channels = (label[text] for text in SOUND[kind])
        audio = audio_format(codec, channels, is_passthrough=fact[IS_PASSTHROUGH])
    return Playback(
        state=MediaPlayerState.PLAYING if goes_on else MediaPlayerState.PAUSED,
        player=player,
        content_type=_content_type(kind, bool(label[SERIES]), fact[IS_FILM]),
        title=label.get(TITLES.get(kind, "")) or None,
        series=label[SERIES] or None,
        season=label[SEASON] or None,
        episode=label[EPISODE] or None,
        artist=label[ARTIST] or None,
        album=label[ALBUM] or None,
        can_seek=progress["canseek"],
        duration=duration or None,
        position=now if duration else None,
        video=video,
        audio=audio,
    )


def _content_type(kind: str, is_episode: bool, is_film: bool) -> MediaType:
    if kind == "audio":
        return MediaType.MUSIC
    if kind == "picture":
        return MediaType.IMAGE
    if is_episode:
        return MediaType.TVSHOW
    return MediaType.MOVIE if is_film else MediaType.VIDEO


def _seconds(time: Mapping[str, int]) -> int:
    return time["hours"] * 3600 + time["minutes"] * 60 + time["seconds"]
