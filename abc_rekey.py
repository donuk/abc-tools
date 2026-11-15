#!/usr/bin/env python3
"""Change the key signature of ABC notation without changing sounding pitch.

This is a convenience wrapper around Rekeyer in lib/transformers.py. For
chaining several transformations, use abc_transform.py.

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
"""
import argparse
import sys

from lib.parser import parse
from lib.renderer import render
from lib.transformers import Rekeyer


def main():
    ap = argparse.ArgumentParser(
        description='Change the key signature of ABC notation (stdin -> stdout) '
                    'while keeping the sounding pitches.')
    ap.add_argument('key', help='target key, e.g. C, Bb, F#, Cmin, Ador')
    args = ap.parse_args()

    try:
        transformer = Rekeyer(args.key)
    except ValueError as e:
        ap.error(str(e))

    document = parse(sys.stdin)
    transformer.transform(document)
    render(document, sys.stdout)


if __name__ == '__main__':
    main()
