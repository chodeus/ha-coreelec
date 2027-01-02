"""A Kodi that answers like the real one, at its port inside the fake box."""

import asyncio
from collections.abc import Callable
from copy import deepcopy
from functools import partial
import json
from pathlib import Path
import re
from typing import Any, override
from urllib.parse import unquote

import asyncssh
from asyncssh.constants import OPEN_ADMINISTRATIVELY_PROHIBITED, OPEN_CONNECT_FAILED

from .fake_screen import CLOSING, Cover, Screen

# What a real Kodi 21.2 answered to these questions while it played each thing.
RECORDED = json.loads((Path(__file__).parent / "fixtures" / "kodi.json").read_text())

# Requests that change something. The real Kodi took them as the tests expect them.
ORDERS = {
    "Application.SetMute",
    "Application.SetVolume",
    "GUI.ShowNotification",
    "Input.ButtonEvent",
    "Input.ExecuteAction",
    "Input.Home",
    "Input.SendText",
    "Player.GoTo",
    "Player.PlayPause",
    "Player.Seek",
    "Player.Stop",
}
# If there is a screensaver, these only end it.
KEYS = {"Input.ButtonEvent", "Input.ExecuteAction", "Input.Home"}


class _Client(asyncssh.SSHTCPSession[bytes]):
    def __init__(self, kodi: FakeKodi) -> None:
        self._kodi = kodi

    @override
    def connection_made(self, chan: asyncssh.SSHTCPChannel[bytes]) -> None:
        self.channel = chan
        self._kodi.clients.append(self)

    @override
    def connection_lost(self, exc: Exception | None) -> None:
        self._kodi.clients.remove(self)

    @override
    def data_received(self, data: bytes, datatype: asyncssh.DataType) -> None:
        request = json.loads(data)
        if not self._kodi.is_stuck:
            answer = self._kodi.answer(request["method"], request["params"])
            self.send({"id": request["id"], "jsonrpc": "2.0", **answer})
        if (event := self._kodi.after.pop(request["method"], None)) is not None:
            event()

    def send(self, *messages: dict[str, Any]) -> None:
        """Send messages with nothing between them, and cut at an awkward place."""
        text = "".join(json.dumps(message, ensure_ascii=False) for message in messages)
        data = text.encode()
        # Inside the first character that takes more than one byte, if there is one.
        special = (place for place, byte in enumerate(data) if byte > 0x7F)
        cut = next(special, len(data) // 2) + 1
        self.channel.write(data[:cut])
        self.channel.write(data[cut:])


class FakeKodi:
    """Kodi: change its attributes to change what it does next."""

    def __init__(self) -> None:
        self.is_on = True
        self.is_allowed = True
        self.is_stuck = False
        self.is_obedient = True
        self.refuses: set[str] = set()
        # Questions that get an answer with nothing in it, as while it quits.
        self.ignores: set[str] = set()
        # What Kodi knows at any time, whatever it plays.
        self.is_muted = False
        self.has_screensaver = False
        # One on HDMI that takes the mute. From Kodi's source, not from a recording.
        self.has_sound_system = False
        self.answers: dict[str, Any] = deepcopy(RECORDED["nothing"])
        # Seconds that it takes to announce what happened; it answers before that.
        self.announces_after = 0.0
        # What happens once after this question, answered or not.
        self.after: dict[str, Callable[[], None]] = {}
        # Names and versions by ID, and how many of them Kodi counts as outdated.
        self.add_ons = {"skin.estuary": ("Estuary", "4.1.0")}
        self.outdated = "0"
        # What Kodi does with updates: 0 installs them, 1 tells, 2 never looks.
        self.update_mode = 0
        self.window = {"id": 10000, "label": "Home"}
        self.screen = Screen()
        self.orders: list[tuple[str, dict[str, Any]]] = []
        self.asked: list[str] = []
        self.clients: list[_Client] = []

    def connect(self, host: str, port: int) -> _Client:
        """Return a new connection, or refuse it like the box does."""
        if not self.is_allowed:
            raise asyncssh.ChannelOpenError(
                OPEN_ADMINISTRATIVELY_PROHIBITED, "open failed"
            )
        if not self.is_on or (host, port) != ("localhost", 9090):
            raise asyncssh.ChannelOpenError(OPEN_CONNECT_FAILED, "Connection refused")
        return _Client(self)

    def start(self) -> None:
        """Start Kodi; it plays nothing."""
        self.is_on = True
        self.answers = deepcopy(RECORDED["nothing"])

    def quit(self) -> None:
        """Stop Kodi, with everyone that is connected."""
        self.is_on = False
        for client in self.clients:
            client.channel.close()

    def play(self, what: str) -> None:
        """Start one of the things that were recorded."""
        self.answers = deepcopy(RECORDED[what])
        self.announce("Player.OnPlay", "Player.OnAVStart")

    def end(self) -> None:
        """Let what plays come to its end."""
        self.answers = deepcopy(RECORDED["nothing"])
        self.announce("Player.OnStop")

    def mute(self, is_muted: bool) -> None:
        """Mute the sound or bring it back, like the key of the real remote."""
        if is_muted == self.is_muted:
            return
        self.is_muted = is_muted
        if not self.has_sound_system:
            sound = {"muted": is_muted, "volume": 98}
            self.announce("Application.OnVolumeChanged", data=sound)

    def rest(self, has_screensaver: bool) -> None:
        """Start the screensaver, or end it like a key does."""
        self.has_screensaver = has_screensaver
        if has_screensaver:
            self.announce("GUI.OnScreensaverActivated")
        else:
            self.announce("GUI.OnScreensaverDeactivated", data={"shuttingdown": False})
            if isinstance(self.screen, Cover):
                asyncio.get_running_loop().call_later(CLOSING, self._uncover)

    def _uncover(self) -> None:
        assert isinstance(self.screen, Cover)
        self.screen = self.screen.hidden

    def announce(self, *methods: str, data: Any = None) -> None:
        """Tell everyone that is connected what happened."""
        params = {"data": data, "sender": "xbmc"}
        messages = [
            {"jsonrpc": "2.0", "method": method, "params": params} for method in methods
        ]
        if self.announces_after:
            loop = asyncio.get_running_loop()
            loop.call_later(self.announces_after, self._tell, messages)
        else:
            self._tell(messages)

    def _tell(self, messages: list[dict[str, Any]]) -> None:
        for client in self.clients:
            client.send(*messages)

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Answer a question with only what it asks for, or take an order."""
        self.asked.append(method)
        if method in self.ignores:
            return {"result": None}
        active = self.answers["Player.GetActivePlayers"] or []
        players = [None, *(player["playerid"] for player in active)]
        is_possible = params.get("playerid") in players
        if is_possible and self.is_obedient and method in ORDERS:
            return self._obey(method, params)
        about_kodi = self._about_kodi(method, params) or self._about_now(method, params)
        if about_kodi and method not in self.refuses:
            return {"result": about_kodi}
        if not is_possible or method not in self.answers:
            return {"error": {"code": -32100, "message": "Failed to execute method."}}
        answer = self.answers[method]
        if method == "Textures.GetTextures" and answer is not None:
            return {"result": _filtered(answer, **params["filter"])}
        for names in params.values():
            if isinstance(names, list) and answer is not None:
                answer = {name: answer[name] for name in names if name in answer}
        return {"result": answer}

    def _about_kodi(self, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        """Answer a question about Kodi itself in the form of a real Kodi 21.2."""
        match method, params:
            case "GUI.GetProperties", {"properties": ["currentwindow"]}:
                return {"currentwindow": self.window}
            case "Settings.GetSettingValue", {"setting": "general.addonupdates"}:
                return {"value": self.update_mode}
            case "XBMC.GetInfoLabels", {"labels": ["System.AddonUpdateCount"]}:
                return {"System.AddonUpdateCount": self.outdated}
            case "Addons.GetAddons", {"properties": ["name", "version"]}:
                kind = "xbmc.python.script"
                end = len(self.add_ons)
                return {
                    "addons": [
                        {"addonid": key, "name": name, "type": kind, "version": version}
                        for key, (name, version) in self.add_ons.items()
                    ],
                    "limits": {"end": end, "start": 0, "total": end},
                }
        return None

    def _about_now(self, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        """Answer what a real Kodi 21.2 knows whatever it plays, in its own form."""
        match method, params:
            case "Application.GetProperties", {"properties": ["muted"]}:
                return {"muted": self.is_muted}
            case "XBMC.GetInfoBooleans", {"booleans": ["System.ScreenSaverActive"]}:
                return {"System.ScreenSaverActive": self.has_screensaver}
            case "XBMC.GetInfoLabels", {"labels": [str(name)]}:
                return {name: self.screen.label(name)}
            case "XBMC.GetInfoBooleans", {"booleans": list(names)} if (
                "Window." in names[0]
            ):
                return {name: name in self.screen.windows for name in names}
        return None

    def _obey(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Take an order like the real Kodi, which announces a mute after its answer."""
        if method == "GUI.ShowNotification" and not _is_notification(params):
            return {"error": {"code": -32602, "message": "Invalid params."}}
        self.orders.append((method, params))
        if self.has_screensaver and method in KEYS:
            self.rest(False)
        else:
            self.screen.obey(method, params)
        if method != "Application.SetMute":
            return {"result": "OK"}
        if self.has_sound_system:
            # Kodi follows some time later: let the test call mute().
            return {"result": self.is_muted}
        self.after[method] = partial(self.mute, params["mute"])
        return {"result": params["mute"]}


def _is_notification(params: dict[str, Any]) -> bool:
    """Tell if it has the title and the message that the real Kodi insists on."""
    return all(isinstance(params.get(name), str) for name in ("title", "message"))


def _filtered(
    answer: dict[str, Any], field: str, operator: str, value: str
) -> dict[str, Any]:
    """Return the stored pictures with this address; % and _ in it match anything."""
    assert (field, operator) == ("url", "is")
    pattern = re.escape(value).replace("%", ".*").replace("_", ".")
    found = [
        texture
        for texture in answer["textures"]
        if re.fullmatch(pattern, _address(texture["url"]), re.IGNORECASE)
    ]
    return {"textures": found}


def _address(url: str) -> str:
    """Return the address from which Kodi made this; one with an @ it leaves alone."""
    if "@" in url:
        return url
    return unquote(url.removeprefix("image://").removesuffix("/"))
