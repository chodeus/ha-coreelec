"""The add-ons in Kodi."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import re
from typing import Any, Final

from .kodi import kodi_errors

# What Kodi does with the updates that it finds in its repositories.
UPDATE_MODE: Final = "general.addonupdates"
ONLY_TELL: Final = 1
UPDATE_COUNT: Final = "System.AddonUpdateCount"

# A name can have a colour or style, as in "[COLOR red]Name[/COLOR]".
MARKUP: Final = re.compile(r"\[/?(?:B|I|LIGHT|COLOR)\b[^\]]*\]")


@dataclass(frozen=True, slots=True)
class AddOn:
    """An add-on that is installed in Kodi."""

    name: str
    version: str


@dataclass(frozen=True, slots=True)
class AddOns:
    """The add-ons in Kodi, and how many of them wait for an update."""

    installed: Mapping[str, AddOn]
    # None if Kodi installs updates itself: its count then stays too high for hours.
    waiting: int | None


async def async_get_add_ons(ask: Callable[..., Awaitable[Any]]) -> AddOns:
    """Ask Kodi which add-ons it has."""
    with kodi_errors():
        answer = await ask("Addons.GetAddons", properties=["name", "version"])
        mode = await ask("Settings.GetSettingValue", setting=UPDATE_MODE)
        labels = await ask("XBMC.GetInfoLabels", labels=[UPDATE_COUNT])
        count = labels[UPDATE_COUNT]
        return AddOns(
            {
                one["addonid"]: AddOn(
                    MARKUP.sub("", one["name"]).strip() or one["addonid"],
                    one["version"],
                )
                for one in answer["addons"]
            },
            int(count) if mode["value"] == ONLY_TELL and count.isdecimal() else None,
        )


def zip_of(add_on_id: str) -> re.Pattern[str]:
    """Return how the zip files of an add-on are named; group 1 is the version."""
    version = r"[-_]v?\.?(\d.*)"
    # Any other word after the ID would make it the ID of another add-on.
    if not add_on_id.startswith("repository."):
        version = rf"(?:{version}|[-_](?:latest|main|master))?"
    # A repository often lies next to an add-on, in a release with its version.
    return re.compile(re.escape(add_on_id) + version + r"\.zip")
