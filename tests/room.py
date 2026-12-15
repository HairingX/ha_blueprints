"""A simulated room: a lamp with a local switch, a motion sensor and a lux sensor.

The automation under test runs in the real Home Assistant engine. Only the
hardware is simulated, so a test can decide exactly what happens and when.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
import shutil
import urllib.request

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import CoreState
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockPlatform,
    async_fire_time_changed,
    mock_platform,
)

REPO = Path(__file__).parent.parent
CACHE = Path(__file__).parent / ".cache"
# Not ours and without a license: fetched from the author, never stored in this repo.
BLACKSHOME = "https://gist.githubusercontent.com/Blackshome/6edfec0ff6a25c5da0d07b88dc908238/raw/4190bd34497f9fff8c2d0971adee333119ee27f3/sensor-light.yaml"


def fetch_blackshome() -> Path:
    """Download once. Must run before the tests start: they have no network."""
    cached = CACHE / f"sensor-light-{BLACKSHOME.split('/')[-2]}.yaml"
    if not cached.exists():
        CACHE.mkdir(exist_ok=True)
        with urllib.request.urlopen(BLACKSHOME, timeout=30) as response:
            cached.write_bytes(response.read())
    return cached


def install_blueprints(config_dir: Path) -> None:
    """Put our blueprints and the pinned Blackshome version in a config folder."""
    target = config_dir / "blueprints" / "automation"
    (target / "HairingX").mkdir(parents=True)
    (target / "Blackshome").mkdir()
    for file in (REPO / "automation").glob("*/*.yaml"):
        shutil.copy(file, target / "HairingX" / file.name)
    # A link, as the file is large and every test has its own config folder.
    (target / "Blackshome" / "sensor-light.yaml").symlink_to(fetch_blackshome())


LIGHT = "light.lamp"
MOTION = "binary_sensor.motion"
MOTION_2 = "binary_sensor.motion_2"
BUTTON = "binary_sensor.button"
LUX = "sensor.lux"
START = "2026-12-14 20:00:00+00:00"  # noon in the time zone of the tests


class Lamp(LightEntity):
    """A dimmer that its wall switch toggles locally, without Home Assistant."""

    _attr_should_poll = False
    _attr_name = "lamp"
    _attr_unique_id = "lamp"
    _attr_color_mode = ColorMode.COLOR_TEMP
    _attr_supported_color_modes = {ColorMode.COLOR_TEMP}
    _attr_supported_features = LightEntityFeature.TRANSITION
    _attr_color_temp_kelvin = 4000

    def __init__(self, room: Room) -> None:
        self.room = room
        self._attr_is_on = False
        self._attr_brightness = 255
        self.commands: list[str] = []
        self.calls: list[tuple] = []  # (when, what, with which settings)
        self.ignore = 0  # number of commands that get lost on the way

    async def async_turn_on(self, **kwargs) -> None:
        self.commands.append("on")
        self.calls.append((round(self.room.elapsed, 1), "on", kwargs))
        if self._lost():
            return
        self._attr_color_temp_kelvin = kwargs.get(ATTR_COLOR_TEMP_KELVIN, self._attr_color_temp_kelvin)
        self._attr_brightness = kwargs.get(ATTR_BRIGHTNESS, self._attr_brightness)
        self.set(True)

    async def async_turn_off(self, **kwargs) -> None:
        self.commands.append("off")
        self.calls.append((round(self.room.elapsed, 1), "off", kwargs))
        if self._lost():
            return
        self.set(False)

    def _lost(self) -> bool:
        self.ignore -= 1
        return self.ignore >= 0

    def set_available(self, available: bool) -> None:
        self._attr_available = available
        self.async_write_ha_state()

    def set(self, on: bool) -> None:
        self._attr_is_on = on
        self.async_write_ha_state()
        self.room.lamp_changed()


class Room:
    """Drives the simulated hardware and the clock."""

    def __init__(self, hass, freezer, daylight=5.0, lamp_lux=55.0, lux_lag=3.0, scripts=None, booting=False, lamp_on=False):
        self.hass, self.freezer = hass, freezer
        # Always the same clock, so a test gives the same result every time.
        freezer.move_to(START)
        self.daylight, self.lamp_lux, self.lux_lag = daylight, lamp_lux, lux_lag
        self.lamp = Lamp(self)
        self.scripts = scripts or {}
        self.lamp._attr_is_on = lamp_on
        if booting:  # the test calls boot() when Home Assistant is ready
            hass.set_state(CoreState.not_running)
        self._lux_due = None
        self.elapsed = 0.0
        self.log: list[tuple[float, str]] = []

    async def setup(self, pairs, tmp_path: Path) -> None:
        install_blueprints(tmp_path)
        self.hass.config.config_dir = str(tmp_path)

        async def platform(hass, config, add, discovery=None):
            add([self.lamp])

        mock_platform(
            self.hass, "test.light", MockPlatform(async_setup_platform=platform)
        )
        self.hass.states.async_set("sun.sun", "below_horizon", {"elevation": -20, "rising": False})
        self.hass.states.async_set(MOTION, "off")
        self.hass.states.async_set(MOTION_2, "off")
        self.hass.states.async_set(BUTTON, "off")
        self.hass.states.async_set(LUX, str(self.daylight))
        assert await async_setup_component(self.hass, "light", {"light": {"platform": "test"}})
        await self.hass.async_block_till_done()
        # Everything a normal installation has loaded and a blueprint may call.
        for domain in ("homeassistant", "system_log", "scene", "switch", "input_boolean", "timer"):
            config = dict.fromkeys(("guests", "hold", "dynamic", "always", "pause")) if domain == "input_boolean" else {"lock": {"restore": True}} if domain == "timer" else {}
            assert await async_setup_component(self.hass, domain, {domain: config})
        assert await async_setup_component(self.hass, "script", {"script": self.scripts})
        await self.hass.async_block_till_done()
        await self.add_automation(*pairs)

    async def add_automation(self, *pairs) -> None:
        configs = [
            {"id": f"t{i}", "alias": f"t{i}"}
            | (pair if isinstance(pair, dict) else {"use_blueprint": {"path": pair[0], "input": pair[1]}})
            for i, pair in enumerate(pairs)
        ]
        assert await async_setup_component(self.hass, "automation", {"automation": configs})
        await self.settle()
        for i in range(len(pairs)):
            state = self.hass.states.get(f"automation.t{i}")
            assert state and state.state == "on", f"automation {i} did not load: {state}"

    async def boot(self) -> None:
        """Finish the start of Home Assistant, exactly as the real one does it."""
        await self.hass.async_start()
        await self.settle()

    def lamp_changed(self) -> None:
        self.log.append((round(self.elapsed, 2), "lamp on" if self.lamp.is_on else "lamp off"))
        self._lux_due = self.elapsed + self.lux_lag

    async def settle(self) -> None:
        """Run everything that is ready now.

        `async_block_till_done` cannot be used: it also waits for an automation
        that sits in a delay, and time only moves when the test says so.
        """
        loop = asyncio.get_running_loop()
        idle = 0
        while idle < 5:
            await asyncio.sleep(0)
            idle = idle + 1 if not loop._ready else 0

    def _publish_lux(self) -> None:
        self._lux_due = None
        value = self.daylight + (self.lamp_lux if self.lamp.is_on else 0)
        self.hass.states.async_set(LUX, str(value))

    async def wait(self, seconds: float, step: float = 0.5) -> None:
        """Let time pass in small steps, so every timer fires in order."""
        end = self.elapsed + seconds
        while self.elapsed < end - 1e-9:
            d = min(step, end - self.elapsed)
            self.elapsed += d
            self.freezer.tick(timedelta(seconds=d))
            if self._lux_due is not None and self.elapsed >= self._lux_due:
                self._publish_lux()
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.settle()

    async def motion(self, on: bool, sensor: str = MOTION) -> None:
        await self.set_state(sensor, "on" if on else "off")

    async def set_state(self, entity_id: str, state: str) -> None:
        self.hass.states.async_set(entity_id, state)
        await self.settle()

    async def flag(self, name: str, on: bool) -> None:
        """Switch one of the helpers that other automations use."""
        service = "turn_on" if on else "turn_off"
        await self.hass.services.async_call("input_boolean", service, {"entity_id": f"input_boolean.{name}"})
        await self.settle()

    async def set_daylight(self, lux: float) -> None:
        self.daylight = lux
        self._publish_lux()
        await self.settle()

    async def set_sun(self, elevation: float, rising: bool) -> None:
        state = "above_horizon" if elevation > 0 else "below_horizon"
        self.hass.states.async_set("sun.sun", state, {"elevation": elevation, "rising": rising})
        await self.settle()

    async def press(self, seen: bool = True, hold: float = 0.24) -> None:
        """Press the wall switch. `seen=False`: Home Assistant misses the press."""
        self.log.append((round(self.elapsed, 2), "PRESS"))
        if seen:
            self.hass.states.async_set(BUTTON, "on")
        self.lamp.set(not self.lamp.is_on)
        await self.settle()
        await self.wait(hold, step=hold)
        if seen:
            self.hass.states.async_set(BUTTON, "off")
            await self.settle()

    @property
    def is_on(self) -> bool:
        return self.hass.states.get(LIGHT).state == "on"

    @property
    def pct(self) -> int | None:
        b = self.hass.states.get(LIGHT).attributes.get("brightness")
        return None if b is None else round(b / 2.55)
