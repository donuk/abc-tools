#!/usr/bin/env python3
"""Render the internal music model back to ABC notation."""
from dataclasses import dataclass, field
from fractions import Fraction

from .model import (Bar, Blank, Chord, ChordSymbol, Comment, Decoration,
                    Grace, KeyField, KeySignature, LengthField, MeterField,
                    Note, PartField, Raw, Rest, TextField, TimeSignature,
                    VoiceField, format_note)

ACC_OUT = {2: '^^', 1: '^', 0: '=', -1: '_', -2: '__'}


def accidental_text(value):
    if value in ACC_OUT:
        return ACC_OUT[value]
    return '^' * value if value > 0 else '_' * -value


def decoration_text(value):
    return '~' if value == '~' else '!' + value + '!'


def length_text(duration, unit):
    multiplier = duration / unit
    if multiplier == 1:
        return ''
    if multiplier.denominator == 1:
        return str(multiplier.numerator)
    if multiplier.numerator == 1:
        return '/' + str(multiplier.denominator)
    return '%d/%d' % (multiplier.numerator, multiplier.denominator)


@dataclass
class RenderState:
    key: KeySignature = field(default_factory=lambda: KeySignature('C'))
    meter: TimeSignature = field(default_factory=TimeSignature)
    length: Fraction = Fraction(1, 8)
    length_explicit: bool = False
    bar_accidentals: dict = field(default_factory=dict)

    def set_key(self, key):
        self.key = key
        self.bar_accidentals = {}

    def set_meter(self, meter):
        self.meter = meter
        if not self.length_explicit:
            self.length = (Fraction(1, 16) if meter.fraction < Fraction(3, 4)
                           else Fraction(1, 8))

    def set_length(self, length):
        self.length = length
        self.length_explicit = True


class Renderer:
    def __init__(self, out):
        self.out = out

    def render(self, document):
        for index, tune in enumerate(document.tunes):
            if index:
                self.out.write('\n')
            self.tune(tune)

    def tune(self, tune):
        state = RenderState()
        for item in tune.items:
            if isinstance(item, Bar):
                self.bar(item, state)
            elif isinstance(item, KeyField):
                state.set_key(item.key)
                self.out.write('K: %s\n' % item.key.value)
            elif isinstance(item, MeterField):
                state.set_meter(item.meter)
                self.out.write('M: %s\n' % item.meter.value)
            elif isinstance(item, LengthField):
                state.set_length(item.length)
                self.out.write('L: %s\n' % item.length)
            elif isinstance(item, VoiceField):
                self.out.write('V: %s\n' % item.voice.value)
            elif isinstance(item, PartField):
                self.out.write('P: %s\n' % item.name)
            elif isinstance(item, TextField):
                value = ' ' + item.value if item.value else ''
                self.out.write('%s:%s\n' % (item.name, value))
            elif isinstance(item, Comment):
                self.out.write(item.text + '\n')
            elif isinstance(item, Blank):
                self.out.write('\n')

    def bar(self, bar, state):
        state.bar_accidentals = {}
        parts = [bar.start] if bar.start else []
        lines = []

        def flush(comment=None):
            if comment is not None:
                parts.append(comment)
            text = ' '.join(part for part in parts if part)
            if text:
                lines.append(text)
            parts.clear()

        for event in bar.events:
            if isinstance(event, Comment):
                flush(event.text)
            elif isinstance(event, Note):
                parts.extend(event.decorations and
                             [decoration_text(d) for d in event.decorations]
                             or [])
                text = (self.pitch(event.pitch, state)
                        + self.length(event.duration, state))
                if event.tie:
                    text += '-'
                parts.append(text)
            elif isinstance(event, Rest):
                parts.extend(event.decorations and
                             [decoration_text(d) for d in event.decorations]
                             or [])
                char = 'x' if event.invisible else 'z'
                parts.append(char + self.length(event.duration, state))
            elif isinstance(event, Chord):
                parts.extend(event.decorations and
                             [decoration_text(d) for d in event.decorations]
                             or [])
                pitches = ' '.join(self.pitch(pitch, state)
                                   for pitch in event.pitches)
                text = '[' + pitches + ']' + self.length(event.duration, state)
                if event.tie:
                    text += '-'
                parts.append(text)
            elif isinstance(event, Grace):
                pitches = ' '.join(self.grace_pitch(pitch, state)
                                   for pitch in event.pitches)
                parts.append('{' + pitches + '}')
            elif isinstance(event, ChordSymbol):
                parts.append('"' + event.text + '"')
            elif isinstance(event, Decoration):
                parts.append(decoration_text(event.text))
            elif isinstance(event, Raw):
                parts.append(event.text)
            elif isinstance(event, KeyField):
                state.set_key(event.key)
                parts.append('[K:%s]' % event.key.value)
            elif isinstance(event, MeterField):
                state.set_meter(event.meter)
                parts.append('[M:%s]' % event.meter.value)
            elif isinstance(event, LengthField):
                state.set_length(event.length)
                parts.append('[L:%s]' % event.length)
            elif isinstance(event, TextField):
                parts.append('[%s:%s]' % (event.name, event.value))
        parts.append(bar.end)
        text = ' '.join(part for part in parts if part)
        if text:
            lines.append(text)
        for line in lines:
            self.out.write(line + '\n')

    def pitch(self, pitch, state, update=True):
        expected = state.bar_accidentals.get(
            pitch.key, state.key.signature()[pitch.step])
        prefix = ''
        if pitch.accidental != expected:
            prefix = accidental_text(pitch.accidental)
            if update:
                state.bar_accidentals[pitch.key] = pitch.accidental
        return prefix + format_note(pitch.step, pitch.octave)

    def grace_pitch(self, pitch, state):
        expected = state.key.signature()[pitch.step]
        prefix = ('' if pitch.accidental == expected
                  else accidental_text(pitch.accidental))
        return prefix + format_note(pitch.step, pitch.octave)

    def length(self, duration, state):
        return length_text(duration, state.length)


def render(document, out):
    """Write a Document to an output stream as ABC notation."""
    Renderer(out).render(document)
