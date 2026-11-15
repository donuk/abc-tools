#!/usr/bin/env python3
"""Apply one or more ABC transformations to stdin, in order.

Usage:
    abc_transform.py OPERATION [ARGUMENTS] [OPERATION ...] < in.abc > out.abc

Operations:
    transpose AMOUNT [--flats] [--diatonic]
    t AMOUNT [-f] [-d]
        Shift notes and key by AMOUNT. Chromatic by default (semitones);
        --diatonic treats AMOUNT as scale steps and keeps the key.

    rekey KEY
    k KEY
        Set the key signature to KEY while keeping sounding pitches.

Examples:
    abc_transform.py rekey C < tune.abc
    abc_transform.py transpose 2 < tune.abc
    abc_transform.py transpose -3 --flats rekey Cmin < tune.abc
    abc_transform.py transpose --diatonic 2 rekey Bb < tune.abc

Operations are applied left to right. A tune can be transposed and then
rekeyed, for example; each operation sees the output of the previous one.
"""
import sys

from lib.abclib import Pipeline
from lib.abctransformers import Rekeyer, Transposer

OPS = {'transpose', 't', 'rekey', 'k'}


class UsageError(Exception):
    pass


def usage(stream):
    stream.write(__doc__.strip() + '\n')


def build_ops(argv):
    ops = []
    i = 0
    while i < len(argv):
        name = argv[i]
        i += 1
        if name in ('-h', '--help'):
            usage(sys.stdout)
            raise SystemExit(0)
        if name in ('transpose', 't'):
            amount = None
            flats = False
            diatonic = False
            while i < len(argv) and argv[i] not in OPS:
                tok = argv[i]
                i += 1
                if tok in ('-h', '--help'):
                    usage(sys.stdout)
                    raise SystemExit(0)
                if tok in ('-f', '--flats'):
                    flats = True
                elif tok in ('-d', '--diatonic'):
                    diatonic = True
                elif amount is None:
                    try:
                        amount = int(tok)
                    except ValueError:
                        raise UsageError(
                            'transpose expects an integer amount, got %r' % tok)
                else:
                    raise UsageError('unexpected transpose argument %r' % tok)
            if amount is None:
                raise UsageError('transpose needs an amount')
            ops.append(Transposer(amount, flats, diatonic))
        elif name in ('rekey', 'k'):
            if i >= len(argv):
                raise UsageError('rekey needs a target key')
            try:
                ops.append(Rekeyer(argv[i]))
            except ValueError as e:
                raise UsageError(str(e))
            i += 1
        else:
            raise UsageError('unknown operation %r' % name)
    if not ops:
        raise UsageError('no operations given')
    return ops


def main():
    try:
        ops = build_ops(sys.argv[1:])
    except UsageError as e:
        sys.stderr.write('abc_transform.py: %s\n\n' % e)
        usage(sys.stderr)
        return 2
    Pipeline(ops).run(sys.stdin, sys.stdout)
    return 0


if __name__ == '__main__':
    sys.exit(main())
