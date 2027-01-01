"""The releases of a project on GitHub, and which of them a box still needs."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from http import HTTPStatus
import re
from typing import Final, override

from aiohttp import ClientError, ClientTimeout

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import LOGGER

GITHUB: Final = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+/[\w.-]+)", re.IGNORECASE
)
# 100 is the most that GitHub lists at once; old types of boxes are far back.
RELEASES: Final = "https://api.github.com/repos/{}/releases?per_page=100"
TIMEOUT: Final = ClientTimeout(total=30)
# GitHub answers 60 questions an hour from one address.
INTERVAL: Final = timedelta(hours=12)
RETRY: Final = timedelta(hours=1)

# Some builders have only this number in both the version and the name of the file.
BUILD_NUMBER: Final = re.compile(r"\d{8,}")


@dataclass(frozen=True, kw_only=True, slots=True)
class Release:
    """One release of a project, and the names of its files."""

    version: str
    files: tuple[str, ...]
    is_prerelease: bool
    published_at: datetime
    url: str
    notes: str


class ReleaseCoordinator(DataUpdateCoordinator[list[Release]]):
    """Keeps the newest releases of a project."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, project: str) -> None:
        """Follow this project."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{entry.title} releases",
            update_interval=INTERVAL,
        )
        self._project = project

    @override
    async def _async_update_data(self) -> list[Release]:
        """Ask GitHub for the releases."""
        try:
            return await async_get_releases(self.hass, self._project)
        except (ClientError, TimeoutError) as err:
            raise UpdateFailed(
                f"GitHub did not list {self._project}: {type(err).__name__}: {err}",
                retry_after=RETRY.total_seconds(),
            ) from err


def github_project(address: str) -> str | None:
    """Return "owner/name" if this is the address of a project on GitHub."""
    found = GITHUB.match(address)
    return found[1].removesuffix(".git") if found else None


def releases_with(file: re.Pattern[str], releases: list[Release]) -> list[Release]:
    """Return the releases that have such a file, with the version in its name."""
    found = []
    for release in releases:
        versions = [name[1] for name in map(file.fullmatch, release.files) if name]
        if versions:
            # No version in the name, or one file for each generation of Kodi.
            tag = release.version.removeprefix("v")
            version = versions[0] if len(versions) == 1 else None
            found.append(replace(release, version=version or tag))
    return found


def find_update(
    releases: list[Release], version: str, built_at: datetime | None
) -> Release | None:
    """Return the newest release that is newer than what the box has."""
    # An older line can still get releases, such as 21.4 after 22.0.
    in_line = [one for one in releases if _line(one.version) >= _line(version)]
    mine = _releases_of(version, in_line)
    # Only for who has one already, or where there is nothing else.
    takes_prereleases = all(one.is_prerelease for one in mine or in_line)
    dates = [one.published_at for one in mine]
    if built_at is not None:
        dates.append(built_at)
    # Of an equal number, only a date tells which one is newer.
    since = max(dates, default=None)
    newer = [
        one
        for one in in_line
        if one not in mine
        and (takes_prereleases or not one.is_prerelease)
        and (
            _line(one.version) > _line(version)
            or (since is not None and one.published_at >= since)
        )
    ]
    return max(newer, key=lambda one: one.published_at, default=None)


async def async_get_releases(hass: HomeAssistant, project: str) -> list[Release]:
    """Ask GitHub for the newest releases of a project."""
    address = RELEASES.format(project)
    session = async_get_clientsession(hass)
    async with session.get(address, timeout=TIMEOUT) as response:
        if response.status == HTTPStatus.NOT_FOUND:
            # The project is private or gone, which is nothing to warn about.
            return []
        response.raise_for_status()
        answer = await response.json()
    return [
        Release(
            version=release["tag_name"],
            files=tuple(file["name"] for file in release["assets"]),
            is_prerelease=release["prerelease"],
            published_at=datetime.fromisoformat(release["published_at"]),
            url=release["html_url"],
            notes=release["body"] or "",
        )
        for release in answer
    ]


def _releases_of(version: str, releases: list[Release]) -> list[Release]:
    """Return the releases that are this version."""
    same = [one for one in releases if _parts(one.version) == _parts(version)]
    number = BUILD_NUMBER.search(version)
    if same or number is None:
        return same
    return [one for one in releases if number[0] in one.version]


def _parts(version: str) -> list[str]:
    """Return a version without its signs: GitHub changes a ~ in the name of a file."""
    return re.findall(r"[^\W_]+", version)


def _line(version: str) -> tuple[int, ...]:
    """Return the number that a version starts with: (22, 0) of "22.0-Piers_rc2"."""
    start = re.match(r"[\d.]*", version)
    return tuple(map(int, re.findall(r"\d+", start[0] if start else "")))
