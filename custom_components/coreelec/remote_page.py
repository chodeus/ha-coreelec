"""A page in the sidebar with the keys of the remote."""

from typing import Any, Final, override

from homeassistant.components import frontend
from homeassistant.components.lovelace.const import (
    DOMAIN as LOVELACE,
    LOVELACE_DATA,
    MODE_YAML,
)
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import cached_json_fragment, json_fragment

from .const import DOMAIN
from .coordinator import CoreElecConfigEntry

ICON: Final = "mdi:remote"


@callback
def async_add_remote_page(hass: HomeAssistant, entry: CoreElecConfigEntry) -> None:
    """Show the page as long as this box is loaded."""
    if LOVELACE_DATA not in hass.data:
        return
    path = f"{DOMAIN}-{entry.entry_id.lower()}"
    dashboards = hass.data[LOVELACE_DATA].dashboards
    dashboards[path] = RemotePage(hass, path, entry)
    frontend.async_register_built_in_panel(
        hass,
        LOVELACE,
        sidebar_title=entry.title,
        sidebar_icon=ICON,
        frontend_url_path=path,
        config={"mode": MODE_YAML},
    )

    @callback
    def _remove() -> None:
        frontend.async_remove_panel(hass, path)
        del dashboards[path]

    entry.async_on_unload(_remove)


class RemotePage(LovelaceConfig):
    """A dashboard that is made from the entities of a box, not by the user."""

    def __init__(
        self, hass: HomeAssistant, path: str, entry: CoreElecConfigEntry
    ) -> None:
        """Describe the page for the list of dashboards."""
        super().__init__(
            hass,
            path,
            {
                "id": path,
                "title": entry.title,
                "icon": ICON,
                "mode": MODE_YAML,
                "require_admin": False,
                "show_in_sidebar": True,
            },
        )
        self._mac = entry.unique_id

    @property
    @override
    def mode(self) -> str:
        """Tell that the page cannot be edited."""
        return MODE_YAML

    @override
    async def async_get_info(self) -> dict[str, Any]:
        """Return what the system information adds up."""
        return {"mode": self.mode, "views": 1}

    @override
    async def async_load(self, force: bool) -> dict[str, Any]:
        """Return the page with the names that the entities have now."""
        player = self._entity(Platform.MEDIA_PLAYER, "player")
        keys = [
            self._key("back"),
            self._key("up"),
            self._key("home"),
            self._key("left"),
            self._key("select"),
            self._key("right"),
            _volume("volume_down", "mdi:volume-minus", player),
            self._key("down"),
            _volume("volume_up", "mdi:volume-plus", player),
        ]
        cards = [
            {"type": "grid", "columns": 3, "square": False, "cards": keys},
            {"type": "entities", "entities": [self._entity(Platform.TEXT, "keyboard")]},
            {"type": "media-control", "entity": player},
        ]
        view = {
            "type": "sections",
            "max_columns": 1,
            "path": "remote",
            "sections": [{"type": "grid", "cards": cards}],
        }
        return {"views": [view]}

    @override
    async def async_json(self, force: bool) -> json_fragment:
        """Return the page as the browser gets it."""
        return cached_json_fragment(await self.async_load(force))

    def _entity(self, platform: Platform, key: str) -> str | None:
        entities = er.async_get(self.hass)
        return entities.async_get_entity_id(platform, DOMAIN, f"{self._mac}_{key}")

    def _key(self, name: str) -> dict[str, Any]:
        return {
            "type": "button",
            "entity": self._entity(Platform.BUTTON, name),
            "show_name": False,
            "tap_action": {"action": "toggle"},
        }


def _volume(action: str, icon: str, player: str | None) -> dict[str, Any]:
    """Return a button for the volume of the player, which has no entity of its own."""
    return {
        "type": "button",
        "icon": icon,
        "show_name": False,
        "tap_action": {
            "action": "perform-action",
            "perform_action": f"{Platform.MEDIA_PLAYER}.{action}",
            "target": {"entity_id": player},
        },
    }
