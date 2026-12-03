"""Simulated EDU PICO V2 that answers the same commands as circuitpython/code.py.

Room values change plausibly: turning the RGB LEDs on raises the measured light a bit,
like on the real board. Used by `python main.py --sim` and the offline tests.
"""
import random
import time

COMPONENTS = ['button_a', 'button_b', 'log_switch', 'potentiometer', 'i2c', 'temp_humidity_aht20',
              'light_colour_opt4048', 'gesture_proximity_paj7620', 'oled', 'microphone', 'rgb_leds',
              'onboard_led', 'buzzer', 'usb_relay', 'servo_1', 'servo_2', 'servo_3', 'servo_4',
              'motor_1', 'motor_2']


class SimBoard:
    port = 'SIM'

    def __init__(self, room_lux=15.0):
        self.room_lux = room_lux          # a dark room by default
        self.leds = [[0, 0, 0] for _ in range(5)]
        self.brightness = 0.3
        self.onboard = False
        self.relay = False
        self.servos = [90.0, None, None, None]
        self.motors = [0.0, 0.0]
        self.oled = None
        self.sound = None
        self.sound_started = 0.0
        self.mic_check_at = None
        self.log = []                      # every command, for tests

    def _mic_check(self):
        pending = self.mic_check_at is not None and time.monotonic() < self.mic_check_at
        level = 54.0 if self.mic_check_at is not None and not pending else None
        return {'pending': pending, 'level_db': level}

    def _sound_level(self):
        elapsed = time.monotonic() - self.sound_started
        for frequency, duration in self.sound or []:
            if elapsed < duration:
                return 54.0 if frequency > 0 else 38.0
            elapsed -= duration
        return 38.0

    def _lux(self):
        led = sum(sum(c) for c in self.leds) / (5 * 765) * self.brightness
        return round(self.room_lux + 120 * led + random.uniform(-1, 1), 1)

    def sensors(self, which):
        every = 'all' in which
        out = {}
        if every or {'temperature', 'humidity'} & set(which):
            out.update(temperature_c=26.3, humidity_pct=58.0)
        if every or 'light' in which:
            out.update(light_lux=self._lux(), light_cie_xy=[0.36, 0.39], light_rgb_share_pct=[36, 38, 26])
        if every or 'proximity' in which:
            out['proximity'] = 0
        if every or 'potentiometer' in which:
            out['potentiometer_pct'] = 50
        if every or 'buttons' in which:
            out.update(button_a_pressed=False, button_b_pressed=False, log_switch='DISABLE')
        if every or 'sound' in which:
            out['sound_level_db'] = self._sound_level()
        if every or 'outputs' in which:
            out.update(rgb_leds=self.leds, onboard_led=self.onboard, usb_relay_on=self.relay,
                       servo_angles=self.servos, motor_speeds=self.motors, fan_on=self.motors[0] != 0)
        return out

    def request(self, cmd, timeout=4.0, **kw):
        self.log.append((cmd, kw))
        r = {}
        if cmd == 'INFO':
            r = {'board': 'Cytron EDU PICO V2 (simulated)', 'components': {c: 'ok' for c in COMPONENTS}}
        elif cmd == 'READ_SENSORS':
            r = {'sensors': self.sensors(kw.get('which') or ['all'])}
        elif cmd == 'LED':
            idx = range(5) if kw.get('pixels', 'all') == 'all' else kw['pixels']
            if 'brightness' in kw:
                self.brightness = kw['brightness']
            for i in idx:
                if not 0 <= i < 5:
                    raise RuntimeError('pixel index must be 0..4')
                self.leds[i] = list(kw['color'])
            r = {'rgb_leds': self.leds, 'brightness': self.brightness}
        elif cmd == 'LED_OFF':
            self.leds = [[0, 0, 0] for _ in range(5)]
            r = {'rgb_leds': self.leds}
        elif cmd == 'ONBOARD_LED':
            self.onboard = bool(kw['on'])
            r = {'onboard_led': self.onboard}
        elif cmd == 'BUZZER':
            self.sound = kw['notes']
            self.sound_started = time.monotonic()
            self.mic_check_at = None
            r = {'playing_seconds': round(sum(d for _, d in kw['notes']), 2), 'notes': len(kw['notes'])}
            if kw.get('check_mic'):
                delay = 0.0
                for frequency, duration in self.sound:
                    if frequency > 0:
                        self.mic_check_at = self.sound_started + delay
                        break
                    delay += duration
                r['mic_check'] = self._mic_check()
        elif cmd == 'BUZZER_CHECK':
            r = self._mic_check()
        elif cmd in ('BUZZER_STOP', 'STOP_ALL'):
            self.sound = None
            self.mic_check_at = None
            if cmd == 'STOP_ALL':
                self.motors = [0.0, 0.0]
        elif cmd == 'MOTOR_STOP':
            self.motors = [0.0, 0.0]
        elif cmd == 'OLED_CLEAR':
            self.oled = None
        elif cmd == 'SERVO':
            self.servos[int(kw['port']) - 1] = max(0, min(180, float(kw['angle'])))
            r = {'servo_angles': self.servos}
        elif cmd == 'SERVO_RELEASE':
            self.servos[int(kw['port']) - 1] = None
            r = {'servo_angles': self.servos}
        elif cmd == 'MOTOR':
            self.motors[int(kw['motor']) - 1] = max(-1, min(1, float(kw['speed'])))
            limit = 1800 if int(kw['motor']) == 1 else 10   # motor 1 = fan
            r = {'motor_speeds': self.motors, 'auto_stop_after_s': min(limit, float(kw.get('seconds', 2)))}
        elif cmd == 'RELAY':
            self.relay = bool(kw['on'])
            r = {'usb_relay_on': self.relay}
        elif cmd == 'OLED':
            self.oled = kw['lines'][:6]
            r = {'oled_lines': self.oled}
        elif cmd == 'WAIT_GESTURE':
            r = {'gesture': 'wave'}
        elif cmd == 'WAIT_BUTTON':
            r = {'button': 'A'}
        elif cmd == 'GROVE':
            r = {'pin': kw['pin'], 'value': False}
        else:
            raise RuntimeError(f'unknown command {cmd}')
        return {'id': 'sim', 'ok': True, **r}

    def close(self):
        pass
