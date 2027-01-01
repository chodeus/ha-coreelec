"""The picture of what Kodi plays, such as a poster or an album cover."""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from hashlib import sha256
import re
from typing import Any, Final
from urllib.parse import unquote

from aiohttp import ClientError, ClientTimeout

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import CoreElecClient, CoreElecError
from .const import LOGGER
from .kodi import KodiError

# Kodi keeps a copy of each picture that it has shown.
STORE: Final = "/storage/.kodi/userdata/Thumbnails/"
STORED: Final = re.compile(r"[0-9a-f]/[0-9a-f]{8}\.(jpg|png)")
# With a type before an @, it is not an address but a picture inside a file.
WRAPPED: Final = re.compile(r"image://([^@/?]+)/")
TYPES: Final = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
TIMEOUT: Final = ClientTimeout(total=10)


@dataclass(frozen=True, slots=True)
class Picture:
    """A picture, and the name of Kodi's copy if there is one."""

    # It can hold a login, such as the token of a Plex server: never show or log it.
    address: str = field(repr=False)
    copy: str | None

    @property
    def name(self) -> str:
        """Return a name that changes with it and does not give the address away."""
        return sha256(f"{self.copy} {self.address}".encode()).hexdigest()[:16]


async def async_find_picture(
    ask: Callable[..., Awaitable[Any]], addresses: Iterable[str]
) -> Picture | None:
    """Return the first of these that can be fetched."""
    for address in map(_unwrap, addresses):
        copy = await _async_find_copy(ask, address) if address else None
        if copy or address.startswith(("http://", "https://")):
            return Picture(address, copy)
    return None


async def _async_find_copy(
    ask: Callable[..., Awaitable[Any]], address: str
) -> str | None:
    try:
        found = await ask(
            "Textures.GetTextures",
            properties=["url", "cachedurl"],
            filter={"field": "url", "operator": "is", "value": address},
        )
    except KodiError:
        # Kodi cannot read its own list. The player can do without a copy.
        return None
    for copy in found["textures"]:
        # Kodi reads a % in the address as a wildcard, so this can be another one.
        if _unwrap(copy["url"]) == address and STORED.fullmatch(copy["cachedurl"]):
            return str(copy["cachedurl"])
    return None


def _unwrap(address: str) -> str:
    """Return the address inside "image://<address>/", as Kodi often writes it."""
    wrapped = WRAPPED.fullmatch(address)
    return unquote(wrapped[1]) if wrapped else address


async def async_fetch_picture(
    hass: HomeAssistant, client: CoreElecClient, picture: Picture
) -> tuple[bytes | None, str | None]:
    """Return the picture and its type; nothing if it cannot be fetched."""
    if picture.copy:
        kind = TYPES[picture.copy.rpartition(".")[2]]
        try:
            return await client.async_read_file(STORE + picture.copy), kind
        except CoreElecError as err:
            LOGGER.debug("Kodi's copy of the picture cannot be read: %s", err)
    # Behind a | are headers for Kodi.
    address = picture.address.partition("|")[0]
    try:
        async with async_get_clientsession(hass).get(
            address, timeout=TIMEOUT, raise_for_status=True
        ) as response:
            # Only pictures: a web page would run as a page of Home Assistant.
            if (kind := response.content_type) in TYPES.values():
                return await response.read(), kind
            LOGGER.debug("The address of the picture gives %s", kind)
    except (ClientError, TimeoutError) as err:
        # Not the text of the error, which can hold the address.
        LOGGER.debug("The picture cannot be fetched: %s", type(err).__name__)
    return None, None
