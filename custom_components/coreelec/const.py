"""Constants for the CoreELEC integration."""

from datetime import timedelta
import logging
from typing import Final

LOGGER: Final = logging.getLogger(__package__)

DOMAIN: Final = "coreelec"
CONF_HOST_KEY: Final = "host_key"

# A project on GitHub, and the names of its add-ons in Kodi by their ID.
ADD_ON: Final = "add_on"
CONF_PROJECT: Final = "project"
CONF_ADD_ONS: Final = "add_ons"
# The pages that were found, by the ID of the add-on. See Page in finder.py.
CONF_PAGES: Final = "pages"
# Whether the user wants a page with a remote, see remote_page.py.
CONF_REMOTE: Final = "remote"
# The entity ID of the player that the user chose, see sound_system.py.
CONF_SOUND_SYSTEM: Final = "sound_system"

DEFAULT_PORT: Final = 22
DEFAULT_USERNAME: Final = "root"
DEFAULT_PASSWORD: Final = "coreelec"  # noqa: S105

UPDATE_INTERVAL: Final = timedelta(minutes=1)
# The wait before a reading that cannot wait for the next minute.
SOON: Final = timedelta(seconds=5)
