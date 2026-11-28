"""LangChain tool-calling loop; run on computer, not Pico."""
import json
import math
import time
from datetime import datetime
from pathlib import Path
from langchain_core.messages import SystemMessage, HumanMessage, ToolMessage
import os
from langchain_core.tools import tool

TOLERANCE = 5.0
PROMPT = '''You control a physical meter pointer (servo on a Raspberry Pi Pico) using a
camera and tools. Interpret the user's instruction and select targets dynamically from
the latest observation. Image angle convention: left=0, up=90, right=180; a positive
delta increases the image angle (rotates toward the right side).
Observe first. The observation gives the measured pointer angle, visible targets, the
signed error_deg = target angle - pointer angle, the Pico potentiometer movement limit
(pico.max_step servo degrees, about max_visual_step_estimate image degrees per move) and
pico.safety_hold (true when the board's proximity sensor sees a hand; moves are refused).
Targets are identified by id:
- "<colour>_zone" (kind zone): the printed green / orange / red arcs of the meter, fixed,
  with span_deg. "Point to the red zone" means its centre angle_deg.
- "<colour>_object" (kind object): movable coloured objects placed by people. If several
  share a colour they are numbered (_1, _2 in order of increasing angle). "Red object"
  means an object, never the printed zone. If a request is ambiguous, stop and explain.
Commands may be short or spoken ("go to red", "red", "point green then blue"). A bare colour
means the one visible target of that colour, whether zone or object; only if both a zone
and an object (or several objects) of that colour are visible is it ambiguous. Spoken
commands come from speech-to-text and may contain small recognition errors (e.g. "read"
for "red"); interpret the obvious intent, but stop and explain if it is unclear.
Words like left/right/middle refer to the camera image (left = small angles).
If the needed rotation exceeds the step limit, plan several moves with checks between them.
Choose a signed visual delta in degrees and give a brief observable reason, not private
reasoning. The tool converts it to calibrated servo units and the Pico limits each step.
Commanded angle is NOT measured position. After every movement call observe or
verify_alignment before another movement.
Sequences ("A, then B") are done one target at a time, in order: once A's
verify_alignment passes, A is COMPLETE. Moving away from A afterwards is expected; never
return to, re-check or re-align a completed target. verify_alignment reports the
completed_targets list so far.
Use verify_alignment for each requested target (including intermediate targets in
sequences); it takes a fresh picture and calculates the measured angular error.
If verification fails, use the latest evidence to choose a correction. Reassess if the
target moves (re-read its angle every observation). Never guess positions of things that
are not detected, never move if the target or pointer is missing, and do not claim success
without passing checks for all requested targets. If a target is unreachable (outside the
servo range), ambiguous, missing, or there is no progress after repeated attempts, stop
and explain. Do not move on unrelated requests. Only one tool call per turn.
Stop after the user's goal is achieved; report what was actually verified.
'''

def _text(content):
    """Message content as plain text (Anthropic returns a list of content blocks)."""
    if isinstance(content, list):
        return ' '.join(b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text').strip()
    return str(content or '').strip()


class RunLog:
    def __init__(self, listener=None):
        self.directory = Path('logs') / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.directory.mkdir(parents=True)
        self.count = 0
        self.listener = listener  # e.g. the chat web page: called with every log entry

    def write(self, stage, **data):
        entry = {'time': datetime.now().isoformat(timespec='milliseconds'), 'stage': stage, **data}
        with (self.directory/'execution.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps(entry, ensure_ascii=False)+'\n')
        print(f'[{stage}] {json.dumps(data, ensure_ascii=False)}', flush=True)
        if self.listener:
            try:
                self.listener(json.loads(json.dumps(entry, default=str)), self.directory)
            except Exception as exc:  # the UI must never break the control loop
                print('listener error:', exc)

    def image_path(self):
        self.count += 1
        return self.directory / f'frame_{self.count:03d}.jpg'


def make_llm(tools):
    """LLM_PROVIDER=openai (default) or anthropic; model from LLM_MODEL / OPENAI_MODEL."""
    provider = os.getenv('LLM_PROVIDER', 'openai').lower()
    if provider == 'anthropic':
        from langchain_anthropic import ChatAnthropic
        model = os.getenv('LLM_MODEL') or 'claude-sonnet-5-5'
        llm = ChatAnthropic(model=model, temperature=0, timeout=45, max_retries=1)
        return llm.bind_tools(tools), f'anthropic/{model}'
    from langchain_openai import ChatOpenAI
    model = os.getenv('LLM_MODEL') or os.getenv('OPENAI_MODEL', 'gpt-4.1-mini')
    effort = os.getenv('LLM_REASONING_EFFORT')  # gpt-5 family: minimal | low | medium | high
    extra = {'reasoning_effort': effort} if effort else {'temperature': 0}
    llm = ChatOpenAI(model=model, timeout=90, max_retries=1, **extra)
    return llm.bind_tools(tools, parallel_tool_calls=False), f'openai/{model}'


def run_agent(instruction, camera, pico, calibration, max_turns=60, listener=None, stop_event=None):
    """stop_event (threading.Event): set it to stop the run before the next model turn."""
    log = RunLog(listener)
    last = None
    needs_check = False
    checks = []
    move_count = 0
    fault = False
    slope = float(calibration['visual_deg_per_command_deg'])
    log.write('USER', instruction=instruction, calibration=calibration)

    def snapshot():
        nonlocal last, needs_check
        obs, _ = camera.capture(log.image_path())
        obs['pico'] = pico.request('READ')
        obs['max_visual_step_estimate'] = round(obs['pico']['max_step'] * abs(slope), 2)
        obs['tolerance_deg'] = TOLERANCE
        if 'reachable_visual_range_deg' in calibration:
            obs['reachable_pointer_range_deg'] = calibration['reachable_visual_range_deg']
        stage = 'CHECK' if needs_check else 'SENSE'
        last = obs
        needs_check = False
        log.write(stage, observation=obs)
        return obs

    @tool
    def observe(reason: str) -> dict:
        """Capture fresh camera measurements and read the Pico movement limit. Give a brief purpose."""
        return snapshot()

    @tool
    def move_pointer(target: str, delta_deg: float, reason: str) -> dict:
        """Rotate the pointer toward a visible target id (e.g. red_zone, blue_object) by a signed IMAGE angle in degrees (positive = toward the right / larger angles), with a brief rationale. Pico limits each move."""
        nonlocal needs_check, move_count, fault
        if fault or needs_check or last is None or last['pointer_angle_deg'] is None or not last['targets']:
            return {'ok': False, 'error': 'Movement blocked: observe a valid pointer and targets first, or stop on fault.'}
        target = target.strip().lower()
        if target not in last['targets']:
            return {'ok': False, 'error': f'Target {target!r} is not in the latest observation; visible: {sorted(last["targets"])}.'}
        if not math.isfinite(delta_deg) or not -180 <= delta_deg <= 180:
            return {'ok': False, 'error': 'Invalid delta'}
        if move_count >= 35:
            return {'ok': False, 'error': 'Movement budget exhausted; stop.'}
        command_delta = round(delta_deg / slope)
        if command_delta == 0:
            return {'ok': False, 'error': 'Delta below resolution; verify or choose a different movement.'}
        # A movement is potentially physical even if the acknowledgement is lost.
        needs_check = True
        move_count += 1
        try:
            result = pico.request('MOVE', delta=command_delta)
        except RuntimeError as exc:
            if 'safety hold' in str(exc):
                # Pico refused before moving: not a fault, the agent may observe and retry later.
                needs_check = False
                move_count -= 1
                log.write('ACT', target=target, requested_visual_delta_deg=delta_deg,
                          command_delta=command_delta, refused=str(exc))
                return {'ok': False, 'error': str(exc), 'note': 'No movement happened. Observe again; '
                        'if safety_hold stays true, stop and ask the user to clear the area.'}
            fault = True
            raise
        except Exception:
            fault = True
            raise
        log.write('ACT', target=target, requested_visual_delta_deg=delta_deg, command_delta=command_delta, pico_reply=result)
        time.sleep(.25)
        return {'ok': True, 'pico_reply': result, 'note': 'Command only; observe actual angle before another movement.'}

    @tool
    def verify_alignment(target: str, reason: str) -> dict:
        """Capture fresh evidence and measure the absolute angular error between the pointer and a target id."""
        obs = snapshot()
        target = target.strip().lower()
        found = obs['targets'].get(target)
        error = found['error_deg'] if found else None
        result = {'target': target, 'absolute_error_deg': abs(error) if error is not None else None,
                  'aligned': error is not None and abs(error) <= TOLERANCE,
                  'image': obs['image'], 'observation': obs}
        checks.append({k: v for k, v in result.items() if k != 'observation'})
        # Passing checks in the order they happened, so the model can track sequence progress.
        result['completed_targets'] = [c['target'] for c in checks if c['aligned']]
        log.write('VERIFY', **checks[-1])
        return result

    tools = {t.name: t for t in (observe, move_pointer, verify_alignment)}
    final = 'Tool-call limit reached; task not confirmed.'
    messages = [SystemMessage(content=PROMPT), HumanMessage(content=instruction)]
    try:
        llm, model_id = make_llm(list(tools.values()))
        log.write('MODEL', model=model_id)
        for _ in range(max_turns):
            if stop_event is not None and stop_event.is_set():
                final = 'Stopped by the user before the task was confirmed.'
                break
            response = llm.invoke(messages)
            messages.append(response)
            summary = _text(response.content)
            if summary and response.tool_calls:
                # Any explanation the model gives alongside its tool choice (decision summary).
                log.write('PLAN', summary=summary)
            if not response.tool_calls:
                if needs_check and not fault:
                    messages.append(HumanMessage(content='You must obtain fresh feedback after the last movement before finishing.'))
                    continue
                final = summary or '(no final message)'
                break
            for call in response.tool_calls:
                name, args = call['name'], call['args']
                log.write('THINK', tool=name, arguments=args)
                try:
                    result = tools[name].invoke(args)
                except Exception as exc:
                    fault = True
                    result = {'ok': False, 'error': str(exc), 'note': 'Hardware or tool fault; stop movement.'}
                log.write('TOOL_RESULT', tool=name, result=result)
                messages.append(ToolMessage(content=json.dumps(result), tool_call_id=call['id']))
            if fault:
                final = 'Stopped because a tool or hardware fault occurred. Inspect hardware before continuing.'
                break
    except Exception as exc:
        final = f'Agent stopped: {exc}'
        log.write('ERROR', error=str(exc))
    finally:
        # Evidence, not an automatic claim that the instruction was satisfied.
        # A human compares the requested target(s) and order with these checks.
        log.write('END', agent_report=final, movements=move_count, verification_records=checks,
                  unchecked_movement=needs_check, fault=fault,
                  note='Score task success against the original instruction and verification records.')
    print('\nAgent:', final, '\nEvidence folder:', log.directory)
    return log.directory, final
