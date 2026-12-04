#!/usr/bin/env python3
"""Reformat ABC notation from stdin to stdout.

This only changes the textual layout of the output; pitches, durations and
other musical content are preserved. For transposition or other changes, use
abc_transpose.py or abc_transform.py.

Usage:
    abc_format.py [--bars-per-line N] [--beam METER:PATTERN ...] [--no-beam]
        [--nest MODE] < in.abc > out.abc

Options:
    --bars-per-line N
        Put N bars on each output line (default: 1). Embedded comments and
        non-bar items such as voice or part changes still force a line break.

    --nest MODE
        Rearrange parts and voices into nested blocks. MODE is one of:
          as-is            leave the existing order unchanged (default)
          voices-in-parts  one block per part, with each voice in its own
                           block inside it
          parts-in-voices  one block per voice, with each part in its own
                           block inside it
          interleaved      one block per part, with each voice's bars in
                           turn; every line starts with an inline [V: ...]
                           tag. With --bars-per-line N, each voice writes N
                           bars before switching
        Repeated part names stay as separate blocks, so P:D ... P:E ... P:D
        does not merge its two D sections.

    --beam METER:PATTERN
        Override the beam grouping for the given meter. PATTERN is a
        comma-separated list of pulse counts in units of the meter's
        denominator and must add up to its numerator, or 'none' to leave
        that meter ungrouped. Repeat the option for several meters. Events
        within one group are written without spaces between them; a group
        boundary inserts a space.

    --no-beam
        Turn off the default grouping for every meter not given by --beam.

Default grouping, used for any meter without a --beam entry:
    denominator 1, 2 or 4   one group per beat    4/4 -> 1,1,1,1
    numerator 3, 6, 9, 12   groups of three       6/8 -> 3,3
    other even numerators   groups of two         4/8 -> 2,2
    other odd numerators    a three, then twos    7/8 -> 3,2,2
A bar whose length doesn't match the pattern (e.g. a pickup) is left
ungrouped.

Examples:
    abc_format.py --bars-per-line 4 < tune.abc
    abc_format.py --beam 4/4:1,1,1,1 < tune.abc
    abc_format.py --beam 7/8:4,3 < tune.abc
    abc_format.py --beam 7/8:3,2,2 < tune.abc
    abc_format.py --bars-per-line 2 --beam 6/8:3,3 < tune.abc
    abc_format.py --no-beam < tune.abc
    abc_format.py --beam 4/4:none < tune.abc
    abc_format.py --nest voices-in-parts < tune.abc
    abc_format.py --nest interleaved --bars-per-line 2 < tune.abc
"""
import argparse
import sys

from lib.parser import parse
from lib.renderer import (FormatOptions, NESTING_MODES, parse_beam_arg,
                          render)


def main():
    ap = argparse.ArgumentParser(
        description='Reformat ABC notation (stdin -> stdout).')
    ap.add_argument('--bars-per-line', type=int, default=1, metavar='N',
                    help='number of bars per output line (default: 1)')
    ap.add_argument('--beam', action='append', default=[], metavar='METER:PATTERN',
                    help="beam grouping for a meter, e.g. 7/8:3,2,2 "
                         "(or 'none' to disable it for that meter)")
    ap.add_argument('--no-beam', action='store_true',
                    help='disable the default beam grouping')
    ap.add_argument('--nest', choices=NESTING_MODES, default='as-is',
                    metavar='MODE',
                    help='nest parts and voices by mode: %s (default: as-is)'
                         % ', '.join(NESTING_MODES))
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

    options = FormatOptions(args.bars_per_line, beam_groups,
                            not args.no_beam, args.nest)
    document = parse(sys.stdin)
    render(document, sys.stdout, options)


if __name__ == '__main__':
    main()
