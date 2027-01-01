"""Tells when there is a newer release of the system or of an add-on on a box."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
import re
from typing import Final, override

from homeassistant.components.update import (
    UpdateEntity,
    UpdateEntityDescription,
    UpdateEntityFeature,
)
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntryState,
    ConfigSubentry,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .add_ons import zip_of
from .const import ADD_ON, CONF_ADD_ONS, CONF_PROJECT, DOMAIN
from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity
from .finder import FoundPage, PageFinder, found_pages
from .probe import Build
from .releases import Release, ReleaseCoordinator, find_update, releases_with

PARALLEL_UPDATES = 0

# In the unique ID of an add-on whose page was found, between the address and its ID.
FOUND: Final = "zip_"


@dataclass(frozen=True, kw_only=True)
class ReleaseDescription(UpdateEntityDescription):
    """Something on the box, and what its files on GitHub are named."""

    # Diagnostic like every update that Home Assistant cannot install itself.
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    title: str
    file: re.Pattern[str]
    built_at: datetime | None = None
    installed_fn: Callable[[CoreElecCoordinator], str | None]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Follow the releases of the system, and of the add-ons from a zip file."""
    _follow_system(hass, entry, async_add_entities)
    _remove_old_add_ons(hass, entry)
    _follow_add_ons(hass, entry, async_add_entities)
    finder = PageFinder(hass, entry)
    entry.async_on_unload(entry.runtime_data.async_add_listener(finder.async_look))
    # Kodi can have told its add-ons before this was listening.
    finder.async_look()


@callback
def _follow_system(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the entity as soon as GitHub has a release for this type of box."""
    box = entry.runtime_data
    build = box.data.build

    @callback
    def _start_again() -> None:
        if box.data.build != build:
            # Another system was installed: its releases can be on another page.
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(box.async_add_listener(_start_again))
    if build is None:
        return
    releases = _follow_project(hass, entry, build.project)
    waiting = [ReleaseUpdate(box, releases, _system(build))]

    @callback
    def _create() -> None:
        if waiting and waiting[0].releases:
            async_add_entities([waiting.pop()])

    entry.async_on_unload(releases.async_add_listener(_create))


@callback
def _follow_add_ons(
    hass: HomeAssistant,
    entry: CoreElecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the entities for each page that the user entered or that was found."""
    box = entry.runtime_data
    entered: set[str] = set()
    found: dict[str, FoundPage] = {}
    asked: dict[str, ReleaseCoordinator] = {}

    @callback
    def _follow(*_: object) -> None:
        pages = found_pages(entry)
        if any(pages.get(add_on_id) != page for add_on_id, page in found.items()):
            # Only a new start takes entities away. This also runs while it unloads.
            if entry.state is ConfigEntryState.LOADED:
                hass.config_entries.async_schedule_reload(entry.entry_id)
            return
        for subentry in entry.get_subentries_of_type(ADD_ON):
            if subentry.subentry_id in entered:
                continue
            entered.add(subentry.subentry_id)
            releases = _follow_project(hass, entry, subentry.data[CONF_PROJECT])
            async_add_entities(
                [AddOnUpdate(box, releases, add_on) for add_on in _add_ons(subentry)],
                config_subentry_id=subentry.subentry_id,
            )
        for add_on_id, page in pages.items():
            if add_on_id in found:
                continue
            found[add_on_id] = page
            if page.project not in asked:
                asked[page.project] = _follow_project(hass, entry, page.project)
            add_on = _add_on(f"{FOUND}{add_on_id}", add_on_id, page.name)
            async_add_entities([ReleaseUpdate(box, asked[page.project], add_on)])

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _follow)
    )
    _follow()


@callback
def _remove_old_add_ons(hass: HomeAssistant, entry: CoreElecConfigEntry) -> None:
    """Forget the entities of add-ons that are gone, or whose page the user entered."""
    start = f"{entry.unique_id}_{FOUND}"
    found = {f"{start}{add_on_id}" for add_on_id in found_pages(entry)}
    entities = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
        if entity.unique_id.startswith(start) and entity.unique_id not in found:
            entities.async_remove(entity.entity_id)


@callback
def _follow_project(
    hass: HomeAssistant, entry: CoreElecConfigEntry, project: str
) -> ReleaseCoordinator:
    """Ask for the releases of a project, now and twice a day."""
    releases = ReleaseCoordinator(hass, entry, project)
    entry.runtime_data.releases[project] = releases
    # Not awaited: the box works without GitHub.
    entry.async_create_background_task(hass, releases.async_refresh(), releases.name)
    return releases


def _system(build: Build) -> ReleaseDescription:
    """Describe the system on a box."""
    # CoreELEC lets a box change from 32-bit programs (.arm) to 64-bit (.aarch64).
    box_type = build.kind.partition(".")[0]
    file = re.escape(f"{build.system}-{box_type}.") + r"\w+-(.+)\.tar"
    return ReleaseDescription(
        key="system",
        translation_key="system",
        title=build.system,
        file=re.compile(file),
        built_at=build.at,
        installed_fn=lambda box: box.data.version,
    )


def _add_ons(page: ConfigSubentry) -> list[ReleaseDescription]:
    """Describe the add-ons that a page has files for."""
    return [
        # The ID of an add-on can have an underscore in it, but no slash.
        _add_on(f"{page.unique_id}/{add_on_id}", add_on_id, name)
        for add_on_id, name in page.data[CONF_ADD_ONS].items()
    ]


def _add_on(key: str, add_on_id: str, name: str) -> ReleaseDescription:
    """Describe an add-on."""
    return ReleaseDescription(
        key=key,
        translation_key="add_on",
        translation_placeholders={"name": name},
        title=name,
        file=zip_of(add_on_id),
        installed_fn=partial(_installed_add_on, add_on_id),
    )


def _installed_add_on(add_on_id: str, box: CoreElecCoordinator) -> str | None:
    add_ons = box.kodi.add_ons
    add_on = add_ons.installed.get(add_on_id) if add_ons else None
    return add_on.version if add_on else None


class ReleaseUpdate(CoreElecEntity, UpdateEntity):
    """What is installed on the box, and the newest release of it."""

    _attr_supported_features = UpdateEntityFeature.RELEASE_NOTES
    entity_description: ReleaseDescription

    def __init__(
        self,
        coordinator: CoreElecCoordinator,
        project: ReleaseCoordinator,
        description: ReleaseDescription,
    ) -> None:
        """Compare this box with the releases of this project."""
        super().__init__(coordinator, description)
        self._project = project
        self._attr_title = description.title

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the releases too."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._project.async_add_listener(self._handle_coordinator_update)
        )

    @property
    def releases(self) -> list[Release]:
        """Return the releases that have a file for this box."""
        return releases_with(self.entity_description.file, self._project.data or [])

    @property
    def _update(self) -> Release | None:
        if (installed := self.installed_version) is None:
            return None
        return find_update(self.releases, installed, self.entity_description.built_at)

    @override
    async def async_update(self) -> None:
        """Ask GitHub too when the user checks for updates."""
        await super().async_update()
        await self._project.async_request_refresh()

    @property
    @override
    def available(self) -> bool:
        """Tell if there is something to compare; a box that is off keeps its update."""
        return self.installed_version is not None and bool(self.releases)

    @property
    @override
    def installed_version(self) -> str | None:
        """Return the version on the box."""
        return self.entity_description.installed_fn(self.coordinator)

    @property
    @override
    def latest_version(self) -> str | None:
        """Return the version to install, or the one that the box has."""
        update = self._update
        return update.version if update else self.installed_version

    @property
    @override
    def release_url(self) -> str | None:
        """Return the page of the release."""
        update = self._update
        return update.url if update else None

    @override
    async def async_release_notes(self) -> str | None:
        """Return the text that the release came with."""
        update = self._update
        return update.notes if update else None

    @override
    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """Trust find_update: the versions have no fixed form to compare."""
        return True


class AddOnUpdate(ReleaseUpdate):
    """An update of an add-on, next to the other entities of its box."""

    def __init__(
        self,
        coordinator: CoreElecCoordinator,
        project: ReleaseCoordinator,
        description: ReleaseDescription,
    ) -> None:
        """Link to the box, and do not describe it."""
        super().__init__(coordinator, project, description)
        # Described in a subentry, the box would move there and lose its other entities.
        self._attr_device_info = None
        entry = coordinator.config_entry
        devices = dr.async_get(coordinator.hass)
        self.device_entry = devices.async_get_device_by_identifier(
            (DOMAIN, str(entry.unique_id)), entry.entry_id
        )
