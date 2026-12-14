"""What the Blackshome sensor light does when its button input is a wall switch that controls the lamp itself."""

import pytest

from room import BUTTON, LIGHT, LUX, MOTION

known_fault = pytest.mark.xfail(strict=True, raises=AssertionError, reason="Blackshome does not follow the wall switch")

BP = "Blackshome/sensor-light.yaml"
GARAGE = {
    "motion_trigger": [MOTION],
    "light_switch": {"entity_id": LIGHT},
    "include_light_control": ["use_brightness"],
    "light_transition_off": 30,
    "light_transition_on": 0,
    "time_delay": 2,
    "motion_bypass_lights_stop": [BUTTON],
    "motion_bypass_lights_on": [],
    "include_bypass_auto_off": ["bypass_auto_off_enabled_on", "bypass_auto_off_enabled_off", "bypass_auto_off_enabled_stop"],
    "include_bypass": ["bypass_enabled_stop"],
    "light_brightness": 20,
    "ambient_light_options": "ambient_light_option_enabled",
    "ambient_light_sensor": LUX,
    "ambient_light_value": 30,
    "include_ambient": "ambient_enabled",
    "bypass_auto_off_delay": 180,
    "bypass_time_delay": 0,
}


async def test_motion_turns_on_and_off(make_room):
    room = await make_room(BP, GARAGE)
    await room.motion(True)
    assert room.is_on and room.pct == 20
    await room.wait(60)
    await room.motion(False)
    await room.wait(110)
    assert room.is_on
    await room.wait(20)
    assert not room.is_on


async def test_bright_room_stays_off(make_room):
    room = await make_room(BP, GARAGE, daylight=200)
    await room.motion(True)
    await room.wait(10)
    assert not room.is_on


@known_fault
async def test_press_off_is_respected(make_room):
    """Pressed off, the room gets dark, and the lux trigger turns it on again."""
    room = await make_room(BP, GARAGE)
    await room.motion(True)
    await room.wait(60)
    await room.press()
    await room.wait(60)
    assert len([e for e in room.log if e[1] == "lamp on"]) == 1, room.log


@known_fault
async def test_missed_press_off_is_respected(make_room):
    room = await make_room(BP, GARAGE)
    await room.motion(True)
    await room.wait(60)
    await room.press(seen=False)
    await room.wait(60)
    assert len([e for e in room.log if e[1] == "lamp on"]) == 1, room.log


@known_fault
async def test_manual_on_survives_empty_room(make_room):
    room = await make_room(BP, GARAGE, daylight=200)
    await room.press()
    await room.wait(5)
    assert room.is_on
    await room.motion(True)
    await room.wait(30)
    await room.motion(False)
    await room.wait(600)
    assert room.is_on, room.log
