"""A page in the sidebar with the keys of the remote."""

from typing import Any, Final, override

from homeassistant.components import frontend
from homeassistant.components.lovelace.const import (
    DOMAIN as LOVELACE,
    LOVELACE_DATA,
    MODE_YAML,
)
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.const import STATE_OFF, STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import cached_json_fragment, json_fragment

from .const import DOMAIN
from .coordinator import CoreElecConfigEntry
from .keys import KEYS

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
        keys = [self._entity(Platform.BUTTON, name) for name in KEYS]
        # The card finds the keys with any entity of the box.
        known = next(filter(None, [player, *keys]), None)
        # A Kodi that hangs makes the player unavailable, and needs a restart the most.
        states = [STATE_OFF, STATE_UNAVAILABLE]
        no_kodi = {"condition": "state", "entity": player, "state": states}
        restart_if = {"visibility": [no_kodi]} if player else {}
        cards = [
            *_card("custom:coreelec-remote", known),
            *self._rows(Platform.BUTTON, "restart_kodi", **restart_if),
            *self._rows(Platform.TEXT, "keyboard"),
            *_card("media-control", player),
            *self._rows(Platform.SENSOR, "video_format", "audio_format"),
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
        """Return the ID of an entity, or none if the user disabled it."""
        entities = er.async_get(self.hass)
        entity_id = entities.async_get_entity_id(platform, DOMAIN, f"{self._mac}_{key}")
        if entity_id is None or entities.entities[entity_id].disabled:
            return None
        return entity_id

    def _rows(
        self, platform: Platform, *keys: str, **options: Any
    ) -> list[dict[str, Any]]:
        """Return a card with these entities, or none if the user disabled them all."""
        rows = [
            # Without the name of the box, which is the title of the page.
            {"entity": entity_id, "name": {"type": "entity"}}
            for key in keys
            if (entity_id := self._entity(platform, key))
        ]
        return [{"type": "entities", "entities": rows, **options}] if rows else []


def _card(kind: str, entity_id: str | None) -> list[dict[str, Any]]:
    """Return a card for one entity, or none without it."""
    return [{"type": kind, "entity": entity_id}] if entity_id else []
