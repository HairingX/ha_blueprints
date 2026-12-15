"""Random days. After every event the lamp must be what the rules say.

The expected state is worked out here from what happened in the room, without
looking at the automation, so the same mistake cannot hide in both places.
"""

import random

import pytest

from room import BUTTON, LUX, MOTION, MOTION_2
from test_presence_light import (  # noqa: F401
    BP,
    EMPTY,
    LOCK,
    TIMER,
    TURN_OFF,
    TWO_SENSORS,
    no_warnings,
    reload,
)

DARK, BRIGHT = (0, 5, 19), (300, 1000)
GOOD_NIGHT = {
    "id": "t1",
    "alias": "t1",
    "triggers": {"trigger": "event", "event_type": "good_night"},
    "actions": TURN_OFF,
}


class Expected:
    """What a person who knows the rules would expect."""

    def __init__(self, room):
        self.room = room
        self.sensors = {MOTION: False, MOTION_2: False}
        self.empty_since = -1e9
        self.flags = dict.fromkeys(("pause", "always", "guests"), False)
        self.locked_until = None
        self.by_hand = None
        self.dark = True
        self.stay_off = False  # turned off on purpose, until somebody comes in
        self.unsure_until = -1e9
        self.commands = 0
        self.on_at_nightfall = False

    @property
    def somebody(self):
        return any(self.sensors.values())

    def time_passed(self):
        """Before a new event: did the lock end in the meantime?"""
        if self.locked_until is not None and self.room.elapsed >= self.locked_until:
            if abs(self.room.elapsed - self.locked_until) < 1:
                self.unsure_until = self.room.elapsed + LOCK
            self.locked_until = None
            if not self.flags["pause"]:
                self.handed_back()

    def handed_back(self):
        """The lock or the pause is over, and the lamp is as somebody left it."""
        lamp_on = self.by_hand[0] if self.by_hand else self.room.is_on
        self.stay_off = not lamp_on and self.somebody and not self.flags["always"]

    def motion(self, sensor):
        was_empty = not self.somebody
        self.sensors[sensor] = not self.sensors[sensor]
        if not self.somebody:
            self.empty_since = self.room.elapsed
        elif was_empty and self.locked_until is None and not self.flags["pause"]:
            self.stay_off = False

    def pressed(self):
        self.locked_until = self.room.elapsed + LOCK
        self.by_hand = (self.room.is_on, self.room.pct)
        self.commands = len(self.room.lamp.commands)
        self.stay_off = False

    def flag(self, name):
        self.flags[name] = on = not self.flags[name]
        if self.locked_until is not None:
            return
        if name == "pause" and not on:
            self.by_hand = None
            self.handed_back()
        elif name != "pause" and on and not self.flags["pause"]:
            self.stay_off = False

    def good_night(self, lamp_was_on):
        self.commands = len(self.room.lamp.commands)
        if self.locked_until is not None:
            self.by_hand = (False, None)
        elif lamp_was_on and not self.flags["pause"]:
            self.stay_off = self.somebody or self.flags["always"] or self.flags["guests"]

    def check(self, note):
        room, now = self.room, self.room.elapsed
        self.time_passed()
        state = (room.is_on, room.pct)
        new_commands = len(room.lamp.commands) - self.commands
        self.commands = len(room.lamp.commands)
        info = (note, round(now), state, self.__dict__ | {"room": None}, room.log[-8:])
        if now < self.unsure_until:
            return
        if self.locked_until is not None:
            assert state == self.by_hand and not new_commands, info
        elif self.flags["pause"]:
            assert not new_commands or note[0] == "paused now", info
        elif self.stay_off:
            assert not room.is_on, info
        elif self.flags["always"]:
            assert state == (True, 80), info
        elif self.somebody and self.dark:
            assert room.is_on, info
            # A lamp that was already on keeps its brightness while somebody is there.
            if self.flags["guests"] and not self.on_at_nightfall and self.by_hand is None:
                assert room.pct == 40, info
        elif not self.somebody and now - self.empty_since > EMPTY + 15:
            if not self.flags["guests"]:
                assert not room.is_on, info
            elif self.dark:
                assert state == (True, 10), info


@pytest.mark.parametrize("seed", range(300))
async def test_random_day(make_room, seed):
    rnd = random.Random(seed)
    # Half of the rooms tell the automation about the wall switch, the others do not.
    with_input = seed % 2 == 0
    settings = TWO_SENSORS | ({"wall_switches": [BUTTON]} if with_input else {})
    room = await make_room(BP, settings, GOOD_NIGHT, lux_lag=rnd.choice([0.5, 3, 10]))
    expected = Expected(room)
    await room.wait(EMPTY + 5)
    steps = []
    last_good_night = -1e9
    events = ["motion"] * 5 + ["press", "press_quick", "daylight", "flag", "good_night", "wait"]
    events += ["lux_gone", "lamp_gone", "sensor_gone", "saved"]
    for _ in range(50):
        event = rnd.choice(events)
        note = event
        expected.time_passed()
        if event == "motion":
            sensor = rnd.choice([MOTION, MOTION_2])
            expected.motion(sensor)
            await room.motion(expected.sensors[sensor], sensor)
        elif event.startswith("press"):
            if not with_input and room.elapsed - last_good_night < 5:
                # Home Assistant cannot tell this press from the command before it.
                await room.wait(5)
                expected.time_passed()
            for _ in range(2 if event == "press_quick" else 1):
                await room.press(seen=with_input)
                expected.pressed()
            assert room.hass.states.get(TIMER).state == "active", (seed, steps, room.log[-6:])
        elif event == "good_night":
            lamp_was_on, last_good_night = room.is_on, room.elapsed
            room.hass.bus.async_fire("good_night")
            await room.settle()
            expected.good_night(lamp_was_on)
        elif event == "daylight":
            was_dark, expected.dark = expected.dark, rnd.random() < 0.6
            if expected.dark and not was_dark:
                expected.on_at_nightfall = room.is_on
            await room.set_daylight(rnd.choice(DARK if expected.dark else BRIGHT))
        elif event == "flag":
            name = rnd.choice(list(expected.flags))
            expected.flag(name)
            await room.flag(name, expected.flags[name])
            if name == "pause" and expected.flags[name]:
                note = "paused now"
                expected.commands = len(room.lamp.commands)
        elif event == "lux_gone":
            await room.set_state(LUX, "unavailable")
            await room.wait(2)
            room._publish_lux()
            await room.settle()
        elif event == "lamp_gone":
            room.lamp.set_available(False)
            await room.wait(2)
            room.lamp.set_available(True)
            await room.settle()
        elif event == "sensor_gone":
            sensor = rnd.choice([MOTION, MOTION_2])
            await room.set_state(sensor, "unavailable")
            await room.wait(2)
            await room.motion(expected.sensors[sensor], sensor)
        elif event == "saved":
            await reload(room, [settings, GOOD_NIGHT])
        if event in ("sensor_gone", "saved", "lamp_gone"):
            # The empty time starts again.
            expected.unsure_until = max(expected.unsure_until, room.elapsed + EMPTY + 15)
        steps.append((round(room.elapsed), event))
        pause = rnd.choice([0.2, 3, 4.9, 20, 60, EMPTY - 1, EMPTY + 1, 700, LOCK + 60])
        await room.wait(pause, step=5 if pause > 100 else 0.5)
        if pause >= 20:
            expected.check((note, steps[-6:]))
    # With nothing happening, the automation must come to rest.
    await room.wait(LOCK + 900, step=10)
    commands = len(room.lamp.commands)
    await room.wait(3600, step=10)
    assert len(room.lamp.commands) == commands, (seed, steps, room.log[-8:])
