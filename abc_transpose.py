#!/usr/bin/env python3
"""Transpose ABC notation from stdin to stdout.

Usage:
    abc_transpose.py AMOUNT [--flats] [--diatonic] < in.abc > out.abc

Chromatic (default): AMOUNT is in semitones and the key changes.
Diatonic (-d): AMOUNT is in scale steps (1 = a second, 2 = a third, 7 = an
octave). The key is unchanged; notes move along its scale, and accidentals
keep their offset from the key signature.

Examples:
    abc_transpose.py 2 < tune.abc        # up a tone
    abc_transpose.py -3 -f < tune.abc    # down a minor third, prefer flats
    abc_transpose.py -d 2 < tune.abc     # up a diatonic third, same key

Handles K: lines and [K:] inline fields, notes (accidentals, octave marks),
bar-scoped accidentals, grace notes, chords, and "chord symbols". Notes are
respelled for the new key signature. Other info fields, lyrics, comments and
decorations are left untouched.
"""
import argparse
import re
import sys

LETTERS = 'CDEFGAB'
BASE = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
FIFTHS = {'F': -1, 'C': 0, 'G': 1, 'D': 2, 'A': 3, 'E': 4, 'B': 5}
MODES = {'maj': 0, 'ion': 0, 'mix': -1, 'dor': -2, 'min': -3,
         'aeo': -3, 'phr': -4, 'lyd': 1, 'loc': -5}
SHARP_ORDER = 'FCGDAEB'
FLAT_ORDER = 'BEADGCF'
SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']
ACC_IN = {'^^': 2, '^': 1, '=': 0, '_': -1, '__': -2}
ACC_OUT = {2: '^^', 1: '^', 0: '=', -1: '_', -2: '__'}
NAME_ACC = {'#': 1, 'b': -1, '': 0}
ACC_NAME = {v: k for k, v in NAME_ACC.items()}

KEY_RE = re.compile(r'^(\s*)([A-G])([#b]?)(\s*)(\S*)(.*)$', re.S)
CHORD_RE = re.compile(
    r'^([A-G])([#b]?)((?:maj|min|dim|aug|sus|add|m|M|\d|[#b+\-°ø()])*)'
    r'(?:/([A-G])([#b]?))?$')
TOKEN_RE = re.compile(r'''
    (?P<comment>%.*$)
  | (?P<quote>"[^"\n]*")
  | (?P<deco>![^!\n]*!|\+[^+\n]*\+)
  | (?P<field>\[[A-Za-z]:[^\]\n]*\])
  | (?P<bar>\|)
  | (?P<note>(?P<acc>\^\^|\^|__|_|=)?(?P<letter>[A-Ga-g])(?P<oct>[',]*))
''', re.X)


def signature(fifths):
    sig = dict.fromkeys(LETTERS, 0)
    if fifths > 0:
        for letter in SHARP_ORDER[:fifths]:
            sig[letter] = 1
    elif fifths < 0:
        for letter in FLAT_ORDER[:-fifths]:
            sig[letter] = -1
    return sig


def mode_shift(tok):
    t = tok.lower()
    if t[:3] in MODES:
        return MODES[t[:3]]
    if t == 'm':
        return -3
    return 0


def transpose_key(value, n, flats):
    """Return (new_value, old_fifths, new_fifths) or None if not a plain key."""
    m = KEY_RE.match(value)
    if not m:
        return None
    lead, letter, acc_s, ws, tok, rest = m.groups()
    acc = NAME_ACC[acc_s]
    shift = mode_shift(tok)
    old_f = FIFTHS[letter] + 7 * acc + shift
    pc = (BASE[letter] + acc + n) % 12
    best = None
    for new_letter in BASE:
        for new_acc in (-1, 0, 1):
            if (BASE[new_letter] + new_acc) % 12 != pc:
                continue
            f = FIFTHS[new_letter] + 7 * new_acc + shift
            rank = (abs(f), 0 if (f < 0) == flats else 1)
            if best is None or rank < best[0]:
                best = (rank, new_letter, new_acc, f)
    _, new_letter, new_acc, new_f = best
    name = new_letter + ACC_NAME[new_acc]
    return lead + name + ws + tok + rest, old_f, new_f


class Transposer:
    def __init__(self, n, flats, diatonic=False):
        self.n = n
        self.flats = flats
        self.diatonic = diatonic
        self.reset_tune()

    def reset_tune(self):
        self.old = signature(0)
        self.new = signature(0)
        self.new_f = 0
        self.reset_bar()

    def reset_bar(self):
        self.old_bar = {}
        self.new_bar = {}

    def prefer_flats(self):
        return self.new_f < 0 or (self.new_f == 0 and self.flats)

    def set_key(self, value):
        r = transpose_key(value, 0 if self.diatonic else self.n, self.flats)
        if r is None:
            return value
        new_value, old_f, new_f = r
        self.old, self.new, self.new_f = signature(old_f), signature(new_f), new_f
        self.reset_bar()
        return value if self.diatonic else new_value

    def spell(self, pc):
        for letter in LETTERS:
            if (BASE[letter] + self.new[letter]) % 12 == pc:
                return letter, self.new[letter]
        for letter in LETTERS:
            if BASE[letter] == pc:
                return letter, 0
        flats = self.prefer_flats()
        target = (pc + 1) % 12 if flats else (pc - 1) % 12
        letter = next(x for x in LETTERS if BASE[x] == target)
        return letter, (-1 if flats else 1)

    def note(self, m):
        acc_s, char, octs = m.group('acc'), m.group('letter'), m.group('oct')
        letter = char.upper()
        octave = (1 if char.islower() else 0) + octs.count("'") - octs.count(',')
        key = (letter, octave)
        if acc_s is not None:
            a = ACC_IN[acc_s]
            self.old_bar[key] = a
        else:
            a = self.old_bar.get(key, self.old[letter])
        if self.diatonic:
            idx = LETTERS.index(letter) + octave * 7 + self.n
            new_letter = LETTERS[idx % 7]
            new_octave = idx // 7
            new_acc = self.new[new_letter] + (a - self.old[letter])
        else:
            p = octave * 12 + BASE[letter] + a + self.n
            new_letter, new_acc = self.spell(p % 12)
            new_octave = (p - BASE[new_letter] - new_acc) // 12
        new_key = (new_letter, new_octave)
        out = ''
        if new_acc != self.new_bar.get(new_key, self.new[new_letter]):
            out = ACC_OUT[new_acc]
            self.new_bar[new_key] = new_acc
        if new_octave >= 1:
            return out + new_letter.lower() + "'" * (new_octave - 1)
        return out + new_letter + ',' * (-new_octave)

    def chord_name(self, letter, acc_s):
        if self.diatonic:
            off = NAME_ACC[acc_s] - self.old[letter]
            new_letter = LETTERS[(LETTERS.index(letter) + self.n) % 7]
            new_acc = self.new[new_letter] + off
            if abs(new_acc) > 1:
                return letter + acc_s
            return new_letter + ACC_NAME[new_acc]
        pc = (BASE[letter] + NAME_ACC[acc_s] + self.n) % 12
        return (FLAT_NAMES if self.prefer_flats() else SHARP_NAMES)[pc]

    def quote(self, text):
        m = CHORD_RE.match(text[1:-1])
        if not m:
            return text
        letter, acc_s, qual, bass, bass_acc = m.groups()
        out = self.chord_name(letter, acc_s) + qual
        if bass:
            out += '/' + self.chord_name(bass, bass_acc)
        return '"' + out + '"'

    def token(self, m):
        if m.group('note'):
            return self.note(m)
        if m.group('quote'):
            return self.quote(m.group('quote'))
        if m.group('bar'):
            self.reset_bar()
            return '|'
        if m.group('field'):
            f = m.group('field')
            if f[1] == 'K':
                return '[K:' + self.set_key(f[3:-1]) + ']'
            return f
        return m.group(0)

    def line(self, ln):
        if re.match(r'^\s*%', ln):
            return ln
        m = re.match(r'^([A-Zw]):(.*)$', ln)
        if m:
            if m.group(1) == 'X':
                self.reset_tune()
            elif m.group(1) == 'K':
                return 'K:' + self.set_key(m.group(2))
            return ln
        return TOKEN_RE.sub(self.token, ln)


def main():
    ap = argparse.ArgumentParser(
        description='Transpose ABC notation (stdin -> stdout).')
    ap.add_argument('amount', type=int,
                    help='semitones (chromatic) or scale steps (with -d); e.g. 2, -5')
    ap.add_argument('-d', '--diatonic', action='store_true',
                    help="shift along the key's scale instead of by semitones; key unchanged")
    ap.add_argument('-f', '--flats', action='store_true',
                    help='prefer flat keys when a key could be spelled either way')
    args = ap.parse_args()

    t = Transposer(args.amount, args.flats, args.diatonic)
    for raw in sys.stdin:
        eol = '\n' if raw.endswith('\n') else ''
        sys.stdout.write(t.line(raw.rstrip('\r\n')) + eol)


if __name__ == '__main__':
    main()

