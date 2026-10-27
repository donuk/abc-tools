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
bar-scoped accidentals, grace notes, chords, and "chord symbols".
Info fields, lyrics, comments and decorations are left untouched.
Notes are respelled for the new key signature.
"""
import argparse
import re
import sys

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
  | (?P<note>(?P<acc>\^\^|\^|__|_|=)?(?P<l>[A-Ga-g])(?P<oct>[',]*))
''', re.X)


def signature(fifths):
    sig = {l: 0 for l in 'ABCDEFG'}
    if fifths > 0:
        for l in SHARP_ORDER[:fifths]:
            sig[l] = 1
    elif fifths < 0:
        for l in FLAT_ORDER[:-fifths]:
            sig[l] = -1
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
    lead, letter, a, ws, tok, rest = m.groups()
    acc = {'#': 1, 'b': -1, '': 0}[a]
    shift = mode_shift(tok)
    old_f = FIFTHS[letter] + 7 * acc + shift
    pc = (BASE[letter] + acc + n) % 12
    best = None
    for l2 in BASE:
        for a2 in (-1, 0, 1):
            if (BASE[l2] + a2) % 12 != pc:
                continue
            f = FIFTHS[l2] + 7 * a2 + shift
            rank = (abs(f), 0 if (f < 0) == flats else 1)
            if best is None or rank < best[0]:
                best = (rank, l2, a2, f)
    _, l2, a2, new_f = best
    name = l2 + {1: '#', -1: 'b', 0: ''}[a2]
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
        self.old_bar = {}
        self.new_bar = {}

    def prefer_flats(self):
        return self.new_f < 0 or (self.new_f == 0 and self.flats)

    def set_key(self, value):
        if self.diatonic:
            r = transpose_key(value, 0, self.flats)
            if r is None:
                return value
            self.old = self.new = signature(r[1])
            self.new_f = r[1]
            self.old_bar, self.new_bar = {}, {}
            return value  # key text unchanged
        r = transpose_key(value, self.n, self.flats)
        if r is None:
            return value
        new_value, old_f, new_f = r
        self.old, self.new, self.new_f = signature(old_f), signature(new_f), new_f
        self.old_bar, self.new_bar = {}, {}
        return new_value

    def spell(self, pc):
        for l in 'CDEFGAB':
            if (BASE[l] + self.new[l]) % 12 == pc:
                return l, self.new[l]
        for l in 'CDEFGAB':
            if BASE[l] == pc:
                return l, 0
        target = (pc + 1) % 12 if self.prefer_flats() else (pc - 1) % 12
        l = next(x for x in 'CDEFGAB' if BASE[x] == target)
        return l, (-1 if self.prefer_flats() else 1)

    def note(self, m):
        acc_s, l, octs = m.group('acc'), m.group('l'), m.group('oct')
        letter = l.upper()
        octave = (1 if l.islower() else 0) + octs.count("'") - octs.count(',')
        key = (letter, octave)
        if acc_s is not None:
            a = ACC_IN[acc_s]
            self.old_bar[key] = a
        else:
            a = self.old_bar.get(key, self.old[letter])
        if self.diatonic:
            idx = 'CDEFGAB'.index(letter) + octave * 7 + self.n
            nl = 'CDEFGAB'[idx % 7]
            noct = idx // 7
            na = self.new[nl] + (a - self.old[letter])
        else:
            p = octave * 12 + BASE[letter] + a + self.n
            nl, na = self.spell(p % 12)
            noct = (p - BASE[nl] - na) // 12
        out = ''
        if na != self.new_bar.get((nl, noct), self.new[nl]):
            out = ACC_OUT[na]
            self.new_bar[(nl, noct)] = na
        if noct >= 1:
            return out + nl.lower() + "'" * (noct - 1)
        return out + nl + ',' * (-noct)

    def chord_name(self, letter, a):
        if self.diatonic:
            off = {'#': 1, 'b': -1, '': 0}[a] - self.old[letter]
            nl = 'CDEFGAB'[('CDEFGAB'.index(letter) + self.n) % 7]
            na = self.new[nl] + off
            if abs(na) > 1:
                return letter + a
            return nl + {1: '#', -1: 'b', 0: ''}[na]
        pc = (BASE[letter] + {'#': 1, 'b': -1, '': 0}[a] + self.n) % 12
        return (FLAT_NAMES if self.prefer_flats() else SHARP_NAMES)[pc]

    def quote(self, text):
        m = CHORD_RE.match(text[1:-1])
        if not m:
            return text
        l, a, qual, bl, ba = m.groups()
        out = self.chord_name(l, a) + qual
        if bl:
            out += '/' + self.chord_name(bl, ba)
        return '"' + out + '"'

    def token(self, m):
        k = m.lastgroup
        if m.group('note'):
            return self.note(m)
        if m.group('quote'):
            return self.quote(m.group('quote'))
        if m.group('bar'):
            self.old_bar, self.new_bar = {}, {}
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
    ap = argparse.ArgumentParser(description='Transpose ABC notation (stdin -> stdout).')
    ap.add_argument('amount', type=int,
                    help='semitones (chromatic) or scale steps (with -d); e.g. 2, -5')
    ap.add_argument('-d', '--diatonic', action='store_true',
                    help='shift along the key\'s scale instead of by semitones; key unchanged')
    ap.add_argument('-f', '--flats', action='store_true',
                    help='prefer flat keys when a key could be spelled either way')
    args = ap.parse_args()

    t = Transposer(args.amount, args.flats, args.diatonic)
    for raw in sys.stdin:
        nl = '\n' if raw.endswith('\n') else ''
        sys.stdout.write(t.line(raw.rstrip('\r\n')) + nl)


if __name__ == '__main__':
    main()

