#!/usr/bin/env python3
"""Parse ABC notation into the internal music model."""
import re
from fractions import Fraction

from .model import (Bar, Blank, Chord, ChordSymbol, Comment, Decoration,
                    Document, Grace, KeyField, KeySignature, LengthField,
                    MeterField, Note, PartField, Pitch, Raw, Rest, TextField,
                    TimeSignature, Tune, Voice, VoiceField)

ACC_IN = {'^^': 2, '^': 1, '=': 0, '_': -1, '__': -2}
_LEN = r'(?:\d+(?:/\d*)?|/+\d*)?'
_BROKEN = r'[<>]+'
_ACC = r'\^\^|\^|__|_|='

MUSIC_RE = re.compile(rf'''
    (?P<comment>%.*$)
  | (?P<quote>"[^"\n]*")
  | (?P<deco>![^!\n]*!|\+[^+\n]*\+|~)
  | (?P<grace>\{{[^}}\n]*\}})
  | (?P<field>\[[A-Za-z]:[^\]\n]*\])
  | (?P<chord>\[(?P<chordbody>(?:{_ACC})?[A-Ga-g][^\]]*)\]
       (?P<chordlen>{_LEN})(?P<chordbroken>{_BROKEN})?(?P<chordtie>-)?)
  | (?P<bar>\[[0-9]|\[\||\|[0-9]|\|:\||:\|:|\|:|:\|\]?|::|\|+\]?)
  | (?P<tuplet>\(\d*(?::\d*)?(?::\d*)?)
  | (?P<note>(?P<acc>{_ACC})?(?P<letter>[A-Ga-g])(?P<oct>[',]*)
       (?P<len>{_LEN})(?P<broken>{_BROKEN})?(?P<tie>-)?)
  | (?P<rest>[zxZ](?P<restlen>{_LEN})(?P<restbroken>{_BROKEN})?)
  | (?P<other>.)
''', re.X)

INNER_NOTE_RE = re.compile(
    rf'(?P<acc>{_ACC})?(?P<letter>[A-Ga-g])(?P<oct>[,\']*)')


def parse_length(value):
    """Convert an ABC length suffix such as 2, /2, // or 3/2 to a Fraction."""
    if not value:
        return Fraction(1)
    if '/' not in value:
        return Fraction(int(value))
    left, _, right = value.partition('/')
    numerator = int(left) if left else 1
    slashes = 1 + len(right) - len(right.lstrip('/'))
    denominator = right.lstrip('/')
    if denominator:
        return Fraction(numerator, int(denominator))
    return Fraction(numerator, 2 ** slashes)


def parse_pitch(match, key, bar_accidentals, update=True):
    """Create a Pitch from a note match, resolving bar-scoped accidentals."""
    step = match.group('letter').upper()
    octave = ((1 if match.group('letter').islower() else 0)
              + match.group('oct').count("'")
              - match.group('oct').count(','))
    accidental = ACC_IN.get(match.group('acc'))
    if accidental is None:
        accidental = bar_accidentals.get((step, octave), key.signature()[step])
    elif update:
        bar_accidentals[(step, octave)] = accidental
    return Pitch(step, octave, accidental)


class Parser:
    def __init__(self):
        self.document = Document()
        self.tune = Tune()
        self.key = KeySignature('C', fifths=0)
        self.meter = TimeSignature()
        self.length = Fraction(1, 8)
        self.length_explicit = False
        self.voice = None
        self.part = None
        self.bar_accidentals = {}
        self.current_bar = None
        self.pending_start = ''
        self.music_started = False
        self.decorations = []
        self.pending_broken = Fraction(1)
        self.tuplet_left = 0
        self.tuplet_factor = Fraction(1)

    def parse(self, lines):
        for raw in lines:
            self.line(raw.rstrip('\r\n'))
        self.finish_tune()
        return self.document

    def line(self, line):
        if not line:
            self.add_item(Blank())
            return
        if re.match(r'^\s*%', line):
            self.add_item(Comment(line.strip()))
            return
        field = re.match(r'^([A-Za-z]):(.*)$', line)
        if field:
            self.field(field.group(1), field.group(2))
            return
        self.music(line)

    def add_item(self, item):
        self.finish_bar()
        self.tune.items.append(item)

    def add_event(self, event):
        self.ensure_bar().events.append(event)
        if isinstance(event, (Note, Rest, Chord, Grace)):
            self.music_started = True

    def ensure_bar(self):
        if self.current_bar is None:
            self.current_bar = Bar(start=self.pending_start,
                                   voice=self.voice, part=self.part)
            self.pending_start = ''
        return self.current_bar

    def finish_bar(self, end='|'):
        bar = self.current_bar
        if bar is None:
            return
        if not bar.events and not bar.start:
            self.current_bar = None
            return
        bar.end = end
        self.tune.items.append(bar)
        self.current_bar = None
        self.bar_accidentals = {}

    def finish_tune(self):
        self.flush_decorations()
        self.finish_bar()
        if self.tune.items:
            self.document.tunes.append(self.tune)
        self.tune = Tune()
        self.key = KeySignature('C', fifths=0)
        self.meter = TimeSignature()
        self.length = Fraction(1, 8)
        self.length_explicit = False
        self.voice = None
        self.part = None
        self.bar_accidentals = {}
        self.current_bar = None
        self.pending_start = ''
        self.music_started = False
        self.decorations = []
        self.pending_broken = Fraction(1)
        self.tuplet_left = 0
        self.tuplet_factor = Fraction(1)

    def field(self, name, value):
        if name == 'X':
            self.finish_tune()
            self.tune.items.append(TextField('X', value.strip()))
            return
        if name == 'K':
            self.key_field(value)
        elif name == 'M':
            self.meter_field(value)
        elif name == 'L':
            self.length_field(value)
        elif name == 'P':
            self.part_field(value)
        elif name == 'V':
            self.voice_field(value)
        else:
            self.add_item(TextField(name, value.strip()))

    def key_field(self, value, inline=False):
        key = KeySignature.parse(value)
        if key is None:
            self.text_field('K', value, inline)
            return
        item = KeyField(key, inline)
        if inline:
            self.add_event(item)
        else:
            self.add_item(item)
        self.key = key
        self.bar_accidentals = {}

    def meter_field(self, value, inline=False):
        try:
            meter = TimeSignature.parse(value)
        except (ValueError, ZeroDivisionError):
            self.text_field('M', value, inline)
            return
        item = MeterField(meter, inline)
        if inline:
            self.add_event(item)
        else:
            self.add_item(item)
        self.meter = meter
        if not self.length_explicit:
            self.length = (Fraction(1, 16) if meter.fraction < Fraction(3, 4)
                           else Fraction(1, 8))

    def length_field(self, value, inline=False):
        try:
            length = Fraction(value.strip())
        except (ValueError, ZeroDivisionError):
            self.text_field('L', value, inline)
            return
        item = LengthField(length, inline)
        if inline:
            self.add_event(item)
        else:
            self.add_item(item)
        self.length = length
        self.length_explicit = True

    def text_field(self, name, value, inline=False):
        item = TextField(name, value.strip(), inline)
        if inline:
            self.add_event(item)
        else:
            self.add_item(item)

    def part_field(self, value):
        self.add_item(PartField(value.strip()))
        self.part = value.strip()

    def voice_field(self, value, inline=False):
        token = value.strip().split(None, 1)[0] if value.strip() else ''
        if inline and self.current_bar is not None:
            if not self.current_bar.events:
                # A voice change before the first event belongs to the bar
                # that is already open (for example after a repeat sign).
                self.current_bar.voice = token
                self.voice = token
                return
            # A voice change partway through a bar cannot be a tune-level
            # item, so leave it as an inline field inside the bar.
            self.text_field('V', value, inline=True)
            return
        self.add_item(VoiceField(Voice(token, value.strip()), inline))
        self.voice = token

    def music(self, line):
        for match in MUSIC_RE.finditer(line):
            if match.lastgroup == 'comment':
                comment = Comment(match.group(0))
                if self.current_bar is None:
                    self.add_item(comment)
                else:
                    self.add_event(comment)
            elif match.lastgroup == 'quote':
                self.add_event(ChordSymbol(match.group(0)[1:-1]))
            elif match.lastgroup == 'deco':
                text = match.group(0).strip('!+')
                self.decorations.append(text)
            elif match.lastgroup == 'grace':
                self.add_event(self.grace(match.group(0)[1:-1]))
            elif match.lastgroup == 'field':
                self.inline_field(match.group(0)[1:-1])
            elif match.lastgroup == 'chord':
                self.add_event(self.chord(match))
            elif match.lastgroup == 'bar':
                self.barline(match.group(0))
            elif match.lastgroup == 'tuplet':
                self.start_tuplet(match.group(0))
            elif match.lastgroup == 'note':
                self.add_event(self.note(match))
            elif match.lastgroup == 'rest':
                self.add_event(self.rest(match))
            elif match.lastgroup == 'other':
                if not match.group(0).isspace():
                    self.add_event(Raw(match.group(0)))

    def inline_field(self, text):
        name, _, value = text.partition(':')
        if name == 'K':
            self.key_field(value, inline=True)
        elif name == 'M':
            self.meter_field(value, inline=True)
        elif name == 'L':
            self.length_field(value, inline=True)
        elif name == 'V':
            self.voice_field(value, inline=True)
        else:
            self.text_field(name, value, inline=True)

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

    def duration(self, match, length_group, broken_group):
        multiplier = parse_length(match.group(length_group) or '')
        multiplier *= self.pending_broken
        self.pending_broken = Fraction(1)
        broken = match.group(broken_group)
        if broken:
            count = len(broken)
            long = Fraction(2 ** (count + 1) - 1, 2 ** count)
            short = Fraction(1, 2 ** count)
            current, following = ((long, short) if broken[0] == '>'
                                  else (short, long))
            multiplier *= current
            self.pending_broken = following
        if self.tuplet_left:
            multiplier *= self.tuplet_factor
            self.tuplet_left -= 1
            if self.tuplet_left == 0:
                self.tuplet_factor = Fraction(1)
        return self.length * multiplier

    def take_decorations(self):
        decorations = self.decorations
        self.decorations = []
        return decorations

    def note(self, match):
        pitch = parse_pitch(match, self.key, self.bar_accidentals)
        return Note(pitch, self.duration(match, 'len', 'broken'),
                    bool(match.group('tie')), self.take_decorations())

    def rest(self, match):
        text = match.group(0)
        decorations = self.take_decorations()
        if text[0] == 'Z':
            digits = match.group('restlen') or ''
            count = int(digits) if digits.isdigit() else 1
            return Rest(self.meter.fraction * count, False, decorations)
        return Rest(self.duration(match, 'restlen', 'restbroken'),
                    text[0] == 'x', decorations)

    def grace(self, body):
        pitches = []
        for match in INNER_NOTE_RE.finditer(body):
            pitches.append(parse_pitch(match, self.key, {}, update=False))
        return Grace(pitches)

    def chord(self, match):
        pitches = []
        for inner in INNER_NOTE_RE.finditer(match.group('chordbody')):
            pitches.append(parse_pitch(inner, self.key, self.bar_accidentals))
        return Chord(pitches, self.duration(match, 'chordlen', 'chordbroken'),
                     bool(match.group('chordtie')), self.take_decorations())

    def flush_decorations(self):
        for text in self.take_decorations():
            self.add_event(Decoration(text))

    def barline(self, token):
        self.music_started = True
        self.flush_decorations()
        start = ''
        rest = token
        if rest.startswith('|:'):
            start, rest = '|:', rest[2:]
        elif rest[:2] in ('[1', '[2', '[3', '[4', '[|'):
            start, rest = rest[:2], rest[2:]
        end = None
        if rest == '|' or rest == '':
            end = '|'
        elif rest in ('||', '|]', ':|', '::'):
            end = rest
        elif rest.startswith(':') and rest.endswith('|'):
            end = ':|'
        elif rest.startswith('|') and len(rest) > 1:
            end = '|'
        elif rest:
            end = '|'

        if start:
            if self.current_bar is not None and self.current_bar.events:
                self.finish_bar(end or '|')
            self.pending_start = start
            if end is None:
                return
        if end is not None:
            self.finish_bar(end)


def parse(lines):
    """Parse an iterable of text lines into a Document."""
    return Parser().parse(lines)



