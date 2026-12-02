#!/usr/bin/env python3
"""Transformations that operate on the internal music model."""
import re
import sys
from fractions import Fraction

from .model import (Bar, BASE, Chord, ChordSymbol, FIFTHS, FLAT_NAMES, Grace,
                    KeyField, KeySignature, MeterField, Note, PartField, Pitch,
                    Rest, SHARP_NAMES, TextField, TimeSignature, VoiceField)

CHORD_RE = re.compile(
    r'^([A-G])([#b]?)((?:maj|min|dim|aug|sus|add|m|M|\d|[#b+\-°ø()])*)'
    r'(?:/([A-G])([#b]?))?$')


def transpose_key(key, amount, flats):
    """Return a KeySignature shifted by amount semitones."""
    pitch_class = (BASE[key.tonic] + key.accidental + amount) % 12
    best = None
    for letter in BASE:
        for accidental in (-1, 0, 1):
            if (BASE[letter] + accidental) % 12 != pitch_class:
                continue
            fifths = FIFTHS[letter] + 7 * accidental + key.shift
            rank = (abs(fifths), 0 if (fifths < 0) == flats else 1)
            if best is None or rank < best[0]:
                best = (rank, letter, accidental, fifths)
    _, letter, accidental, fifths = best
    return KeySignature(letter, accidental, key.mode, key.extras, fifths,
                        key.shift)


def spell(pitch_class, key, flats):
    """Choose a step and accidental for a pitch class in a key."""
    sig = key.signature()
    for letter in 'CDEFGAB':
        if (BASE[letter] + sig[letter]) % 12 == pitch_class:
            return letter, sig[letter]
    for letter in 'CDEFGAB':
        if BASE[letter] == pitch_class:
            return letter, 0
    target = (pitch_class + 1) % 12 if flats else (pitch_class - 1) % 12
    letter = next(x for x in 'CDEFGAB' if BASE[x] == target)
    return letter, (-1 if flats else 1)


def prefer_flats(key, flats=False):
    return key.fifths < 0 or (key.fifths == 0 and flats)


def transpose_pitch(pitch, amount, key, flats=False):
    """Transpose a pitch chromatically and respell it for the new key."""
    value = pitch.octave * 12 + BASE[pitch.step] + pitch.accidental + amount
    step, accidental = spell(value % 12, key, prefer_flats(key, flats))
    octave = (value - BASE[step] - accidental) // 12
    return Pitch(step, octave, accidental)


def transpose_pitch_diatonically(pitch, amount, old_key, new_key):
    """Move a pitch by scale steps, retaining its key-relative alteration."""
    index = 'CDEFGAB'.index(pitch.step) + pitch.octave * 7 + amount
    step = 'CDEFGAB'[index % 7]
    octave = index // 7
    accidental = (new_key.signature()[step]
                  + pitch.accidental - old_key.signature()[pitch.step])
    if accidental < -2 or accidental > 2:
        value = octave * 12 + BASE[step] + accidental
        step, accidental = spell(value % 12, new_key, False)
        octave = (value - BASE[step] - accidental) // 12
    return Pitch(step, octave, accidental)


def chord_name(letter, accidental, amount, key, flats=False, diatonic=False,
               old_key=None):
    alteration = {'#': 1, 'b': -1, '': 0}[accidental]
    if diatonic:
        signature = (old_key or key).signature()
        offset = alteration - signature[letter]
        new_letter = 'CDEFGAB'[
            ('CDEFGAB'.index(letter) + amount) % 7]
        new_accidental = key.signature()[new_letter] + offset
        if abs(new_accidental) > 1:
            return letter + accidental
        return new_letter + {1: '#', -1: 'b', 0: ''}[new_accidental]
    value = (BASE[letter] + alteration + amount) % 12
    names = FLAT_NAMES if prefer_flats(key, flats) else SHARP_NAMES
    return names[value]


def transpose_chord_symbol(text, amount, key, flats=False, diatonic=False,
                            old_key=None):
    match = CHORD_RE.match(text)
    if match is None:
        return text
    letter, accidental, quality, bass, bass_accidental = match.groups()
    result = chord_name(letter, accidental, amount, key, flats, diatonic,
                        old_key) + quality
    if bass:
        result += '/' + chord_name(bass, bass_accidental, amount, key, flats,
                                   diatonic, old_key)
    return result


class Transformer:
    """Base class for transformations of a Document."""

    def transform(self, document):
        raise NotImplementedError


class Pipeline(Transformer):
    def __init__(self, transformers):
        self.transformers = list(transformers)

    def transform(self, document):
        for transformer in self.transformers:
            transformer.transform(document)
        return document


class Transposer(Transformer):
    """Shift pitches and keys chromatically or diatonically."""

    def __init__(self, amount, flats=False, diatonic=False, keep_key=False):
        self.amount = amount
        self.flats = flats
        self.diatonic = diatonic
        self.keep_key = keep_key

    def transform(self, document):
        for tune in document.tunes:
            self.tune(tune)
        return document

    def tune(self, tune):
        old_key = KeySignature('C')
        new_key = old_key

        def set_key(field):
            nonlocal old_key, new_key
            old_key = field.key
            if self.diatonic or self.keep_key:
                new_key = old_key
            else:
                new_key = transpose_key(old_key, self.amount, self.flats)
                field.key = new_key

        for item in tune.items:
            if isinstance(item, KeyField):
                set_key(item)
            elif isinstance(item, Bar):
                for event in item.events:
                    if isinstance(event, KeyField):
                        set_key(event)
                    elif isinstance(event, Note):
                        event.pitch = self.pitch(event.pitch, old_key,
                                                 new_key)
                    elif isinstance(event, Chord):
                        event.pitches = [self.pitch(pitch, old_key, new_key)
                                         for pitch in event.pitches]
                    elif isinstance(event, Grace):
                        event.pitches = [self.pitch(pitch, old_key, new_key)
                                         for pitch in event.pitches]
                    elif isinstance(event, ChordSymbol):
                        event.text = transpose_chord_symbol(
                            event.text, self.amount, new_key, self.flats,
                            self.diatonic, old_key)

    def pitch(self, pitch, old_key, new_key):
        if self.diatonic:
            return transpose_pitch_diatonically(
                pitch, self.amount, old_key, new_key)
        return transpose_pitch(pitch, self.amount, new_key, self.flats)


class Rekeyer(Transformer):
    """Change every key signature while preserving sounding pitches."""

    def __init__(self, target):
        if not isinstance(target, KeySignature):
            target = parse_key_arg(target)
        self.target = target

    def transform(self, document):
        for tune in document.tunes:
            for item in tune.items:
                if isinstance(item, KeyField):
                    self.field(item)
                elif isinstance(item, TextField) and item.name == 'K':
                    self.warn(item)
                elif isinstance(item, Bar):
                    for event in item.events:
                        if isinstance(event, KeyField):
                            self.field(event)
                        elif isinstance(event, TextField) and event.name == 'K':
                            self.warn(event)
        return document

    def warn(self, field):
        sys.stderr.write(
            'abc: cannot interpret key %r; leaving it alone\n'
            % field.value.strip())

    def field(self, field):
        extras = field.key.extras
        field.key = KeySignature(self.target.tonic, self.target.accidental,
                                 self.target.mode, extras,
                                 self.target.fifths, self.target.shift)


def parse_key_arg(value):
    """Parse a command-line target key such as C, Bb, F#min or K:Ador."""
    value = value.strip()
    if value[:2].lower() == 'k:':
        value = value[2:].lstrip()
    if not value:
        raise ValueError('empty key')
    value = value[0].upper() + value[1:]
    key = KeySignature.parse(value)
    if key is None or key.extras:
        raise ValueError(
            'expected a key name, optionally with a mode (e.g. C, Bb, F#min)')
    if not -7 <= key.fifths <= 7:
        raise ValueError('key signature is outside the range of 7 sharps/flats')
    return key


def event_duration(event):
    return getattr(event, 'duration', Fraction(0))


def split_event(event, duration, tied, first):
    decorations = list(event.decorations) if first else []
    if isinstance(event, Note):
        return Note(event.pitch, duration, tied, decorations)
    if isinstance(event, Rest):
        return Rest(duration, event.invisible, decorations)
    if isinstance(event, Chord):
        return Chord(list(event.pitches), duration, tied, decorations)
    return event


class _BarBuilder:
    def __init__(self, beats):
        self.beats = beats
        self.meter = TimeSignature()
        self.events = []
        self.position = Fraction(0)
        self.bars = []
        self.voice = None
        self.part = None

    @property
    def bar_length(self):
        return self.beats / self.meter.denominator

    def set_meter(self, meter):
        if self.events and self.position:
            self.finish()
        self.meter = meter

    def append(self, event):
        duration = event_duration(event)
        if duration <= 0:
            self.events.append(event)
            return
        remaining = duration
        first = True
        while remaining > 0:
            space = self.bar_length - self.position
            if space <= 0:
                self.finish()
                continue
            piece = min(remaining, space)
            tied = (remaining > piece
                    or (getattr(event, 'tie', False) and remaining == piece))
            self.events.append(split_event(event, piece, tied, first))
            self.position += piece
            remaining -= piece
            first = False
            if self.position >= self.bar_length:
                self.finish()

    def finish(self):
        if self.events:
            self.bars.append(Bar(self.events, '', '|', self.voice, self.part))
            self.events = []
            self.position = Fraction(0)


class Rebarer(Transformer):
    """Remove existing bars and regroup events every BEATS beats."""

    def __init__(self, beats):
        self.beats = Fraction(beats)
        if self.beats <= 0:
            raise ValueError('bar length must be positive')

    def transform(self, document):
        for tune in document.tunes:
            self.tune(tune)
        return document

    def tune(self, tune):
        output = []
        builder = _BarBuilder(self.beats)
        voice = None
        part = None
        for item in tune.items:
            if isinstance(item, Bar):
                for event in item.events:
                    if isinstance(event, MeterField) and event.inline:
                        builder.set_meter(event.meter)
                    builder.append(event)
                continue
            builder.finish()
            output.extend(builder.bars)
            builder.bars = []
            if isinstance(item, MeterField):
                builder.set_meter(item.meter)
            elif isinstance(item, VoiceField):
                voice = item.voice.name
            elif isinstance(item, PartField):
                part = item.name
            builder.voice = voice
            builder.part = part
            output.append(item)
        builder.finish()
        output.extend(builder.bars)
        tune.items = output



