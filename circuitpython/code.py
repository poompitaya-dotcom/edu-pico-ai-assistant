"""Whole-board firmware for the Cytron EDU PICO V2 (Pico 2 W, CircuitPython 10.x).

The desktop AI agent talks to it over the USB *data* serial port (boot.py) with
newline-delimited JSON: {"id": "...", "cmd": "...", ...} -> {"id": ..., "ok": true, ...}.
The firmware only executes bounded commands; every decision is made by the agent.

Board map (all on-board unless noted):
  GP0 / GP1   Button A / Button B (pressed = low)
  GP2 / GP3   PDM microphone data / clock
  GP4 / GP5   I2C SDA / SCL: AHT20 temp+humidity 0x38, SSD1315 OLED 0x3C,
              OPT4048 light+colour 0x44, PAJ7620 gesture+proximity 0x73
  GP6..GP9    Servo ports 1..4 (port 1 = the meter pointer in this project)
  GP10/GP11   DC motor 1 (M1A/M1B) = desk FAN (motor + propeller)
  GP12/GP13   DC motor 2 (M2A/M2B)
  GP14        5 x RGB LEDs (NeoPixel)
  GP15        "Log data to Pico's flash" switch
  GP16..GP19  micro SD card (SPI) - not used here
  GP20 / GP21 Audio right / piezo buzzer + audio left (audio switch must be on BUZZER)
  GP22        USB relay: switches power of the USB-A port (USB lamp, fan, ...)
  GP26 / GP27 Grove 9 port (A0 / A1) for external modules
  GP28        Potentiometer
  LED         Pico 2 W on-board LED

Commands: INFO, READ_SENSORS, LED, LED_OFF, ONBOARD_LED, BUZZER, BUZZER_STOP, SERVO,
SERVO_RELEASE, MOTOR, MOTOR_STOP, RELAY, OLED, OLED_CLEAR, WAIT_GESTURE, WAIT_BUTTON,
GROVE, STOP_ALL; plus READ / MOVE / SET kept for the meter-pointer versions (servo port 1).
"""
import array
import json
import math
import time

import analogio
import board
import busio
import digitalio
import pwmio
import usb_cdc

serial = usb_cdc.data or usb_cdc.console
status = {}   # component -> "ok" or error text


def try_init(name, fn):
    try:
        obj = fn()
        status[name] = "ok"
        return obj
    except Exception as e:  # keep the rest of the board usable
        status[name] = "unavailable: " + str(e)[:60]
        return None


# ---------------------------------------------------------------- inputs
def _button(pin):
    b = digitalio.DigitalInOut(pin)
    b.switch_to_input(pull=digitalio.Pull.UP)
    return b


button_a = try_init("button_a", lambda: _button(board.GP0))
button_b = try_init("button_b", lambda: _button(board.GP1))
log_switch = try_init("log_switch", lambda: _button(board.GP15))
pot = try_init("potentiometer", lambda: analogio.AnalogIn(board.GP28))

i2c = try_init("i2c", lambda: busio.I2C(board.GP5, board.GP4))


def _aht():
    import adafruit_ahtx0
    return adafruit_ahtx0.AHTx0(i2c)


def _opt():
    from adafruit_opt4048 import OPT4048, Mode
    s = OPT4048(i2c)
    s.mode = Mode.CONTINUOUS
    return s


def _paj():
    import edupico2_paj7620
    return edupico2_paj7620.PAJ7620(i2c)


def _oled():
    import adafruit_ssd1306
    return adafruit_ssd1306.SSD1306_I2C(128, 64, i2c)


aht = try_init("temp_humidity_aht20", _aht) if i2c else None
opt = try_init("light_colour_opt4048", _opt) if i2c else None
paj = try_init("gesture_proximity_paj7620", _paj) if i2c else None
oled = try_init("oled", _oled) if i2c else None


def _mic():
    import audiobusio
    return audiobusio.PDMIn(board.GP3, board.GP2, sample_rate=32000, bit_depth=16)  # silent at 16 kHz on this board


mic = try_init("microphone", _mic)

# --------------------------------------------------------------- outputs
def _pixels():
    import neopixel
    return neopixel.NeoPixel(board.GP14, 5, brightness=0.3, auto_write=True)


pixels = try_init("rgb_leds", _pixels)
led_colors = [[0, 0, 0] for _ in range(5)]


def _onboard():
    d = digitalio.DigitalInOut(board.LED)
    d.switch_to_output(False)
    return d


onboard_led = try_init("onboard_led", _onboard)
buzzer = try_init("buzzer", lambda: pwmio.PWMOut(board.GP21, frequency=440, duty_cycle=0, variable_frequency=True))


def _relay():
    d = digitalio.DigitalInOut(board.GP22)
    d.switch_to_output(False)
    return d


relay = try_init("usb_relay", _relay)

SERVO_PINS = (board.GP6, board.GP7, board.GP8, board.GP9)
SERVO_MIN_US, SERVO_MAX_US = 500, 2500
servos = [try_init("servo_%d" % (i + 1), lambda p=p: pwmio.PWMOut(p, frequency=50, duty_cycle=0))
          for i, p in enumerate(SERVO_PINS)]
servo_angles = [None, None, None, None]


def _motor(a, b):
    from adafruit_motor import motor
    return motor.DCMotor(pwmio.PWMOut(a, frequency=10000), pwmio.PWMOut(b, frequency=10000))


motors = [try_init("motor_1", lambda: _motor(board.GP10, board.GP11)),
          try_init("motor_2", lambda: _motor(board.GP12, board.GP13))]
motor_speed = [0.0, 0.0]
motor_stop_at = [None, None]
motor_kick_until = [None, None]
KICK_SECONDS = 0.3

grove = {}      # pin name -> io object (created on demand)

# --------------------------------------------------------------- limits
MAX_MOTOR_SECONDS = 10.0        # motor 2 (unknown load)
MAX_FAN_SECONDS = 30 * 60.0     # motor 1 drives the propeller fan: up to 30 min, then auto-off
MAX_SOUND_SECONDS = 60.0     # whole songs; plays in the background, Stop cuts it
MAX_WAIT_SECONDS = 15.0
PROXIMITY_HOLD = 150      # hand over the sensor blocks servo/motor movement
POINTER_MIN, POINTER_MAX = 10, 170   # meter pointer (servo port 1) limits
MIN_STEP, MAX_STEP = 5, 30

# ------------------------------------------------------------ helpers
def read_proximity():
    if paj is None:
        return None
    try:
        return int(paj.proximity())
    except Exception:
        return None


def safety_hold():
    p = read_proximity()
    return p is not None and p >= PROXIMITY_HOLD


def pot_raw():
    return sum(pot.value for _ in range(8)) // 8 if pot else None


def set_servo(port, angle):
    angle = max(0, min(180, float(angle)))
    pulse = SERVO_MIN_US + (SERVO_MAX_US - SERVO_MIN_US) * angle / 180
    servos[port - 1].duty_cycle = int(pulse * 65535 / 20000)
    servo_angles[port - 1] = angle


def sound_level(samples=512):
    """Approximate loudness in dB (relative, not calibrated SPL)."""
    if mic is None:
        return None
    buf = array.array("H", [0] * samples)
    mic.record(buf, len(buf))   # warm-up: the first PDM buffer is often empty
    mic.record(buf, len(buf))
    mean = sum(buf) / len(buf)
    rms = math.sqrt(sum((s - mean) * (s - mean) for s in buf) / len(buf))
    return round(20 * math.log(rms) / math.log(10), 1) if rms > 0 else 0.0


GESTURES = (("UP", "up"), ("DOWN", "down"), ("LEFT", "left"), ("RIGHT", "right"),
            ("CW", "rotate clockwise"), ("CCW", "rotate anticlockwise"),
            ("NEAR", "towards sensor"), ("FAR", "away from sensor"), ("WAVE", "wave"))


def read_gesture():
    g = paj.gesture()
    for attr, name in GESTURES:
        if g & getattr(paj, attr):
            return name
    return None


def sensors(which=None):
    want = set(which or ["all"])
    every = "all" in want
    out = {}
    def wanted(name):
        return every or name in want
    if wanted("temperature") or wanted("humidity"):
        try:
            out["temperature_c"] = round(aht.temperature, 1)
            out["humidity_pct"] = round(aht.relative_humidity, 1)
        except Exception as e:
            out["temperature_c"] = "error: %s" % e
    if wanted("light") or wanted("colour") or wanted("color"):
        try:
            x, y, lux = opt.cie
            r, g, b, c = opt.rgb
            out["light_lux"] = round(lux, 1)
            out["light_cie_xy"] = [round(x, 4), round(y, 4)]
            total = (r + g + b) or 1
            out["light_rgb_share_pct"] = [round(100 * r / total), round(100 * g / total), round(100 * b / total)]
        except Exception as e:
            out["light_lux"] = "error: %s" % e
    if wanted("proximity"):
        out["proximity"] = read_proximity()
    if wanted("potentiometer"):
        raw = pot_raw()
        out["potentiometer_pct"] = round(100 * raw / 65535) if raw is not None else None
    if wanted("buttons"):
        out["button_a_pressed"] = (not button_a.value) if button_a else None
        out["button_b_pressed"] = (not button_b.value) if button_b else None
        out["log_switch"] = ("ENABLE" if not log_switch.value else "DISABLE") if log_switch else None
    if wanted("sound"):
        try:
            out["sound_level_db"] = sound_level()
        except Exception as e:
            out["sound_level_db"] = "error: %s" % e
    if wanted("outputs"):
        out["rgb_leds"] = led_colors
        out["onboard_led"] = bool(onboard_led.value) if onboard_led else None
        out["usb_relay_on"] = bool(relay.value) if relay else None
        out["servo_angles"] = servo_angles
        out["motor_speeds"] = motor_speed
        left = motor_stop_at[0] - time.monotonic() if motor_stop_at[0] else 0
        out["fan_on"] = motor_speed[0] != 0
        out["fan_seconds_left"] = round(max(0, left))
    return out


# ------------------------------------------------------------- buzzer queue
notes = []          # [(freq, seconds)], played without blocking serial commands
note_end = 0.0
buzzer_mic_check = {"pending": False, "level_db": None}


def service_buzzer():
    global note_end
    if buzzer is None:
        return
    now = time.monotonic()
    if now < note_end:
        return
    if not notes:
        buzzer.duty_cycle = 0
        return
    freq, dur = notes.pop(0)
    if freq <= 0:
        buzzer.duty_cycle = 0
    else:
        buzzer.frequency = int(freq)
        buzzer.duty_cycle = 32768
    note_end = now + dur
    if freq > 0 and buzzer_mic_check["pending"]:
        try:
            # Sample while PWM is driving the tone, including a short first note.
            buzzer_mic_check["level_db"] = sound_level(256)
        except Exception:
            buzzer_mic_check["level_db"] = None
        buzzer_mic_check["pending"] = False


def stop_buzzer():
    global notes, note_end
    notes = []
    note_end = 0.0
    buzzer_mic_check["pending"] = False
    if buzzer:
        buzzer.duty_cycle = 0


def service_motors():
    now = time.monotonic()
    for i in (0, 1):
        if motor_kick_until[i] is not None and now >= motor_kick_until[i]:
            motors[i].throttle = motor_speed[i] or None   # kick-start over: run at the asked speed
            motor_kick_until[i] = None
        if motor_stop_at[i] is not None and now >= motor_stop_at[i]:
            motor_kick_until[i] = None
            motors[i].throttle = None   # coast: both outputs low (0 would BRAKE: both high)
            motor_speed[i] = 0.0
            motor_stop_at[i] = None


# ------------------------------------------------------------------ OLED
oled_text = None
last_event = "ready"


def show():
    if oled is None:
        return
    try:
        oled.fill(0)
        if oled_text:
            for i, line in enumerate(oled_text[:6]):
                oled.text(line[:21], 0, i * 10, 1)
        else:
            oled.text("EDU PICO AI agent", 0, 0, 1)
            oled.text("Waiting for PC...", 0, 14, 1)
            oled.text(last_event[:21], 0, 34, 1)
            if safety_hold():
                oled.text("HOLD: hand near", 0, 48, 1)
        oled.show()
    except Exception:
        pass


def stop_all():
    stop_buzzer()
    for i in (0, 1):
        if motors[i]:
            motors[i].throttle = None   # coast: both outputs low (0 would BRAKE: both high)
        motor_speed[i] = 0.0
        motor_stop_at[i] = None


# ---------------------------------------------------------------- commands
def need(obj, name):
    if obj is None:
        raise RuntimeError("%s not available (%s)" % (name, status.get(name, "?")))


def pointer_state():
    raw = pot_raw() or 0
    prox = read_proximity()
    return {"commanded_angle": int(servo_angles[0] if servo_angles[0] is not None else 90),
            "pot_raw": raw, "max_step": MIN_STEP + raw * (MAX_STEP - MIN_STEP) // 65535,
            "min_angle": POINTER_MIN, "max_angle": POINTER_MAX,
            "proximity": prox, "safety_hold": prox is not None and prox >= PROXIMITY_HOLD}


def handle(req):
    global oled_text, last_event, notes, buzzer_mic_check
    cmd = req["cmd"]

    if cmd == "INFO":
        return {"board": "Cytron EDU PICO V2 (Pico 2 W)", "components": status}
    if cmd == "READ_SENSORS":
        return {"sensors": sensors(req.get("which"))}

    if cmd == "LED":
        need(pixels, "rgb_leds")
        color = [max(0, min(255, int(v))) for v in req["color"]]
        idx = req.get("pixels", "all")
        idx = range(5) if idx == "all" else [int(i) for i in idx]
        if "brightness" in req:
            pixels.brightness = max(0.0, min(1.0, float(req["brightness"])))
        for i in idx:
            if not 0 <= i < 5:
                raise ValueError("pixel index must be 0..4")
            pixels[i] = tuple(color)
            led_colors[i] = color
        last_event = "LED %s" % color
        return {"rgb_leds": led_colors, "brightness": pixels.brightness}
    if cmd == "LED_OFF":
        need(pixels, "rgb_leds")
        pixels.fill((0, 0, 0))
        for c in led_colors:
            c[0] = c[1] = c[2] = 0
        last_event = "LEDs off"
        return {"rgb_leds": led_colors}
    if cmd == "ONBOARD_LED":
        need(onboard_led, "onboard_led")
        onboard_led.value = bool(req["on"])
        return {"onboard_led": onboard_led.value}

    if cmd == "BUZZER":
        need(buzzer, "buzzer")
        seq, total = [], 0.0
        for f, d in req["notes"]:
            f, d = float(f), max(0.02, min(2.0, float(d)))
            if f and not 20 <= f <= 10000:
                raise ValueError("frequency must be 20..10000 Hz (0 = rest)")
            total += d
            if total > MAX_SOUND_SECONDS:
                break
            seq.append((f, d))
        stop_buzzer()
        notes = seq
        buzzer_mic_check = {"pending": bool(req.get("check_mic")) and any(f > 0 for f, _ in seq),
                            "level_db": None}
        service_buzzer()
        last_event = "sound %.1fs" % total
        result = {"playing_seconds": round(sum(d for _, d in seq), 2), "notes": len(seq)}
        if req.get("check_mic"):
            result["mic_check"] = buzzer_mic_check
        return result
    if cmd == "BUZZER_CHECK":
        return dict(buzzer_mic_check)
    if cmd == "BUZZER_STOP":
        stop_buzzer()
        return {}

    if cmd in ("SERVO", "SERVO_RELEASE"):
        port = int(req["port"])
        if not 1 <= port <= 4:
            raise ValueError("servo port must be 1..4")
        need(servos[port - 1], "servo_%d" % port)
        if cmd == "SERVO_RELEASE":
            servos[port - 1].duty_cycle = 0
            servo_angles[port - 1] = None
            return {"servo_angles": servo_angles}
        if safety_hold():
            raise RuntimeError("safety hold: hand detected by proximity sensor; movement refused")
        set_servo(port, req["angle"])
        last_event = "servo%d %d" % (port, servo_angles[port - 1])
        return {"servo_angles": servo_angles}

    if cmd == "MOTOR":
        m = int(req["motor"])
        if m not in (1, 2):
            raise ValueError("motor must be 1 or 2")
        need(motors[m - 1], "motor_%d" % m)
        speed = max(-1.0, min(1.0, float(req["speed"])))
        limit = MAX_FAN_SECONDS if m == 1 else MAX_MOTOR_SECONDS
        seconds = max(0.1, min(limit, float(req.get("seconds", 2))))
        if speed and safety_hold():
            raise RuntimeError("safety hold: hand detected by proximity sensor; movement refused")
        if speed and abs(speed) < 1 and motor_speed[m - 1] == 0:
            # Kick-start: a stopped motor needs more power to start than to keep turning.
            motors[m - 1].throttle = 1.0 if speed > 0 else -1.0
            motor_kick_until[m - 1] = time.monotonic() + KICK_SECONDS
        else:
            motors[m - 1].throttle = speed if speed else None   # 0 -> coast, not brake
            motor_kick_until[m - 1] = None
        motor_speed[m - 1] = speed
        motor_stop_at[m - 1] = time.monotonic() + seconds if speed else None
        last_event = ("fan %d%% %dmin" % (abs(speed) * 100, seconds // 60)) if m == 1 else "motor%d %.1f %.0fs" % (m, speed, seconds)
        return {"motor_speeds": motor_speed, "auto_stop_after_s": seconds if speed else 0}
    if cmd == "MOTOR_STOP":
        for i in (0, 1):
            if motors[i]:
                motors[i].throttle = None   # coast: both outputs low (0 would BRAKE: both high)
            motor_speed[i] = 0.0
            motor_stop_at[i] = None
        return {"motor_speeds": motor_speed}

    if cmd == "RELAY":
        need(relay, "usb_relay")
        relay.value = bool(req["on"])
        last_event = "USB power %s" % ("ON" if relay.value else "OFF")
        return {"usb_relay_on": relay.value}

    if cmd == "OLED":
        need(oled, "oled")
        oled_text = [str(l)[:21] for l in req["lines"]][:6]
        show()
        return {"oled_lines": oled_text}
    if cmd == "OLED_CLEAR":
        oled_text = None
        show()
        return {}

    if cmd == "WAIT_GESTURE":
        need(paj, "gesture_proximity_paj7620")
        end = time.monotonic() + max(0.5, min(MAX_WAIT_SECONDS, float(req.get("seconds", 5))))
        while time.monotonic() < end:
            g = read_gesture()
            if g:
                return {"gesture": g}
            service_buzzer()
            service_motors()   # motor auto-stop and fan kick-start must not wait for us
            time.sleep(0.05)
        return {"gesture": None}
    if cmd == "WAIT_BUTTON":
        end = time.monotonic() + max(0.5, min(MAX_WAIT_SECONDS, float(req.get("seconds", 5))))
        wanted = req.get("button", "any").upper()
        while time.monotonic() < end:
            if wanted in ("A", "ANY") and button_a and not button_a.value:
                return {"button": "A"}
            if wanted in ("B", "ANY") and button_b and not button_b.value:
                return {"button": "B"}
            service_buzzer()
            service_motors()
            time.sleep(0.02)
        return {"button": None}

    if cmd == "GROVE":
        pin = req["pin"].upper()
        if pin not in ("GP26", "GP27"):
            raise ValueError("Grove 9 pins are GP26 and GP27")
        mode = req["mode"]
        key = pin + mode
        if key not in grove:
            for k in [k for k in grove if k.startswith(pin)]:
                grove.pop(k).deinit()
            p = getattr(board, pin)
            if mode == "analog_read":
                grove[key] = analogio.AnalogIn(p)
            else:
                io = digitalio.DigitalInOut(p)
                if mode == "digital_write":
                    io.switch_to_output(False)
                else:
                    io.switch_to_input(pull=digitalio.Pull.DOWN)
                grove[key] = io
        io = grove[key]
        if mode == "analog_read":
            return {"pin": pin, "value_pct": round(100 * io.value / 65535, 1)}
        if mode == "digital_write":
            io.value = bool(req["value"])
        return {"pin": pin, "value": bool(io.value)}

    if cmd == "STOP_ALL":
        stop_all()
        last_event = "STOP ALL"
        return {}

    # ---- meter-pointer protocol (servo port 1), used by starter/ and starter_chat/
    if cmd == "READ":
        return pointer_state()
    if cmd in ("MOVE", "SET"):
        before = pointer_state()
        if before["safety_hold"]:
            raise RuntimeError("safety hold: object/hand detected by proximity sensor; movement refused")
        if cmd == "MOVE":
            delta = max(-before["max_step"], min(before["max_step"], int(req["delta"])))
            target = before["commanded_angle"] + delta
        else:
            target = int(req["angle"])
        set_servo(1, max(POINTER_MIN, min(POINTER_MAX, target)))
        time.sleep(0.45)
        result = pointer_state()
        if cmd == "MOVE":
            result["applied_command_delta"] = result["commanded_angle"] - before["commanded_angle"]
        last_event = "%s -> %d" % (cmd, result["commanded_angle"])
        return result
    raise ValueError("unknown command " + str(cmd))


def reply(obj):
    data = (json.dumps(obj) + "\n").encode()
    view = memoryview(data)
    sent = 0
    while sent < len(view):  # small writes are more reliable on Windows CDC
        sent += serial.write(view[sent:sent + 256]) or 0


# ------------------------------------------------------------------- main
if servos[0]:
    set_servo(1, 90)   # meter pointer to centre, as the pointer firmware did
show()
buf = bytearray()
last_show = time.monotonic()
while True:
    service_buzzer()
    service_motors()
    if serial.in_waiting:
        buf.extend(serial.read(serial.in_waiting))
        while b"\n" in buf:
            i = buf.index(b"\n")
            line, buf = bytes(buf[:i]).strip(), buf[i + 1:]
            if not line:
                continue
            req_id = None
            try:
                req = json.loads(line.decode())
                req_id = req.get("id")
                result = handle(req)
                result["ok"] = True
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            result["id"] = req_id
            reply(result)
        if len(buf) > 16384:   # long songs arrive as one big JSON line
            buf = bytearray()
    elif time.monotonic() - last_show > 0.7:
        show()
        last_show = time.monotonic()
    else:
        time.sleep(0.01)
