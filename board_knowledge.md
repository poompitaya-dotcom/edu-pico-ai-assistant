# Cytron EDU PICO V2 — board knowledge for the AI agent

The board is a **Cytron EDU PICO V2** carrier with a **Raspberry Pi Pico 2 W** (RP2350 + Wi-Fi/Bluetooth chip) running **CircuitPython 10.x**. The PC talks to it over USB serial. The firmware (`circuitpython/code.py`) only executes bounded commands; the AI agent decides what to do.

## Outputs (things the agent can control)

| Component | Pin(s) | Tool | Notes |
|---|---|---|---|
| 5 × RGB LEDs (NeoPixel, WS2812) | GP14 | `set_rgb_leds`, `blink_rgb_leds`, `turn_off_rgb_leds` | Numbered 0–4. Any colour, brightness 0–1 (default 0.3). These are the board's own "lights". |
| On-board LED of the Pico 2 W | `LED` (wireless chip) | `set_onboard_led` | Small green status LED on the Pico. |
| Piezo buzzer | GP21 (audio left), GP20 = audio right | `play_sound`, `stop_sound` | Tones 20–10 000 Hz, max 60 s per command (plays in the background). The audio switch must be on **BUZZER** (not the 3.5 mm jack). |
| OLED display (SSD1315, 128×64) | I2C 0x3C | `show_on_screen`, `clear_screen` | 6 lines × 21 characters. Without text it shows a status page. |
| 4 servo ports | GP6, GP7, GP8, GP9 (ports 1–4) | `set_servo`, `release_servo` | Angle 0–180°. **Port 1 = the meter pointer** in this project. Ports 2–4 do nothing unless a servo is plugged in. |
| **Desk fan** = DC motor 1 with a propeller | Motor 1: GP10/GP11 | `set_fan` | **Connected.** Speed 0.7–1 (low/medium/high = 0.7/0.85/1.0; below about 0.7 the propeller does not turn, tested). Each start gets a 0.3 s full-power kick. Runs up to 30 min, then turns itself off. A hand at the proximity sensor blocks starting it. |
| DC motor 2 (MX1515 driver) | GP12/GP13 | `run_motor`, `stop_motors` | Nothing known to be attached. Speed −1…1, auto-stops after max 10 s. |
| USB relay | GP22 | `set_usb_power` | Switches **power to the USB-A socket**, e.g. a USB lamp or USB fan if one is plugged in. |
| Grove 9 port | GP26 (A0), GP27 (A1) | `grove_pin` | For external Grove modules: digital read/write, analog read. |

## Devices attached by the group

- **Motor 1 has a motor with a propeller attached: it is the room fan.** Control it with `set_fan`; turn it off with `set_fan(on=false)`.

## Inputs and sensors (things the agent can measure)

| Component | Pin(s) / address | Tool field | Meaning |
|---|---|---|---|
| Light & colour sensor OPT4048 | I2C 0x44 | `light_lux`, `light_cie_xy`, `light_rgb_share_pct` | Ambient light in lux (≈ <50 dark room, 100–300 dim, 300–1000 normal indoor, >10 000 daylight) and colour of the light. |
| Temperature & humidity AHT20 | I2C 0x38 | `temperature_c`, `humidity_pct` | Air temperature (°C) and relative humidity (%). The board's own warmth can add ~1 °C. |
| Gesture & proximity PAJ7620 | I2C 0x73 | `proximity`, `wait_for_gesture` | Proximity 0 (nothing) … 255 (very close). Gestures: up, down, left, right, rotate clockwise/anticlockwise, towards/away, wave. A hand closer than proximity 150 is a **safety hold**: servos and motors refuse to move. |
| PDM microphone | GP2 (data), GP3 (clock) | `sound_level_db` | Relative loudness in dB (not calibrated). Cannot recognise speech. |
| Potentiometer | GP28 (ADC) | `potentiometer_pct` | Knob position 0–100 %. Also sets the pointer's max step in the meter versions. |
| Buttons A and B | GP0, GP1 | `button_a_pressed`, `button_b_pressed`, `wait_for_button` | Pressed = true. |
| "Log data to Pico's flash" switch | GP15 | `log_switch` | ENABLE / DISABLE position. |

## Other hardware on the board (known, not controlled by the agent)

- **I2C bus**: SDA GP4, SCL GP5 (all four I2C chips above share it).
- **micro SD card slot**: SPI on GP16–GP19 (MISO GP16, CS GP17, SCK GP18, MOSI GP19).
- **3.5 mm audio jack**: GP20/GP21 when the audio switch is on AUDIO.
- **Grove ports**: several Grove connectors expose GP20/21, GP28, GP2/GP3, I2C (GP4/GP5) and GP26/GP27.
- **Pico 2 W wireless**: Wi-Fi and Bluetooth exist on the chip but are not used by this firmware.
- **Power**: USB-C / VIN; servos and motors draw from the board's supply.

## What the agent cannot do

- The board has no camera. It can see only when the user's computer webcam is on in the web chat, which attaches one snapshot to their message; without an attached image it cannot see anything.
- It cannot tell whether a servo, motor 2 or a USB device is actually plugged in (motor 1 is known: the fan). For those it must say what it assumed.
- It cannot measure airflow; while the fan runs, `outputs` shows `fan_on` / `fan_seconds_left`. The microphone barely hears this fan, so sound is not a reliable check.
- No speech output (the buzzer plays tones only) and no speech recognition on the board.
- It cannot reprogram the board or change pins. It cannot use Wi-Fi, Bluetooth or the SD card through these tools.
