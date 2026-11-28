"""Host-side Pico USB serial communication."""
import json
import time
import uuid

PICO_USB_VID = 0x2E8A  # Raspberry Pi (MicroPython on RP2040/RP2350 reports this)


def find_pico_port():
    """Return the Pico's command serial port, or None.

    CircuitPython with boot.py exposes two ports: console (USB interface 0) and data
    (interface 2). The firmware listens on the data port, so prefer the highest
    interface number. MicroPython exposes a single port, which is then chosen.
    """
    from serial.tools import list_ports
    ports = [p for p in list_ports.comports() if p.vid == PICO_USB_VID]
    if not ports:
        return None

    def interface(p):
        loc = p.location or ''
        try:
            return int(loc.rsplit('.', 1)[1])
        except (IndexError, ValueError):
            return 0
    return max(ports, key=interface).device


class Pico:
    def __init__(self, port=None):
        import serial
        if not port or port.lower() == 'auto' or 'XXXX' in port:
            port = find_pico_port()
            if not port:
                raise RuntimeError('No Raspberry Pi Pico found on USB. Check the cable or set PICO_PORT in .env.')
        self.port = port
        self.auto = not port or port.lower() == 'auto'
        import threading
        self.lock = threading.Lock()  # the chat page's status panel and the agent share the port
        self.ser = None
        self._open()

    def _open(self):
        import serial
        try:
            self.ser = serial.Serial(self.port, 115200, timeout=0.25, write_timeout=2)
        except serial.SerialException as exc:
            raise RuntimeError(f'Cannot open {self.port}: {exc}. Close Thonny/mpremote or other programs using it.') from exc
        time.sleep(1)
        self.ser.reset_input_buffer()

    def reconnect(self, attempts=10):
        """Reopen the port after the board reset or was replugged (Windows then refuses the old handle)."""
        try:
            self.ser.close()
        except Exception:
            pass
        last = None
        for _ in range(attempts):
            time.sleep(1)
            port = find_pico_port() or self.port
            try:
                self.port = port
                self._open()
                print(f'Reconnected to the board on {port}.', flush=True)
                return
            except RuntimeError as exc:
                last = exc
        raise RuntimeError(f'Board connection lost and could not be reopened: {last}')

    def request(self, cmd, timeout=4.0, **kwargs):
        """Send one command; `timeout` (s) must cover blocking commands like WAIT_GESTURE.

        If the USB link broke (board reset / replugged), reconnect and send it once more.
        A command whose write failed never reached the board, so retrying it is safe.
        """
        import serial
        request_id = uuid.uuid4().hex[:12]
        data = {"id": request_id, "cmd": cmd, **kwargs}
        with self.lock:
            try:
                self.ser.write((json.dumps(data) + '\n').encode())
            except (serial.SerialException, OSError):
                self.reconnect()
                self.ser.write((json.dumps(data) + '\n').encode())
            try:
                return self._exchange(cmd, request_id, data, timeout, sent=True)
            except (serial.SerialException, OSError) as exc:
                # The link died while waiting for the answer: the command may have run.
                self.reconnect()
                raise RuntimeError(f'Board connection dropped during {cmd} and was reopened; '
                                   'check the board state before repeating it.') from exc

    def _exchange(self, cmd, request_id, data, timeout, sent=False):
        if not sent:
            self.ser.write((json.dumps(data)+'\n').encode())
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            line = self.ser.readline()
            try:
                response = json.loads(line.decode())
            except (ValueError, UnicodeError):
                continue
            if not isinstance(response, dict) or response.get('id') != request_id:
                continue
            if not response.get('ok'):
                raise RuntimeError(str(response.get('error')))
            return response
        # Do not retry a MOVE automatically: it may already have been executed.
        raise RuntimeError(f"Pico {cmd} timed out. Check firmware/USB; movement state may be unknown.")

    def close(self):
        self.ser.close()
