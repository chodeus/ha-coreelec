"""One JSON-RPC session with Kodi."""

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import count
import json
from typing import Any, Final, override

import asyncssh

from .client import CoreElecError, ssh_errors

_DECODER: Final = json.JSONDecoder()


class KodiError(CoreElecError):
    """Kodi refused a request."""


@contextmanager
def kodi_errors() -> Iterator[None]:
    """Raise KodiError for an empty answer, which Kodi gives while it quits."""
    try:
        yield
    except (LookupError, TypeError) as err:
        raise KodiError(f"Kodi gave an incomplete answer: {err!r}") from err


class KodiSession(asyncssh.SSHTCPSession[str]):
    """Sends requests to Kodi and passes on its announcements."""

    def __init__(
        self,
        on_announcement: Callable[[str, Any], None],
        on_lost: Callable[[KodiSession], None],
    ) -> None:
        """Take what to call for an announcement, and when Kodi is gone."""
        self._on_announcement = on_announcement
        self._on_lost = on_lost
        self._channel: asyncssh.SSHTCPChannel[str]
        self._received = ""
        self._numbers = count(1)
        self._answers: dict[int, asyncio.Future[dict[str, Any]]] = {}

    async def async_request(self, method: str, **params: Any) -> Any:
        """Ask Kodi something and return its result."""
        number = next(self._numbers)
        request = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
        answer = asyncio.get_running_loop().create_future()
        self._answers[number] = answer
        try:
            async with ssh_errors():
                self._channel.write(json.dumps(request))
                message = await answer
        finally:
            del self._answers[number]
        if "error" in message:
            raise KodiError(f"Kodi said: {message['error']['message']}")
        return message["result"]

    def close(self) -> None:
        """Close the session."""
        self._channel.close()

    @override
    def connection_made(self, chan: asyncssh.SSHTCPChannel[str]) -> None:
        self._channel = chan

    @override
    def data_received(self, data: str, datatype: asyncssh.DataType) -> None:
        """Take out the messages that are complete; nothing separates them."""
        self._received += data
        while text := self._received.lstrip():
            try:
                message, end = _DECODER.raw_decode(text)
            except json.JSONDecodeError:
                return
            self._received = text[end:]
            self._handle(message)

    def _handle(self, message: Any) -> None:
        match message:
            case {"id": int(number)} if number in self._answers:
                if not self._answers[number].done():
                    self._answers[number].set_result(message)
            case {"method": str(method)}:
                self._on_announcement(method, message.get("params"))

    @override
    def connection_lost(self, exc: Exception | None) -> None:
        for answer in self._answers.values():
            if not answer.done():
                answer.set_exception(CoreElecError("The connection to Kodi was closed"))
        self._on_lost(self)
