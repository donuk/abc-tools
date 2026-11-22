#!/usr/bin/env python3
"""Render ABC notation to a mono 16-bit PCM WAV file.

Pitches, durations and accidentals come from the shared ABC parser, so the
renderer sees absolute pitches and can synthesise them directly. Tempo is
taken from the tune's Q: field when present; --bpm is the fallback.

Only pure stdlib modules are used, so this runs in a bare Termux install.

Usage:
    abc2wav.py [OPTIONS] [IN.abc]

With no IN.abc, notation is read from stdin. With no -o, WAV bytes are written
to stdout, which keeps the usual pipeline idiom working:

    abc2wav.py < tune.abc > tune.wav
    abc2wav.py -o tune.wav tune.abc
    abc2wav.py --tune 2 --wave triangle < tunes.abc > second.wav

Notes on rendering:
    - Chords are mixed down to mono; grace notes are played as short notes
      ahead of what follows.
    - Tied notes of the same pitch are joined into a single tone.
    - Repeats and first/second endings are not expanded; bars are played in
      the order they appear. Multi-voice tunes are flattened into one stream.
"""
import argparse
import math
import re
import struct
import sys
from array import array
from dataclasses import dataclass

from lib.model import Bar, Chord, Grace, Note, TextField
from lib.parser import parse

Q_FRACTION_RE = re.compile(r'(\d+)\s*/\s*(\d+)\s*=\s*(\d+(?:\.\d+)?)')
Q_BPM_RE = re.compile(r'=\s*(\d+(?:\.\d+)?)')
Q_PLAIN_RE = re.compile(r'^\s*(\d+(?:\.\d+)?)')


def seconds_per_whole(value, fallback):
    """Convert a Q: value such as '1/4=300' or 'C=100' to seconds per whole."""
    match = Q_FRACTION_RE.search(value)
    if match:
        numerator, denominator, bpm = int(match.group(1)), int(match.group(2)), float(match.group(3))
        if denominator and bpm > 0:
            return 60.0 / (bpm * numerator / denominator)
    match = Q_BPM_RE.search(value)
    if match:
        bpm = float(match.group(1))
        if bpm > 0:
            return 60.0 / (bpm * 0.25)
    match = Q_PLAIN_RE.match(value)
    if match:
        bpm = float(match.group(1))
        if bpm > 0:
            return 60.0 / (bpm * 0.25)
    return fallback


@dataclass
class Tone:
    """A run of one or more simultaneous pitches."""

    start: float
    duration: float
    pitches: tuple
    tie: bool = False


def tune_events(tune):
    """Yield tempo fields and bar events in playing order."""
    for item in tune.items:
        if isinstance(item, Bar):
            for event in item.events:
                yield event
        elif isinstance(item, TextField) and item.name == 'Q':
            yield item


def collect_tones(tune, options, fallback):
    """Turn a tune's events into timed tones, honouring Q: and note lengths."""
    seconds_whole = fallback
    cursor = 0.0
    tones = []
    for event in tune_events(tune):
        if isinstance(event, TextField) and event.name == 'Q':
            seconds_whole = seconds_per_whole(event.value, seconds_whole)
            continue
        if isinstance(event, Grace):
            for pitch in event.pitches:
                tones.append(Tone(cursor, options.grace, (pitch,)))
                cursor += options.grace
            continue
        duration = getattr(event, 'duration', None)
        seconds = float(duration * seconds_whole) if duration is not None else 0.0
        if isinstance(event, Note):
            pitches = (event.pitch,)
        elif isinstance(event, Chord):
            pitches = tuple(event.pitches)
        else:
            pitches = ()
        if pitches:
            tones.append(Tone(cursor, seconds, pitches, event.tie))
        cursor += seconds
    return tones


def join_ties(tones):
    """Merge consecutive tied tones with the same pitches."""
    merged = []
    for tone in tones:
        if merged and merged[-1].tie and merged[-1].pitches == tone.pitches:
            previous = merged[-1]
            merged[-1] = Tone(previous.start,
                              previous.duration + tone.duration,
                              previous.pitches, tone.tie)
        else:
            merged.append(tone)
    return merged


def waveform(phase, kind):
    if kind == 'square':
        return 1.0 if phase < 0.5 else -1.0
    if kind == 'triangle':
        return 1.0 - 4.0 * abs(phase - 0.5)
    if kind == 'saw':
        return 2.0 * phase - 1.0
    return math.sin(2.0 * math.pi * phase)


def synthesize(tones, options):
    """Mix tones into 16-bit mono PCM samples."""
    end = max((tone.start + tone.duration for tone in tones), default=0.0)
    frames = int(math.ceil(end * options.rate))
    samples = array('f', [0.0]) * frames
    for tone in tones:
        first = int(round(tone.start * options.rate))
        last = min(frames, int(math.ceil((tone.start + tone.duration) * options.rate)))
        if last <= first:
            continue
        frequencies = [440.0 * 2.0 ** ((pitch.midi - 9) / 12.0)
                       for pitch in tone.pitches]
        scale = options.volume / math.sqrt(len(frequencies))
        attack = min(0.01, tone.duration / 4)
        release = min(0.02, tone.duration / 4)
        for index in range(first, last):
            elapsed = (index - first) / options.rate
            remaining = tone.duration - elapsed
            envelope = 1.0
            if elapsed < attack:
                envelope = elapsed / attack if attack else 1.0
            if remaining < release:
                envelope *= max(remaining, 0.0) / release if release else 1.0
            value = sum(waveform((frequency * elapsed) % 1.0, options.wave)
                        for frequency in frequencies)
            samples[index] += value * envelope * scale
    pcm = array('h')
    for sample in samples:
        pcm.append(int(max(-1.0, min(1.0, sample)) * 32767))
    return pcm


def write_wav(stream, pcm, rate):
    """Write a RIFF/WAVE header followed by interleaved PCM data."""
    data = pcm.tobytes()
    header = (b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVE'
              + b'fmt ' + struct.pack('<IHHIIHH', 16, 1, 1, rate,
                                      rate * 2, 2, 16)
              + b'data' + struct.pack('<I', len(data)))
    stream.write(header)
    stream.write(data)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description='Render ABC notation to a 16-bit mono WAV file '
                    '(stdin/stdout by default).')
    ap.add_argument('input', nargs='?', help='ABC file (default: stdin)')
    ap.add_argument('-o', '--output', help='WAV file (default: stdout)')
    ap.add_argument('-r', '--rate', type=int, default=44100,
                    help='sample rate in Hz (default: 44100)')
    ap.add_argument('-b', '--bpm', type=float, default=120,
                    help='quarter-note tempo when there is no Q: field (default: 120)')
    ap.add_argument('--tune', type=int, metavar='N',
                    help='render only the Nth tune in the file (1-based)')
    ap.add_argument('--wave', choices=('sine', 'triangle', 'square', 'saw'),
                    default='sine', help='oscillator waveform (default: sine)')
    ap.add_argument('--volume', type=float, default=0.5,
                    help='peak amplitude, 0 to 1 (default: 0.5)')
    ap.add_argument('--grace', type=float, default=0.05,
                    help='seconds per grace note (default: 0.05)')
    ap.add_argument('--gap', type=float, default=0.5,
                    help='seconds of silence between tunes (default: 0.5)')
    args = ap.parse_args(argv)

    if args.rate <= 0:
        ap.error('--rate must be positive')
    if args.bpm <= 0:
        ap.error('--bpm must be positive')
    if not 0.0 <= args.volume <= 1.0:
        ap.error('--volume must be between 0 and 1')
    if args.grace < 0 or args.gap < 0:
        ap.error('--grace and --gap cannot be negative')

    if args.input:
        try:
            source = open(args.input, encoding='utf-8', errors='replace')
        except OSError as error:
            ap.error('cannot read %r: %s' % (args.input, error))
    else:
        source = sys.stdin
    try:
        document = parse(source)
    finally:
        if args.input:
            source.close()

    if not document.tunes:
        ap.error('no tunes found in the input')
    if args.tune is not None:
        if not 1 <= args.tune <= len(document.tunes):
            ap.error('there %s %d tune%s in the input'
                     % ('is' if len(document.tunes) == 1 else 'are',
                        len(document.tunes), '' if len(document.tunes) == 1 else 's'))
        tunes = [document.tunes[args.tune - 1]]
    else:
        tunes = document.tunes

    fallback = 240.0 / args.bpm  # quarter notes per minute -> whole notes
    tones = []
    offset = 0.0
    for tune in tunes:
        local = join_ties(collect_tones(tune, args, fallback))
        tones.extend(Tone(t.start + offset, t.duration, t.pitches)
                     for t in local)
        if local:
            offset += max(t.start + t.duration for t in local) + args.gap
    pcm = synthesize(tones, args)

    if args.output:
        try:
            with open(args.output, 'wb') as stream:
                write_wav(stream, pcm, args.rate)
        except OSError as error:
            ap.error('cannot write %r: %s' % (args.output, error))
    else:
        write_wav(sys.stdout.buffer, pcm, args.rate)


if __name__ == '__main__':
    main()
