"""A real SSH server on this machine that answers like the box."""

import asyncio
from pathlib import Path
from typing import override

import asyncssh

from custom_components.coreelec import finder, probe

from .fake_kodi import FakeKodi

# What a Ugoos AM9 Pro printed for COMMAND; its addresses and IDs are replaced.
OUTPUT = (Path(__file__).parent / "fixtures" / "ugoos_am9_pro.txt").read_text()
MAC = "02:00:00:00:00:01"
WIFI_MAC = "02:00:00:00:00:02"
OTHER_MAC = "02:00:00:00:01:01"

# Slow to make, so all boxes share it and reinstalling keeps it.
RSA_HOST_KEY = asyncssh.generate_private_key("ssh-rsa")


def with_line(output: str, source: str, value: str) -> str:
    """Return the output with the first line from this source changed."""
    before, found, rest = output.partition(f"{source}:")
    assert found, f"{source} is not in the output"
    return f"{before}{source}:{value}\n{rest.partition('\n')[2]}"


def without(output: str, source: str) -> str:
    """Return the output without the lines from this source."""
    lines = output.splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith(source)]
    assert len(kept) < len(lines), f"{source} is not in the output"
    return "".join(kept)


def _value(output: str, source: str) -> str:
    """Return what the first line from this source says."""
    return output.partition(f"{source}:")[2].partition("\n")[0]


def a_minute_later(output: str) -> str:
    """Return the output 60 s on: 25% busy, 120 kB received and 6 kB sent."""
    uptime, idle = _value(output, "/proc/uptime").split()
    output = with_line(output, "/proc/uptime", f"{float(uptime) + 60:.2f} {idle}")
    ticks = _value(output, "/proc/stat").split()[1:]
    ticks[0] = str(int(ticks[0]) + 6000)
    ticks[3] = str(int(ticks[3]) + 17000)
    ticks[4] = str(int(ticks[4]) + 1000)
    output = with_line(output, "/proc/stat", f"cpu  {' '.join(ticks)}")
    for name, added in (("rx_bytes", 120_000), ("tx_bytes", 6_000)):
        source = f"/sys/class/net/eth0/statistics/{name}"
        output = with_line(output, source, str(int(_value(output, source)) + added))
    return output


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

    @override
    def connection_requested(
        self, dest_host: str, dest_port: int, orig_host: str, orig_port: int
    ) -> asyncssh.SSHTCPSession[bytes]:
        return self._box.kodi.connect(dest_host, dest_port)


class FakeBox:
    """The box: change its attributes to change what it does next."""

    def __init__(self, disk: Path) -> None:
        self.disk = disk
        self.output = OUTPUT
        # What it prints for COMMAND in finder.py, and the status after that.
        self.origins = ""
        self.origins_status = 0
        self.kodi = FakeKodi()
        self.password = "Qm4-correct"
        self.status = 0
        self.loses_connection = False
        self.kills_commands = False
        self.addresses = ["127.0.0.1"]
        self.port = 0
        self.commands: list[str | None] = []
        self.connections: list[asyncssh.SSHServerConnection] = []
        self.passwords_seen: list[str] = []
        self._servers: list[asyncssh.SSHAcceptor] = []
        self._stuck: list[asyncssh.SSHServerConnection] = []
        self._switched_off = asyncio.Event()
        self.reinstall()

    @property
    def readings(self) -> int:
        """Return how often Home Assistant has read the box."""
        return self.commands.count(probe.COMMAND)

    def reinstall(self) -> None:
        """Give the box new SSH host keys, from its next start."""
        self._host_keys = [
            RSA_HOST_KEY,
            asyncssh.generate_private_key("ecdsa-sha2-nistp256"),
            asyncssh.generate_private_key("ssh-ed25519"),
        ]

    def restore_backup_of(self, box: FakeBox) -> None:
        """Take over what a CoreELEC backup of the other box contains."""
        self._host_keys = box._host_keys
        self.password = box.password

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
                sftp_factory=lambda channel: asyncssh.SFTPServer(
                    channel, chroot=bytes(self.disk)
                ),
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
        if self.kills_commands:
            process.exit_with_signal("TERM")
            return
        if process.command == finder.COMMAND:
            process.stdout.write(self.origins)
            process.exit(self.origins_status)
            return
        process.stdout.write(self.output)
        process.exit(self.status)
