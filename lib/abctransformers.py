#!/usr/bin/env python3
"""ABC source transformations, as composable Transformer objects.

Each class reads lines with the parser in lib/abclib.py and rewrites only the
parts it cares about. Combine them with lib.abclib.Pipeline, or use
abc_transform.py.
"""
import re
import sys

from .abclib import (ACC_OUT, BASE, FIFTHS, FLAT_NAMES, SHARP_NAMES, Key,
                     Transformer, format_note, parse_key_arg, signature)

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
    """Shift notes and keys chromatically or diatonically."""

    def __init__(self, n, flats=False, diatonic=False):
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
            if na not in ACC_OUT:
                # An accidental beyond a double sharp/flat cannot be written
                # in ABC; respell the same pitch enharmonically.
                p = noct * 12 + BASE[nl] + na
                nl, na = self.spell(p % 12)
                noct = (p - BASE[nl] - na) // 12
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


class Rekeyer(Transformer):
    """Change the key signature while keeping sounding pitches unchanged."""

    def __init__(self, target):
        if not isinstance(target, Key):
            target = parse_key_arg(target)
        self.target_name = target.name
        self.target_mode = target.mode_text
        self.target_f = target.fifths
        super().__init__()

    def reset_tune(self):
        super().reset_tune()
        self.new = signature(self.target_f)

    def key(self, value):
        info = Key.parse(value)
        if info is None:
            sys.stderr.write(
                'abc: cannot interpret key %r; leaving it alone\n'
                % value.strip())
            return value
        self.old = info.signature()
        self.new = signature(self.target_f)
        self.reset_bar()
        return info.render(name=self.target_name, mode_text=self.target_mode)

    def note(self, note):
        a = note.sounding_accidental(self.old, self.old_bar)
        if note.acc is not None:
            self.old_bar[note.key] = a
        out = ''
        if a != self.new_bar.get(note.key, self.new[note.letter]):
            out = ACC_OUT[a]
            self.new_bar[note.key] = a
        return out + note.text
