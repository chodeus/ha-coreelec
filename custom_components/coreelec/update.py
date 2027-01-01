"""Tells when there is a newer release of the system on a CoreELEC box."""

import re
from typing import override

from homeassistant.components.update import (
    UpdateEntity,
    UpdateEntityDescription,
    UpdateEntityFeature,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CoreElecConfigEntry, CoreElecCoordinator
from .entity import CoreElecEntity
from .probe import Build
from .releases import Release, ReleaseCoordinator, find_update, releases_with

PARALLEL_UPDATES = 0

# Diagnostic like every update that Home Assistant cannot install itself.
SYSTEM = UpdateEntityDescription(
    key="system",
    translation_key="system",
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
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
    releases = ReleaseCoordinator(hass, entry, build.project)
    waiting = [SystemUpdate(box, releases, build)]

    @callback
    def _create() -> None:
        if waiting and waiting[0].releases:
            async_add_entities([waiting.pop()])

    entry.async_on_unload(releases.async_add_listener(_create))
    # Not awaited: the box works without GitHub.
    entry.async_create_background_task(hass, releases.async_refresh(), releases.name)


class SystemUpdate(CoreElecEntity, UpdateEntity):
    """The system on the box, and the newest release of it."""

    _attr_supported_features = UpdateEntityFeature.RELEASE_NOTES

    def __init__(
        self,
        coordinator: CoreElecCoordinator,
        releases: ReleaseCoordinator,
        build: Build,
    ) -> None:
        """Compare this box with these releases."""
        super().__init__(coordinator, SYSTEM)
        self._project = releases
        # CoreELEC lets a box change from 32-bit programs (.arm) to 64-bit (.aarch64).
        box_type = build.kind.partition(".")[0]
        self._file = re.compile(
            re.escape(f"{build.system}-{box_type}.") + r"\w+-(.+)\.tar"
        )
        self._built_at = build.at
        self._attr_title = build.system

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the releases too."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._project.async_add_listener(self._handle_coordinator_update)
        )

    @property
    def releases(self) -> list[Release]:
        """Return the releases that have a file for this type of box."""
        return releases_with(self._file, self._project.data or [])

    @property
    def _update(self) -> Release | None:
        return find_update(self.releases, self.installed_version, self._built_at)

    @override
    async def async_update(self) -> None:
        """Ask GitHub too when the user checks for updates."""
        await super().async_update()
        await self._project.async_request_refresh()

    @property
    @override
    def available(self) -> bool:
        """Stay while the box is off, because it still needs the update."""
        return bool(self.releases)

    @property
    @override
    def installed_version(self) -> str:
        """Return the version on the box."""
        return self.coordinator.data.version

    @property
    @override
    def latest_version(self) -> str:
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
        """Trust the dates: the versions have no fixed form to compare."""
        return True
