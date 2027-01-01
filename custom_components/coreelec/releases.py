"""The releases of a project on GitHub, and which of them a box still needs."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from http import HTTPStatus
import re
from typing import Any, Final, override

from aiohttp import ClientError, ClientTimeout

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import LOGGER

GITHUB: Final = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+/[\w.-]+)", re.IGNORECASE
)
API: Final = "https://api.github.com"
# 100 is the most that GitHub lists at once; old types of boxes are far back.
RELEASES: Final = "/repos/{}/releases?per_page=100"
COPIES: Final = "/repos/{}/forks?sort=stargazers&per_page=100"
SEARCH: Final = "/search/repositories"
# Private or deleted, or blocked because its owner had no right to what is in it.
GONE: Final = (HTTPStatus.NOT_FOUND, HTTPStatus.UNAVAILABLE_FOR_LEGAL_REASONS)
TIMEOUT: Final = ClientTimeout(total=30)
# GitHub answers 60 questions an hour from one address.
INTERVAL: Final = timedelta(hours=12)
RETRY: Final = timedelta(hours=1)

# Some builders have only this number in both the version and the name of the file.
BUILD_NUMBER: Final = re.compile(r"\d{8,}(?:\.\d+)*")
# A tag that is a version, such as v1.2.0 or release-1.2.0.
VERSION_TAG: Final = re.compile(r"(?:v|release)?[\W_]*(\d.*)", re.IGNORECASE)
# How add-ons mark a version that is not finished, such as 1.2.0~beta3.
UNFINISHED: Final = re.compile(r"(?<![a-z])(alpha|beta|rc)[\W_]?(\d*)", re.IGNORECASE)


@dataclass(frozen=True, kw_only=True, slots=True)
class Release:
    """One release of a project, and the names of its files."""

    tag: str
    files: tuple[str, ...]
    is_prerelease: bool
    published_at: datetime
    url: str
    notes: str
    # Of its files for one box or add-on, see releases_with.
    versions: tuple[str, ...] = ()

    @property
    def version(self) -> str:
        """Return the version to show."""
        return self.versions[0]

    @property
    def stage(self) -> tuple[str, int]:
        """Return how finished it is: a file tells more than a tag such as 1.2.0-dev."""
        return _stage(self.versions[-1])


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
    """Return the releases that have such a file and a version, with that version."""
    return [
        replace(release, versions=versions)
        for release in releases
        if (versions := _versions(file, release))
    ]


def has_version(
    file: re.Pattern[str], releases: list[Release], version: str, *, exactly: bool
) -> bool:
    """Tell if one of such files is this version, by its name or by its release."""
    for release in releases:
        tag = VERSION_TAG.match(release.tag)
        for found in filter(None, map(file.fullmatch, release.files)):
            name = found[1] or (tag[1] if tag else "")
            if name and (
                _parts(name) == _parts(version)
                or (not exactly and _says_more(name, version))
            ):
                return True
    return False


def is_lower(version: str, than: str) -> bool:
    """Tell if a version has a lower number, or the same one but is less finished."""
    return _rank(version) < _rank(than)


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
    since = max(dates, default=None)

    def _is_newer(one: Release) -> bool:
        if _line(one.version) != _line(version):
            return True
        # Not for a system: who builds one can name it freely, so its date decides.
        if built_at is None and one.stage != _stage(version):
            return one.stage > _stage(version)
        return since is not None and one.published_at >= since

    newer = [
        one
        for one in in_line
        if one not in mine
        and (takes_prereleases or not one.is_prerelease)
        and _is_newer(one)
    ]
    if built_at is not None:
        return max(newer, key=lambda one: one.published_at, default=None)
    return newest_of(newer)


def newest_of(releases: list[Release]) -> Release | None:
    """Return the release with the highest version, or the last one of equal ones."""
    return max(
        releases,
        key=lambda one: (_line(one.version), one.stage, one.published_at),
        default=None,
    )


async def async_get_releases(hass: HomeAssistant, project: str) -> list[Release]:
    """Ask GitHub for the newest releases of a project."""
    return [
        Release(
            tag=release["tag_name"],
            files=tuple(file["name"] for file in release["assets"]),
            is_prerelease=release["prerelease"],
            published_at=datetime.fromisoformat(release["published_at"]),
            url=release["html_url"],
            notes=release["body"] or "",
        )
        for release in await _async_ask(hass, RELEASES.format(project)) or []
    ]


async def async_get_copies(hass: HomeAssistant, project: str) -> list[str]:
    """Ask GitHub for the copies of a project that someone changed, best known first."""
    return [
        copy["full_name"]
        for copy in await _async_ask(hass, COPIES.format(project)) or []
        if (copy["pushed_at"] or "") > copy["created_at"]
    ]


async def async_get_namesakes(hass: HomeAssistant, name: str) -> list[str]:
    """Ask GitHub for the projects that have exactly this name; copies do not count."""
    answer = await _async_ask(hass, SEARCH, q=f"{name} in:name") or {"items": []}
    return [
        project["full_name"]
        for project in answer["items"]
        if project["name"].lower() == name.lower()
    ]


async def _async_ask(hass: HomeAssistant, path: str, **params: str) -> Any:
    """Return the answer of GitHub, or None for a project that is gone."""
    session = async_get_clientsession(hass)
    async with session.get(API + path, params=params, timeout=TIMEOUT) as response:
        if response.status in GONE:
            return None
        response.raise_for_status()
        return await response.json()


def _versions(file: re.Pattern[str], release: Release) -> tuple[str, ...]:
    """Return what a release calls the newest of such files, the one to show first."""
    names = [name[1] for name in map(file.fullmatch, release.files) if name]
    # Some projects keep all their files in one release, also the old ones.
    newest = max((_rank(name) for name in names if name), default=None)
    versions = tuple(name for name in names if name and _rank(name) == newest)
    tag = VERSION_TAG.match(release.tag)
    if names and tag and not versions:
        return (tag[1],)
    if tag and len(set(versions)) > 1 and _line(tag[1]) == _line(versions[0]):
        # One file for each generation of Kodi: no name is right for everyone.
        return (tag[1], *versions)
    return versions


def _releases_of(version: str, releases: list[Release]) -> list[Release]:
    """Return the releases that are this version."""
    parts = _parts(version)
    same = [one for one in releases if parts in map(_parts, one.versions)]
    number = BUILD_NUMBER.search(version)
    if same or number is None:
        return same
    return [
        one
        for one in releases
        if any(number[0] in BUILD_NUMBER.findall(name) for name in one.versions)
    ]


def _parts(version: str) -> list[str]:
    """Return a version without its signs: GitHub changes a ~ in the name of a file."""
    return re.findall(r"\d+|[^\W\d_]+", version.lower())


def _says_more(name: str, version: str) -> bool:
    """Tell if a name is this version and more, such as 1.2.0+matrix.1 for 1.2.0."""
    added, own = (_parts(one.lstrip("0123456789.")) for one in (name, version))
    return _rank(name) == _rank(version) and added[: len(own)] == own


def _line(version: str) -> tuple[int, ...]:
    """Return the number that a version starts with: (21, 3) of "21.3.0-Omega_rc2"."""
    start = re.split(r"(?:\.0*)*(?:[^\d.]|$)", version, maxsplit=1)[0]
    return tuple(map(int, re.findall(r"\d+", start)))


def _stage(version: str) -> tuple[str, int]:
    """Return how finished a version is, so that an rc is more than a beta."""
    # The order of the alphabet is the right one: alpha, beta, rc, release.
    found = UNFINISHED.search(version)
    return (found[1].lower(), int(found[2] or 0)) if found else ("release", 0)


def _rank(version: str) -> tuple[tuple[int, ...], tuple[str, int]]:
    """Return the place of a version in the order: its number, then its stage."""
    return (_line(version), _stage(version))
