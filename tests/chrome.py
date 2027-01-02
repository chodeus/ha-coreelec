"""A page of Home Assistant in a real Chrome, and a person who uses the card in it."""

import asyncio
from collections.abc import AsyncIterator, Iterable, Iterator
from contextlib import asynccontextmanager, contextmanager
from itertools import count
import json
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any

from aiohttp import ClientSession, ClientWebSocketResponse

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import json_dumps

PROGRAMS = (
    "google-chrome",
    "chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
KEYBOARD = {
    "Enter": {"key": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"},
    "Space": {"key": " ", "windowsVirtualKeyCode": 32, "text": " "},
}

# The web page brings its own list of elements, which has none of the browser's old one.
APP = """
const browser = customElements;
const elements = {};
Object.defineProperty(window, "customElements", {
  value: {
    get: (name) => elements[name],
    define: (name, element) => {
      elements[name] = element;
      browser.define(name, element);
    },
    whenDefined: (name) => browser.whenDefined(name),
  },
});
customElements.define("home-assistant", class extends HTMLElement {});
"""
# What a card gets from the web page, with the texts that it has there.
PAGE = """
document.body.textContent = "";
document.body.style.height = "3000px";
customElements.define("ha-state-icon", class extends HTMLElement {
  connectedCallback() {
    this.style.cssText = "display: block; height: 28px; margin: auto; width: 28px";
  }
});
const TEXTS = {
  "ui.card.common.entity_not_found": "Entity not found",
  "ui.card.media_player.media_volume_down": "Volume down",
  "ui.card.media_player.media_volume_mute": "Volume mute",
  "ui.card.media_player.media_volume_up": "Volume up",
};
const calls = [];
const callService = (...call) =>
  new Promise((resolve, reject) => {
    calls.push({ resolve, reject });
    toHomeAssistant(JSON.stringify([calls.length - 1, ...call]));
  });
const show = (states, entities) => {
  card.hass = { states, entities, callService, localize: (key) => TEXTS[key] };
};
const key = (name) => card.shadowRoot.querySelector(`[title="${name}"]`);
const middle = (name) => {
  const { x, y, width, height } = key(name).getBoundingClientRect();
  return { x: x + width / 2, y: y + height / 2 };
};
"""


@contextmanager
def running_chrome(profile: Path) -> Iterator[str]:
    """Run Chrome without a window, and return the address where it takes orders."""
    program = next(filter(None, map(shutil.which, PROGRAMS)), None)
    assert program, "The tests of the card need Google Chrome"
    options = ["--headless=new", "--remote-debugging-port=0", "--no-first-run"]
    process = subprocess.Popen(
        [program, *options, f"--user-data-dir={profile}", "about:blank"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield f"http://127.0.0.1:{_port(profile / 'DevToolsActivePort')}"
    finally:
        process.terminate()
        process.wait(10)


def _port(file: Path) -> str:
    """Wait for the file that Chrome writes as soon as it takes orders."""
    for _ in range(300):
        if file.exists() and (lines := file.read_text().splitlines()):
            return lines[0]
        time.sleep(0.1)
    raise TimeoutError("Chrome does not start")


@asynccontextmanager
async def open_page(
    hass: HomeAssistant, chrome: str, script: str, *, is_app_first: bool = False
) -> AsyncIterator[Page]:
    """Open a page of this Home Assistant with the card that the script has."""
    async with ClientSession(chrome) as session:
        async with session.put("/json/new") as answer:
            tab = await answer.json()
        try:
            async with session.ws_connect(tab["webSocketDebuggerUrl"]) as socket:
                page = Page(hass, socket)
                reader = asyncio.create_task(page.read())
                scripts = [f"import({script!r}).then(() => null)", APP]
                await page.load(script, reversed(scripts) if is_app_first else scripts)
                yield page
                reader.cancel()
        finally:
            await session.get(f"/json/close/{tab['id']}")


class Page:
    """One page with the card, and a person who finds a key by the name it shows."""

    def __init__(self, hass: HomeAssistant, socket: ClientWebSocketResponse) -> None:
        self.errors: list[str] = []
        self._hass = hass
        self._socket = socket
        self._numbers = count(1)
        self._answers: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._is_loaded = asyncio.Event()

    async def read(self) -> None:
        """Take what comes from Chrome."""
        async for message in self._socket:
            match message.json():
                case {"id": number, **answer}:
                    # Whoever asked may have been cancelled since then.
                    if not (waiting := self._answers.pop(number)).done():
                        waiting.set_result(answer)
                case {"method": "Page.loadEventFired"}:
                    self._is_loaded.set()
                case {"method": "Runtime.bindingCalled", "params": {"payload": call}}:
                    self._hass.async_create_task(self._call(*json.loads(call)))
                case {"method": "Runtime.exceptionThrown", "params": error}:
                    self.errors.append(str(error))

    async def load(self, address: str, scripts: Iterable[str]) -> None:
        """Run the scripts one after the other in a page with this address."""
        await self.order("Page.enable")
        await self.order("Runtime.enable")
        await self.order("Runtime.addBinding", name="toHomeAssistant")
        await self.order("Page.navigate", url=address)
        await self._is_loaded.wait()
        for script in (*scripts, PAGE):
            await self.run(script)

    async def add(self, **config: Any) -> None:
        """Put the card on the page."""
        await self.run(
            "globalThis.card = new (customElements.get('coreelec-remote'))();"
            f"card.setConfig({json.dumps(config)});"
            "document.body.append(card);"
        )
        await self.update()
        # Until it has drawn something, Chrome takes no touches.
        await self.order("Page.captureScreenshot")

    async def update(self) -> None:
        """Tell the card what Home Assistant knows now."""
        states = {one.entity_id: one.as_dict() for one in self._hass.states.async_all()}
        entities = {
            one.entity_id: {
                "device_id": one.device_id,
                "name": one.name or one.original_name,
                "platform": one.platform,
                "translation_key": one.translation_key,
            }
            for one in er.async_get(self._hass).entities.values()
            if not one.disabled
        }
        await self.run(f"show({json_dumps(states)}, {json_dumps(entities)})")

    async def run(self, script: str) -> Any:
        """Return the value of a script in the page."""
        answer = await self.order(
            "Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True
        )
        assert "exceptionDetails" not in answer, answer
        return answer["result"].get("value")

    async def press(self, key: str, how: str = "finger") -> None:
        """Press a key and keep it pressed."""
        self._how = how
        self._place = await self.run(f"middle({key!r})")
        if how in KEYBOARD:
            await self.run(f"key({key!r}).focus()")
        await self._input("touchStart", "mousePressed", "keyDown")
        if how in KEYBOARD:
            self._typing = asyncio.create_task(self._type_on(KEYBOARD[how]))

    async def move(self, x: int, y: int) -> None:
        """Move the finger or the mouse by this much."""
        self._place = {"x": self._place["x"] + x, "y": self._place["y"] + y}
        await self._input("touchMove", "mouseMoved")

    async def release(self) -> None:
        """Let go, and wait until Home Assistant did all that the card asked for."""
        if self._how in KEYBOARD:
            self._typing.cancel()
        await self._input("touchEnd", "mouseReleased", "keyUp")
        await self.run("null")
        await self._hass.async_block_till_done()

    async def _input(self, finger: str, mouse: str, keyboard: str = "") -> None:
        match self._how:
            case "finger":
                points = [] if finger == "touchEnd" else [self._place]
                touch = {"type": finger, "touchPoints": points}
                await self.order("Input.dispatchTouchEvent", **touch)
            case "mouse":
                click = {"type": mouse, "button": "left", "clickCount": 1}
                await self.order("Input.dispatchMouseEvent", **click, **self._place)
            case key:
                await self.order(
                    "Input.dispatchKeyEvent", type=keyboard, **KEYBOARD[key]
                )

    async def _type_on(self, key: dict[str, Any]) -> None:
        """Repeat a key, as a keyboard does as long as it is down."""
        for _ in range(1000):
            await asyncio.sleep(0.03)
            again = {"type": "keyDown", "autoRepeat": True, **key}
            await self.order("Input.dispatchKeyEvent", **again)

    async def order(self, method: str, **params: Any) -> dict[str, Any]:
        """Give Chrome an order, and return its answer."""
        number = next(self._numbers)
        self._answers[number] = asyncio.get_running_loop().create_future()
        await self._socket.send_json({"id": number, "method": method, "params": params})
        answer = await self._answers[number]
        assert "error" not in answer, answer
        return answer["result"]

    async def _call(
        self,
        number: int,
        domain: str,
        action: str,
        data: dict[str, Any],
        target: dict[str, Any],
        shows_error: bool = True,
        wants_answer: bool = False,
    ) -> None:
        """Do what the card asks for, and show an error, like the web page."""
        try:
            response = await self._hass.services.async_call(
                domain,
                action,
                {**data, **target},
                blocking=True,
                return_response=wants_answer,
            )
        except HomeAssistantError as err:
            if shows_error:
                self.errors.append(str(err))
            await self.run(f"calls[{number}].reject(new Error({str(err)!r}))")
        else:
            answer = json.dumps({"context": {}, "response": response})
            await self.run(f"calls[{number}].resolve({answer})")
