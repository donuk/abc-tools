#!/usr/bin/env python3
"""Render the internal music model back to ABC notation."""
from bisect import bisect_right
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


def meter_key(meter):
    """Return the normalised string used to look up a beam pattern."""
    return '%d/%d' % (meter.numerator, meter.denominator)


def default_beam_pattern(numerator, denominator):
    """Return the default beam grouping for a meter.

    Counts are in units of 1/denominator and add up to the numerator:
      - denominators up to 4 (4/4, 3/4, 2/2, ...): one group per beat;
      - 3/8 style numerators divisible by 3 (3/8, 6/8, 9/8, 12/8): threes;
      - other even numerators (2/8, 4/8, 8/8): twos;
      - other odd numerators (5/8, 7/8, 11/8): a three, then twos.
    """
    if numerator < 1:
        return []
    if denominator <= 4:
        return [1] * numerator
    if numerator % 3 == 0:
        return [3] * (numerator // 3)
    if numerator % 2 == 0:
        return [2] * (numerator // 2)
    return [3] + [2] * ((numerator - 3) // 2)


def parse_beam_arg(value):
    """Parse a METER:PATTERN argument, e.g. '7/8:3,2,2' or '4/4:none'.

    Returns (meter_key, [count, ...]) where the counts are in units of the
    meter's denominator and must add up to its numerator. The pattern 'none'
    gives an empty list, which turns grouping off for that meter.
    """
    meter_text, sep, pattern_text = value.partition(':')
    if not sep:
        raise ValueError(
            'expected METER:PATTERN (e.g. 7/8:3,2,2), got %r' % value)
    try:
        meter = TimeSignature.parse(meter_text.strip())
    except (ValueError, ZeroDivisionError):
        raise ValueError('invalid meter %r' % meter_text.strip())
    if pattern_text.strip().lower() == 'none':
        return meter_key(meter), []
    try:
        pattern = [int(part) for part in pattern_text.split(',')]
    except ValueError:
        raise ValueError('invalid beam pattern %r' % pattern_text)
    if not pattern or any(count <= 0 for count in pattern):
        raise ValueError('beam pattern must be positive counts')
    if sum(pattern) != meter.numerator:
        raise ValueError(
            'beam pattern %r must add up to %d for %s'
            % (pattern_text, meter.numerator, meter_key(meter)))
    return meter_key(meter), pattern


@dataclass
class FormatOptions:
    """Controls over the textual layout of rendered ABC."""

    bars_per_line: int = 1
    beam_groups: dict = field(default_factory=dict)
    auto_beam: bool = True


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
    def __init__(self, out, options=None):
        self.out = out
        self.options = options or FormatOptions()

    def render(self, document):
        for index, tune in enumerate(document.tunes):
            if index:
                self.out.write('\n')
            self.tune(tune)

    def tune(self, tune):
        state = RenderState()
        pending = []
        pending_bars = 0

        def flush_pending():
            nonlocal pending, pending_bars
            if pending:
                self.out.write(' '.join(part for part in pending if part)
                               + '\n')
            pending = []
            pending_bars = 0

        for item in tune.items:
            if isinstance(item, Bar):
                lines = self.bar(item, state)
                if len(lines) > 1:
                    flush_pending()
                    for line in lines:
                        self.out.write(line + '\n')
                    continue
                if lines:
                    self.append_bar_line(pending, lines[0])
                    pending_bars += 1
                if pending_bars >= self.options.bars_per_line:
                    flush_pending()
            elif isinstance(item, KeyField):
                flush_pending()
                state.set_key(item.key)
                self.out.write('K: %s\n' % item.key.value)
            elif isinstance(item, MeterField):
                flush_pending()
                state.set_meter(item.meter)
                self.out.write('M: %s\n' % item.meter.value)
            elif isinstance(item, LengthField):
                flush_pending()
                state.set_length(item.length)
                self.out.write('L: %s\n' % item.length)
            elif isinstance(item, VoiceField):
                flush_pending()
                self.out.write('V: %s\n' % item.voice.value)
            elif isinstance(item, PartField):
                flush_pending()
                self.out.write('P: %s\n' % item.name)
            elif isinstance(item, TextField):
                flush_pending()
                value = ' ' + item.value if item.value else ''
                self.out.write('%s:%s\n' % (item.name, value))
            elif isinstance(item, Comment):
                flush_pending()
                self.out.write(item.text + '\n')
            elif isinstance(item, Blank):
                flush_pending()
                self.out.write('\n')
        flush_pending()

    @staticmethod
    def append_bar_line(pending, line):
        """Add a rendered bar, merging a leading repeat sign with the bar
        before it so combined lines read `... |: ...` rather than `... | |:`."""
        if not line:
            return
        if (pending and line.startswith('|:')
                and pending[-1].endswith('|')
                and not pending[-1].endswith((':|', '||', '|]'))):
            pending[-1] = pending[-1][:-1].rstrip()
        pending.append(line)

    def group_boundaries(self, state, bar):
        """Return cumulative beam-group boundaries for this bar, or None."""
        pattern = self.options.beam_groups.get(meter_key(state.meter))
        if pattern is None:
            if not self.options.auto_beam:
                return None
            pattern = default_beam_pattern(state.meter.numerator,
                                           state.meter.denominator)
        if not pattern:
            return None
        denominator = state.meter.denominator
        if Fraction(sum(pattern), denominator) != bar.duration:
            return None
        boundaries = []
        total = 0
        for count in pattern:
            total += count
            boundaries.append(Fraction(total, denominator))
        return boundaries

    def bar(self, bar, state):
        state.bar_accidentals = {}
        parts = []
        lines = []

        def add(text, glue=False):
            parts.append((text, glue))

        def add_plain(text):
            nonlocal beam_previous, beam_group
            add(text, False)
            beam_previous = False
            beam_group = None

        def flush(comment=None):
            if comment is not None:
                add_plain(comment)
            rendered = []
            for text, glue in parts:
                if not text:
                    continue
                if rendered and not glue:
                    rendered.append(' ')
                rendered.append(text)
            text = ''.join(rendered)
            if text:
                lines.append(text)
            parts.clear()

        boundaries = self.group_boundaries(state, bar)
        position = Fraction(0)
        beam_previous = False
        beam_group = None

        def add_beamable(text, duration):
            nonlocal position, beam_previous, beam_group
            if boundaries is None:
                add(text, False)
                beam_previous = False
                beam_group = None
            else:
                group = bisect_right(boundaries, position)
                glue = beam_previous and group == beam_group
                add(text, glue)
                beam_previous = True
                beam_group = group
            position += duration

        if bar.start:
            add(bar.start)

        for event in bar.events:
            if isinstance(event, Comment):
                flush(event.text)
            elif isinstance(event, Note):
                for decoration in event.decorations:
                    add_plain(decoration_text(decoration))
                text = (self.pitch(event.pitch, state)
                        + self.length(event.duration, state))
                if event.tie:
                    text += '-'
                add_beamable(text, event.duration)
            elif isinstance(event, Rest):
                for decoration in event.decorations:
                    add_plain(decoration_text(decoration))
                char = 'x' if event.invisible else 'z'
                add_beamable(char + self.length(event.duration, state),
                             event.duration)
            elif isinstance(event, Chord):
                for decoration in event.decorations:
                    add_plain(decoration_text(decoration))
                pitches = ' '.join(self.pitch(pitch, state)
                                   for pitch in event.pitches)
                text = '[' + pitches + ']' + self.length(event.duration, state)
                if event.tie:
                    text += '-'
                add_beamable(text, event.duration)
            elif isinstance(event, Grace):
                pitches = ' '.join(self.grace_pitch(pitch, state)
                                   for pitch in event.pitches)
                add_plain('{' + pitches + '}')
            elif isinstance(event, ChordSymbol):
                add_plain('"' + event.text + '"')
            elif isinstance(event, Decoration):
                add_plain(decoration_text(event.text))
            elif isinstance(event, Raw):
                add_plain(event.text)
            elif isinstance(event, KeyField):
                state.set_key(event.key)
                add_plain('[K:%s]' % event.key.value)
            elif isinstance(event, MeterField):
                state.set_meter(event.meter)
                add_plain('[M:%s]' % event.meter.value)
            elif isinstance(event, LengthField):
                state.set_length(event.length)
                add_plain('[L:%s]' % event.length)
            elif isinstance(event, TextField):
                add_plain('[%s:%s]' % (event.name, event.value))
        add_plain(bar.end)
        flush()
        return lines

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


def render(document, out, options=None):
    """Write a Document to an output stream as ABC notation."""
    Renderer(out, options).render(document)
