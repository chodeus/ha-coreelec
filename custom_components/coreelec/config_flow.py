"""Setup, reconfigure and log-in-again forms."""

import asyncio
from collections.abc import Mapping
from typing import Any, Final, override

from aiohttp import ClientError
import probatio

from homeassistant.config_entries import (
    SOURCE_USER,
    SOURCE_ZEROCONF,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlowWithReload,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_URL,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .add_ons import AddOns, zip_of
from .client import (
    CoreElecAuthError,
    CoreElecClient,
    CoreElecError,
    CoreElecHostKeyError,
    async_get_host_key,
)
from .const import (
    ADD_ON,
    CONF_ADD_ONS,
    CONF_HOST_KEY,
    CONF_PROJECT,
    CONF_REMOTE,
    CONF_SOUND_SYSTEM,
    DEFAULT_PASSWORD,
    DEFAULT_PORT,
    DEFAULT_USERNAME,
    DOMAIN,
    LOGGER,
)
from .coordinator import CoreElecConfigEntry
from .probe import COMMAND, NotCoreElecError, Reading, parse
from .releases import Release, async_get_releases, github_project, releases_with
from .sound_system import async_get_selector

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

PAGE_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(CONF_URL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.URL)
        ),
    }
)


async def _async_read(data: Mapping[str, Any]) -> Reading:
    """Log in with this data and read the box once."""
    client = CoreElecClient(data)
    try:
        return parse(await client.async_run(COMMAND))
    finally:
        await client.async_close()


async def _async_is_at(entry: ConfigEntry, host: str) -> bool:
    """Return whether this saved box is the one that answers at this address."""
    try:
        reading = await _async_read({**entry.data, CONF_HOST: host})
    except CoreElecError:
        return False
    return entry.unique_id in reading.macs


async def _async_resolve(host: str) -> set[str]:
    """Return the IP addresses of a host, or the host itself if they are unknown."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return {host}
    return {str(address[0]) for *_, address in found}


class CoreElecConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds a box, or changes how to reach or log in to one."""

    def __init__(self) -> None:
        """Start without knowing anything about the box."""
        self._known: Mapping[str, Any] = {CONF_HOST_KEY: None}

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Let the user add the pages of add-ons to a box."""
        return {ADD_ON: AddOnFlow}

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> CoreElecOptionsFlow:
        """Let the user change the settings of a box."""
        return CoreElecOptionsFlow()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a box."""
        return await self._async_step_login("user", LOGIN_SCHEMA, user_input)

    @override
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Offer a box that is new, or follow a saved one to its new address."""
        host = discovery_info.host
        port = discovery_info.port or DEFAULT_PORT
        try:
            host_key = await async_get_host_key(host, port)
        except CoreElecError:
            return self.async_abort(reason="cannot_connect")

        for entry in self._async_current_entries(include_ignore=False):
            # Boxes restored from the same backup also have the same host key.
            same_key = entry.data[CONF_HOST_KEY] == host_key
            if same_key and await _async_is_at(entry, host):
                await self.async_set_unique_id(entry.unique_id)
                saved = entry.data[CONF_HOST]
                # A box on both cable and Wi-Fi keeps the address that was saved.
                moved = host != saved and not await _async_is_at(entry, saved)
                self._abort_if_unique_id_configured({CONF_HOST: host} if moved else {})
        # A box that was reinstalled is still at its address, with a new host key.
        # Whatever the SSH port: an announced address belongs to one machine.
        if await self._async_saved_at(host):
            return self.async_abort(reason="already_configured")

        # The MAC address, which identifies saved boxes, is unknown before the login.
        await self.async_set_unique_id(host_key)
        self._abort_if_unique_id_configured()
        self._known = {
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_USERNAME: DEFAULT_USERNAME,
            CONF_HOST_KEY: host_key,
        }
        name = discovery_info.hostname.removesuffix(".local.")
        self.context["title_placeholders"] = {"name": f"{name} ({host})"}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add the box that was found."""
        schema = self.add_suggested_values_to_schema(
            PASSWORD_SCHEMA, {CONF_PASSWORD: DEFAULT_PASSWORD}
        )
        return await self._async_step_login("zeroconf_confirm", schema, user_input)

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
                # An offer can be older than the box that is saved at its address.
                if step_id in ("user", "zeroconf_confirm"):
                    await self._async_check_host_key(data)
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
            description_placeholders={
                "host": self._known.get(CONF_HOST, ""),
                **self.context.get("title_placeholders", {}),
            },
        )

    async def _async_saved_at(self, host: str) -> list[ConfigEntry]:
        """Return the boxes saved for this address; a name counts as its addresses."""
        addresses = await _async_resolve(host)
        return [
            entry
            for entry in self._async_current_entries(include_ignore=False)
            if addresses & await _async_resolve(entry.data[CONF_HOST])
        ]

    async def _async_check_host_key(self, data: Mapping[str, Any]) -> None:
        """Raise if host keys are saved for this address, but not this one."""
        saved = {
            entry.data[CONF_HOST_KEY]
            for entry in await self._async_saved_at(data[CONF_HOST])
            if entry.data[CONF_PORT] == data[CONF_PORT]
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

        # Discovery may still be offering this box as a new one.
        offered = {"unique_id": data[CONF_HOST_KEY]}
        for flow in self._async_in_progress(match_context=offered):
            self.hass.config_entries.flow.async_abort(flow["flow_id"])

        if entry is None:
            return self.async_create_entry(title=reading.model, data=data)
        if self.source in (SOURCE_USER, SOURCE_ZEROCONF):
            return self.async_update_reload_and_abort(
                entry, data_updates=data, reason="already_configured"
            )
        return self.async_update_reload_and_abort(entry, data=data)


class CoreElecOptionsFlow(OptionsFlowWithReload):
    """Takes the settings of a box: the page with the remote, the sound system."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the choices; a change reloads the entry of the box."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        choices = probatio.Schema(
            {
                probatio.Required(CONF_REMOTE, default=False): BooleanSelector(),
                probatio.Optional(CONF_SOUND_SYSTEM): async_get_selector(self.hass),
            }
        )
        schema = self.add_suggested_values_to_schema(choices, self.config_entry.options)
        return self.async_show_form(step_id="init", data_schema=schema)


class AddOnFlow(ConfigSubentryFlow):
    """Adds the GitHub page that an add-on on the box came from."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask for the page, and find the add-ons that it has zip files for."""
        entry: CoreElecConfigEntry = self._get_entry()
        if (add_ons := await _async_get_add_ons(entry)) is None:
            return self.async_abort(reason="add_ons_unknown")
        if user_input is None:
            return self._show_form({}, None)

        project = github_project(user_input[CONF_URL].strip())
        if project is None:
            return self._show_form(user_input, "not_github")
        try:
            releases = await async_get_releases(self.hass, project)
        except ClientError, TimeoutError:
            return self._show_form(user_input, "no_answer")
        names = _with_zip_file(add_ons, releases)
        if not names:
            return self._show_form(user_input, "no_zip_file")
        return self._save(entry, project, names)

    def _save(
        self, entry: CoreElecConfigEntry, project: str, names: dict[str, str]
    ) -> SubentryFlowResult:
        """Save a new page, or which add-ons a saved one is for now."""
        title = ", ".join(names.values())
        for page in entry.get_subentries_of_type(ADD_ON):
            if page.unique_id == project.lower():
                return self.async_update_reload_and_abort(
                    entry,
                    page,
                    title=title,
                    data_updates={CONF_ADD_ONS: names},
                    reason="already_configured",
                    reload_even_if_entry_is_unchanged=False,
                )
        return self.async_create_entry(
            title=title,
            data={CONF_PROJECT: project, CONF_ADD_ONS: names},
            unique_id=project.lower(),
        )

    def _show_form(
        self, user_input: dict[str, Any], error: str | None
    ) -> SubentryFlowResult:
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(PAGE_SCHEMA, user_input),
            errors={"base": error} if error else {},
        )


async def _async_get_add_ons(entry: CoreElecConfigEntry) -> AddOns | None:
    """Return the add-ons on a box, or None if they are not known now."""
    if entry.state is not ConfigEntryState.LOADED:
        return None
    kodi = entry.runtime_data.kodi
    # The user can have installed the add-on just now.
    await kodi.async_update_add_ons()
    return kodi.add_ons


def _with_zip_file(add_ons: AddOns, releases: list[Release]) -> dict[str, str]:
    """Return the names of the add-ons with a file and a version in these, by ID."""
    return {
        add_on_id: add_on.name
        for add_on_id, add_on in add_ons.installed.items()
        if releases_with(zip_of(add_on_id), releases)
    }
