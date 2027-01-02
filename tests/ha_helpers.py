"""Home Assistant's test helpers, from the package that fits its version."""

try:
    from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
    from pytest_homeassistant.components.diagnostics import (
        get_diagnostics_for_config_entry,
    )
    from pytest_homeassistant.typing import (
        ClientSessionGenerator,
        MockHAClientWebSocket,
        WebSocketGenerator,
    )
except ModuleNotFoundError:
    # Home Assistant before 2026.11
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
    )
    from pytest_homeassistant_custom_component.components.diagnostics import (
        get_diagnostics_for_config_entry,
    )
    from pytest_homeassistant_custom_component.typing import (
        ClientSessionGenerator,
        MockHAClientWebSocket,
        WebSocketGenerator,
    )

__all__ = [
    "ClientSessionGenerator",
    "MockConfigEntry",
    "MockHAClientWebSocket",
    "WebSocketGenerator",
    "async_fire_time_changed",
    "get_diagnostics_for_config_entry",
]
