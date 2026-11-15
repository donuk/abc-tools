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

from abclib import (ACC_OUT, BASE, FIFTHS, FLAT_NAMES, SHARP_NAMES, Key,
                    Transformer, format_note, signature)

CHORD_RE = re.compile(
    r'^([A-G])([#b]?)((?:maj|min|dim|aug|sus|add|m|M|\d|[#b+\-°ø()])*)'
    r'(?:/([A-G])([#b]?))?$')


def transpose_key(key, n, flats):
    """Return (new_key_name, new_fifths) for a Key shifted by n semitones."""
    pc = (BASE[key.letter] + key.acc + n) % 12
    best = None
    for l2 in BASE:
        for a2 in (-1, 0, 1):
            if (BASE[l2] + a2) % 12 != pc:
                continue
            f = FIFTHS[l2] + 7 * a2 + key.shift
            rank = (abs(f), 0 if (f < 0) == flats else 1)
            if best is None or rank < best[0]:
                best = (rank, l2, a2, f)
    _, l2, a2, new_f = best
    return l2 + {1: '#', -1: 'b', 0: ''}[a2], new_f


class Transposer(Transformer):
    def __init__(self, n, flats, diatonic=False):
        self.n = n
        self.flats = flats
        self.diatonic = diatonic
        super().__init__()

    def reset_tune(self):
        super().reset_tune()
        self.new_f = 0

    def prefer_flats(self):
        return self.new_f < 0 or (self.new_f == 0 and self.flats)

    def key(self, value):
        key = Key.parse(value)
        if key is None:
            return value
        if self.diatonic:
            self.old = self.new = key.signature()
            self.new_f = key.fifths
            self.reset_bar()
            return value  # key text unchanged
        name, new_f = transpose_key(key, self.n, self.flats)
        self.old, self.new, self.new_f = (key.signature(),
                                          signature(new_f), new_f)
        self.reset_bar()
        return key.render(name=name)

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

    def note(self, note):
        letter = note.letter
        a = note.sounding_accidental(self.old, self.old_bar)
        if note.acc is not None:
            self.old_bar[note.key] = a
        if self.diatonic:
            idx = 'CDEFGAB'.index(letter) + note.octave * 7 + self.n
            nl = 'CDEFGAB'[idx % 7]
            noct = idx // 7
            na = self.new[nl] + (a - self.old[letter])
        else:
            p = note.octave * 12 + BASE[letter] + a + self.n
            nl, na = self.spell(p % 12)
            noct = (p - BASE[nl] - na) // 12
        out = ''
        if na != self.new_bar.get((nl, noct), self.new[nl]):
            out = ACC_OUT[na]
            self.new_bar[(nl, noct)] = na
        return out + format_note(nl, noct)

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

    def chord_symbol(self, text):
        m = CHORD_RE.match(text[1:-1])
        if not m:
            return text
        l, a, qual, bl, ba = m.groups()
        out = self.chord_name(l, a) + qual
        if bl:
            out += '/' + self.chord_name(bl, ba)
        return '"' + out + '"'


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
    t.run(sys.stdin, sys.stdout)


if __name__ == '__main__':
    main()
