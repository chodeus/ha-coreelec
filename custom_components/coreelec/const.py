"""Constants for the CoreELEC integration."""

from datetime import timedelta
import logging
from typing import Final

LOGGER: Final = logging.getLogger(__package__)

DOMAIN: Final = "coreelec"
CONF_HOST_KEY: Final = "host_key"

DEFAULT_PORT: Final = 22
DEFAULT_USERNAME: Final = "root"
DEFAULT_PASSWORD: Final = "coreelec"  # noqa: S105

UPDATE_INTERVAL: Final = timedelta(minutes=1)
# Usage and speed come from two readings, so the second one follows soon.
SECOND_READING_AFTER: Final = timedelta(seconds=5)
