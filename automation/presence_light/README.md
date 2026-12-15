# Presence Light

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FHairingX%2Fha_blueprints%2Fblob%2Fmain%2Fautomation%2Fpresence_light%2Fpresence_light.yaml)

Turns a light on when somebody comes into a dark room, and off again when the room has been empty for a while. The wall switch always wins. It can control the light directly, so it also works without Home Assistant, or through another automation.

Inspired by [Blackshome's Sensor Light](https://community.home-assistant.io/t/481048). The code is written from scratch.

## Who decides

The first one that applies wins:

| | What the light does |
|---|---|
| 1. Switched by hand | Stays exactly as it is for the **lock time** (30 minutes). A new press starts the time again. On, off and dimming by a person in Home Assistant count too. |
| 2. **Pause** is on | Is left alone |
| 3. **Always on** is on | On, also by day and in an empty room |
| 4. **Dim light** is on, and it is dark | Dim in an empty room, brighter when somebody is there |
| 5. Otherwise | On when somebody comes and it is dark. Off when the room has been empty for **Turn off after** |

## The difficult cases

| What happens | What the light does |
|---|---|
| It gets dark while somebody is there | Turns on |
| It gets light while the light is on | Stays on until the room is empty. The light may shine on its own sensor, and would blink otherwise. |
| The lock ends while somebody is there | Nothing. A light that is off stays off until somebody comes into the empty room, and a light that is on turns off when the room is empty. |
| A pause ends | The same as when a lock ends. With *Always on* or *Dim light* turned on, the light does that instead. |
| Another automation turns it off ("Good night") while somebody is there | Stays off until somebody comes into the empty room. This is remembered through a restart. |
| Another automation turns it on in an empty room | Stays on until somebody has been there and left |
| A presence sensor is unavailable | Stays as it is |
| The light sensor is unavailable | Uses the sun if that is turned on. Otherwise somebody who comes in gets light, also by day. |
| Home Assistant restarts, or the automation is saved | A lock continues. Otherwise the rules above apply, and an empty room still turns dark (checked once a minute). |
| The light does not react, or not with the right brightness | One more try after 10 seconds, then a warning in the log |

## Before you start

Create one [timer helper](https://www.home-assistant.io/integrations/timer/) for each room and turn on **Restore**. Only this automation may use it. The timer is the memory of the room:

| Timer | Meaning |
|---|---|
| Active | Switched by hand. The light is left alone until the time is up. |
| Paused | Turned off on purpose. The light stays off until somebody comes into the empty room. |
| Idle | The sensors decide |

Cancel the timer to hand the light back to the sensors early.

## Inputs

| Input | Required | Description |
|---|---|---|
| Presence sensors | Yes | The room is empty when all of them are off |
| Light | Yes | One light, or a light group helper |
| Lock timer | Yes | The timer helper of the room |
| Turn off after | No | Default 2 minutes |
| Brightness | No | Default 100 % |
| Lock time | No | Default 30 minutes |
| Wall switch inputs | See description | Only listened to. Needed when the switch works through another automation, otherwise a press is not seen as a press. Recommended when the switch controls the light directly, as dimming on the wall is not seen without them. |
| Only the wall switch inputs count as a press | No | Turn on when the light is also changed from outside Home Assistant, for example by the Hue app |
| Light sensor, Dark below | No | Without a light sensor the room always counts as dark |
| Daylight above | No | Turns the *dim light* off in the morning. Must be well above what the sensor shows at night with the light on. |
| Use the sun, Dark when the sun is below | No | Used without a light sensor, or while it is unavailable |
| Daylight sensor and its four values | No | Chooses the brightness from the daylight when the light turns on |
| Colour temperature | No | Off by default |
| Pause, Always on, Dim light | No | Helpers that other automations or a dashboard switch |

## Known limits

Home Assistant does not say who changed a light. The blueprint works it out, and that has limits. All but the last one disappear when you choose the **Wall switch inputs** and turn on **Only the wall switch inputs count as a press**:

- A press within 5 seconds of a command from *another* automation works, but does not lock.
- A Hue scene or a change in the Hue app counts as a press and locks.
- An automation that starts at a fixed time and waits more than 5 seconds before it switches the light counts as a press.
- A light that takes more than 5 seconds to report a change counts as a press.
- A script that a *person* starts, and that waits more than 5 seconds before it switches the light, always counts as that person switching the light.

Also:

- A press while Home Assistant is restarting is not seen.

## Tests

The rules above are tested in [`tests/test_presence_light.py`](../../tests/test_presence_light.py), and random days in [`tests/test_presence_light_random.py`](../../tests/test_presence_light_random.py). They run in the real Home Assistant engine with a simulated room.
