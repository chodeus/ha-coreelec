"""The file that a user can add to a bug report."""

from typing import Any

from homeassistant.core import HomeAssistant

from .add_ons import zip_of
from .const import ADD_ON, CONF_ADD_ONS, CONF_PAGES, CONF_PROJECT
from .coordinator import CoreElecConfigEntry
from .finder import entered_by_hand
from .releases import newest_of, releases_with
from .sensor import SENSORS


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CoreElecConfigEntry
) -> dict[str, Any]:
    """Return facts to find a bug with; the README promises what is left out."""
    box = entry.runtime_data
    build, playback, add_ons = box.data.build, box.kodi.playback, box.kodi.add_ons
    return {
        "box": {
            "model": box.data.model,
            "project": build.project if build else None,
            **{sensor.key: sensor.value_fn(box.data) for sensor in SENSORS},
            "add_on_updates": add_ons.waiting if add_ons else None,
        },
        "kodi": {
            "is_connected": box.kodi.is_connected,
            "state": playback.state if playback else None,
            "video_format": playback.video if playback else None,
            "audio_format": playback.audio if playback else None,
        },
        "add_ons_from_zip_files": _add_ons_from_zip_files(entry),
    }


def _add_ons_from_zip_files(entry: CoreElecConfigEntry) -> list[dict[str, Any]]:
    """Return what the update notices know about these add-ons."""
    pages = [
        (add_on_id, name, page.data[CONF_PROJECT])
        for page in entry.get_subentries_of_type(ADD_ON)
        for add_on_id, name in page.data[CONF_ADD_ONS].items()
    ]
    entered = entered_by_hand(entry)
    pages += [
        (add_on_id, page["name"], page["project"])
        for add_on_id, page in entry.data.get(CONF_PAGES, {}).items()
        if add_on_id not in entered
    ]
    return [
        {
            "id": add_on_id,
            "name": name,
            "version": entry.runtime_data.kodi.installed_version(add_on_id),
            "project": project,
            "newest_release": _newest_release(entry, add_on_id, project),
        }
        for add_on_id, name, project in pages
    ]


def _newest_release(
    entry: CoreElecConfigEntry, add_on_id: str, project: str | None
) -> str | None:
    """Return the newest version of an add-on that this project has a file of."""
    asked = entry.runtime_data.releases
    releases = asked[project].data if project in asked else None
    newest = newest_of(releases_with(zip_of(add_on_id), releases or []))
    return newest.version if newest else None
