"""Setup, reconfigure and log-in-again forms."""

from collections.abc import Mapping
from typing import Any, Final, override

import probatio

from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import (
    CoreElecAuthError,
    CoreElecClient,
    CoreElecError,
    CoreElecHostKeyError,
    async_get_host_key,
)
from .const import (
    CONF_HOST_KEY,
    DEFAULT_PORT,
    DEFAULT_USERNAME,
    DOMAIN,
    LOGGER,
)
from .probe import COMMAND, NotCoreElecError, Reading, parse

PASSWORD_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(probatio.Secret(CONF_PASSWORD)): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)
LOGIN_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): probatio.Port(),
        probatio.Required(CONF_USERNAME, default=DEFAULT_USERNAME): str,
        **PASSWORD_SCHEMA.schema,
    }
)


async def _async_read(data: Mapping[str, Any]) -> Reading:
    """Log in with this data and read the box once."""
    client = CoreElecClient(data)
    try:
        return parse(await client.async_run(COMMAND))
    finally:
        await client.async_close()


class CoreElecConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds a box, or changes how to reach or log in to one."""

    def __init__(self) -> None:
        """Start without knowing anything about the box."""
        self._known: Mapping[str, Any] = {CONF_HOST_KEY: None}

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a box."""
        return await self._async_step_login("user", LOGIN_SCHEMA, user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or login of a box."""
        self._known = self._get_reconfigure_entry().data
        shown = {key: self._known[key] for key in (CONF_HOST, CONF_PORT, CONF_USERNAME)}
        schema = self.add_suggested_values_to_schema(LOGIN_SCHEMA, shown)
        return await self._async_step_login("reconfigure", schema, user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Ask for a login that works; no host key means that it changed."""
        self._known = entry_data
        if entry_data[CONF_HOST_KEY] is None:
            return await self.async_step_new_identity()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password the box accepts now."""
        return await self._async_step_login(
            "reauth_confirm", PASSWORD_SCHEMA, user_input
        )

    async def async_step_new_identity(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Warn that the SSH host key changed before asking for the password."""
        self._known = {**self._known, CONF_HOST_KEY: None}
        return await self._async_step_login("new_identity", PASSWORD_SCHEMA, user_input)

    async def _async_step_login(
        self,
        step_id: str,
        schema: probatio.Schema,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Show a form until the box accepts the login, then save it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**self._known, **user_input}
            try:
                if data[CONF_HOST_KEY] is None:
                    data[CONF_HOST_KEY] = await async_get_host_key(
                        data[CONF_HOST], data[CONF_PORT]
                    )
                if step_id == "user":
                    self._check_host_key(data)
                reading = await _async_read(data)
            except CoreElecHostKeyError:
                self._known = data
                return await self.async_step_new_identity()
            except CoreElecAuthError:
                errors["base"] = "invalid_auth"
            except NotCoreElecError:
                errors["base"] = "not_coreelec"
            except CoreElecError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error while reading the box")
                errors["base"] = "unknown"
            else:
                return await self._async_save(data, reading)

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders={"host": self._known.get(CONF_HOST, "")},
        )

    def _check_host_key(self, data: Mapping[str, Any]) -> None:
        """Raise if a device we do not know answers at the address of a saved box."""
        saved = {
            entry.data[CONF_HOST_KEY]
            for entry in self._async_current_entries(include_ignore=False)
            if entry.data[CONF_HOST] == data[CONF_HOST]
            and entry.data[CONF_PORT] == data[CONF_PORT]
        }
        if saved and data[CONF_HOST_KEY] not in saved:
            raise CoreElecHostKeyError

    async def _async_save(
        self, data: dict[str, Any], reading: Reading
    ) -> ConfigFlowResult:
        """Save a login that works, for a new box or for the saved one it belongs to."""
        # Network adapters come and go: any address of a saved box identifies it.
        saved = {entry.unique_id for entry in self._async_current_entries()}
        mac = next((mac for mac in reading.macs if mac in saved), reading.macs[0])
        entry = await self.async_set_unique_id(mac)
        self._abort_if_unique_id_mismatch(reason="different_box")

        if entry is None:
            return self.async_create_entry(title=reading.model, data=data)
        if self.source == SOURCE_USER:
            return self.async_update_reload_and_abort(
                entry, data=data, reason="already_configured"
            )
        return self.async_update_reload_and_abort(entry, data=data)
