"""Songs and note names for the EDU PICO piezo buzzer.

A song is a string of "NOTE:beats" tokens, e.g. "C5:1 D5:0.5 R:1" (R = rest).
Notes: C D E F G A B with optional # or b and an octave (C4 = middle C).
The piezo sounds best around octaves 5-6, so melodies are written there.
"""
import re

SEMITONE = {'C': -9, 'D': -7, 'E': -5, 'F': -4, 'G': -2, 'A': 0, 'B': 2}


def note_freq(name):
    """'A4' -> 440.0, 'C#5' -> 554.4, 'R' / 'rest' -> 0."""
    name = str(name).strip()
    if name.upper() in ('R', 'REST', '0', '-'):
        return 0.0
    m = re.fullmatch(r'([A-Ga-g])([#b]?)(-?\d)', name)
    if not m:
        return float(name)          # already a frequency in Hz
    letter, acc, octave = m.groups()
    n = SEMITONE[letter.upper()] + (1 if acc == '#' else -1 if acc == 'b' else 0) + 12 * (int(octave) - 4)
    return round(440.0 * 2 ** (n / 12), 1)


def to_notes(score, beat=0.3, gap=0.03):
    """'C5:1 E5:0.5 R:1' -> [[freq, seconds], ...]; a tiny gap keeps repeated notes separate."""
    out = []
    for token in score.split():
        name, _, beats = token.partition(':')
        seconds = float(beats or 1) * beat
        f = note_freq(name)
        if f and seconds > gap * 2:
            out += [[f, round(seconds - gap, 3)], [0, gap]]
        else:
            out.append([f, round(seconds, 3)])
    return out


# Traditional / public-domain melodies (one verse or the main theme each).
SONGS = {
    'twinkle twinkle little star': (0.32, '''
        C5 C5 G5 G5 A5 A5 G5:2  F5 F5 E5 E5 D5 D5 C5:2
        G5 G5 F5 F5 E5 E5 D5:2  G5 G5 F5 F5 E5 E5 D5:2
        C5 C5 G5 G5 A5 A5 G5:2  F5 F5 E5 E5 D5 D5 C5:2'''),
    'happy birthday': (0.32, '''
        G5:0.75 G5:0.25 A5 G5 C6 B5:2   G5:0.75 G5:0.25 A5 G5 D6 C6:2
        G5:0.75 G5:0.25 G6 E6 C6 B5 A5:2   F6:0.75 F6:0.25 E6 C6 D6 C6:2'''),
    'jingle bells': (0.26, '''
        E5 E5 E5:2 E5 E5 E5:2 E5 G5 C5:1.5 D5:0.5 E5:4
        F5 F5 F5:1.5 F5:0.5 F5 E5 E5 E5:0.5 E5:0.5 E5 D5 D5 E5 D5:2 G5:2
        E5 E5 E5:2 E5 E5 E5:2 E5 G5 C5:1.5 D5:0.5 E5:4
        F5 F5 F5:1.5 F5:0.5 F5 E5 E5 E5:0.5 E5:0.5 G5 G5 F5 D5 C5:4'''),
    'ode to joy': (0.33, '''
        E5 E5 F5 G5 G5 F5 E5 D5 C5 C5 D5 E5 E5:1.5 D5:0.5 D5:2
        E5 E5 F5 G5 G5 F5 E5 D5 C5 C5 D5 E5 D5:1.5 C5:0.5 C5:2'''),
    'brahms lullaby': (0.36, '''
        E5 E5 G5:2 E5 E5 G5:2 E5 G5 C6 B5:1.5 A5:0.5 A5 G5:2
        D5 E5 F5:2 D5 D5 E5 F5:2 D5 F5 B5 A5 G5 B5 C6:3'''),
    'fur elise': (0.17, '''
        E6 D#6 E6 D#6 E6 B5 D6 C6 A5:3 C5 E5 A5 B5:3 E5 G#5 B5 C6:3
        E5 E6 D#6 E6 D#6 E6 B5 D6 C6 A5:3 C5 E5 A5 B5:3 E5 C6 B5 A5:4'''),
    'old macdonald': (0.3, '''
        G5 G5 G5 D5 E5 E5 D5:2 B5 B5 A5 A5 G5:3 R:1
        D5 G5 G5 G5 D5 E5 E5 D5:2 B5 B5 A5 A5 G5:3'''),
    'london bridge is falling down': (0.3, '''
        G5:1.5 A5:0.5 G5 F5 E5 F5 G5:2 D5 E5 F5:2 E5 F5 G5:2
        G5:1.5 A5:0.5 G5 F5 E5 F5 G5:2 D5:2 G5:2 E5 C5:3'''),
    'row row row your boat': (0.3, '''
        C5:1.5 C5:1.5 C5 D5:0.5 E5:1.5 E5 D5:0.5 E5 F5:0.5 G5:3
        C6:0.5 C6:0.5 C6:0.5 G5:0.5 G5:0.5 G5:0.5 E5:0.5 E5:0.5 E5:0.5 C5:0.5 C5:0.5 C5:0.5
        G5 F5:0.5 E5 D5:0.5 C5:3'''),
    'frere jacques': (0.3, '''
        C5 D5 E5 C5 C5 D5 E5 C5 E5 F5 G5:2 E5 F5 G5:2
        G5:0.5 A5:0.5 G5:0.5 F5:0.5 E5 C5 G5:0.5 A5:0.5 G5:0.5 F5:0.5 E5 C5
        C5 G4 C5:2 C5 G4 C5:2'''),
    'mary had a little lamb': (0.3, '''
        E5 D5 C5 D5 E5 E5 E5:2 D5 D5 D5:2 E5 G5 G5:2
        E5 D5 C5 D5 E5 E5 E5 E5 D5 D5 E5 D5 C5:4'''),
}

# Cytron's own buzzer demo on the board (edu_pico_lib/edu_audio_buzzer.py), note for note.
CYTRON_DEMO = [2637, 2637, 0, 2637, 0, 2093, 2637, 0, 3136, 0, 0, 0, 1568, 0, 0, 0, 2093, 0, 0, 1568, 0, 0,
               1319, 0, 0, 1760, 0, 1976, 0, 1865, 1760, 0, 1568, 2637, 0, 3136, 3520, 0, 2794, 3136, 0,
               2637, 0, 2093, 2349, 1976, 0, 0, 0, 0, 0]

SHORT_SOUNDS = {
    'beep': [[1000, 0.15]],
    'double beep': [[1000, 0.12], [0, 0.08], [1000, 0.12]],
    'alarm': [[880, 0.25], [660, 0.25]] * 6,
    'happy': [[523, 0.15], [659, 0.15], [784, 0.15], [1047, 0.3]],
    'sad': [[784, 0.3], [659, 0.3], [523, 0.5]],
    'doorbell': [[659, 0.4], [523, 0.6]],
    'success': [[784, 0.1], [1047, 0.2]],
    'error': [[220, 0.4]],
    'good night': to_notes('G5:1 E5:1 C5:2', beat=0.35),
}


def song_names():
    return list(SONGS) + ['cytron demo melody']


def get_song(name):
    """Song name (loose match) -> notes, or None."""
    key = re.sub(r'[^a-z ]', '', str(name).lower()).strip()
    if not key:
        return None
    if 'cytron' in key or 'demo' in key:
        return [[f, 0.15] for f in CYTRON_DEMO]
    for title, (beat, score) in SONGS.items():
        if key == title or key in title or title in key:
            return to_notes(score, beat=beat)
    return None
