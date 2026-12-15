"""The rules of Presence Light, one by one."""

from datetime import timedelta
import logging
from unittest.mock import patch

from homeassistant.components.group.light import LightGroup
from homeassistant.components.light import ColorMode
from homeassistant.core import Context, State
from homeassistant.helpers import restore_state
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockUser

from room import BUTTON, LIGHT, LUX, MOTION, MOTION_2, START, Lamp

BP = "HairingX/presence_light.yaml"
TIMER = "timer.lock"
EMPTY = 2 * 60
LOCK = 30 * 60

BASE = {
    "presence_sensors": [MOTION],
    "light": LIGHT,
    "lock_timer": TIMER,
    "empty_delay": 2,
    "lock_time": 30,
    "brightness": 60,
}
WITH_LUX = {**BASE, "lux_sensor": LUX, "dark_below": 20, "bright_above": 200}
MODES = {
    **WITH_LUX,
    "pause_when": ["input_boolean.pause"],
    "always_on_when": ["input_boolean.always"],
    "always_on_brightness": 80,
    "dim_when": ["input_boolean.guests"],
    "dim_brightness": 10,
    "dim_presence_brightness": 40,
}
TWO_SENSORS = {**MODES, "presence_sensors": [MOTION, MOTION_2]}


@pytest.fixture(autouse=True)
def no_warnings(caplog, request):
    """A template that meets something it does not expect only logs a warning."""
    yield
    if "expects_warning" in request.keywords:
        return
    found = [
        r.getMessage()
        for r in caplog.get_records("call")
        if r.levelno >= logging.WARNING and r.name.startswith(("homeassistant.", "blueprints."))
    ]
    assert not found, found


@pytest.fixture
def presence(make_room):
    async def _make(settings=MODES, *more, **kwargs):
        return await make_room(BP, settings, *more, **kwargs)

    return _make


def locked(room) -> bool:
    return room.hass.states.get(TIMER).state == "active"


async def by_automation(room, service, **data):
    """Another automation, started by something else, switches the lamp."""
    context = Context(parent_id="01ANOTHERAUTOMATION0000000")
    await room.hass.services.async_call("light", service, {"entity_id": LIGHT, **data}, context=context)
    await room.settle()


# ---------------------------------------------------------------- normal


async def test_on_when_somebody_comes_and_off_when_empty(presence):
    room = await presence()
    await room.motion(True)
    assert room.is_on and room.pct == 60
    await room.wait(600)
    assert room.is_on
    await room.motion(False)
    await room.wait(EMPTY - 1)
    assert room.is_on
    await room.wait(2)
    assert not room.is_on
    assert room.lamp.commands == ["on", "off"] and not locked(room)


async def test_new_motion_starts_the_empty_time_again(presence):
    room = await presence()
    for _ in range(5):
        await room.motion(True)
        await room.wait(5)
        await room.motion(False)
        await room.wait(EMPTY - 5)
    assert room.is_on and room.lamp.commands == ["on"]


@pytest.mark.parametrize(("lux", "on"), [(0, True), (19.9, True), (20, False), (500, False)])
async def test_only_when_dark(presence, lux, on):
    room = await presence(daylight=lux)
    await room.motion(True)
    assert room.is_on == on


async def test_gets_dark_while_somebody_is_there(presence):
    room = await presence(daylight=100)
    await room.motion(True)
    await room.wait(600)
    assert not room.is_on
    await room.set_daylight(10)
    assert room.is_on


async def test_gets_dark_in_an_empty_room(presence):
    room = await presence(daylight=100)
    await room.set_daylight(10)
    await room.wait(10)
    assert not room.lamp.commands


async def test_gets_light_while_the_lamp_is_on(presence):
    """The lamp may light up its own sensor, so daylight never turns it off."""
    room = await presence()
    await room.motion(True)
    for lux in (100, 500, 5, 1000):
        await room.set_daylight(lux)
        await room.wait(400)
        assert room.is_on
    assert room.lamp.commands == ["on"]


async def test_never_blinks(presence):
    """The lamp changes the light sensor; that must not start anything."""
    for lag in (0.5, 3):
        room = await presence(lux_lag=lag) if lag == 0.5 else room
        for _ in range(4):
            await room.motion(True)
            await room.wait(30)
            await room.motion(False)
            await room.wait(EMPTY + 60)
    assert room.lamp.commands == ["on", "off"] * 8


async def test_without_light_sensor_always_dark(presence):
    room = await presence(BASE, daylight=5000)
    await room.motion(True)
    assert room.is_on


async def test_lamp_already_on_keeps_its_brightness(presence):
    room = await presence()
    await by_automation(room, "turn_on", brightness_pct=5)
    await room.motion(True)
    await room.wait(5)
    assert room.pct == 5
    await room.motion(False)
    await room.wait(EMPTY + 1)
    assert not room.is_on


async def test_lamp_lit_by_automation_in_empty_room_stays(presence):
    """Nobody came, so this is not ours to turn off."""
    room = await presence()
    await by_automation(room, "turn_on")
    await room.set_daylight(500)
    await room.set_daylight(5)
    await room.wait(3600)
    assert room.is_on


async def test_zero_delay(presence):
    room = await presence({**MODES, "empty_delay": 0})
    await room.motion(True)
    assert room.is_on
    await room.motion(False)
    await room.wait(1)
    assert not room.is_on


@pytest.mark.parametrize("gap", [0.5, 1, 2, 2.9, 3.1, 10])
async def test_coming_back_just_after_the_lamp_went_off(presence, gap):
    """The light sensor still shows the light of the lamp at that moment."""
    room = await presence(lux_lag=3)
    await room.motion(True)
    await room.wait(60)
    await room.motion(False)
    await room.wait(EMPTY, step=0.1)
    assert not room.is_on
    await room.wait(gap, step=0.1)
    await room.motion(True)
    await room.wait(4, step=0.1)
    assert room.is_on


async def test_short_pulse(presence):
    room = await presence()
    await room.motion(True)
    await room.motion(False)
    assert room.is_on
    await room.wait(EMPTY + 1)
    assert not room.is_on


async def test_two_sensors(presence):
    room = await presence(TWO_SENSORS)
    await room.motion(True, MOTION)
    await room.wait(5)
    await room.motion(True, MOTION_2)
    await room.motion(False, MOTION)
    await room.wait(EMPTY * 3)
    assert room.is_on
    await room.motion(False, MOTION_2)
    await room.wait(EMPTY - 1)
    assert room.is_on
    await room.wait(2)
    assert not room.is_on and room.lamp.commands == ["on", "off"]


async def test_two_sensors_at_the_same_moment(presence):
    room = await presence(TWO_SENSORS)
    room.hass.states.async_set(MOTION, "on")
    room.hass.states.async_set(MOTION_2, "on")
    await room.settle()
    assert room.is_on


# ---------------------------------------------------------------- sun, daylight, colour

SUN = {**BASE, "dark_by_sun": True, "sun_below": -2}


@pytest.mark.parametrize(("elevation", "on"), [(-20, True), (-2.1, True), (-2, False), (30, False)])
async def test_by_the_sun(presence, elevation, on):
    room = await presence(SUN)
    await room.set_sun(elevation, False)
    await room.motion(True)
    assert room.is_on == on


async def test_sun_sets_while_somebody_is_there(presence):
    room = await presence(SUN)
    await room.set_sun(10, False)
    await room.motion(True)
    await room.wait(60)
    assert not room.is_on
    await room.set_sun(-3, False)
    assert room.is_on


async def test_sun_takes_over_when_the_light_sensor_is_gone(presence):
    room = await presence({**SUN, "lux_sensor": LUX}, daylight=5)
    await room.set_sun(40, False)
    await room.set_state(LUX, "unavailable")
    await room.motion(True)
    assert not room.is_on


DAYLIGHT = {
    **BASE, "daylight_sensor": "sensor.outdoor", "daylight_low": 10, "daylight_high": 80,
    "daylight_low_brightness": 3, "daylight_high_brightness": 30,
}


@pytest.mark.parametrize(
    ("lux", "pct"), [("0", 3), ("10", 3), ("45", 16), ("80", 30), ("9000", 30), ("unavailable", 60), ("unknown", 60)]
)
async def test_brightness_follows_daylight(presence, lux, pct):
    room = await presence(DAYLIGHT)
    await room.set_state("sensor.outdoor", lux)
    await room.motion(True)
    assert abs(room.pct - pct) <= 1


async def test_brightness_can_go_the_other_way(presence):
    room = await presence({**DAYLIGHT, "daylight_low_brightness": 90, "daylight_high_brightness": 10})
    await room.set_state("sensor.outdoor", "80")
    await room.motion(True)
    assert room.pct == 10


@pytest.mark.parametrize("use", [True, False])
async def test_colour_temperature(presence, use):
    room = await presence({**BASE, "use_colour_temperature": use, "colour_temperature": 2700})
    await room.motion(True)
    assert room.lamp.calls[0][2].get("color_temp_kelvin") == (2700 if use else None)


# ---------------------------------------------------------------- wall switch


@pytest.mark.parametrize("after", [0.1, 0.5, 2, 4.9, 5.1, 60])
@pytest.mark.parametrize("lag", [0.1, 3])
@pytest.mark.parametrize("delay", [0.5, 2])
async def test_press_off_stays_off(presence, after, lag, delay):
    """The garage, 7 December: pressed off, the room got dark, and it came back on."""
    room = await presence({**MODES, "empty_delay": delay}, lux_lag=lag)
    await room.motion(True)
    await room.wait(after, step=0.1)
    await room.press(seen=False)
    await room.wait(LOCK - 5)
    assert not room.is_on and locked(room)


@pytest.mark.parametrize("daylight", [5, 200, 500])
async def test_press_on_stays_on_and_then_turns_off(presence, daylight):
    room = await presence(daylight=daylight)
    await room.press(seen=False)
    assert locked(room)
    await room.motion(True)
    await room.wait(60)
    await room.motion(False)
    await room.wait(LOCK - 70)
    assert room.is_on
    await room.wait(20)
    assert not room.is_on and not room.lamp.commands[:-1]


async def test_press_on_wins_over_motion(presence):
    """Whatever the lamp lands in after the press is kept: no new brightness."""
    room = await presence()
    await room.press(seen=False)
    await room.motion(True)
    await room.wait(60)
    assert room.lamp.commands == []


async def test_lock_ends_while_somebody_is_there(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await room.press(seen=False)  # off
    await room.wait(LOCK + 600)
    assert not room.is_on and not locked(room)
    await room.set_daylight(500)
    await room.set_daylight(5)
    assert not room.is_on, "switched off by hand while somebody is there"
    await room.motion(False)
    await room.wait(5)
    await room.motion(True)
    assert room.is_on


async def test_lock_ends_just_after_the_room_got_empty(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await room.press(seen=False)
    await room.wait(10)
    await room.press(seen=False)  # on, locked
    await room.wait(LOCK - 30)
    await room.motion(False)
    await room.wait(60)
    assert room.is_on and not locked(room)
    await room.wait(EMPTY - 59)
    assert not room.is_on


async def test_new_press_starts_the_lock_again(presence):
    room = await presence()
    await room.press(seen=False)
    await room.wait(LOCK - 60)
    await room.press(seen=False)
    await room.wait(LOCK - 60)
    await room.motion(True)
    assert not room.is_on and locked(room)


async def test_double_press(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await room.press(seen=False)
    await room.wait(0.1, step=0.1)
    await room.press(seen=False)
    await room.wait(600)
    assert room.is_on and room.lamp.commands == ["on"]


async def test_ending_the_lock_by_hand(presence):
    """Cancelling the timer gives the room back to the sensor."""
    room = await presence()
    await room.press(seen=False)
    await room.wait(EMPTY + 5)
    await room.hass.services.async_call("timer", "cancel", {"entity_id": TIMER})
    await room.settle()
    assert not room.is_on


@pytest.mark.parametrize("states", [("on", "off"), ("2026-12-14T20:00:01+00:00", "2026-12-14T20:00:02+00:00")])
async def test_wall_switch_input_locks(presence, states):
    """The press reaches the lamp through another automation."""
    room = await presence({**MODES, "wall_switches": [BUTTON]})
    await room.motion(True)
    await room.wait(60)
    for state in states:
        await room.set_state(BUTTON, state)
    await by_automation(room, "turn_off")
    await room.wait(LOCK - 5)
    assert not room.is_on and locked(room)


async def test_wall_switch_input_coming_back_is_not_a_press(presence):
    room = await presence({**MODES, "wall_switches": [BUTTON]})
    for state in ("unavailable", "off", "unknown", "off"):
        await room.set_state(BUTTON, state)
    assert not locked(room)


@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
async def test_switched_in_the_app_counts_as_a_press(presence, service):
    room = await presence(lamp_on=service == "turn_off")
    user = MockUser(is_owner=True).add_to_hass(room.hass)
    await room.hass.services.async_call(
        "light", service, {"entity_id": LIGHT}, context=Context(user_id=user.id)
    )
    await room.settle()
    assert locked(room)


async def test_dimmed_in_the_app_counts_as_a_press(presence):
    room = await presence()
    user = MockUser(is_owner=True).add_to_hass(room.hass)
    await room.motion(True)
    await room.wait(60)
    await room.hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "brightness_pct": 15}, context=Context(user_id=user.id)
    )
    await room.settle()
    assert locked(room)
    await room.motion(False)
    await room.wait(EMPTY * 3)
    assert room.is_on and room.pct == 15


# ---------------------------------------------------------------- other automations


@pytest.mark.parametrize("lag", [0.1, 3])
async def test_good_night_is_respected(presence, lag):
    """Off by another automation: stays off until the room was empty and somebody comes."""
    room = await presence(lux_lag=lag)
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(3600)
    assert not room.is_on and not locked(room)
    await room.motion(False)
    await room.wait(5)
    await room.motion(True)
    assert room.is_on


async def test_good_night_also_turns_off_the_dim_light(presence):
    """The lamp going out makes the room dark. That is not nightfall."""
    room = await presence()
    await room.flag("guests", True)
    await room.wait(600)
    await by_automation(room, "turn_off")
    await room.wait(600)
    assert not room.is_on
    await room.motion(True)
    assert room.pct == 40


async def test_good_night_with_two_sensors(presence):
    """Walking from one sensor to the other is not a new arrival."""
    room = await presence(TWO_SENSORS)
    await room.motion(True, MOTION)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.motion(True, MOTION_2)
    await room.wait(60)
    assert not room.is_on


@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
async def test_automation_started_by_the_clock_is_not_a_press(presence, service):
    """Such a run has no parent, exactly like a press on the wall."""
    clock = {
        "triggers": {"trigger": "time", "at": "12:10:00"},
        "actions": {"action": f"light.{service}", "target": {"entity_id": LIGHT}},
    }
    room = await presence(MODES, clock, lamp_on=service == "turn_off")
    await room.wait(11 * 60, step=1)
    assert room.is_on == (service == "turn_on")
    assert not locked(room)


async def test_script_started_by_a_person_is_not_a_press(presence):
    """Good night from the dashboard: coming back for water must give light."""
    script = {"good_night": {"sequence": [{"action": "light.turn_off", "target": {"entity_id": LIGHT}}]}}
    room = await presence(MODES, scripts=script)
    user = MockUser(is_owner=True).add_to_hass(room.hass)
    await room.motion(True)
    await room.wait(60)
    await room.hass.services.async_call("script", "good_night", {}, context=Context(user_id=user.id))
    await room.settle()
    assert not room.is_on and not locked(room)


async def test_lamp_flashed_by_the_alarm_is_not_a_press(presence):
    alarm = {
        "triggers": {"trigger": "event", "event_type": "alarm"},
        "actions": [
            {"repeat": {"count": 6, "sequence": [
                {"action": "light.toggle", "target": {"entity_id": LIGHT}},
                {"delay": 1},
            ]}},
        ],
    }
    room = await presence(MODES, alarm)
    room.hass.bus.async_fire("alarm")
    await room.settle()
    await room.wait(10)
    assert len(room.lamp.commands) >= 6 and not locked(room)


# ---------------------------------------------------------------- pause, always on, dim


async def test_pause(presence):
    room = await presence()
    await room.flag("pause", True)
    await room.motion(True)
    await room.wait(60)
    assert not room.lamp.commands
    await room.flag("pause", False)
    assert not room.is_on, "somebody sleeps here: the end of a pause must not turn the light on"
    await room.motion(False)
    await room.motion(True)
    assert room.is_on


async def test_pause_wins_over_always_on_and_dim(presence):
    room = await presence()
    await room.flag("pause", True)
    await room.flag("always", True)
    await room.flag("guests", True)
    await room.wait(60)
    assert not room.lamp.commands
    await room.flag("pause", False)
    assert room.pct == 80


async def test_pause_ends_in_an_empty_room(presence):
    room = await presence()
    await room.motion(True)
    await room.flag("pause", True)
    await room.motion(False)
    await room.wait(600)
    assert room.is_on
    await room.flag("pause", False)
    assert not room.is_on


@pytest.mark.parametrize("daylight", [5, 5000])
async def test_always_on(presence, daylight):
    room = await presence(daylight=daylight)
    await room.flag("always", True)
    assert room.pct == 80
    await room.motion(True)
    await room.wait(60)
    await room.motion(False)
    await room.wait(1000)
    assert room.pct == 80 and room.lamp.commands == ["on"]
    await room.flag("always", False)
    assert not room.is_on


async def test_always_on_ends_while_somebody_is_there(presence):
    room = await presence()
    await room.flag("always", True)
    await room.motion(True)
    await room.flag("always", False)
    assert room.pct == 60


async def test_press_wins_over_always_on(presence):
    room = await presence()
    await room.press(seen=False)
    await room.press(seen=False)  # off
    await room.flag("always", True)
    await room.motion(True)
    await room.wait(LOCK - 10)
    assert not room.is_on
    await room.wait(20)
    assert room.pct == 80


async def test_dim_light(presence):
    room = await presence()
    await room.flag("guests", True)
    assert room.pct == 10
    await room.motion(True)
    assert room.pct == 40
    await room.motion(False)
    await room.wait(EMPTY - 1)
    assert room.pct == 40
    await room.wait(2)
    assert room.is_on and room.pct == 10
    await room.flag("guests", False)
    assert not room.is_on


async def test_dim_light_ends_while_somebody_is_there(presence):
    room = await presence()
    await room.flag("guests", True)
    await room.motion(True)
    await room.wait(10)
    await room.flag("guests", False)
    assert room.pct == 60
    await room.motion(False)
    await room.wait(EMPTY + 1)
    assert not room.is_on


async def test_dim_light_only_when_dark(presence):
    room = await presence(daylight=500)
    await room.flag("guests", True)
    await room.motion(True)
    await room.motion(False)
    await room.wait(300)
    assert not room.lamp.commands
    await room.set_daylight(10)
    assert room.pct == 10
    await room.wait(3600, step=5)
    assert room.lamp.commands == ["on"], "the lamp's own light is not daylight"
    await room.set_daylight(400)
    await room.wait(60)
    assert room.is_on, "only a short flash of sunlight so far"
    await room.wait(300)
    assert not room.is_on


async def test_dim_light_by_the_sun(presence):
    room = await presence({**SUN, "dim_when": ["input_boolean.guests"], "dim_brightness": 10})
    await room.set_sun(10, False)
    await room.flag("guests", True)
    await room.wait(EMPTY)
    assert not room.is_on
    await room.set_sun(-3, False)
    assert room.pct == 10
    await room.set_sun(-1, True)
    assert not room.is_on


async def test_press_wins_over_dim_light(presence):
    room = await presence()
    await room.flag("guests", True)
    await room.wait(60)
    await room.press(seen=False)
    await room.motion(True)
    await room.motion(False)
    await room.wait(LOCK - 10)
    assert not room.is_on
    await room.wait(20)
    assert room.pct == 10


# ---------------------------------------------------------------- things that go wrong


async def test_sensor_goes_away_while_somebody_is_there(presence):
    room = await presence()
    await room.motion(True)
    await room.set_state(MOTION, "unavailable")
    await room.wait(3600, step=5)
    assert room.is_on
    await room.motion(False)
    await room.wait(EMPTY + 1)
    assert not room.is_on


async def test_sensor_blip_after_good_night(presence):
    """Somebody sleeps, and the sensor drops out: the light must not turn on."""
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(10)
    for gone in ("unavailable", "unknown"):
        await room.set_state(MOTION, gone)
        await room.wait(1)
        await room.motion(True)
        await room.wait(60)
        assert not room.is_on


async def test_light_sensor_goes_away(presence):
    room = await presence(daylight=500)
    await room.set_state(LUX, "unavailable")
    await room.motion(True)
    assert room.is_on, "better light than darkness"


async def test_lamp_is_offline(presence):
    room = await presence()
    room.lamp.set_available(False)
    await room.motion(True)
    await room.wait(60)
    assert not room.lamp.commands


async def test_lamp_comes_back_on_in_an_empty_room(presence):
    room = await presence()
    room.lamp.set_available(False)
    room.lamp._attr_is_on = True
    await room.wait(60)
    room.lamp.set_available(True)
    await room.wait(EMPTY + 5)
    assert not room.is_on


async def test_lost_command_is_repeated(presence):
    room = await presence()
    room.lamp.ignore = 1
    await room.motion(True)
    assert not room.is_on
    await room.wait(11)
    assert room.is_on and room.lamp.commands == ["on", "on"]


@pytest.mark.expects_warning
async def test_dead_lamp_is_reported(presence, caplog):
    room = await presence()
    room.lamp.ignore = 2
    await room.motion(True)
    await room.wait(25)
    assert not room.is_on and len(room.lamp.commands) == 2
    [report] = [r for r in caplog.records if r.name == "blueprints.presence_light"]
    assert report.levelno == logging.WARNING and "light.lamp did not react" in report.getMessage()


async def test_press_while_waiting_for_a_lost_command(presence):
    """The command got lost, the person presses instead: the light stays on.

    Within 5 seconds of a command Home Assistant cannot tell the press from a late
    answer, so there is no lock, and the light gets the brightness of the room."""
    room = await presence()
    room.lamp.ignore = 1
    await room.motion(True)
    await room.wait(3)
    await room.press(seen=False)
    await room.wait(60)
    assert room.is_on and room.pct == 60


@pytest.mark.parametrize("after", [0.5, 3, 7])
async def test_press_off_is_never_sent_again(presence, after):
    """The light came on, but not as bright as asked for, and is pressed off."""
    room = await presence()
    real = room.lamp.async_turn_on

    async def wrong_brightness(**kwargs):
        await real(**{**kwargs, "brightness": 30})

    room.lamp.async_turn_on = wrong_brightness
    await room.motion(True)
    await room.wait(after)
    await room.press(seen=False)
    await room.wait(60)
    assert not room.is_on and room.lamp.commands == ["on"]


# ---------------------------------------------------------------- restart


@pytest.mark.parametrize("somebody", [True, False])
async def test_restart_with_the_lamp_on(presence, somebody):
    room = await presence(booting=True, lamp_on=True)
    room.hass.states.async_set(MOTION, "on" if somebody else "off")
    await room.boot()
    await room.wait(EMPTY + 5)
    assert room.is_on == somebody
    if somebody:
        await room.motion(False)
        await room.wait(EMPTY + 1)
        assert not room.is_on


async def test_restart_and_the_sensor_is_slow(presence):
    room = await presence(booting=True, lamp_on=True)
    room.hass.states.async_set(MOTION, "unavailable")
    await room.boot()
    await room.wait(90)
    await room.motion(False)
    await room.wait(EMPTY - 1)
    assert room.is_on
    await room.wait(2)
    assert not room.is_on


def saved(hass, *states) -> None:
    """The states that Home Assistant saved before the restart."""
    known = {s.entity_id: restore_state.StoredState(s, None, dt_util.utcnow()) for s in states}
    restore_state.async_get(hass).async_get_stored_state = known.get


def turned_off_on_purpose() -> State:
    return State(TIMER, "paused", {"duration": "0:30:00", "remaining": "0:30:00", "editable": False})


@pytest.mark.parametrize("sensor", ["on", "unavailable"])
@pytest.mark.parametrize("lux_first", [True, False, None])
async def test_restart_does_not_wake_anybody(hass, presence, sensor, lux_first):
    """Good night is remembered, also when the sensors need time to connect."""
    saved(hass, turned_off_on_purpose())
    room = await presence(booting=True)
    room.hass.states.async_set(MOTION, sensor)
    if lux_first is not None:
        room.hass.states.async_set(LUX, "unavailable")
    await room.boot()
    await room.wait(20)
    order = [(LUX, "0"), (MOTION, "on")]
    for entity_id, state in order if lux_first else reversed(order):
        await room.set_state(entity_id, state)
    await room.wait(600)
    assert not room.lamp.commands
    await room.motion(False)
    await room.wait(5)
    await room.motion(True)
    assert room.is_on


async def test_restart_when_it_got_dark_meanwhile(presence):
    room = await presence(booting=True)
    room.hass.states.async_set(MOTION, "on")
    await room.boot()
    await room.wait(5)
    assert room.is_on and room.pct == 60


@pytest.mark.parametrize("flag", ["always", "guests"])
async def test_restart_keeps_the_mode(hass, presence, flag):
    saved(hass, State(f"input_boolean.{flag}", "on"))
    room = await presence(booting=True)
    await room.boot()
    assert room.pct == (80 if flag == "always" else 10)


@pytest.mark.parametrize("minutes_left", [10, -5])
async def test_restart_keeps_the_lock(hass, presence, freezer, minutes_left):
    end = dt_util.parse_datetime(START) + timedelta(minutes=minutes_left)
    attributes = {"duration": "0:30:00", "remaining": "0:30:00", "finishes_at": end.isoformat(), "restore": True}
    saved(hass, State(TIMER, "active", attributes))
    freezer.move_to(START)
    room = await presence(booting=True, lamp_on=True)
    await room.boot()
    if minutes_left > 0:
        await room.wait(minutes_left * 60 - 10)
        assert room.is_on and locked(room)
        await room.wait(20)
    else:
        await room.wait(EMPTY + 5)
    assert not room.is_on and not locked(room)


# ---------------------------------------------------------------- devices that drop out


async def drop_out(room, seconds=0.5) -> None:
    """The lamp loses its connection for a moment."""
    room.lamp.set_available(False)
    await room.wait(seconds)
    room.lamp.set_available(True)
    await room.settle()


async def test_lamp_dropped_out_before_dusk(presence):
    room = await presence(daylight=100)
    await room.motion(True)
    await room.wait(600)
    await drop_out(room)
    await room.wait(600)
    await room.set_daylight(5)
    assert room.is_on


async def test_arrival_while_the_lamp_is_gone(presence):
    room = await presence()
    room.lamp.set_available(False)
    await room.settle()
    await room.motion(True)
    await room.wait(1)
    room.lamp.set_available(True)
    await room.settle()
    assert room.is_on


async def test_lamp_returns_after_good_night(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await drop_out(room, 30)
    await room.wait(600)
    assert not room.is_on


async def test_lamp_connects_after_the_sensor(presence):
    room = await presence(booting=True, daylight=100)
    room.lamp.set_available(False)
    room.hass.states.async_set(MOTION, "on")
    await room.boot()
    await room.wait(5)
    room.lamp.set_available(True)
    await room.wait(600)
    await room.set_daylight(5)
    assert room.is_on


@pytest.mark.parametrize("motion_first", [True, False])
async def test_sensors_reconnect_after_good_night(presence, motion_first):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(3600, step=5)
    await room.set_state(MOTION, "unavailable")
    await room.set_state(LUX, "unavailable")
    await room.wait(10)
    order = [(MOTION, "on"), (LUX, "0")]
    for entity_id, state in order if motion_first else reversed(order):
        await room.set_state(entity_id, state)
    await room.wait(60)
    assert not room.is_on


# ---------------------------------------------------------------- slow lamps and groups


def make_slow(room, seconds: float) -> None:
    """The lamp tells Home Assistant about a change some time after it happened."""
    lamp, wait, due = room.lamp, room.wait, []

    def set_later(on: bool) -> None:
        lamp._attr_is_on = on
        room.lamp_changed()
        due.append(room.elapsed + seconds)

    async def wait_and_report(time: float, step: float = 0.1) -> None:
        end = room.elapsed + time
        while room.elapsed < end - 1e-9:
            await wait(min(step, end - room.elapsed), step)
            if due and room.elapsed >= due[0]:
                due.clear()
                lamp.async_write_ha_state()
                await room.settle()

    lamp.set, room.wait = set_later, wait_and_report


async def test_slow_lamp_is_not_a_press(presence):
    room = await presence()
    make_slow(room, 2)
    await room.motion(True)
    await room.wait(20)
    await room.motion(False)
    assert room.is_on and not locked(room)
    await room.wait(EMPTY + 10)
    assert not room.is_on and not locked(room)


@pytest.mark.parametrize("settings", [BASE, MODES], ids=["no lux", "lux"])
@pytest.mark.parametrize("seconds", [0.2, 1])
async def test_somebody_returns_before_the_lamp_reports_off(presence, settings, seconds):
    room = await presence(settings)
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    make_slow(room, seconds)
    while "off" not in room.lamp.commands:
        await room.wait(0.1)
    await room.motion(True)
    await room.wait(60)
    assert room.is_on


async def test_somebody_returns_after_a_lost_off(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(30)
    room.lamp.ignore = 1
    await room.motion(False)
    await room.wait(EMPTY + 5)
    await room.motion(True)
    await room.wait(60)
    assert room.is_on and room.lamp.commands == ["on", "off"]


async def test_lost_command_is_not_repeated_during_a_pause(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(30)
    room.lamp.ignore = 1
    await room.motion(False)
    await room.wait(EMPTY + 3)
    await room.flag("pause", True)
    await room.wait(60)
    assert room.is_on and room.lamp.commands == ["on", "off"]


async def test_lost_dim_command_is_sent_again(presence):
    room = await presence()
    await room.flag("guests", True)
    await room.motion(True)
    assert room.pct == 40
    room.lamp.ignore = 1
    await room.motion(False)
    await room.wait(EMPTY + 30)
    assert room.pct == 10


async def test_lamp_that_reports_its_fading(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(30)
    switch = room.lamp.set

    def fade(on: bool) -> None:
        full = room.lamp._attr_brightness
        room.lamp._attr_brightness = full // 2
        room.lamp.async_write_ha_state()
        room.lamp._attr_brightness = full
        switch(on)

    room.lamp.set = fade
    await room.motion(False)
    await room.wait(EMPTY + 5)
    assert not room.is_on and not locked(room)


@pytest.mark.parametrize("other_level", [False, True])
@pytest.mark.parametrize("own", [True, False])
async def test_light_group(presence, other_level, own):
    room = await presence({**MODES, "light": "light.both"})
    second = Lamp(room)
    second._attr_name = second._attr_unique_id = "second"
    await room.hass.data["light"].async_add_entities([second])
    group = LightGroup("both", "both", [LIGHT, "light.second"], False)
    await room.hass.data["light"].async_add_entities([group])
    await room.settle()
    await room.motion(True)
    await room.wait(10)
    if other_level:
        second._attr_brightness = 80
        second.async_write_ha_state()
        await room.wait(10)
    if own:
        await room.motion(False)
        await room.wait(EMPTY + 5)
    else:
        context = Context(parent_id="01ANOTHERAUTOMATION0000000")
        await room.hass.services.async_call("light", "turn_off", {"entity_id": "light.both"}, context=context)
        await room.wait(5)
    assert room.hass.states.get("light.both").state == "off" and not locked(room)


# ---------------------------------------------------------------- who switched the lamp


TURN_OFF = {"action": "light.turn_off", "target": {"entity_id": LIGHT}}


@pytest.mark.parametrize("steps", [[TURN_OFF], [{"delay": 2}, TURN_OFF], [TURN_OFF, {"delay": 8}]])
async def test_script_started_by_a_person(hass, presence, steps):
    room = await presence(scripts={"good_night": {"sequence": steps}})
    user = MockUser(is_owner=True).add_to_hass(hass)
    await room.motion(True)
    await room.wait(60)
    await hass.services.async_call("script", "good_night", {}, context=Context(user_id=user.id), blocking=False)
    await room.settle()
    await room.wait(20)
    assert not room.is_on and not locked(room)


@pytest.mark.parametrize(("delay", "only_inputs"), [(0, False), (2, False), (8, True)])
async def test_automation_started_by_the_clock(presence, delay, only_inputs):
    """Its run has no parent, so it looks like a press when it waits too long."""
    clock = {
        "triggers": {"trigger": "time", "at": "12:10:00"},
        "actions": [{"delay": delay}, TURN_OFF],
    }
    room = await presence({**MODES, "only_wall_switches": only_inputs}, clock, lamp_on=True)
    await room.wait(595)
    make_slow(room, 0.5)
    await room.wait(30)
    assert not room.is_on and not locked(room)


async def test_only_wall_switches(hass, presence):
    """Hue scenes and the Hue app look like a press, unless only the inputs count."""
    room = await presence({**MODES, "wall_switches": [BUTTON], "only_wall_switches": True})
    await room.motion(True)
    await room.wait(60)
    room.lamp.set(False)
    await room.wait(5)
    assert not locked(room)
    await room.press()
    assert room.is_on and locked(room)


async def test_only_wall_switches_still_counts_a_person_in_the_app(hass, presence):
    room = await presence({**MODES, "wall_switches": [BUTTON], "only_wall_switches": True})
    user = MockUser(is_owner=True).add_to_hass(hass)
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT}, context=Context(user_id=user.id))
    await room.settle()
    assert locked(room)


async def test_first_press_of_an_event_entity(presence):
    room = await presence({**MODES, "wall_switches": ["event.switch"]})
    await room.set_state("event.switch", "unknown")
    assert not locked(room)
    await room.set_state("event.switch", "2026-12-14T20:00:01+00:00")
    assert locked(room)


async def test_dimming_on_the_wall(presence):
    room = await presence({**TWO_SENSORS, "wall_switches": [BUTTON]})
    await room.flag("guests", True)
    await room.motion(True)
    await room.wait(60)
    await room.set_state(BUTTON, "on")
    room.lamp._attr_brightness = 200
    room.lamp.async_write_ha_state()
    await room.set_state(BUTTON, "off")
    await room.motion(True, MOTION_2)
    await room.wait(60)
    assert room.pct == 78


# ---------------------------------------------------------------- turned off on purpose


@pytest.mark.parametrize("seconds", [1, 4, 9, 60])
@pytest.mark.parametrize("kind", ["automation", "script"])
async def test_exit_soon_after_coming_in(presence, seconds, kind):
    """Through the hall and out: the light must not come on again behind you."""
    leave = {"triggers": {"trigger": "event", "event_type": "leave"}, "actions": TURN_OFF}
    if kind == "script":
        leave["actions"] = {"action": "script.leave"}
    room = await presence(MODES, leave, scripts={"leave": {"sequence": [TURN_OFF]}})
    await room.motion(True)
    await room.wait(seconds)
    room.hass.bus.async_fire("leave")
    await room.settle()
    assert not room.is_on
    await room.wait(60)
    assert not room.is_on and not locked(room)


@pytest.mark.parametrize("steps", [1, 2])
async def test_good_night_with_guests(presence, steps):
    """The light sensor sees the lamp go off, at once or in steps."""
    room = await presence(lux_lag=5)
    await room.flag("guests", True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(1)
    if steps == 2:
        await room.set_state(LUX, "40")
    await room.wait(60)
    assert not room.is_on


async def test_second_sensor_after_good_night(presence):
    room = await presence(TWO_SENSORS)
    await room.flag("guests", True)
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.motion(True, MOTION_2)
    await room.wait(5)
    assert not room.is_on


async def test_off_after_a_pause_stays_off(presence):
    room = await presence()
    await room.flag("pause", True)
    await room.motion(True)
    await room.wait(600)
    await room.flag("pause", False)
    await room.wait(60)
    await room.set_state(LUX, "unavailable")
    await room.wait(5)
    await room.set_state(LUX, "5")
    assert not room.is_on


@pytest.mark.expects_warning
async def test_press_while_the_lamp_does_not_react(presence):
    room = await presence({**TWO_SENSORS, "wall_switches": [BUTTON]})
    room.lamp.ignore = 2
    await room.motion(True)
    for _ in range(6):
        await room.set_state(BUTTON, "on")
        await room.wait(0.5)
        await room.set_state(BUTTON, "off")
        await room.wait(0.5)
    await room.wait(30)
    assert locked(room)


# ---------------------------------------------------------------- saving the automation


async def reload(room, settings) -> None:
    """Save the automation, as the editor does. Other automations can follow in a list."""
    pairs = settings if isinstance(settings, list) else [settings]
    configs = [
        pair if "actions" in pair else {"id": "t0", "alias": "t0", "use_blueprint": {"path": BP, "input": pair}}
        for pair in pairs
    ]
    # An unchanged automation is not loaded again.
    configs[0]["description"] = f"saved at {room.elapsed}"
    with patch("homeassistant.config.load_yaml_config_file", return_value={"automation": configs}, autospec=True):
        await room.hass.services.async_call("automation", "reload", {}, blocking=True)
        await room.settle()


@pytest.mark.parametrize("seconds_left", [10, 100])
async def test_saved_during_the_countdown(presence, seconds_left):
    room = await presence()
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    await room.wait(EMPTY - seconds_left)
    await reload(room, {**MODES, "brightness": 70})
    await room.wait(seconds_left + 61)  # checked once a minute
    assert not room.is_on
    await room.wait(5)
    await room.motion(True)
    assert room.pct == 70


async def test_saved_after_good_night(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await reload(room, {**MODES, "brightness": 70})
    await room.wait(600)
    assert not room.is_on


async def test_saved_while_locked(presence):
    room = await presence()
    await room.motion(True)
    await room.press(seen=False)
    assert locked(room)
    await reload(room, {**MODES, "brightness": 70})
    await room.wait(600)
    assert not room.is_on and locked(room)


async def test_good_night_and_arrival_right_after_saving(presence):
    """The room that became empty before the save must not block the next person."""
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await room.motion(False)
    await reload(room, {**MODES, "brightness": 70})
    await room.wait(20)
    await by_automation(room, "turn_off")
    await room.wait(20)
    await room.motion(True)
    assert room.is_on and not locked(room)


async def test_save_continues_the_countdown(presence):
    room = await presence({**MODES, "empty_delay": 10})
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    await room.wait(8 * 60)
    await reload(room, {**MODES, "empty_delay": 10, "brightness": 70})
    await room.wait(90)
    assert room.is_on
    await room.wait(91)  # checked once a minute
    assert not room.is_on


async def test_light_from_another_automation_in_an_empty_room_stays(presence):
    room = await presence()
    await room.wait(3600, step=5)
    await by_automation(room, "turn_on")
    await room.wait(3600, step=5)
    assert room.is_on


async def test_restart_and_the_lamp_is_slow(presence):
    room = await presence(booting=True, lamp_on=True)
    room.lamp.set_available(False)
    await room.boot()
    await room.wait(60)
    room.lamp.set_available(True)
    await room.settle()
    assert room.is_on
    await room.wait(EMPTY)
    assert not room.is_on


# ---------------------------------------------------------------- found by the random days


@pytest.mark.parametrize(("flag", "pct"), [("always", 80), ("guests", 10)])
async def test_mode_turned_on_during_a_pause(presence, flag, pct):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(5)
    await room.flag("pause", True)
    await room.motion(False)
    await room.flag(flag, True)
    await room.wait(60)
    assert not room.is_on
    await room.flag("pause", False)
    assert room.is_on and room.pct == pct


async def test_guest_light_at_dusk_after_the_lamp_was_used_by_day(presence):
    room = await presence(daylight=300)
    await room.flag("guests", True)
    await room.press(seen=False)
    await room.wait(LOCK + 60, step=5)
    assert not room.is_on
    await room.set_daylight(5)
    await room.wait(10)
    assert room.is_on and room.pct == 10


# ---------------------------------------------------------------- found by inserting faults


async def test_cancelling_the_timer_hands_the_light_back(hass, presence):
    """Somebody is there after good night, and ends it on the dashboard."""
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(10)
    assert not room.is_on
    await hass.services.async_call("timer", "cancel", {"entity_id": TIMER})
    await room.settle()
    assert room.is_on


async def test_saved_while_one_sensor_is_gone(presence):
    """Nobody knows whether the room is empty, so the light stays on."""
    room = await presence(TWO_SENSORS)
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    await room.set_state(MOTION_2, "unavailable")
    await reload(room, {**TWO_SENSORS, "brightness": 70})
    await room.wait(EMPTY + 120)
    assert room.is_on


async def test_only_wall_switches_and_a_quick_change(presence):
    """The Hue app turns the light off right after it came on."""
    room = await presence({**MODES, "wall_switches": [BUTTON], "only_wall_switches": True})
    await room.motion(True)
    await room.wait(2)
    room.lamp.set(False)
    await room.wait(2)
    assert not locked(room)


async def test_script_that_dims_is_not_a_press(hass, presence):
    dim = {"action": "light.turn_on", "target": {"entity_id": LIGHT}, "data": {"brightness_pct": 30}}
    room = await presence(scripts={"cosy": {"sequence": [dim]}})
    user = MockUser(is_owner=True).add_to_hass(hass)
    await room.motion(True)
    await room.wait(60)
    await hass.services.async_call("script", "cosy", {}, context=Context(user_id=user.id))
    await room.settle()
    assert room.pct == 30 and not locked(room)


async def guests_have_left_and_the_lamp_is_slow(presence):
    """The automation is busy: it waits for the lamp to become dim."""
    room = await presence(TWO_SENSORS)
    await room.flag("guests", True)
    await room.motion(True)
    await room.wait(30)
    assert room.pct == 40
    room.lamp.ignore = 1
    await room.motion(False)
    await room.wait(EMPTY + 3)
    assert room.pct == 40 and room.lamp.commands == ["on", "on", "on"]
    return room


async def test_two_sensors_while_the_automation_is_busy(presence):
    """Both saw the person come in. Only the last one may think it was not the first."""
    room = await guests_have_left_and_the_lamp_is_slow(presence)
    await room.motion(True)
    await room.wait(1)
    await room.motion(True, MOTION_2)
    await room.wait(30)
    assert room.pct == 40


async def test_short_motion_while_the_automation_is_busy(presence):
    """The sensor is off again before the automation gets to look at it."""
    room = await guests_have_left_and_the_lamp_is_slow(presence)
    await room.motion(True)
    await room.wait(1)
    await room.motion(False)
    await room.wait(30)
    assert room.pct == 40


async def test_one_sensor_gone_for_hours(presence):
    """It may be the one that sees the person."""
    room = await presence(TWO_SENSORS)
    await room.set_state(MOTION_2, "unavailable")
    await room.wait(3600, step=5)
    await room.motion(True)
    await room.motion(False)
    await room.wait(EMPTY + 60)
    assert room.is_on
    await room.set_state(MOTION_2, "off")
    await room.wait(EMPTY + 1)
    assert not room.is_on


async def test_light_sensor_gone_by_day(presence):
    """Somebody is there without light. A lamp that reconnects is no reason to turn it on."""
    room = await presence(daylight=300)
    await room.motion(True)
    await room.wait(60)
    await room.set_state(LUX, "unavailable")
    await drop_out(room)
    await room.wait(60)
    assert not room.is_on


# ---------------------------------------------------------------- small rules that nothing else covers


async def test_daylight_limits_that_are_the_same(presence):
    """There is nothing to scale between, so the normal brightness is used."""
    room = await presence({**MODES, "daylight_sensor": "sensor.outdoor", "daylight_low": 50, "daylight_high": 50})
    await room.set_state("sensor.outdoor", "50")
    await room.motion(True)
    assert room.pct == 60


async def test_turned_off_while_the_sensor_is_gone(presence):
    """The room may be in use, so the light does not come back by itself."""
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await room.set_state(MOTION, "unavailable")
    await room.wait(2)
    await by_automation(room, "turn_off")
    await room.motion(True)
    await room.set_daylight(500)
    await room.set_daylight(5)
    await room.wait(60)
    assert not room.is_on


async def test_always_on_turned_off_by_an_automation(presence):
    """Good night is respected in an empty room, until somebody comes."""
    room = await presence()
    await room.flag("always", True)
    await room.wait(600)
    await by_automation(room, "turn_off")
    await room.set_daylight(500)
    await room.set_daylight(5)
    assert not room.is_on
    await room.motion(True)
    assert room.pct == 80


async def test_turned_on_again_after_good_night(presence):
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_off")
    await room.wait(60)
    await by_automation(room, "turn_on")
    await room.motion(False)
    await room.wait(EMPTY + 1)
    assert not room.is_on


async def test_guests_while_somebody_is_there(presence):
    room = await presence()
    await room.motion(True)
    await room.flag("guests", True)
    assert room.pct == 40


async def test_dim_light_keeps_a_level_set_by_another_automation(presence):
    room = await presence(TWO_SENSORS)
    await room.flag("guests", True)
    await room.motion(True)
    await room.wait(60)
    await by_automation(room, "turn_on", brightness_pct=70)
    await room.motion(True, MOTION_2)
    assert room.pct == 70


async def test_dim_light_waits_for_the_empty_time(presence):
    """It gets darker just after somebody left."""
    room = await presence()
    await room.flag("guests", True)
    await room.motion(True)
    await room.motion(False)
    await room.wait(30)
    await room.set_state(LUX, "30")
    await room.set_state(LUX, "5")
    assert room.pct == 40
    await room.wait(EMPTY)
    assert room.pct == 10


async def test_light_changes_in_an_empty_room(presence):
    """Neither daylight nor dusk turns off a light that another automation turned on."""
    room = await presence()
    await room.wait(EMPTY * 2)
    await by_automation(room, "turn_on")
    await room.set_daylight(500)
    await room.wait(400)
    assert room.is_on
    await room.set_state(LUX, "5")
    await room.wait(400)
    assert room.is_on


async def test_restart_without_empty_time(presence):
    room = await presence({**MODES, "empty_delay": 0}, booting=True, lamp_on=True)
    await room.boot()
    await room.wait(5)
    assert not room.is_on


async def test_power_cut_turns_the_lamp_on_in_an_empty_room(presence):
    room = await presence()
    await room.wait(3600)
    room.lamp.set_available(False)
    room.lamp._attr_is_on = True
    await room.wait(60)
    room.lamp.set_available(True)
    await room.wait(EMPTY + 65)
    assert not room.is_on


async def test_lamp_without_dimming(presence, monkeypatch):
    monkeypatch.setattr(Lamp, "_attr_color_mode", ColorMode.ONOFF)
    monkeypatch.setattr(Lamp, "_attr_supported_color_modes", {ColorMode.ONOFF})
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    assert room.is_on and room.pct is None
    await room.flag("always", True)
    await room.wait(60)
    assert room.lamp.commands == ["on"]
    await room.flag("always", False)
    await room.motion(False)
    await room.wait(EMPTY + 1)
    assert room.lamp.commands == ["on", "off"] and not room.is_on


async def test_another_automation_while_waiting_for_a_lost_command(presence):
    room = await presence()
    room.lamp.ignore = 1
    await room.motion(True)
    await room.wait(3)
    await by_automation(room, "turn_on", brightness_pct=5)
    await room.wait(60)
    assert room.pct == 5


async def test_event_while_waiting_for_a_lost_command(presence):
    """It gets dark while the light is being turned off: the turning off is finished first."""
    room = await presence()
    await room.motion(True)
    await room.wait(60)
    await room.motion(False)
    room.lamp.ignore = 1
    await room.wait(EMPTY + 2)
    assert room.is_on
    await room.set_state(LUX, "30")
    await room.set_state(LUX, "5")
    await room.wait(20)
    assert not room.is_on


# ---------------------------------------------------------------- a wall switch that works through Home Assistant


SWITCH = ("HairingX/single_button_advanced_light_switch.yaml", {"button": BUTTON, "light": LIGHT})


@pytest.fixture(params=["presence light first", "switch first"])
def switched_room(request, make_room):
    """The press goes to our own switch blueprint, and that one controls the lamp."""

    async def _make(settings=MODES):
        pairs = [(BP, {**settings, "wall_switches": [BUTTON]}), SWITCH]
        if request.param == "switch first":
            pairs.reverse()
        return await make_room(*pairs[0], pairs[1])

    return _make


async def push(room, seconds=0.2) -> None:
    await room.set_state(BUTTON, "on")
    await room.wait(seconds, step=0.1)
    await room.set_state(BUTTON, "off")
    await room.wait(1)


async def test_indirect_press_off_stays_off(switched_room):
    room = await switched_room()
    await room.motion(True)
    await room.wait(60)
    await push(room)
    assert not room.is_on and locked(room)
    for _ in range(5):
        await room.motion(False)
        await room.wait(100)
        await room.motion(True)
        await room.wait(100)
        assert not room.is_on
    await room.motion(False)
    await room.wait(LOCK)
    await room.motion(True)
    assert room.is_on and not locked(room)


async def test_indirect_press_off_just_after_coming_in(switched_room):
    room = await switched_room()
    await room.motion(True)
    await room.wait(0.5)
    await push(room)
    await room.wait(LOCK - 10)
    assert not room.is_on and locked(room)


async def test_indirect_press_on_in_an_empty_room(switched_room):
    room = await switched_room()
    await room.wait(600)
    await push(room)
    await room.wait(LOCK - 10)
    assert room.is_on and locked(room)
    await room.wait(20)
    assert not room.is_on


async def test_indirect_hold_dims_and_stays(switched_room):
    room = await switched_room(TWO_SENSORS)
    await room.flag("guests", True)
    await room.motion(True)
    await room.wait(60)
    assert room.pct == 40
    await push(room, 2)
    level = room.pct
    assert level != 40 and locked(room)
    await room.motion(True, MOTION_2)
    await room.wait(LOCK - 10)
    assert room.pct == level
