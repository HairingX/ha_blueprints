"""Can other automations switch the Blackshome features on and off with a flag?"""

import pytest

from room import BUTTON, LIGHT
from test_blackshome import BP, GARAGE

GUESTS = "input_boolean.guests"
NO_BUTTON = {**GARAGE, "motion_bypass_lights_stop": [], "include_bypass": [], "include_bypass_auto_off": [], "light_transition_off": 0}

# Low light when nobody is there, brighter on motion, only while the flag is on.
GLOW = {
    **NO_BUTTON,
    "include_night_lights": "night_lights_enabled",
    "night_lights_conditions": ["entity_state_enabled"],
    "night_lights_entity_state": [GUESTS],
    "night_lights": {"entity_id": LIGHT},
    "night_time_delay": 2,
    "include_night_light_control": ["use_brightness", "if_lights_are_on_adjust_when_crossing_over"],
    "night_light_brightness": 40,
    "include_night_glow": "night_glow_enabled",
    "night_glow_lights": {"entity_id": LIGHT},
    "include_night_glow_light_control": ["use_brightness"],
    "night_glow_light_brightness": 10,
}
ALWAYS_ON = {**NO_BUTTON, "include_bypass": ["bypass_enabled_turn_on"], "motion_bypass_lights_on": [GUESTS], "light_brightness": 60}
HOLD = {**NO_BUTTON, "include_bypass": ["bypass_enabled_stop"], "motion_bypass_lights_stop": [GUESTS]}


async def flag(room, on):
    await room.hass.services.async_call("input_boolean", "turn_on" if on else "turn_off", {"entity_id": GUESTS})
    await room.settle()


async def test_glow_flag_on_in_empty_room(make_room):
    room = await make_room(BP, GLOW)
    await flag(room, True)
    await room.wait(5)
    assert room.is_on and room.pct == 10, (room.log, room.pct)


async def test_glow_brighter_on_motion_then_back(make_room):
    room = await make_room(BP, GLOW)
    await flag(room, True)
    await room.wait(5)
    await room.motion(True)
    await room.wait(30)
    assert room.pct == 40, room.log
    await room.motion(False)
    await room.wait(130)
    assert room.is_on and room.pct == 10, (room.log, room.pct)


async def test_glow_flag_off_in_empty_room(make_room):
    room = await make_room(BP, GLOW)
    await flag(room, True)
    await room.wait(5)
    await flag(room, False)
    await room.wait(130)
    assert not room.is_on, room.log


async def test_glow_flag_off_during_motion(make_room):
    room = await make_room(BP, GLOW)
    await flag(room, True)
    await room.motion(True)
    await room.wait(30)
    await flag(room, False)
    await room.wait(5)
    assert room.is_on and room.pct == 20, (room.log, room.pct)
    await room.motion(False)
    await room.wait(130)
    assert not room.is_on, room.log


@pytest.mark.parametrize("daylight", [5, 200])
async def test_always_on(make_room, daylight):
    room = await make_room(BP, ALWAYS_ON, daylight=daylight)
    await flag(room, True)
    await room.wait(5)
    assert room.is_on, room.log
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    await room.wait(600)
    assert room.is_on and room.pct == 60, (room.log, room.pct)
    await flag(room, False)
    await room.wait(130)
    assert not room.is_on, room.log


@pytest.mark.parametrize("lag", [0.5, 3.0])
async def test_hold_flag_keeps_pressed_off_light_off(make_room, lag):
    """A helper automation could raise the flag when the lamp is switched by hand."""
    room = await make_room(BP, HOLD, lux_lag=lag)
    await room.motion(True)
    await room.wait(60)
    await room.press(seen=False)
    await flag(room, True)
    await room.wait(600)
    assert not room.is_on, room.log


async def test_hold_flag_keeps_manual_light_on(make_room):
    room = await make_room(BP, HOLD, daylight=200)
    await room.press(seen=False)
    await flag(room, True)
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    await room.wait(600)
    assert room.is_on, room.log


async def test_hold_flag_released_in_empty_room(make_room):
    """After the hold ends, motion must work again."""
    room = await make_room(BP, HOLD)
    await room.motion(True)
    await room.wait(60)
    await room.press(seen=False)
    await flag(room, True)
    await room.motion(False)
    await room.wait(60)
    await flag(room, False)
    await room.wait(10)
    assert not room.is_on, room.log
    await room.motion(True)
    await room.wait(5)
    assert room.is_on, room.log
