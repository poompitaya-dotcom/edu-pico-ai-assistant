"""ChatGPT-style page for the EDU PICO board assistant (local web page).

    python main.py               # real board
    python main.py --sim         # simulated board (no hardware)

Opens http://localhost:8765. Type a request ("it's dark in here, turn on the light");
the page shows every SENSE / THINK / ACT / CHECK step live, then the agent's answer.
Only the standard library is used. The server listens on 127.0.0.1 only.
One request runs at a time; Stop stops the agent and switches off buzzer and motors.
"""
import base64
import binascii
import json
import os
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from board_agent import run_board_agent

HERE = Path(__file__).resolve().parent
PAGE = HERE / 'chat_ui.html'
HISTORY_TURNS = 3          # earlier exchanges given to the agent as context
STEP_STAGES = {'SENSE', 'CHECK', 'PLAN', 'THINK', 'ACT', 'ERROR'}
MAX_REQUEST_BYTES = 1024 * 1024
JPEG_PREFIX = 'data:image/jpeg;base64,'


def webcam_frame(value):
    """Accept one inline JPEG from the chat page."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.startswith(JPEG_PREFIX):
        raise ValueError('Webcam input must be an inline JPEG.')
    try:
        decoded = base64.b64decode(value[len(JPEG_PREFIX):], validate=True)
    except binascii.Error as exc:
        raise ValueError('Invalid webcam image encoding.') from exc
    if not decoded.startswith(b'\xff\xd8\xff') or not decoded.endswith(b'\xff\xd9'):
        raise ValueError('Invalid webcam JPEG.')
    return value


class ChatState:
    def __init__(self, board, simulated):
        self.board, self.simulated = board, simulated
        self.events = []                    # every event ever sent to the page, in order
        self.cond = threading.Condition()
        self.hw_lock = threading.Lock()     # camera + Pico: one user at a time
        self.busy = False
        self.stop_event = threading.Event()
        self.history = []                   # (instruction, final answer)
        self.run_count = 0

    # ---- events -----------------------------------------------------------
    def emit(self, **event):
        with self.cond:
            event['seq'] = len(self.events) + 1
            self.events.append(event)
            self.cond.notify_all()

    def events_after(self, after, timeout=25.0):
        deadline = time.monotonic() + timeout
        with self.cond:
            while len(self.events) <= after and time.monotonic() < deadline:
                self.cond.wait(timeout=max(0.0, deadline - time.monotonic()))
            return self.events[after:]

    def listener(self, run_id):
        def on_entry(entry, directory):
            stage = entry['stage']
            if stage not in STEP_STAGES:
                return
            text = entry.get('summary')
            if not text:
                return
            step = {'stage': stage, 'label': stage, 'text': str(text), 'time': entry['time'][11:19]}
            if entry.get('error'):
                step['failed'] = True
            self.emit(type='step', run=run_id, step=step)
        return on_entry

    # ---- running the agent ------------------------------------------------
    def start(self, text, image=None):
        with self.cond:
            if self.busy:
                return None
            self.busy = True
            self.run_count += 1
            run_id = self.run_count
            self.stop_event.clear()
        self.emit(type='user', run=run_id, text=text)
        threading.Thread(target=self._run, args=(run_id, text, image), daemon=True).start()
        return run_id

    def _instruction_with_context(self, text):
        if not self.history:
            return text
        lines = [f'- "{u}" -> {a[:200]}' for u, a in self.history[-HISTORY_TURNS:]]
        return ('Earlier in this chat (context only; the scene may have changed, observe again):\n'
                + '\n'.join(lines) + f'\nNew instruction: {text}')

    def _run(self, run_id, text, image=None):
        final, folder = None, None
        try:
            with self.hw_lock:
                folder, final = run_board_agent(self._instruction_with_context(text), self.board,
                                                listener=self.listener(run_id), stop_event=self.stop_event,
                                                image=image)
        except Exception as exc:
            final = f'Error: {exc}'
        finally:
            self.history.append((text, final or ''))
            self.emit(type='final', run=run_id, text=final or '(no answer)',
                      folder=str(folder) if folder else None,
                      stopped=self.stop_event.is_set())
            with self.cond:
                self.busy = False
                self.cond.notify_all()

    def stop(self):
        """Stop button: halt the agent and switch buzzer and motors off now, not at its next step.

        Does not take hw_lock (the running agent holds it); the board link has its own lock,
        so this waits at most for the command currently on the wire.
        """
        self.stop_event.set()
        self.board.request('STOP_ALL')

    def reset_board(self):
        """Back to the starting state (for recording test runs); the USB connection stays open."""
        with self.hw_lock:
            b = self.board.request
            b('STOP_ALL')                       # buzzer off, fan + motor 2 off
            b('LED', color=[0, 0, 0], pixels='all', brightness=0.3)   # off + default brightness
            b('ONBOARD_LED', on=False)
            b('RELAY', on=False)
            b('OLED_CLEAR')
            b('SERVO', port=1, angle=90)        # meter pointer to centre
            for port in (2, 3, 4):
                b('SERVO_RELEASE', port=port)
        print('Board reset to starting state.', flush=True)

    def board_status(self):
        """All sensor readings and output states, read directly (works while the agent runs)."""
        r = self.board.request('READ_SENSORS', which=['all'])
        return r.get('sensors', {})

    def status(self):
        return {'busy': self.busy, 'simulated': self.simulated,
                'model': f"{os.getenv('LLM_PROVIDER', 'openai')}/{os.getenv('LLM_MODEL') or os.getenv('OPENAI_MODEL', 'gpt-4.1-mini')}",
                'pico': getattr(self.board, 'port', '?'), 'events': len(self.events)}


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # keep the console for agent output

        def _send(self, code, body, ctype='application/json'):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass  # the browser tab closed or reloaded while waiting; harmless

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == '/':
                return self._send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
            if url.path == '/api/status':
                return self._send(200, state.status())
            if url.path == '/api/events':
                after = int(parse_qs(url.query).get('after', ['0'])[0])
                return self._send(200, {'events': state.events_after(after), 'status': state.status()})
            if url.path == '/api/board':
                try:
                    return self._send(200, state.board_status())
                except Exception as exc:
                    return self._send(500, {'error': str(exc)})
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            url = urlparse(self.path)
            try:
                length = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                return self._send(400, {'error': 'Invalid request length.'})
            if not 0 <= length <= MAX_REQUEST_BYTES:
                return self._send(413, {'error': 'Request is too large. Try sending a new webcam frame.'})
            try:
                data = json.loads(self.rfile.read(length) or b'{}')
            except ValueError:
                return self._send(400, {'error': 'bad json'})
            if not isinstance(data, dict):
                return self._send(400, {'error': 'Expected a JSON object.'})
            if url.path == '/api/send':
                text = str(data.get('text', '')).strip()[:500]
                if not text:
                    return self._send(400, {'error': 'empty'})
                try:
                    image = webcam_frame(data.get('image'))
                except ValueError as exc:
                    return self._send(400, {'error': str(exc)})
                run_id = state.start(text, image)
                return self._send(200, {'run': run_id}) if run_id else self._send(409, {'error': 'busy'})
            if url.path == '/api/stop':
                try:
                    state.stop()
                except Exception as exc:
                    return self._send(500, {'error': str(exc)})
                return self._send(200, {'ok': True})
            if url.path == '/api/reset':
                if state.busy:
                    return self._send(409, {'error': 'busy'})
                try:
                    state.reset_board()
                except Exception as exc:
                    return self._send(500, {'error': str(exc)})
                state.history.clear()
                state.emit(type='reset')
                return self._send(200, {'ok': True})
            if url.path == '/api/new':
                if state.busy:
                    return self._send(409, {'error': 'busy'})
                state.history.clear()          # the agent forgets earlier messages
                state.emit(type='reset')       # pages clear their thread (also on reload)
                return self._send(200, {'ok': True})
            self._send(404, {'error': 'not found'})
    return Handler


def serve(board, simulated=False, port=8765, open_browser=True):
    state = ChatState(board, simulated)
    server = ThreadingHTTPServer(('127.0.0.1', port), make_handler(state))
    url = f'http://localhost:{port}'
    print(f'Chat UI running at {url}  ({"SIMULATOR" if simulated else "real hardware"}). Ctrl+C to quit.')
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopping chat server.')
    finally:
        state.stop_event.set()
        server.server_close()
