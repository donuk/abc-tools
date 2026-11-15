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
from lib.abclib import Key
from lib.abctransformers import Transposer


class BarRamp(Transposer):
    """Transpose successive bars by step, step * 2, step * 3, ... semitones."""

    def __init__(self, step=1, flats=False):
        self.step = step
        super().__init__(0, flats=flats)

    def reset_tune(self):
        super().reset_tune()
        self.offset = 0
        self.n = 0

    def key(self, value):
        info = Key.parse(value)
        if info is not None:
            self.old = self.new = info.signature()
            self.new_f = info.fifths
            self.reset_bar()
        return value  # keep the key signature unchanged

    def token(self, match):
        if match.group('bar'):
            self.offset += self.step
            self.n = self.offset
        return super().token(match)


def make_transformer():
    return BarRamp()
