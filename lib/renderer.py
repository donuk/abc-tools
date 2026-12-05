#!/usr/bin/env python3
"""Render the internal music model back to ABC notation."""
from bisect import bisect_right
from dataclasses import dataclass, field
from fractions import Fraction

from .model import (Bar, Blank, Chord, ChordSymbol, Comment, Decoration,
                    Grace, KeyField, KeySignature, LengthField, MeterField,
                    Note, PartField, Raw, Rest, TextField, TimeSignature,
                    Voice, VoiceField, format_note)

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


NESTING_MODES = ('as-is', 'voices-in-parts', 'parts-in-voices', 'interleaved')


def parse_nesting_arg(value):
    """Validate a --nest value, returning its canonical spelling."""
    if value not in NESTING_MODES:
        raise ValueError(
            'nest mode must be one of %s, got %r'
            % (', '.join(NESTING_MODES), value))
    return value


ALIGN_MODES = ('none', 'bars', 'beat-group')
ALIGN_SCOPES = ('consecutive', 'global')


def parse_align_arg(value):
    """Validate an --align value, returning its canonical spelling."""
    if value not in ALIGN_MODES:
        raise ValueError(
            'align mode must be one of %s, got %r'
            % (', '.join(ALIGN_MODES), value))
    return value


def parse_align_scope_arg(value):
    """Validate an --align-scope value, returning its canonical spelling."""
    if value not in ALIGN_SCOPES:
        raise ValueError(
            'align scope must be one of %s, got %r'
            % (', '.join(ALIGN_SCOPES), value))
    return value


@dataclass
class FormatOptions:
    """Controls over the textual layout of rendered ABC."""

    bars_per_line: int = 1
    beam_groups: dict = field(default_factory=dict)
    auto_beam: bool = True
    nesting: str = 'as-is'
    align: str = 'none'
    align_scope: str = 'consecutive'


class Cell:
    """One rendered bar, kept in pieces so alignment can pad it.

    `segments` are the bar's beat groups (a bar that isn't beamed is a single
    segment). Written normally the pieces are joined with single spaces;
    after `layout` is set, each piece is padded to a shared width and the
    closing barline is padded too, so bars in neighbouring lines line up.
    """

    def __init__(self, start, segments, end):
        self.start = start
        self.segments = segments
        self.end = end
        self.layout = None

    def units(self, whole_bar):
        """The strings alignment pads: the beat groups (the opening barline
        stays with the first one), or the whole bar as one string."""
        if whole_bar:
            return [' '.join(part for part in [self.start] + self.segments
                             if part)]
        if self.start and self.segments:
            return [self.start + ' ' + self.segments[0]] + self.segments[1:]
        return ([self.start] if self.start else []) + self.segments

    def text(self):
        if self.layout is None:
            return ' '.join(part for part in
                            [self.start] + self.segments + [self.end]
                            if part)
        units, widths, end_width = self.layout
        body = ' '.join(unit.ljust(width)
                        for unit, width in zip(units, widths))
        if not self.end:
            return body.rstrip()
        return body + (' ' if body else '') + self.end.ljust(end_width)


class MusicLine:
    """A line of bars, with an optional inline voice tag in front."""

    def __init__(self, prefix, cells):
        self.prefix = prefix
        self.cells = [cell for cell in cells if cell.text()]

    def text(self):
        text = self.prefix + ' '.join(cell.text() for cell in self.cells)
        if self.cells and self.cells[-1].layout is not None:
            text = text.rstrip()
        return text


def align_lines(lines, mode):
    """Pad the bars of consecutive MusicLines so that they line up.

    The nth bar of every line is padded to the width of the widest nth bar
    (mode 'bars'). With 'beat-group' each beat group is padded the same way,
    as long as every nth bar has the same number of groups; otherwise that
    column falls back to aligning whole bars.
    """
    widest_prefix = max((len(line.prefix) for line in lines if line.prefix),
                        default=0)
    for line in lines:
        if line.prefix:
            line.prefix = line.prefix.ljust(widest_prefix)
    for column in range(max((len(line.cells) for line in lines), default=0)):
        cells = [line.cells[column] for line in lines
                 if len(line.cells) > column]
        whole_bar = mode == 'bars'
        units = [cell.units(whole_bar) for cell in cells]
        if len({len(unit) for unit in units}) > 1:
            units = [cell.units(True) for cell in cells]
        widths = [max(len(unit[index]) for unit in units)
                  for index in range(len(units[0]))]
        end_width = max(len(cell.end) for cell in cells)
        for cell, unit in zip(cells, units):
            cell.layout = (unit, widths, end_width)


class _NestSection:
    def __init__(self, part, voice, key):
        self.part = part
        self.voice = voice
        self.key = key
        self.entries = []
        self.trailing = []


def nest_items(items, mode, bars_per_line=1):
    """Reorder tune items so parts and voices are nested according to mode.

    Parts and voices are identified by the labels the parser records on each
    bar, so the result does not depend on where P: and V: fields happened to
    appear in the input. Repeated part names are kept as separate sections
    (so a tune with P:D ... P:E ... P:D does not have its two D sections
    merged). Non-structural items (comments, inline fields, blanks) stay next
    to the bar that followed them.
    """
    if mode == 'as-is':
        return items
    first_bar = next(
        (index for index, item in enumerate(items) if isinstance(item, Bar)),
        None)
    if first_bar is None:
        return items

    # Keep P:/V: fields immediately before the first bar with the body, so a
    # tune that starts `P:A / V:1 / |...` is rebuilt rather than duplicated.
    cut = first_bar
    last_key = max((index for index in range(first_bar)
                    if isinstance(items[index], KeyField)), default=None)
    if last_key is not None:
        # Start the body at the first P:/V: field after the key so nesting can
        # put the outer label before the inner one in either direction.
        for index in range(last_key + 1, first_bar):
            if isinstance(items[index], (PartField, VoiceField)):
                cut = index
                break
    else:
        while cut > 0 and isinstance(items[cut - 1], (PartField, VoiceField)):
            cut -= 1
    header = list(items[:cut])
    body = items[cut:]

    out_part = None
    out_voice = None
    defined_voices = set()
    for item in header:
        if isinstance(item, PartField):
            out_part = item.name
        elif isinstance(item, VoiceField):
            out_voice = item.voice.name
            defined_voices.add(out_voice)

    # Split the music into sections sharing a part and voice. The section key
    # numbers each part occurrence within its voice, which lets the first D
    # in every voice be grouped together without merging the later D repeat.
    sections = []
    voice_state = {}
    current_part = out_part
    current_voice = out_voice
    pending = []
    current = None
    for item in body:
        if isinstance(item, PartField):
            current_part = item.name
        elif isinstance(item, VoiceField):
            current_voice = item.voice.name
        elif isinstance(item, Bar):
            part = item.part if item.part is not None else current_part
            voice = item.voice if item.voice is not None else current_voice
            if (current is None or current.part != part
                    or current.voice != voice):
                state = voice_state.setdefault(
                    voice, {'last': None, 'counts': {}})
                if part != state['last']:
                    state['counts'][part] = state['counts'].get(part, 0) + 1
                    state['last'] = part
                key = (part, state['counts'].get(part, 1))
                current = _NestSection(part, voice, key)
                sections.append(current)
            current.entries.append((pending, item))
            pending = []
        else:
            pending.append(item)
    if pending and sections:
        sections[-1].trailing.extend(pending)

    part_order = []
    voice_order = []
    for section in sections:
        if section.key not in part_order:
            part_order.append(section.key)
        if section.voice not in voice_order:
            voice_order.append(section.voice)

    voice_fields = {}
    for item in items:
        if isinstance(item, VoiceField):
            voice_fields.setdefault(item.voice.name, item)

    result = list(header)
    out_part_key = None

    def emit_part_key(key):
        nonlocal out_part, out_part_key
        label = key[0]
        if label is None or key == out_part_key:
            return
        if out_part_key is None and label == out_part:
            # The header already established this part.
            out_part_key = key
            return
        result.append(PartField(label))
        out_part = label
        out_part_key = key

    def emit_voice(voice, force=False, inline=False):
        nonlocal out_voice
        if voice is None:
            return
        if not (force or voice != out_voice):
            return
        field = voice_fields.get(voice)
        if field is None or voice in defined_voices:
            # The full definition (clef, etc.) has already been written; a
            # switch only needs the voice name.
            field = VoiceField(Voice(voice, voice), inline)
        elif inline and field.voice.value.strip() != voice:
            # A fully defined voice first appears here. Write its properties
            # on their own line, then select it inline.
            result.append(VoiceField(Voice(voice, field.voice.value), False))
            field = VoiceField(Voice(voice, voice), True)
        else:
            # The first definition from the source becomes a normal field.
            field = VoiceField(Voice(voice, field.voice.value), inline)
        defined_voices.add(voice)
        result.append(field)
        out_voice = voice

    def emit_section(section):
        for leading, bar in section.entries:
            result.extend(leading)
            result.append(bar)
        result.extend(section.trailing)

    if mode == 'parts-in-voices':
        by_voice = {}
        for section in sections:
            by_voice.setdefault(section.voice, []).append(section)
        for index, voice in enumerate(voice_order):
            emit_voice(voice)
            # The header may already have opened the first part.
            last_part = out_part if index == 0 else None
            for section in by_voice[voice]:
                if section.part is not None and section.part != last_part:
                    result.append(PartField(section.part))
                    last_part = section.part
                emit_section(section)
    elif mode == 'voices-in-parts':
        by_part = {}
        for section in sections:
            by_part.setdefault(section.key, []).append(section)
        for key in part_order:
            emit_part_key(key)
            by_voice = {}
            for section in by_part[key]:
                by_voice.setdefault(section.voice, []).append(section)
            for voice in voice_order:
                if voice not in by_voice:
                    continue
                emit_voice(voice)
                for section in by_voice[voice]:
                    emit_section(section)
    else:  # interleaved
        by_part = {}
        for section in sections:
            by_part.setdefault(section.key, []).append(section)
        per_line = max(1, bars_per_line)
        for key in part_order:
            emit_part_key(key)
            entries = {}
            trailing = []
            for section in by_part[key]:
                entries.setdefault(section.voice, []).extend(section.entries)
                trailing.extend(section.trailing)
            voices = [(voice, entries[voice]) for voice in voice_order
                      if voice in entries]
            chunks = [
                (voice, [lines[index:index + per_line]
                         for index in range(0, len(lines), per_line)])
                for voice, lines in voices]
            count = max(len(lines) for _, lines in chunks)
            for index in range(count):
                for voice, lines in chunks:
                    if index >= len(lines):
                        continue
                    # Tag every interleaved line so its voice is explicit.
                    emit_voice(voice, force=True, inline=True)
                    for leading, bar in lines[index]:
                        result.extend(leading)
                        result.append(bar)
            result.extend(trailing)
    return result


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
        pending_voice = None
        # Lines of output: plain strings, or MusicLines whose bars can still
        # be padded to line up with their neighbours before anything is written.
        entries = []

        items = tune.items
        if self.options.nesting != 'as-is':
            items = nest_items(items, self.options.nesting,
                               self.options.bars_per_line)

        def flush_pending():
            nonlocal pending, pending_bars, pending_voice
            if pending:
                prefix = ''
                if pending_voice is not None:
                    prefix = '[V: %s] ' % pending_voice.voice.value
                entries.append(MusicLine(prefix, pending))
                pending_voice = None
            pending = []
            pending_bars = 0

        def flush_voice_line():
            """Write a pending inline voice as an ordinary V: line."""
            nonlocal pending_voice
            if pending_voice is None:
                return
            flush_pending()
            if pending_voice is not None:
                entries.append('V: %s' % pending_voice.voice.value)
                pending_voice = None

        def break_line():
            flush_voice_line()
            flush_pending()

        for item in items:
            if isinstance(item, Bar):
                lines, cell = self.bar(item, state)
                if len(lines) > 1:
                    break_line()
                    entries.extend(lines)
                    continue
                if lines:
                    self.append_cell(pending, cell)
                    pending_bars += 1
                if pending_bars >= self.options.bars_per_line:
                    flush_pending()
            elif isinstance(item, KeyField):
                break_line()
                state.set_key(item.key)
                entries.append('K: %s' % item.key.value)
            elif isinstance(item, MeterField):
                break_line()
                state.set_meter(item.meter)
                entries.append('M: %s' % item.meter.value)
            elif isinstance(item, LengthField):
                break_line()
                state.set_length(item.length)
                entries.append('L: %s' % item.length)
            elif isinstance(item, VoiceField):
                if item.inline:
                    # The tag prefixes the next line of bars instead of
                    # taking a line of its own.
                    flush_pending()
                    pending_voice = item
                else:
                    pending_voice = None
                    break_line()
                    entries.append('V: %s' % item.voice.value)
            elif isinstance(item, PartField):
                break_line()
                entries.append('P: %s' % item.name)
            elif isinstance(item, TextField):
                break_line()
                value = ' ' + item.value if item.value else ''
                entries.append('%s:%s' % (item.name, value))
            elif isinstance(item, Comment):
                break_line()
                entries.append(item.text)
            elif isinstance(item, Blank):
                break_line()
                entries.append('')
        flush_pending()
        self.write_entries(entries)

    def write_entries(self, entries):
        if self.options.align != 'none':
            if self.options.align_scope == 'global':
                blocks = [[entry for entry in entries
                           if isinstance(entry, MusicLine)]]
            else:
                blocks = []
                previous = None
                for entry in entries:
                    if not isinstance(entry, MusicLine):
                        previous = None
                    elif isinstance(previous, MusicLine):
                        blocks[-1].append(entry)
                        previous = entry
                    else:
                        blocks.append([entry])
                        previous = entry
            for block in blocks:
                align_lines(block, self.options.align)
        for entry in entries:
            text = entry.text() if isinstance(entry, MusicLine) else entry
            self.out.write(text + '\n')

    @staticmethod
    def append_cell(pending, cell):
        """Add a rendered bar, merging a leading repeat sign with the bar
        before it so combined lines read `... |: ...` rather than `... | |:`.
        The repeat sign becomes the previous bar's closing barline."""
        if (pending and cell.start == '|:'
                and pending[-1].end.endswith('|')
                and not pending[-1].end.endswith((':|', '||', '|]'))):
            previous = pending[-1]
            previous.end = (previous.end[:-1].rstrip() + ' |:').strip()
            cell.start = ''
        pending.append(cell)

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

    @staticmethod
    def join_parts(items):
        rendered = []
        for text, glue in items:
            if not text:
                continue
            if rendered and not glue:
                rendered.append(' ')
            rendered.append(text)
        return ''.join(rendered)

    def bar(self, bar, state):
        """Render a bar. Returns its lines of text and, when it fits on a
        single line, a Cell holding the same text in pieces for alignment."""
        state.bar_accidentals = {}
        parts = []
        lines = []
        cell = None
        # Where each beat group starts in `parts`, and where the chord
        # symbols, decorations and so on that lead into the next note start.
        group_starts = []
        lead_start = None

        def add(text, glue=False):
            parts.append((text, glue))

        def add_plain(text):
            nonlocal beam_previous, beam_group, lead_start
            if lead_start is None:
                lead_start = len(parts)
            add(text, False)
            beam_previous = False
            beam_group = None

        def make_cell():
            start = ''
            offset = 0
            if bar.start:
                start = parts[0][0]
                offset = 1
            body = parts[offset:-1]
            cuts = sorted({index - offset for index in group_starts
                           if index - offset > 0})
            segments = [self.join_parts(body[first:last])
                        for first, last in zip([0] + cuts, cuts + [len(body)])]
            return Cell(start, [segment for segment in segments if segment],
                        parts[-1][0])

        def flush(comment=None):
            nonlocal cell, lead_start
            if comment is None and not lines:
                cell = make_cell()
            if comment is not None:
                add_plain(comment)
            text = self.join_parts(parts)
            if text:
                lines.append(text)
            parts.clear()
            group_starts.clear()
            lead_start = None

        boundaries = self.group_boundaries(state, bar)
        position = Fraction(0)
        beam_previous = False
        beam_group = None

        def add_beamable(text, duration):
            nonlocal position, beam_previous, beam_group, lead_start
            if boundaries is None:
                add(text, False)
                beam_previous = False
                beam_group = None
            else:
                group = bisect_right(boundaries, position)
                glue = beam_previous and group == beam_group
                if not glue:
                    group_starts.append(
                        len(parts) if lead_start is None else lead_start)
                add(text, glue)
                beam_previous = True
                beam_group = group
            lead_start = None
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
        if cell is None and len(lines) == 1:
            cell = Cell('', [lines[0]], '')
        return lines, cell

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
