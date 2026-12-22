# z-voice scripts

A Home Assistant integration that lets Assist voice satellites handle the everyday commands
people expect from Alexa.

Features that need more than this have their own repositories:

- [Tell Everyone](https://github.com/z-voice/tell-everyone): announcements in your own voice, and "repeat".
- [Call](https://github.com/z-voice/call): calls between satellites and family phones.

## What it adds

Commands without a room or speaker name use the room of the satellite you are talking to.

| Group | Say | What happens |
| --- | --- | --- |
| Fan speeds | "set the bedroom fan to high", "turn the fan on low", "turn the fan up" | `fan.set_percentage` with low/slow/1 = 33%, medium/half/2 = 66%, high/fast/max/3 = 100%; or `fan.increase_speed` / `decrease_speed` |
| Volume | "volume 7", "set the volume to 3", "louder", "quieter", "turn it up", "mute", "unmute" | Sets the satellite's own speaker on Alexa's 0–10 scale |
| Dimming | "dim the lights", "brighten the lights", "dim the kitchen lights" | `light.turn_on` with `brightness_step_pct` (−25 / +25). Dimming only touches lights that are on |
| Timed actions | "turn on the porch light for 10 minutes", "turn off the heater for an hour", "run the fan for 20 minutes" | Lights, switches, fans, covers and input booleans: acts now, reverts afterwards |
| Weather | "weather", "forecast", "temperature", "what's the weather", "tomorrow's forecast", "will it rain today", "how cold is it outside" | Current temperature plus the day's condition, high, low and chance of rain, from `weather.get_forecasts` |
| Time and date | "time", "what time is it", "date", "what day is it" | "It's 5:30 PM." / "It's Tuesday, December 22nd." |
| Reminders | "remind me to call mom in 20 minutes", "remind me to take the bins out at 7 pm", "what are my reminders", "cancel my reminder to call mom" | Says "Reminder: call your mom" on the same satellite at that time |
| Alarms | "wake me up at 7", "set an alarm for 6:30 on weekdays", "stop", "snooze", "what alarms do I have", "cancel my 7 am alarm" | Rings on the satellite it was set on until you say stop or snooze. Repeats on weekdays, weekends, every day or named days |
| Find my phone | "find my phone", "where's my phone", "find Sam's phone", "ring Sam's phone" | Rings a phone with the Home Assistant Companion app, even on silent |
| Media | "pause", "resume", "next song", "previous track", "what's playing", "stop playing in 30 minutes" | Controls what is playing in your room, or else elsewhere in the house |
| Moving music | "play this in the kitchen", "move the music to the bedroom", "play this in the kitchen too", "play the music everywhere" | Moves what is playing to another room, or groups speakers so it plays in both |
| Shopping list | "put milk on the grocery list", "add eggs to groceries", "what's on my shopping list", "read my grocery list" | Adds to, or reads out, your shopping to-do list |

Timers ("set a pasta timer for 12 minutes") are not here: Home Assistant already handles them.

Durations and times are understood as digits or words: "5 minutes", "an hour and a half",
"half past five", "17:30", "noon".

## Install

[![Open z-voice in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=z-voice&repository=scripts&category=integration)

1. Click the button above. It opens z-voice in the Marketplace of your own Home Assistant.
   Click **Download**, then restart Home Assistant.
2. Click this button to add the integration, tick the commands you want, and submit:

   [![Add z-voice scripts](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=z_voice)

That's all. Every command group is ticked by default; change them any time under **Configure**.

If your satellites run firmware that handles alarms or reminders on the device itself (for
example echo-dot-assist), untick **Alarms** and **Reminders** so the two don't clash.

If the first button doesn't open it, go to **Settings → Marketplace**, select **Add from link**,
enter `z-voice/scripts`, and select **Add**. The first time you use the Marketplace, Home
Assistant asks you to accept that community content isn't reviewed by the Home Assistant project.

Home Assistant 2026.11 or later has the Marketplace built in. On earlier versions (2025.8 or
later), install [HACS](https://hacs.xyz) first; the same button works there.

## Options

Open **Settings → Devices & services → z-voice → Configure** to:

- turn each command group on or off;
- change the fan speed percentages, the dim and brighten steps, how far louder and quieter
  move the volume, how long an alarm rings and how long snooze lasts;
- under **Phones**, pick each person's phone from a list of your phones' real names, and the phone
  "find my phone" rings when nobody's name is said;
- choose the weather entity, the shopping list, and the text-to-speech engine used when a
  satellite can't announce reminders itself.

Anything left empty is picked for you: the first weather entity; `todo.shopping_list` or a list
with shopping or grocery in its name; the only phone, if there is one.

## Your own phrases

To add the words your household uses, create your own file in
`<config>/custom_sentences/en/`, for example `my_phrases.yaml`, and point the sentences at a
z-voice command. Updates to z-voice never touch this file.

```yaml
language: en
intents:
  ZVoiceFanSpeed:
    data:
      - sentences:
          - "crank the {name} [fan]"
        slots:
          speed: high
  ZVoiceWeather:
    data:
      - sentences:
          - "do I need a coat"
        slots:
          day: today
          question: summary
```

Then go to **Developer tools → YAML** and reload **Conversation**, or restart. The command names
are the intent names in
[`sentences/en/z_voice.yaml`](custom_components/z_voice/sentences/en/z_voice.yaml), and the
fixed slots each one needs are shown there. If you switch a command's group off in the options,
your phrases for it stop working until you switch it back on.

## Questions Assist can't answer

For "what's 15% of 84" or general questions, no code is needed. In **Settings → Voice
assistants**, choose an AI conversation agent for your assistant and turn on **Prefer handling
commands locally**. z-voice and Home Assistant handle the commands they know, and everything
else goes to the AI.

## How it works

Home Assistant reads custom sentences only from `<config>/custom_sentences/<language>/`, not
from an integration's folder. So when z-voice starts it writes the sentences for the groups you
have switched on to `custom_sentences/en/z_voice.yaml`, and removes the file when the
integration is removed or disabled. Don't edit that file: your changes would be overwritten.
The source is [`custom_components/z_voice/sentences/en/z_voice.yaml`](custom_components/z_voice/sentences/en/z_voice.yaml).
If you already have your own file with that name, z-voice leaves it alone and logs a warning.

Custom sentences take priority over Home Assistant's built-in ones, so "pause" or "what's the
weather" are handled by z-voice when its media or weather group is on. Other built-in sentences
keep working.

Each command is also a Home Assistant intent (`ZVoiceFanSpeed`, `ZVoiceReminder` and so on), so
an LLM conversation agent that uses the Assist API can call them too.

## Things to know

- **English only**, for now.
- **Volume** needs a `media_player` on the satellite's device (a Home Assistant Voice PE has
  one), or one in the satellite's room.
- **Reminders** are spoken with `assist_satellite.announce`, then `tts.speak` on the
  satellite's speaker, then a persistent notification if neither works. They are saved, so they
  survive a restart; one that came due while Home Assistant was off is still spoken if it is
  less than 15 minutes late. A reminder asked for in the text chat, with no satellite, arrives as
  a notification.
- **Alarms** ring on the satellite they were set on with `assist_satellite.announce`, repeating
  every few seconds for up to 10 minutes. Say "stop" or "snooze" between rings. "Stop" with no
  alarm ringing pauses the music, like on an Echo. Alarms survive a restart. One set in the text
  chat, with no satellite, arrives as a single notification. "Wake me up at 7" means 7 AM.
- **Moving music** uses Music Assistant's queue transfer when the music comes from Music
  Assistant. Otherwise it starts the same stream on the other speaker and pauses the first, which
  only works when the playing speaker reports what it is playing. "Too" and "everywhere" need
  speakers of the same kind that can be grouped.
- **Timed actions and sleep timers** are not saved. If Home Assistant restarts before the time
  is up, the device stays as it is.
- **Find my phone**, Android: z-voice raises the alarm volume to its maximum
  (`command_volume_level`) and sends a notification on the alarm stream. The first time, the app
  asks for the permission it uses for Do Not Disturb. iPhone: z-voice sends a critical alert,
  which you must allow in the Companion app's notification settings. With more than one phone and
  no default chosen, z-voice asks which one and names the phones it knows. "Find Sam's phone"
  uses the phone chosen for Sam under **Phones**, then the phone Sam's person profile tracks, then
  a phone whose name contains "Sam".
- **Media**: "pause" picks a player that is playing in your room, then one playing anywhere in
  the house, then the satellite's own speaker.
- Lights, fans, switches, covers and media players must be exposed to Assist; the satellite's
  own speaker is used either way.

## Development

```sh
pip install -r requirements_test.txt
pytest
```

The tests run spoken sentences through Home Assistant's real conversation agent and check the
service calls that result.

MIT licensed.
