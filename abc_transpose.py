#!/usr/bin/env python3
"""Transpose ABC notation from stdin to stdout.

This is a convenience wrapper around Transposer in lib/transformers.py. For
chaining several transformations, use abc_transform.py.

Usage:
    abc_transpose.py AMOUNT [--flats] [--diatonic] [--keep-key] < in.abc > out.abc

Chromatic (default): AMOUNT is in semitones and the key changes.
Diatonic (-d): AMOUNT is in scale steps (1 = a second, 2 = a third, 7 = an
octave). The key is unchanged; notes move along its scale, and accidentals
keep their offset from the key signature.
Keep key (--keep-key): chromatic transpose by semitones but keep the key
signature unchanged; notes are written with accidentals relative to the
original key.

Examples:
    abc_transpose.py 2 < tune.abc        # up a tone
    abc_transpose.py -3 -f < tune.abc    # down a minor third, prefer flats
    abc_transpose.py -d 2 < tune.abc     # up a diatonic third, same key
    abc_transpose.py 2 --keep-key < tune.abc  # up a tone, keep key signature
"""
import argparse
import sys

from lib.parser import parse
from lib.renderer import render
from lib.transformers import Transposer


def main():
    ap = argparse.ArgumentParser(description='Transpose ABC notation (stdin -> stdout).')
    ap.add_argument('amount', type=int,
                    help='semitones (chromatic) or scale steps (with -d); e.g. 2, -5')
    ap.add_argument('-d', '--diatonic', action='store_true',
                    help='shift along the key\'s scale instead of by semitones; key unchanged')
    ap.add_argument('-f', '--flats', action='store_true',
                    help='prefer flat keys when a key could be spelled either way')
    ap.add_argument('--keep-key', action='store_true',
                    help='keep the key signature unchanged and write notes with accidentals')
    args = ap.parse_args()

    document = parse(sys.stdin)
    Transposer(args.amount, args.flats, args.diatonic,
               args.keep_key).transform(document)
    render(document, sys.stdout)


if __name__ == '__main__':
    main()
