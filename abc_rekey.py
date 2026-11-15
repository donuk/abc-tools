#!/usr/bin/env python3
"""Change the key signature of ABC notation without changing sounding pitch.

Usage:
    abc_rekey.py KEY < in.abc > out.abc

Every K: field (and inline [K:] field) is set to KEY. The notes themselves are
not moved: accidentals are added or removed to compensate for the new key
signature, so the tune sounds exactly as before.

KEY is a key name, optionally with a mode: C, Bb, F#, Cmin, Ador, ... A
leading "K:" is allowed.

Examples:
    abc_rekey.py C < tune-in-D.abc > tune-in-C.abc   # dfa -> d^fa
    abc_rekey.py Cmin < tune.abc > out.abc

Handles K: lines and [K:] inline fields, notes (accidentals, octave marks),
bar-scoped accidentals, grace notes, chords, and "chord symbols".
Info fields, chord symbols, lyrics, comments and decorations are left
untouched (chord symbols do not depend on the key signature).
"""
import argparse
import sys

from abclib import ACC_OUT, Key, Transformer, parse_key_arg, signature


class Rekeyer(Transformer):
    def __init__(self, key):
        self.target_name = key.name
        self.target_mode = key.mode_text
        self.target_f = key.fifths
        super().__init__()

    def reset_tune(self):
        super().reset_tune()
        self.new = signature(self.target_f)

    def key(self, value):
        info = Key.parse(value)
        if info is None:
            sys.stderr.write(
                'abc_rekey.py: cannot interpret key %r; leaving it alone\n'
                % value.strip())
            return value
        self.old = info.signature()
        self.new = signature(self.target_f)
        self.reset_bar()
        return info.render(name=self.target_name, mode_text=self.target_mode)

    def note(self, note):
        a = note.sounding_accidental(self.old, self.old_bar)
        if note.acc is not None:
            self.old_bar[note.key] = a
        out = ''
        if a != self.new_bar.get(note.key, self.new[note.letter]):
            out = ACC_OUT[a]
            self.new_bar[note.key] = a
        return out + note.text


def main():
    ap = argparse.ArgumentParser(
        description='Change the key signature of ABC notation (stdin -> stdout) '
                    'while keeping the sounding pitches.')
    ap.add_argument('key', help='target key, e.g. C, Bb, F#, Cmin, Ador')
    args = ap.parse_args()

    try:
        target = parse_key_arg(args.key)
    except ValueError as e:
        ap.error(str(e))

    Rekeyer(target).run(sys.stdin, sys.stdout)


if __name__ == '__main__':
    main()
