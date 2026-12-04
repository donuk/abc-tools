#!/usr/bin/env python3
"""Internal music model shared by the ABC tools.

The model is deliberately independent of ABC syntax. Pitches are absolute
(step, octave and sounding accidental), durations are fractions of a whole
note, and bars contain abstract events. Only the parser and renderer know how
to read and write ABC text.
"""
import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Optional

BASE = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
FIFTHS = {'F': -1, 'C': 0, 'G': 1, 'D': 2, 'A': 3, 'E': 4, 'B': 5}
MODES = {'maj': 0, 'ion': 0, 'mix': -1, 'dor': -2, 'min': -3,
         'aeo': -3, 'phr': -4, 'lyd': 1, 'loc': -5}
SHARP_ORDER = 'FCGDAEB'
FLAT_ORDER = 'BEADGCF'
SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']
KEY_RE = re.compile(r'^(\s*)([A-Ga-g])([#b]?)(\s*)(\S*)(.*)$', re.S)


def is_mode(token):
    token = token.lower()
    return token == 'm' or token[:3] in MODES


def mode_shift(token):
    """Return a mode token's offset from the major key, in fifths."""
    token = token.lower()
    if token == 'm':
        return -3
    return MODES.get(token[:3], 0)


def signature(fifths):
    """Return the per-letter accidentals of a key signature."""
    sig = {letter: 0 for letter in 'ABCDEFG'}
    if fifths > 0:
        for letter in SHARP_ORDER[:fifths]:
            sig[letter] = 1
    elif fifths < 0:
        for letter in FLAT_ORDER[:-fifths]:
            sig[letter] = -1
    return sig


def format_note(step, octave):
    """Render a step and octave using ABC's case/apostrophe convention."""
    if octave >= 1:
        return step.lower() + "'" * (octave - 1)
    return step + ',' * (-octave)


@dataclass(frozen=True)
class Pitch:
    """A sounding pitch with a diatonic spelling."""

    step: str
    octave: int
    accidental: int = 0

    @property
    def key(self):
        return (self.step, self.octave)

    @property
    def midi(self):
        return self.octave * 12 + BASE[self.step] + self.accidental


@dataclass(frozen=True)
class KeySignature:
    """A tonic, mode and key signature."""

    tonic: str
    accidental: int = 0
    mode: str = ''
    extras: str = ''
    fifths: int = 0
    shift: int = 0

    @property
    def name(self):
        return self.tonic + {1: '#', -1: 'b', 0: ''}[self.accidental]

    @property
    def value(self):
        token = self.name
        if self.mode:
            token += self.mode
        return token + self.extras

    def signature(self):
        return signature(self.fifths)

    def with_extras(self, extras):
        return KeySignature(self.tonic, self.accidental, self.mode,
                            extras, self.fifths, self.shift)

    @classmethod
    def parse(cls, value):
        """Parse a K: value, or return None if it is not a plain key."""
        match = KEY_RE.match(value)
        if match is None:
            return None
        _, letter, accidental, spaces, token, rest = match.groups()
        letter = letter.upper()
        acc = {'#': 1, 'b': -1, '': 0}[accidental]
        if is_mode(token):
            mode = token
            extras = rest
        else:
            mode = ''
            extras = spaces + token + rest
        shift = mode_shift(token)
        return cls(letter, acc, mode, extras,
                   FIFTHS[letter] + 7 * acc + shift, shift)


@dataclass(frozen=True)
class TimeSignature:
    """A meter, retaining its written form for rendering."""

    numerator: int = 4
    denominator: int = 4
    symbol: str = ''

    @property
    def fraction(self):
        return Fraction(self.numerator, self.denominator)

    @property
    def value(self):
        return self.symbol or '%d/%d' % (self.numerator, self.denominator)

    @classmethod
    def parse(cls, value):
        value = value.strip()
        if value in ('C', 'c'):
            return cls(4, 4, value)
        if value in ('C|', 'c|'):
            return cls(2, 2, value)
        if '/' in value:
            numerator, denominator = value.split('/', 1)
            return cls(int(numerator), int(denominator))
        return cls(int(value), 1)


# --- events in a bar -------------------------------------------------------

@dataclass
class Note:
    pitch: Pitch
    duration: Fraction
    tie: bool = False
    decorations: list = field(default_factory=list)


@dataclass
class Rest:
    duration: Fraction
    invisible: bool = False
    decorations: list = field(default_factory=list)


@dataclass
class Chord:
    pitches: list
    duration: Fraction
    tie: bool = False
    decorations: list = field(default_factory=list)


@dataclass
class Grace:
    pitches: list


@dataclass
class ChordSymbol:
    text: str


@dataclass
class Decoration:
    text: str


@dataclass
class Raw:
    text: str


# --- fields and items ------------------------------------------------------

@dataclass
class TextField:
    name: str
    value: str
    inline: bool = False


@dataclass
class KeyField:
    key: KeySignature
    inline: bool = False


@dataclass
class MeterField:
    meter: TimeSignature
    inline: bool = False


@dataclass
class LengthField:
    length: Fraction
    inline: bool = False


@dataclass
class Voice:
    name: str
    value: str


@dataclass
class VoiceField:
    voice: Voice
    inline: bool = False


@dataclass
class PartField:
    name: str


@dataclass
class Comment:
    text: str


@dataclass
class Blank:
    pass


@dataclass
class Bar:
    events: list = field(default_factory=list)
    start: str = ''
    end: str = '|'
    voice: Optional[str] = None
    part: Optional[str] = None

    @property
    def duration(self):
        return sum((event.duration for event in self.events
                    if hasattr(event, 'duration')), Fraction(0))


@dataclass
class Tune:
    items: list = field(default_factory=list)

    @property
    def bars(self):
        return [item for item in self.items if isinstance(item, Bar)]

    @property
    def header(self):
        header = []
        for item in self.items:
            if isinstance(item, Bar):
                break
            header.append(item)
        return header

    @property
    def reference(self):
        for item in self.items:
            if isinstance(item, TextField) and item.name == 'X':
                return item.value
        return ''


@dataclass
class Document:
    tunes: list = field(default_factory=list)


FIELD_TYPES = (TextField, KeyField, MeterField, LengthField, VoiceField,
               PartField)
EVENT_TYPES = (Note, Rest, Chord, Grace, ChordSymbol, Decoration, Raw,
               KeyField, MeterField, LengthField, TextField, Comment)

