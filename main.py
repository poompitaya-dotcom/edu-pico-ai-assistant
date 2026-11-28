"""EDU PICO board assistant.

    python main.py                 chat page on the real board (http://localhost:8765)
    python main.py --sim           chat page with a simulated board (no hardware)
    python main.py cli [--sim]     same agent in the terminal
    python main.py test            quick self-test of every component (no AI)
    python main.py report          readable log of the latest run
"""
import argparse
import json
import os
import time

from dotenv import load_dotenv


def open_board(sim):
    if sim:
        from sim_board import SimBoard
        return SimBoard()
    from hardware import Pico
    board = Pico(os.getenv('PICO_PORT', 'auto'))
    info = board.request('INFO')
    if 'components' not in info:
        raise RuntimeError('The board runs old firmware. Copy circuitpython/code.py to the CIRCUITPY drive.')
    missing = [k for k, v in info['components'].items() if v != 'ok']
    print(f'Connected to {info["board"]} on {board.port}.' + (f' Unavailable: {missing}' if missing else ' All components OK.'))
    return board


def self_test(board):
    print(json.dumps(board.request('INFO')['components'], indent=1))
    print('Sensors:', json.dumps(board.request('READ_SENSORS', which=['all'])['sensors'], indent=1))
    print('LEDs white -> off, beep, OLED text ...')
    board.request('LED', color=[255, 255, 255], pixels='all', brightness=0.3)
    board.request('BUZZER', notes=[[1000, 0.15]])
    board.request('OLED', lines=['Self-test OK'])
    time.sleep(1)
    board.request('LED_OFF')
    board.request('OLED_CLEAR')
    print('Done.')


def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', nargs='?', default='chat', choices=['chat', 'cli', 'test', 'report'])
    parser.add_argument('--sim', action='store_true', help='simulated board, no hardware needed')
    parser.add_argument('--port', type=int, default=8765, help='chat page port')
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--log', help='report mode: log folder (default: latest)')
    args = parser.parse_args()

    if args.mode == 'report':
        from report import write_report
        write_report(args.log)
        return
    board = open_board(args.sim)
    try:
        if args.mode == 'test':
            self_test(board)
        elif args.mode == 'chat':
            from chat_server import serve
            serve(board, simulated=args.sim, port=args.port, open_browser=not args.no_browser)
        else:
            from board_agent import run_board_agent
            print('Board assistant ready. Type a request, q to quit.')
            while True:
                text = input('You> ').strip()
                if text.lower() == 'q':
                    break
                if text:
                    run_board_agent(text, board)
    finally:
        try:
            board.request('STOP_ALL')
        except Exception:
            pass
        board.close()


if __name__ == '__main__':
    main()
