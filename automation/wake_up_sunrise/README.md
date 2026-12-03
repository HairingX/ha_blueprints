# Wake-Up Sunrise

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FHairingX%2Fha_blueprints%2Fblob%2Fmain%2Fautomation%2Fwake_up_sunrise%2Fwake_up_sunrise.yaml)

Fades one or more lights up like a sunrise, from a dim, warm glow to bright, cooler light, and starts a Music Assistant playlist on one or more speakers.

Requires Home Assistant 2026.10 or newer and, for the music, the Music Assistant integration.

## What it does

| Step | Action |
|---|---|
| 1 | If a Sentence trigger started it and *Assist response* is set, Assist says that |
| 2 | Lights that are off are switched on at *Start brightness* and *Start colour temperature* |
| 3 | After 2 s, all lights fade to *End brightness* and *End colour temperature* over *Fade time* |
| 4 | If speakers and a playlist are set, the speakers' volume is set and the playlist starts, replacing what was queued |

Lights that are already on are not dimmed down first; they fade from where they are.

Runs in `single` mode: a new trigger while the sunrise runs is ignored, so it never jumps back to dim.

## Inputs

| Input | Default | Description |
|---|---|---|
| Triggers | - | One or more triggers, e.g. a Sentence trigger, a phone alarm sensor or a time |
| Lights | - | The lights that fade up |
| Fade time | 5 min | Time from dim to full (1-30 min) |
| Start colour temperature | 2000 K | The warm colour the lights start at |
| End colour temperature | 4000 K | The cooler colour the lights end at |
| Speakers | - | *(Music)* Music Assistant players. Leave empty for no music |
| Playlist | - | *(Music)* Music Assistant URI or exact name of the playlist |
| Volume | 15 % | *(Music)* Volume set before the music starts |
| Start brightness | 1 % | *(Advanced)* Brightness that lights which are off start at |
| End brightness | 100 % | *(Advanced)* Brightness at the end of the fade |
| Assist response | - | *(Advanced)* What Assist says when a Sentence trigger started it |

## Finding the playlist URI

In *Developer Tools → Actions*, run **Music Assistant: Get library items** with *Media type* `Playlist` and the playlist's name in *Search*, and copy its `uri` from the response. The exact name also works, but a URI cannot match the wrong playlist.

## Notes

- The fade is one transition handled by the lights themselves (for Hue, by the Hue bridge), not stepped by Home Assistant.
- Colour temperature is meant for lights that support it; set the colour temperatures within your lights' range.
- A Sentence trigger only reacts to Home Assistant's own Assist. Other conversation agents use it only when *Prefer handling commands locally* is on.
- Each speaker plays its own copy of the playlist; they are not grouped.
