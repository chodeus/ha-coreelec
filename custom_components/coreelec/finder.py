"""Finds the GitHub pages that the add-ons from a zip file came from."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, TypedDict

from aiohttp import ClientError

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .add_ons import AddOn, zip_of
from .client import CoreElecError
from .const import ADD_ON, CONF_ADD_ONS, CONF_PAGES, LOGGER
from .coordinator import CoreElecConfigEntry
from .releases import (
    INTERVAL,
    RETRY,
    async_get_copies,
    async_get_namesakes,
    async_get_releases,
    github_project,
    has_version,
    is_lower,
)

# Runs as root on the box: it stays one constant that only reads. Kodi keeps no origin
# for an add-on from a zip file. Its database comes last, so that an error there counts.
COMMAND: Final = """\
grep -HosE "<(source|website)>[^<]*" /storage/.kodi/addons/*/addon.xml
sqlite3 -readonly -cmd ".timeout 5000" \\
"$(ls /storage/.kodi/userdata/Database/Addons*.db | tail -n 1)" \\
"SELECT addonID FROM installed WHERE origin = ''"
"""

# GitHub answers 60 questions an hour. After this many, the other add-ons have to wait.
SHARE: Final = 20
# This many projects with the same name are asked, and this many copies.
MOST: Final = 10


class Page(TypedDict):
    """What is known about an add-on, as the config entry keeps it."""

    name: str
    version: str
    project: str | None
    # When no page had this version, 0 as long as the search is not finished, and None
    # if the project has it.
    in_vain_at: float | None


@dataclass(frozen=True, slots=True)
class FoundPage:
    """The name of an add-on, and the project to follow for it."""

    name: str
    project: str


def entered_by_hand(entry: CoreElecConfigEntry) -> set[str]:
    """Return the add-ons whose page the user entered."""
    pages = entry.get_subentries_of_type(ADD_ON)
    return {add_on_id for page in pages for add_on_id in page.data[CONF_ADD_ONS]}


def found_pages(entry: CoreElecConfigEntry) -> dict[str, FoundPage]:
    """Return the pages that were found, without add-ons whose page the user entered."""
    entered = entered_by_hand(entry)
    return {
        add_on_id: FoundPage(page["name"], page["project"])
        for add_on_id, page in entry.data.get(CONF_PAGES, {}).items()
        if page["project"] and add_on_id not in entered
    }


class PageFinder:
    """Looks for pages when add-ons change and twice a day, or hourly if it failed."""

    def __init__(self, hass: HomeAssistant, entry: CoreElecConfigEntry) -> None:
        """Belong to the box of this entry."""
        self._hass = hass
        self._entry = entry
        self._box = entry.runtime_data
        self._is_looking = False
        self._next_look = dt_util.utcnow()
        # The add-ons at the last look; None if that one left something for the next.
        self._seen: Mapping[str, AddOn] | None = None
        # When each add-on was looked for last.
        self._turns: dict[str, float] = {}

    @callback
    def async_look(self) -> None:
        """Look for pages, if there can be something new."""
        add_ons = self._box.kodi.add_ons
        if self._is_looking or add_ons is None or not self._box.last_update_success:
            return
        entered = entered_by_hand(self._entry)
        installed = {
            add_on_id: add_on
            for add_on_id, add_on in add_ons.installed.items()
            if add_on_id not in entered
        }
        now = dt_util.utcnow()
        if now < self._next_look and self._seen in (None, installed):
            return
        self._is_looking = True
        self._seen, self._next_look = None, now + RETRY
        self._entry.async_create_background_task(
            self._hass, self._async_look(installed), f"{self._box.name} - pages"
        )

    async def _async_look(self, installed: Mapping[str, AddOn]) -> None:
        try:
            await self._async_find(installed)
            self._seen, self._next_look = installed, dt_util.utcnow() + INTERVAL
        except _LaterError as err:
            LOGGER.debug("Pages for %s are looked for later: %s", self._box.name, err)
        finally:
            self._is_looking = False

    async def _async_find(self, installed: Mapping[str, AddOn]) -> None:
        """Find the page of each add-on that has none yet for its version."""
        try:
            named = _parse(await self._box.client.async_run(COMMAND))
        except CoreElecError as err:
            raise _LaterError(err) from err
        entered = entered_by_hand(self._entry)
        known: Mapping[str, Page] = self._entry.data.get(CONF_PAGES, {})
        # Not only what is installed: Kodi does not list an add-on while it updates it.
        pages = {
            add_on_id: page
            for add_on_id, page in known.items()
            if add_on_id in named and add_on_id not in entered
        }
        for add_on_id in named:
            if add_on_id not in pages and (add_on := installed.get(add_on_id)):
                pages[add_on_id] = Page(
                    name=add_on.name,
                    version=add_on.version,
                    project=None,
                    in_vain_at=0,
                )
        self._async_save(pages)
        due = [
            add_on_id
            for add_on_id, page in pages.items()
            if (add_on := installed.get(add_on_id))
            and self._is_due(page, add_on.version)
        ]
        search = _Search(self._hass)
        # Who had a turn goes to the end, so that it cannot hold up the others.
        for add_on_id in sorted(due, key=lambda one: self._turns.get(one, 0)):
            if search.is_long_enough:
                raise _LaterError("GitHub was asked enough for this hour")
            self._turns[add_on_id] = dt_util.utcnow().timestamp()
            page, add_on = pages[add_on_id], installed[add_on_id]
            old = page["project"]
            try:
                found = await search.async_find(
                    add_on_id, add_on.version, named[add_on_id], old
                )
            except (ClientError, TimeoutError) as err:
                raise _LaterError(f"{add_on_id}: {err!r}") from err
            new = found[0] if len(found) == 1 else None
            if found or is_lower(add_on.version, page["version"]):
                # Another variant, or so old that no page has it any more.
                old = None
            pages[add_on_id] = Page(
                name=add_on.name,
                version=add_on.version,
                # No page has a test build, but the old one will have what comes next.
                project=new or old,
                in_vain_at=None if new else dt_util.utcnow().timestamp(),
            )
            self._async_save(pages)

    def _is_due(self, page: Page, version: str) -> bool:
        """Tell if an add-on must be looked for."""
        if page["version"] != version:
            return True
        if (at := page["in_vain_at"]) is None:
            # A project that was found can be gone since.
            followed = self._box.releases.get(page["project"] or "")
            return followed is not None and followed.data == []
        return dt_util.utcnow().timestamp() - at >= INTERVAL.total_seconds()

    @callback
    def _async_save(self, pages: Mapping[str, Page]) -> None:
        if pages != self._entry.data.get(CONF_PAGES, {}):
            self._hass.config_entries.async_update_entry(
                self._entry, data={**self._entry.data, CONF_PAGES: dict(pages)}
            )


class _LaterError(Exception):
    """Something has to wait for the next look."""


class _Search:
    """One look at GitHub, which never gets the same question twice."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._answers: dict[tuple[object, str], list[Any]] = {}

    @property
    def is_long_enough(self) -> bool:
        """Tell if the other add-ons have to wait for the next look."""
        return len(self._answers) >= SHARE

    async def async_find(
        self, add_on_id: str, version: str, named: list[str], old: str | None
    ) -> list[str]:
        """Return the projects that this version of an add-on can come from."""
        file = zip_of(add_on_id)

        async def _async_has(project: str, *, exactly: bool) -> bool:
            releases = await self._async_ask(async_get_releases, project)
            return has_version(file, releases, version, exactly=exactly)

        known = list(dict.fromkeys([old, *named] if old else named))
        for projects, exactly in ((known, True), (named, False)):
            for project in projects:
                if await _async_has(project, exactly=exactly):
                    return [project]
        # Anyone can publish one of these, so the version must be the same. If more than
        # one of those asked has it, none of them is certain.
        namesakes = await self._async_ask(async_get_namesakes, add_on_id)
        copies = [
            copy
            for project in known
            for copy in await self._async_ask(async_get_copies, project)
        ]
        return [
            one
            for one in dict.fromkeys(namesakes[:MOST] + copies[:MOST])
            if await _async_has(one, exactly=True)
        ]

    async def _async_ask[T](
        self, question: Callable[[HomeAssistant, str], Awaitable[list[T]]], about: str
    ) -> list[T]:
        key = (question, about)
        if key not in self._answers:
            self._answers[key] = await question(self._hass, about)
        return self._answers[key]


def _parse(output: str) -> dict[str, list[str]]:
    """Return the add-ons from a zip file, and the projects that each one names."""
    from_zip = []
    named: dict[str, list[str]] = {}
    for line in output.splitlines():
        if not line.startswith("/"):
            from_zip.append(line)
            continue
        path, _, text = line.partition(":")
        if project := github_project(text.partition(">")[2].strip()):
            named.setdefault(path.split("/")[-2], []).append(project)
    return {add_on_id: named.get(add_on_id, []) for add_on_id in from_zip}
