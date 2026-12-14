"""Make pytest-homeassistant-custom-component 0.13.375 (HA 2026.10) run on HA 2026.12.

Remove this file when a test package for the installed version is released.
"""

import homeassistant  # noqa: F401  must load before any plugin imports httpx
from homeassistant.components import logger
from homeassistant.components.logger import helpers

# Moved to logger.helpers after 2026.10.
logger._clear_logger_overwrites = helpers._clear_logger_overwrites
