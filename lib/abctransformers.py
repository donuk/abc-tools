#!/usr/bin/env python3
"""ABC source transformations, as composable Transformer objects.

Each class reads lines with the parser in lib/abclib.py and rewrites only the
parts it cares about. Combine them with lib.abclib.Pipeline, or use
abc_transform.py.
"""
import re
import sys
from fractions import Fraction

from .abclib import (ACC_OUT, BASE, FIFTHS, FLAT_NAMES, SHARP_NAMES, Key,
                     Note, Transformer, format_note, parse_key_arg, signature)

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


_LEN = r'(?:\d+(?:/\d*)?|/+\d*)?'
_BROKEN = r'[<>]+'
REBAR_TOKEN_RE = re.compile(rf'''
    (?P<comment>%.*$)
  | (?P<quote>"[^"\n]*")
  | (?P<deco>![^!\n]*!|\+[^+\n]*\+)
  | (?P<grace>\{{[^}}\n]*\}})
  | (?P<field>\[[A-Za-z]:[^\]\n]*\])
  | (?P<chord>\[(?P<chordbody>(?:\^\^|\^|__|_|=)?[A-Ga-g][^\]]*)\]
       (?P<chordlen>{_LEN})(?P<chordbroken>{_BROKEN})?)
  | (?P<bar>\[[12]|[\[\]:|]+)
  | (?P<tuplet>\(\d*(?::\d*)?(?::\d*)?)
  | (?P<note>(?P<acc>\^\^|\^|__|_|=)?(?P<l>[A-Ga-g])(?P<oct>[',]*)
       (?P<len>{_LEN})(?P<broken>{_BROKEN})?)
  | (?P<rest>[zxZ](?P<rlen>{_LEN})(?P<rbroken>{_BROKEN})?)
''', re.X)

CHORD_NOTE_RE = re.compile(
    r"(?P<acc>\^\^|\^|__|_|=)?(?P<l>[A-Ga-g])(?P<oct>[',]*)")


def length_multiplier(text):
    """Convert an ABC length suffix such as 2, /2, // or 3/2 to a Fraction."""
    if not text:
        return Fraction(1)
    if '/' not in text:
        return Fraction(int(text))
    left, _, right = text.partition('/')
    numerator = int(left) if left else 1
    slashes = 1 + len(right) - len(right.lstrip('/'))
    denominator = right.lstrip('/')
    if denominator:
        return Fraction(numerator, int(denominator))
    return Fraction(numerator, 2 ** slashes)


def parse_meter(text):
    """Parse an M: value such as 4/4, 6/8, C or C|.

    Returns the meter as a fraction and the denominator as written, which is
    the beat unit (4/4 uses quarter-note beats even though the fraction
    reduces to 1).
    """
    value = text.strip()
    if value in ('C', 'c'):
        return Fraction(4, 4), 4
    if value in ('C|', 'c|'):
        return Fraction(2, 2), 2
    if '/' in value:
        numerator, denominator = value.split('/', 1)
        n, d = int(numerator), int(denominator)
        return Fraction(n, d), d
    return Fraction(int(value), 1), 1


class Rebarer(Transformer):
    """Remove existing barlines and insert one every BEATS beats.

    BEATS is measured in units of the M: denominator (eighth notes in 11/8,
    quarter notes in 4/4). The note lengths used to fill each bar come from
    L:, or from ABC's default L: derived from M:. Accidentals are adjusted so
    that moving the barlines does not change the sounding pitches.
    """

    def __init__(self, beats):
        self.beats = Fraction(beats)
        if self.beats <= 0:
            raise ValueError('bar length must be positive')
        super().__init__()

    def reset_tune(self):
        super().reset_tune()
        self.key_sig = signature(0)
        self.meter = Fraction(4, 4)
        self.meter_denominator = 4
        self.length_unit = Fraction(1, 8)
        self.length_is_explicit = False
        self.position = Fraction(0)
        self.pending_broken = Fraction(1)
        self.tuplet_left = 0
        self.tuplet_factor = Fraction(1)

    @property
    def bar_length(self):
        return self.beats / self.meter_denominator

    def set_meter(self, value):
        try:
            meter, denominator = parse_meter(value)
        except (ValueError, ZeroDivisionError):
            return
        self.meter = meter
        self.meter_denominator = denominator
        if not self.length_is_explicit:
            self.length_unit = (Fraction(1, 16) if meter < Fraction(3, 4)
                                else Fraction(1, 8))

    def set_length(self, value):
        try:
            self.length_unit = Fraction(value.strip())
        except (ValueError, ZeroDivisionError):
            return
        self.length_is_explicit = True

    def key(self, value):
        info = Key.parse(value)
        if info is not None:
            self.key_sig = self.old = self.new = info.signature()
            self.old_bar = {}
            self.new_bar = {}
        return value

    def line(self, ln):
        if re.match(r'^\s*%', ln):
            return ln
        m = re.match(r'^([A-Za-z]):(.*)$', ln)
        if m:
            field, value = m.groups()
            if field == 'X':
                self.reset_tune()
            elif field == 'K':
                return 'K:' + self.key(value)
            elif field == 'L':
                self.set_length(value)
            elif field == 'M':
                self.set_meter(value)
            return ln
        return REBAR_TOKEN_RE.sub(self.token, ln)

    def start_tuplet(self, text):
        parts = text[1:].split(':')
        try:
            p = int(parts[0]) if parts[0] else 3
            q = (int(parts[1]) if len(parts) > 1 and parts[1]
                 else (3 if p == 2 else max(p - 1, 1)))
            r = int(parts[2]) if len(parts) > 2 and parts[2] else p
        except ValueError:
            return
        if p:
            self.tuplet_factor = Fraction(q, p)
            self.tuplet_left = r

    def measure(self, match, length_group, broken_group):
        """Return the duration of a timed token and update tuplet state."""
        multiplier = length_multiplier(match.group(length_group) or '')
        multiplier *= self.pending_broken
        self.pending_broken = Fraction(1)
        broken = match.group(broken_group)
        if broken:
            n = len(broken)
            long = Fraction(2 ** (n + 1) - 1, 2 ** n)
            short = Fraction(1, 2 ** n)
            current, following = ((long, short) if broken[0] == '>'
                                  else (short, long))
            multiplier *= current
            self.pending_broken = following
        if self.tuplet_left:
            multiplier *= self.tuplet_factor
            self.tuplet_left -= 1
            if self.tuplet_left == 0:
                self.tuplet_factor = Fraction(1)
        return self.length_unit * multiplier

    def advance(self, duration):
        """Add a duration, emitting a barline whenever a bar is filled."""
        self.position += duration
        bars = ''
        while self.position >= self.bar_length:
            bars += '|'
            self.position -= self.bar_length
            self.new_bar = {}
        return bars

    def accidental(self, note):
        a = note.sounding_accidental(self.key_sig, self.old_bar)
        if note.acc is not None:
            self.old_bar[note.key] = a
        if a != self.new_bar.get(note.key, self.key_sig[note.letter]):
            self.new_bar[note.key] = a
            return ACC_OUT[a]
        return ''

    def chord_note(self, match):
        note = Note.parse(match)
        return self.accidental(note) + note.text

    def token(self, match):
        if (match.group('comment') or match.group('quote')
                or match.group('deco') or match.group('grace')):
            return match.group(0)
        if match.group('field'):
            field = match.group('field')
            if field[1] == 'K':
                self.key(field[3:-1])
            elif field[1] == 'L':
                self.set_length(field[3:-1])
            elif field[1] == 'M':
                self.set_meter(field[3:-1])
            return field
        if match.group('bar'):
            self.old_bar = {}
            return ''
        if match.group('tuplet'):
            self.start_tuplet(match.group('tuplet'))
            return match.group(0)
        if match.group('chord'):
            body = CHORD_NOTE_RE.sub(self.chord_note,
                                    match.group('chordbody'))
            text = ('[' + body + ']' + (match.group('chordlen') or '')
                    + (match.group('chordbroken') or ''))
            return text + self.advance(
                self.measure(match, 'chordlen', 'chordbroken'))
        if match.group('note'):
            note = Note.parse(match)
            text = (self.accidental(note) + note.text
                    + (match.group('len') or '')
                    + (match.group('broken') or ''))
            return text + self.advance(self.measure(match, 'len', 'broken'))
        if match.group('rest'):
            text = match.group(0)
            if text[0] == 'Z':
                digits = match.group('rlen') or ''
                count = Fraction(int(digits)) if digits.isdigit() else Fraction(1)
                return text + self.advance(self.bar_length * count)
            return text + self.advance(self.measure(match, 'rlen', 'rbroken'))
        return match.group(0)
