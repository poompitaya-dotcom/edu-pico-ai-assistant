"""Turn logs/<run>/execution.jsonl into a readable Agent Execution Log (execution_log.md).

    python main.py report                 # latest run
    python main.py report --log logs/2026...
"""
import json
from pathlib import Path


def _latest():
    runs = sorted(p for p in Path('logs').glob('*') if (p / 'execution.jsonl').exists())
    if not runs:
        raise SystemExit('No runs found in logs/. Run the agent first.')
    return runs[-1]


def _obs_summary(obs):
    targets = ', '.join(f"{c} at {t['angle_deg']}° (error {t['error_deg']}°)" for c, t in obs.get('targets', {}).items())
    pico = obs.get('pico', {})
    return (f"pointer {obs.get('pointer_angle_deg')}°; targets: {targets or 'none'}; "
            f"pointer strength {obs.get('pointer_detection_strength')}; "
            f"Pico cmd {pico.get('commanded_angle')}, pot max step {pico.get('max_step')}; "
            f"image `{Path(obs.get('image', '')).name}`")


def _row(e):
    s = e['stage']
    if s in ('SENSE', 'CHECK', 'PLAN', 'THINK', 'ACT', 'ERROR') and e.get('summary'):
        return s, e['summary']   # board-assistant log entries carry a ready summary
    if s == 'USER':
        return 'User instruction', e['instruction']
    if s == 'MODEL':
        return 'Model', e['model']
    if s in ('SENSE', 'CHECK'):
        return s, _obs_summary(e['observation'])
    if s == 'PLAN':
        return 'THINK (summary)', e['summary']
    if s == 'THINK':
        args = dict(e['arguments'])
        reason = args.pop('reason', '')
        return 'THINK (tool choice)', f"**{e['tool']}**({json.dumps(args)}) — {reason}"
    if s == 'ACT':
        r = e['pico_reply']
        return 'ACT', (f"target {e.get('target', e.get('color'))}: requested {e['requested_visual_delta_deg']}° visual → "
                       f"{e['command_delta']} servo cmd; Pico applied {r.get('applied_command_delta')} "
                       f"(cmd now {r.get('commanded_angle')}, limit {r.get('max_step')})")
    if s == 'VERIFY':
        return 'CHECK (verify)', (f"{e.get('target', e.get('color'))}: |error| = {e['absolute_error_deg']}° → "
                                  f"{'ALIGNED' if e['aligned'] else 'NOT aligned'}")
    if s == 'TOOL_RESULT':
        r = e['result']
        if isinstance(r, dict) and r.get('ok') is False:
            return 'Tool result', f"{e['tool']} refused/failed: {r.get('error')}"
        return None
    if s == 'ERROR':
        return 'ERROR', e['error']
    if s == 'END':
        if 'movements' not in e:        # board-assistant run
            return 'END', f"agent report: {e['agent_report']} | actions {e.get('actions')}, fault {e.get('fault')}"
        return 'END', (f"agent report: {e['agent_report']} | movements {e['movements']}, fault {e['fault']}, "
                       f"unchecked movement {e['unchecked_movement']}")
    return s, json.dumps({k: v for k, v in e.items() if k not in ('time', 'stage')})


def write_report(folder=None):
    folder = Path(folder) if folder else _latest()
    entries = [json.loads(l) for l in (folder / 'execution.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
    lines = [f'# Agent Execution Log — {folder.name}', '',
             '| # | Time | Stage | Details |', '|---|---|---|---|']
    n = 0
    for e in entries:
        row = _row(e)
        if row:
            n += 1
            detail = str(row[1]).replace('|', '\\|').replace('\n', ' ')
            lines.append(f"| {n} | {e['time'][11:23]} | {row[0]} | {detail} |")
    # Board-assistant ACT entries name a board command; meter-pointer ones do not.
    if any('command' in e for e in entries if e['stage'] in ('SENSE', 'CHECK', 'ACT')):
        lines += _board_metrics(entries)
    else:
        lines += _pointer_metrics(entries)
    out = folder / 'execution_log.md'
    out.write_text('\n'.join(lines) + '\n', encoding='utf8')
    print('Wrote', out)
    return out


def _board_metrics(entries):
    acts = [e for e in entries if e['stage'] == 'ACT']
    refused = sum(1 for e in acts if e.get('error'))
    checks = sum(1 for e in entries if e['stage'] == 'CHECK')
    return ['', '## Metrics', '',
            f'- Actions carried out: {len(acts) - refused}',
            f'- Actions refused by the board: {refused}',
            f'- Check readings after acting: {checks}',
            '', 'Task success must be judged against the original instruction and the readings above; '
            'the agent report alone is not evidence.']


def _pointer_metrics(entries):
    verifies = [e for e in entries if e['stage'] == 'VERIFY']
    moves = [e for e in entries if e['stage'] == 'ACT']
    return ['', '## Metrics (from verification records)', '',
            f'- Movements executed: {len(moves)}',
            f'- Verifications: ' + (', '.join(f"{v.get('target', v.get('color'))} {v['absolute_error_deg']}° "
                                              f"{'pass' if v['aligned'] else 'fail'}" for v in verifies) or 'none'),
            '- Error after each move (from CHECK observations): ' + _errors_after_moves(entries),
            '', 'Task success must be judged against the original instruction (correct target(s), correct order, '
            'final error within tolerance); the agent report alone is not evidence.']


def _errors_after_moves(entries):
    out, target = [], None
    for e in entries:
        if e['stage'] == 'ACT':
            target = e.get('target', e.get('color'))
        elif e['stage'] == 'CHECK' and target:
            t = e['observation'].get('targets', {}).get(target)
            out.append(f"{target} {abs(t['error_deg']) if t and t['error_deg'] is not None else 'n/a'}°")
    return ', '.join(out) or 'none'


if __name__ == '__main__':
    import sys
    write_report(sys.argv[1] if len(sys.argv) > 1 else None)
