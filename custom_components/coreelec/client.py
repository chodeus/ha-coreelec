"""SSH connection to a CoreELEC box."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any, Final

import asyncssh
from asyncssh.constants import OPEN_CONNECT_FAILED

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME

from .const import CONF_HOST_KEY

TIMEOUT: Final = 20

# Kodi accepts JSON-RPC here, by default only from programs on the box itself.
KODI_PORT: Final = 9090

# A box has several host keys. This fixed order always gets the same one, which
# is how a saved box is recognized; asyncssh's own order changes with its version.
HOST_KEY_TYPES: Final = (
    "ssh-ed25519",
    "ecdsa-sha2-nistp256",
    "rsa-sha2-512",
    "rsa-sha2-256",
)


class CoreElecError(Exception):
    """The box could not be reached, or did not do what was asked."""


class CoreElecAuthError(CoreElecError):
    """The box refused the user name or password."""


class CoreElecHostKeyError(CoreElecError):
    """The SSH host key is not the one saved for this box."""


class CoreElecInterruptedError(CoreElecError):
    """The command had started, but gave no result."""


class KodiOffError(CoreElecError):
    """The box works, but nothing on it answers at Kodi's port."""


@asynccontextmanager
async def ssh_errors() -> AsyncIterator[None]:
    """Give SSH work a time limit and raise its failures as our own errors."""
    try:
        async with asyncio.timeout(TIMEOUT):
            yield
    except asyncssh.PermissionDenied as err:
        raise CoreElecAuthError(str(err)) from err
    except asyncssh.HostKeyNotVerifiable as err:
        raise CoreElecHostKeyError(str(err)) from err
    except (OSError, UnicodeError, asyncssh.Error) as err:
        raise CoreElecError(str(err) or f"No answer within {TIMEOUT} seconds") from err


async def async_get_host_key(host: str, port: int) -> str:
    """Return the host key of the SSH server at this address."""
    async with ssh_errors():
        key = await asyncssh.get_server_host_key(
            host, port, server_host_key_algs=HOST_KEY_TYPES, config=None
        )
    if TYPE_CHECKING:
        assert key is not None
    return key.export_public_key().decode().strip()


class CoreElecClient:
    """One SSH connection to the box, opened when needed and then kept open."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        """Take the address, login and host key from config entry data."""
        self._data = data
        self._connection: asyncssh.SSHClientConnection | None = None
        self._lock = asyncio.Lock()

    async def async_run(self, command: str) -> str:
        """Run a command on the box and return what it printed."""
        async with self._lock:
            try:
                async with ssh_errors():
                    result = await self._async_run(command)
            except CoreElecError:
                await self._async_drop()
                raise
        if result.exit_status != 0:
            raise CoreElecError(f"The command ended with status {result.exit_status}")
        return str(result.stdout)

    async def async_read_file(self, path: str) -> bytes:
        """Return the content of a file, through the connection that is open now."""
        async with (
            ssh_errors(),
            self._open_connection().start_sftp_client() as sftp,
            sftp.open(path, "rb") as file,
        ):
            content = await file.read()
        if TYPE_CHECKING:
            assert isinstance(content, bytes)
        return content

    async def async_connect_kodi(self, session: asyncssh.SSHTCPSession[str]) -> None:
        """Connect this session to Kodi, through the connection that is open now."""
        connection = self._open_connection()
        async with ssh_errors():
            try:
                await connection.create_connection(
                    lambda: session,
                    "localhost",
                    KODI_PORT,
                    encoding="utf-8",
                    errors="replace",
                )
            except asyncssh.ChannelOpenError as err:
                # A lost SSH connection has the same code, and closes a moment later.
                await asyncio.sleep(0)
                if err.code == OPEN_CONNECT_FAILED and not connection.is_closed():
                    raise KodiOffError("Kodi does not answer") from err
                raise

    async def async_close(self) -> None:
        """Close the connection, after any command that is still running."""
        async with self._lock:
            await self._async_drop()

    def _open_connection(self) -> asyncssh.SSHClientConnection:
        if self._connection is None or self._connection.is_closed():
            raise CoreElecError("There is no connection to the box")
        return self._connection

    async def _async_run(self, command: str) -> asyncssh.SSHCompletedProcess:
        if self._connection is None or self._connection.is_closed():
            self._connection = await self._async_connect()
        result = await self._connection.run(command, errors="replace")
        # A lost connection gives partial output and no status, a killed command
        # gives a signal. Neither raises an error by itself.
        if result.exit_status is None or result.exit_signal:
            raise CoreElecInterruptedError("The command was cut off")
        return result

    async def _async_connect(self) -> asyncssh.SSHClientConnection:
        host_key = asyncssh.import_public_key(self._data[CONF_HOST_KEY])
        return await asyncssh.connect(
            self._data[CONF_HOST],
            self._data[CONF_PORT],
            username=self._data[CONF_USERNAME],
            password=self._data[CONF_PASSWORD],
            known_hosts=([host_key], [], []),
            # Use only the saved login: no SSH config, key files or agent.
            config=None,
            client_keys=None,
            agent_path=None,
        )

    async def _async_drop(self) -> None:
        if self._connection is not None:
            self._connection.abort()
            await self._connection.wait_closed()
            self._connection = None
