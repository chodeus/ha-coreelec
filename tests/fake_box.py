"""A real SSH server on this machine that answers like the box."""

import asyncio
from typing import override

import asyncssh

OUTPUT = "first line\nsecond line\n"

# Slow to make, so all boxes share it and reinstalling keeps it.
RSA_HOST_KEY = asyncssh.generate_private_key("ssh-rsa")


class _Login(asyncssh.SSHServer):
    def __init__(self, box: FakeBox) -> None:
        self._box = box

    @override
    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self._box.connections.append(conn)

    @override
    def password_auth_supported(self) -> bool:
        return True

    @override
    def validate_password(self, username: str, password: str) -> bool:
        self._box.passwords_seen.append(password)
        return (username, password) == ("root", self._box.password)


class FakeBox:
    """The box: change its attributes to change what it does next."""

    def __init__(self) -> None:
        self.output = OUTPUT
        self.password = "Qm4-correct"
        self.status = 0
        self.loses_connection = False
        self.addresses = ["127.0.0.1"]
        self.port = 0
        self.commands: list[str | None] = []
        self.connections: list[asyncssh.SSHServerConnection] = []
        self.passwords_seen: list[str] = []
        self._servers: list[asyncssh.SSHAcceptor] = []
        self._stuck: list[asyncssh.SSHServerConnection] = []
        self._switched_off = asyncio.Event()
        self.reinstall()

    def reinstall(self) -> None:
        """Give the box new SSH host keys, from its next start."""
        self._host_keys = [
            RSA_HOST_KEY,
            asyncssh.generate_private_key("ecdsa-sha2-nistp256"),
            asyncssh.generate_private_key("ssh-ed25519"),
        ]

    async def start(self) -> None:
        """Switch the box on, at the same port as before."""
        self._switched_off.clear()
        self._servers = []
        for address in self.addresses:
            server = await asyncssh.create_server(
                lambda: _Login(self),
                address,
                self.port,
                server_host_keys=self._host_keys,
                process_factory=self._run,
            )
            self.port = server.get_port()
            self._servers.append(server)

    async def stop(self) -> None:
        """Switch the box off."""
        self._switched_off.set()
        for server in self._servers:
            server.close()
        for connection in self.connections:
            connection.abort()
            await connection.wait_closed()
        for server in self._servers:
            await server.wait_closed()

    async def restart(self) -> None:
        """Switch the box off and on."""
        await self.stop()
        await self.start()

    def stop_answering_open_connections(self) -> None:
        """Leave the connections of now open but dead; new ones work."""
        self._stuck = list(self.connections)

    async def wait_until_all_left(self) -> None:
        """Wait for every client to disconnect; time out if one stays."""
        async with asyncio.timeout(2):
            for connection in self.connections:
                await connection.wait_closed()

    async def _run(self, process: asyncssh.SSHServerProcess[str]) -> None:
        self.commands.append(process.command)
        connection = process.channel.get_connection()
        if connection in self._stuck:
            await self._switched_off.wait()
            return
        if self.loses_connection:
            process.stdout.write(self.output[: len(self.output) // 2])
            await process.stdout.drain()
            await asyncio.sleep(0.05)
            connection.abort()
            return
        process.stdout.write(self.output)
        process.exit(self.status)
