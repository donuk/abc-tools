#!/usr/bin/env python3
"""Shared ABC notation parsing and rendering helpers.

abc_transpose.py and abc_rekey.py both edit ABC source text in place: they
rewrite K: fields and note accidentals while leaving layout, comments and the
rest of the file alone. A full ABC parser/renderer would normalise the whole
file, so this module only provides the pieces the two tools share:

* note and key parsing, including modes, accidentals and octave marks;
* key signatures and pitch arithmetic;
* bar-scoped accidental state;
* a small line/token walker that subclasses customise, plus Pipeline for
  chaining those transformers together.

The walker recognises comments, quotes ("chord symbols"), decorations, inline
fields, bar lines and notes. Anything else is passed through untouched.
"""
import re
from dataclasses import dataclass
from typing import Optional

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

KEY_RE = re.compile(r'^(\s*)([A-Ga-g])([#b]?)(\s*)(\S*)(.*)$', re.S)
TOKEN_RE = re.compile(r'''
    (?P<comment>%.*$)
  | (?P<quote>"[^"\n]*")
  | (?P<deco>![^!\n]*!|\+[^+\n]*\+)
  | (?P<field>\[[A-Za-z]:[^\]\n]*\])
  | (?P<bar>\|)
  | (?P<note>(?P<acc>\^\^|\^|__|_|=)?(?P<l>[A-Ga-g])(?P<oct>[',]*))
''', re.X)


def signature(fifths):
    """Return the per-letter accidentals of a key signature."""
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


def is_mode(tok):
    t = tok.lower()
    return t == 'm' or t[:3] in MODES


def format_note(letter, octave):
    """Render a letter and octave using ABC's case/apostrophe convention."""
    if octave >= 1:
        return letter.lower() + "'" * (octave - 1)
    return letter + ',' * (-octave)


@dataclass(frozen=True)
class Note:
    """A parsed ABC note: accidental, letter, octave and original spelling."""
    acc: Optional[int]  # explicit accidental as int, or None
    letter: str          # uppercase letter
    octave: int
    source: str          # original letter case
    octs: str            # original apostrophes/commas
    raw: str             # original token text

    @classmethod
    def parse(cls, match):
        acc_s, letter, octs = (match.group('acc'), match.group('l'),
                               match.group('oct'))
        octave = ((1 if letter.islower() else 0)
                  + octs.count("'") - octs.count(','))
        return cls(ACC_IN[acc_s] if acc_s is not None else None,
                   letter.upper(), octave, letter, octs, match.group(0))

    @property
    def key(self):
        """The note's identity for bar-scoped accidentals."""
        return (self.letter, self.octave)

    @property
    def text(self):
        """The note as written, without its accidental."""
        return self.source + self.octs

    def sounding_accidental(self, key_sig, bar_acc):
        """Absolute accidental heard for this note (explicit or implied)."""
        if self.acc is not None:
            return self.acc
        return bar_acc.get(self.key, key_sig[self.letter])


@dataclass(frozen=True)
class Key:
    """A parsed K: value, split into the parts both tools need."""
    lead: str
    letter: str
    acc: int
    mode_text: str       # mode token including its original leading space
    tail: str            # any following fields, including their spacing
    fifths: int
    shift: int           # mode offset from the major key, in fifths

    @property
    def name(self):
        return self.letter + {1: '#', -1: 'b', 0: ''}[self.acc]

    def signature(self):
        return signature(self.fifths)

    def render(self, name=None, mode_text=None):
        """Rebuild a K: value, optionally replacing the tonic and mode."""
        if name is None:
            name = self.name
        if mode_text is None:
            mode_text = self.mode_text
        return self.lead + name + mode_text + self.tail

    @classmethod
    def parse(cls, value):
        """Parse a K: value, or return None if it is not a plain key."""
        m = KEY_RE.match(value)
        if not m:
            return None
        lead, letter, acc_s, ws, tok, rest = m.groups()
        letter = letter.upper()
        acc = {'#': 1, 'b': -1, '': 0}[acc_s]
        if is_mode(tok):
            mode_text = ws + tok
            tail = rest
        else:
            mode_text = ''
            tail = ws + tok + rest
        shift = mode_shift(tok)
        return cls(lead, letter, acc, mode_text, tail,
                   FIFTHS[letter] + 7 * acc + shift, shift)


def parse_key_arg(value):
    """Parse a command-line target key such as C, Bb, F#min or K:Ador."""
    v = value.strip()
    if v[:2].lower() == 'k:':
        v = v[2:].lstrip()
    if not v:
        raise ValueError('empty key')
    v = v[0].upper() + v[1:]
    key = Key.parse(v)
    if key is None or key.tail:
        raise ValueError(
            'expected a key name, optionally with a mode (e.g. C, Bb, F#min)')
    if not -7 <= key.fifths <= 7:
        raise ValueError('key signature is outside the range of 7 sharps/flats')
    return key


class Transformer:
    """Walk ABC text and let a subclass rewrite keys, notes and chords.

    Subclasses override key(), note() and/or chord_symbol(). The base class
    owns the line/token syntax and the bar-scoped accidental bookkeeping.
    """

    def __init__(self):
        self.reset_tune()

    def reset_tune(self):
        self.old = signature(0)
        self.new = signature(0)
        self.old_bar = {}
        self.new_bar = {}

    def reset_bar(self):
        self.old_bar = {}
        self.new_bar = {}

    def key(self, value):
        return value

    def note(self, note):
        return note.raw

    def chord_symbol(self, text):
        return text

    def token(self, match):
        if match.group('note'):
            return self.note(Note.parse(match))
        if match.group('bar'):
            self.reset_bar()
            return match.group(0)
        if match.group('quote'):
            return self.chord_symbol(match.group('quote'))
        if match.group('field'):
            field = match.group('field')
            if field[1] == 'K':
                return '[K:' + self.key(field[3:-1]) + ']'
            return field
        return match.group(0)

    def line(self, ln):
        if re.match(r'^\s*%', ln):
            return ln
        m = re.match(r'^([A-Zw]):(.*)$', ln)
        if m:
            if m.group(1) == 'X':
                self.reset_tune()
            elif m.group(1) == 'K':
                return 'K:' + self.key(m.group(2))
            return ln
        return TOKEN_RE.sub(self.token, ln)

    def run(self, lines, out):
        for raw in lines:
            nl = '\n' if raw.endswith('\n') else ''
            out.write(self.line(raw.rstrip('\r\n')) + nl)


class Pipeline(Transformer):
    """Apply several transformers to each line, in order."""

    def __init__(self, transformers):
        self.transformers = list(transformers)

    def reset_tune(self):
        for transformer in self.transformers:
            transformer.reset_tune()

    def line(self, ln):
        for transformer in self.transformers:
            ln = transformer.line(ln)
        return ln
