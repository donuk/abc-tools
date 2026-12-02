#!/usr/bin/env python3
"""Reformat ABC notation from stdin to stdout.

This only changes the textual layout of the output; pitches, durations and
other musical content are preserved. For transposition or other changes, use
abc_transpose.py or abc_transform.py.

Usage:
    abc_format.py [--bars-per-line N] [--beam METER:PATTERN ...]
        < in.abc > out.abc

Options:
    --bars-per-line N
        Put N bars on each output line (default: 1). Embedded comments and
        non-bar items such as voice or part changes still force a line break.

    --beam METER:PATTERN
        Group notes so that they beam together, for the given meter. PATTERN
        is a comma-separated list of pulse counts in units of the meter's
        denominator and must add up to its numerator. Repeat the option for
        several meters. Events within one pulse are written without spaces
        between them; a pulse boundary inserts a space.

Examples:
    abc_format.py --bars-per-line 4 < tune.abc
    abc_format.py --beam 4/4:1,1,1,1 < tune.abc
    abc_format.py --beam 7/8:4,3 < tune.abc
    abc_format.py --beam 7/8:3,2,2 < tune.abc
    abc_format.py --bars-per-line 2 --beam 6/8:3,3 < tune.abc
"""
import argparse
import sys

from lib.parser import parse
from lib.renderer import FormatOptions, parse_beam_arg, render


def main():
    ap = argparse.ArgumentParser(
        description='Reformat ABC notation (stdin -> stdout).')
    ap.add_argument('--bars-per-line', type=int, default=1, metavar='N',
                    help='number of bars per output line (default: 1)')
    ap.add_argument('--beam', action='append', default=[], metavar='METER:PATTERN',
                    help='beam grouping for a meter, e.g. 7/8:3,2,2')
    args = ap.parse_args()

    if args.bars_per_line < 1:
        ap.error('--bars-per-line must be at least 1')
    beam_groups = {}
    for value in args.beam:
        try:
            meter, pattern = parse_beam_arg(value)
        except ValueError as e:
            ap.error(str(e))
        beam_groups[meter] = pattern

    options = FormatOptions(args.bars_per_line, beam_groups)
    document = parse(sys.stdin)
    render(document, sys.stdout, options)


if __name__ == '__main__':
    main()
