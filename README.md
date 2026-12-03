# EDU PICO Assistant — an AI agent that knows the whole Cytron EDU PICO V2

A Physical AI course project (SENSE → THINK → ACT → CHECK) built on a Cytron EDU PICO V2. Here the AI agent knows **every component and pin of the Cytron EDU PICO V2** and can use all of them from a ChatGPT-style web page:

> **You:** Can you turn on the light? It's dark in here.
> **SENSE** light sensor → 15 lux · **ACT** 5 RGB LEDs → warm white, brightness 0.6 · **CHECK** light sensor → 66 lux
> **Agent:** Lights are on — the light level went from about 15 to 66 lux.

## What it can do

| Ask for… | Uses |
|---|---|
| light, colours, blinking | 5 RGB LEDs (GP14), Pico on-board LED |
| sounds, alarms, whole songs | piezo buzzer (GP21; audio switch on **BUZZER**): up to 60 s, plays in the background. 12 songs in `songs.py` (Happy Birthday, Twinkle Twinkle, Jingle Bells, Ode to Joy, Brahms' Lullaby, Für Elise, London Bridge, Row Row Row Your Boat, Frère Jacques, Old MacDonald, Mary Had a Little Lamb, Cytron's demo melody); other tunes are written by the AI with note names like `C5:1 D5:0.5` |
| everyday situations | no hard-coded scenes: every request starts with a plain "currently ON" summary (SENSE), and the agent must call `make_plan` (situation, what was asked, a keep/change/off decision for **each** ON output with a reason, steps) before acting. The code only checks that each ON output got a decision; the decision itself is the model's |
| text on the screen | OLED 128×64 (I2C 0x3C) |
| temperature, humidity | AHT20 (I2C 0x38) |
| how bright / what colour the light is | OPT4048 (I2C 0x44) |
| hand gestures, "is something close?" | PAJ7620 (I2C 0x73) |
| how loud it is | PDM microphone (GP2/GP3) |
| knob position, button presses | potentiometer (GP28), buttons A/B (GP0/GP1) |
| servos | ports 1–4 (GP6–GP9); port 1 = meter pointer |
| "it's hot", "I need air", fan on/off | **desk fan = motor 1** (GP10/11) with a propeller: speed 0.7–1, up to 30 min, then auto-off |
| other DC motor | motor 2 (GP12/13), auto-stop ≤ 10 s |
| USB lamp / fan on/off | USB relay (GP22) switching the USB-A socket |
| external Grove module | Grove 9 (GP26/GP27) |
| questions about the board | `board_knowledge.md`, given to the agent in full |

The complete board map, sensor meanings and limits are in [board_knowledge.md](board_knowledge.md). It is also good material for the report.

## Setup (Windows)

1. Put `circuitpython/boot.py` and `circuitpython/code.py` on the board's `CIRCUITPY` drive (CircuitPython 10.x for the Cytron EDU PICO V2 / Pico 2 W), then unplug and replug the board.
2. In this folder, run:
   ```
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   Copy-Item .env.example .env
   ```
3. Put your OpenAI API key in `.env`. Never commit `.env`; it is in `.gitignore`.

## Run it

```
run_chat.bat                 # double-click: real board, opens http://localhost:8765
run_chat.bat --sim           # simulated board (no hardware)
python main.py test          # component self-test without AI (LEDs flash, beep, OLED text)
python main.py cli           # same agent in the terminal
python main.py report        # readable log of the latest request
```
- **One program at a time:** only one program can use the board. Stop the other versions (and Thonny) first.
- **Auto-reconnect:** if the board resets or the USB cable is bumped, the next command reopens the port by itself (tested with a hard reset). Before this fix, the page answered with "access denied" errors until it was restarted. A command cut off while waiting for its answer is reported as unsure rather than repeated.
- **The page:** shows every SENSE / THINK / ACT / CHECK step live. **Board status** lists every sensor reading and output state. **New chat** clears the conversation. **Reset** (for recording test runs) puts the board back to its starting state and clears the chat, without restarting anything: LEDs off at default brightness, Pico LED off, fan/motors/buzzer off, USB power off, OLED back to the status page, pointer servo at 90, servos 2–4 released. **Stop** halts the agent and switches off the buzzer and motors.
- **Logs:** each request is logged in `logs/<timestamp>/execution.jsonl` (evidence for the report).

## V3 webcam and Pico sensors

Start the chat with `run_chat.bat` or use `run_chat.bat --sim` for simulated board readings.
Open `http://localhost:8765`, select **Webcam**, grant camera permission, and wait for the preview.
Each message you send while the webcam is on attaches one fresh snapshot from your computer's camera.
Select **Webcam on** again to turn it off and continue chatting with the Pico.

Try “What colour object am I holding, and how bright does the Pico light sensor say it is?”
The same request includes the snapshot and board readings. The agent can also take new board
measurements and use the existing gesture, button, Grove, and output tools during the request.
To show a change to the camera, send another message with the webcam on.

Use a model that supports both image input and tool calling, such as the example configuration's
`gpt-5-nano`. Your configured model provider receives the snapshot as part of that turn. The local
log records that a snapshot was attached. Microphone loudness comes from the Pico sensor.

The webcam feature runs in the web chat and uses the existing whole-board firmware. The
older meter-pointer loop in `agent.py` requires separate camera detection and calibration
code. V3 provides scene understanding from snapshots. Calibrated pointer alignment is outside
this version's scope.

## Firmware

`circuitpython/code.py` (+ `boot.py`) goes on the `CIRCUITPY` drive. It's already loaded on the group's board.
- It initialises every component separately. If one fails, the rest still work, and `INFO` / the startup line says which part is unavailable.
- Limits enforced on the board: fan (motor 1) ≤ 30 min, motor 2 ≤ 10 s, sounds ≤ 60 s, waits ≤ 15 s, LED values clamped. A hand near the proximity sensor (≥ 150) blocks servos and motors.
- **Backwards compatible:** it still answers the meter pointer's `READ` / `MOVE` / `SET`, so the earlier meter-pointer versions of the project also work on this firmware (tested).
- **Microphone:** it runs at 32 kHz. At 16 kHz this board's PDM microphone returns only zeros.

## Buzzer playback check

Every song, preset sound, and custom score automatically takes a Pico microphone reading before
playback and checks for a rise in loudness during the first audible note. The chat shows a
**CHECK** step and reports whether it detected sound. Playback continues in the background.
For example, ask “I'm sleepy. Can you play Twinkle Twinkle Little Star before bed?”

Set the board's audio switch to **BUZZER**. The check measures a change in loudness during playback.
It does not identify the tune or verify every note. If the microphone is unavailable or the reading
is inconclusive, the assistant reports that it could not confirm sound.

Copy the updated `circuitpython/code.py` onto `CIRCUITPY` for the board-timed check. It samples
during the tone even when it is short or starts after a rest. The older whole-board firmware still
works with a USB-timed check, which may be inconclusive on short tones.

## Files

| File | Purpose |
|---|---|
| `board_agent.py` | agent prompt, `make_plan` + 21 tools (LEDs, buzzer, OLED, servos, motors, relay, sensors, gestures, buttons, Grove, stop) |
| `board_knowledge.md` | everything the agent knows about the board |
| `circuitpython/code.py` | whole-board firmware |
| `chat_server.py`, `chat_ui.html`, `run_chat.bat` | local chat page (standard library only) |
| `sim_board.py` | simulated board for `--sim` |
| `hardware.py` | USB serial link (auto-finds the board's data port) |
| `agent.py`, `report.py` | shared logging / model setup / log report |

## Tested (27 Nov 2026, real board, gpt-5-nano)

- **All 20 components:** report OK.
- **Readings:** 24–25 °C, 44–45 % humidity, about 460–560 lux, 42–49 dB.
- **"Can you turn on the light? It's dark in here.":** read light (505 lux), turned the LEDs warm white, checked again (507 lux; small rise because the room was bright).
- **Knowledge question + actions:** "Which pin is the buzzer on? Then play a happy sound, show Hello! and turn the lights off" → answered GP21 (+ GP20, buzzer switch), played the tune, wrote on the OLED, turned the LEDs off.
- **Fan (motor 1 + propeller):** "Ugh, the room is so hot and stuffy" → read 24.4 °C / 59.9 % → fan on at 85 % for 15 min, status on the OLED. "Turn off the fan now" → fan off, confirmed `fan_on=false`.
- **Fan findings:**
  - The propeller only turns at about **70 % or more**, so the fan speeds are 0.7 / 0.85 / 1.0, and each start gets a 0.3 s full-power kick.
  - Motor stops now **coast**. With Adafruit's `throttle = 0` (brake), both outputs stayed high, the motor LED stayed lit, and the board's M1A test button did nothing.
  - Closing the chat server switches everything off (STOP_ALL).
- **Bedtime (honest result):** "thank you ive finish reading and is about to go to bed can u keep the fan on for 1 more minute…" with the LEDs on → fan on for exactly 1 min in every run, but gpt-5-nano decided to **keep** the lights on in 0/3, 0/3 and 0/3 simulator runs, with the plan step alone, with maximum reasoning effort, and with a general "would they still want this on?" rule. It reviews the lights and gives a reason ("sleep ambience"), so this is the small model's judgement, not missing information. The project can't use larger models (gpt-5-mini, gpt-4.1, gpt-4o all return 403); enabling one is the way to improve this. Until then, ask explicitly ("…and turn off the lights"). A scene tool that mapped "sleep" to lights-off was tried and removed, because it was the code deciding, not the AI.
- **Songs:** "sing me happy birthday please" → full melody (8 s). Before, it played the 4-note "happy" jingle (0.75 s), and the firmware cut every sound at 10 s. A full 15 s Twinkle Twinkle reached the board (84/84 notes) and the board kept answering while it played.
- **Not yet tried with the AI:** motor 2, servo ports 2–4, the USB relay with a device, gestures and buttons.
