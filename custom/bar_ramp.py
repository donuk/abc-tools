#!/usr/bin/env python3
"""Example custom transformer: raise each bar by one more semitone.

The first bar is unchanged, the second is a semitone higher, the third a tone
higher, and so on. The key signature is left alone and accidentals are added
as needed, so the effect is a chromatic ramp rather than a series of key
changes.

Load it with the pipeline:

    abc_transform.py --load custom/bar_ramp.py < tune.abc

The file is deliberately outside lib/ to demonstrate --load.
"""
from lib.model import (Bar, Chord, ChordSymbol, Grace, KeyField,
                       KeySignature, Note)
from lib.transformers import (Transformer, transpose_chord_symbol,
                              transpose_pitch)


class BarRamp(Transformer):
    """Transpose successive bars by step, step * 2, step * 3, ... semitones."""

    def __init__(self, step=1, flats=False):
        self.step = step
        self.flats = flats

    def transform(self, document):
        for tune in document.tunes:
            self.tune(tune)
        return document

    def tune(self, tune):
        key = KeySignature('C')
        offset = 0
        for item in tune.items:
            if isinstance(item, KeyField):
                key = item.key
            elif isinstance(item, Bar):
                for event in item.events:
                    if isinstance(event, KeyField):
                        key = event.key
                    elif isinstance(event, Note):
                        event.pitch = transpose_pitch(
                            event.pitch, offset, key, self.flats)
                    elif isinstance(event, Chord):
                        event.pitches = [
                            transpose_pitch(pitch, offset, key, self.flats)
                            for pitch in event.pitches]
                    elif isinstance(event, Grace):
                        event.pitches = [
                            transpose_pitch(pitch, offset, key, self.flats)
                            for pitch in event.pitches]
                    elif isinstance(event, ChordSymbol):
                        event.text = transpose_chord_symbol(
                            event.text, offset, key, self.flats)
                offset += self.step


def make_transformer():
    return BarRamp()
