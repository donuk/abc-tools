#!/usr/bin/env python3
"""Apply one or more ABC transformations to stdin, in order.

Usage:
    abc_transform.py OPERATION [ARGUMENTS] [OPERATION ...] < in.abc > out.abc

Operations:
    transpose AMOUNT [--flats] [--diatonic] [--keep-key]
    t AMOUNT [-f] [-d] [--keep-key]
        Shift notes and key by AMOUNT. Chromatic by default (semitones);
        --diatonic treats AMOUNT as scale steps and keeps the key.
        --keep-key keeps the key signature unchanged and writes notes with
        accidentals relative to the original key.

    rekey KEY
    k KEY
        Set the key signature to KEY while keeping sounding pitches.

    rebar BEATS
    b BEATS
        Remove all existing barlines and insert one every BEATS beats.
        BEATS is counted in units of the M: denominator; note durations are
        read using L: (or ABC's default L: for the meter).

    --load FILE
        Insert a custom transformer loaded from FILE, in pipeline order.
        FILE should define make_transformer() returning a Transformer, or a
        module-level TRANSFORMER object. See custom/bar_ramp.py.

Formatting options (may appear anywhere, not just at the end):
    --bars-per-line N
        Put N bars on each output line (default: 1).
    --beam METER:PATTERN
        Override the beam grouping for a meter, e.g. --beam 7/8:3,2,2.
        PATTERN is a comma-separated list of pulse counts in units of the
        meter's denominator and must add up to its numerator, or 'none' to
        leave that meter ungrouped. Repeat for several meters.
    --no-beam
        Turn off the default beam grouping (which applies to every meter
        without a --beam entry; see abc_format.py for the rules).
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
    --align MODE
        Pad lines with spaces so their bars line up. MODE is none (default),
        bars (the nth bar of every line starts in the same column) or
        beat-group (beat groups line up too, where the bars have the same
        number of groups on every line). See abc_format.py.
    --align-scope SCOPE
        consecutive (default) lines up only runs of consecutive music lines;
        global lines up every music line in the tune.

Formatting options can be used without any musical operation, for example to
only reformat or re-nest a tune.

Examples:
    abc_transform.py rekey C < tune.abc
    abc_transform.py transpose 2 < tune.abc
    abc_transform.py transpose -3 --flats rekey Cmin < tune.abc
    abc_transform.py rebar 11 < tune-in-11-8.abc
    abc_transform.py --load custom/bar_ramp.py transpose 2 < tune.abc
    abc_transform.py transpose 2 --bars-per-line 4 --beam 6/8:3,3 < tune.abc
    abc_transform.py --nest voices-in-parts < tune.abc
    abc_transform.py --nest interleaved --bars-per-line 2 < tune.abc
    abc_transform.py --bars-per-line 4 --align beat-group < tune.abc

Operations are applied left to right. A tune can be transposed and then
rekeyed, for example; each operation sees the output of the previous one.
"""
import importlib.util
import os
import sys
import uuid

from lib.parser import parse
from lib.renderer import (ALIGN_MODES, ALIGN_SCOPES, FormatOptions,
                          NESTING_MODES, parse_align_arg,
                          parse_align_scope_arg, parse_beam_arg,
                          parse_nesting_arg, render)
from lib.transformers import (Pipeline, Rebarer, Rekeyer, Transposer,
                              Transformer)

OPS = {'transpose', 't', 'rekey', 'k', 'rebar', 'b', '--load', 'load',
       '--bars-per-line', '--beam', '--no-beam', '--nest', '--align',
       '--align-scope'}


class UsageError(Exception):
    pass


def usage(stream):
    stream.write(__doc__.strip() + '\n')


def load_transformer(path):
    """Load a custom Transformer from a Python file."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise UsageError('cannot find transformer file %r' % path)
    spec = importlib.util.spec_from_file_location(
        '_abc_custom_%s' % uuid.uuid4().hex, path)
    if spec is None or spec.loader is None:
        raise UsageError('cannot load transformer file %r' % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    directory = os.path.dirname(path)
    sys.path.insert(0, directory)
    try:
        spec.loader.exec_module(module)
    except Exception as e:
        raise UsageError('error loading %r: %s' % (path, e))
    finally:
        sys.path.remove(directory)

    factory = getattr(module, 'make_transformer', None)
    if factory is not None:
        transformer = factory()
    else:
        transformer = getattr(module, 'TRANSFORMER', None)
        if transformer is None:
            cls = getattr(module, 'Transformer', None)
            if cls is None:
                raise UsageError(
                    '%r must define make_transformer(), TRANSFORMER or '
                    'Transformer' % path)
            transformer = cls()
    if not isinstance(transformer, Transformer):
        raise UsageError('%r did not provide a Transformer' % path)
    return transformer


def build_ops(argv):
    ops = []
    bars_per_line = 1
    beam_groups = {}
    auto_beam = True
    nesting = 'as-is'
    align = 'none'
    align_scope = 'consecutive'
    formatting = False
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
            keep_key = False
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
                elif tok == '--keep-key':
                    keep_key = True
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
            ops.append(Transposer(amount, flats, diatonic, keep_key))
        elif name in ('rekey', 'k'):
            if i >= len(argv):
                raise UsageError('rekey needs a target key')
            try:
                ops.append(Rekeyer(argv[i]))
            except ValueError as e:
                raise UsageError(str(e))
            i += 1
        elif name in ('rebar', 'b'):
            if i >= len(argv):
                raise UsageError('rebar needs a number of beats')
            try:
                ops.append(Rebarer(argv[i]))
            except (ValueError, ZeroDivisionError) as e:
                raise UsageError('invalid beat count %r: %s'
                                 % (argv[i], e))
            i += 1
        elif name in ('--load', 'load'):
            if i >= len(argv):
                raise UsageError('--load needs a Python file')
            ops.append(load_transformer(argv[i]))
            i += 1
        elif name == '--bars-per-line':
            formatting = True
            if i >= len(argv):
                raise UsageError('--bars-per-line needs a number')
            try:
                bars_per_line = int(argv[i])
            except ValueError:
                raise UsageError('--bars-per-line expects a number, got %r'
                                 % argv[i])
            if bars_per_line < 1:
                raise UsageError('--bars-per-line must be at least 1')
            i += 1
        elif name == '--beam':
            formatting = True
            if i >= len(argv):
                raise UsageError('--beam needs METER:PATTERN')
            try:
                meter, pattern = parse_beam_arg(argv[i])
            except ValueError as e:
                raise UsageError(str(e))
            beam_groups[meter] = pattern
            i += 1
        elif name == '--no-beam':
            formatting = True
            auto_beam = False
        elif name == '--nest':
            formatting = True
            if i >= len(argv):
                raise UsageError('--nest needs a mode (%s)'
                                 % ', '.join(NESTING_MODES))
            try:
                nesting = parse_nesting_arg(argv[i])
            except ValueError as e:
                raise UsageError(str(e))
            i += 1
        elif name == '--align':
            formatting = True
            if i >= len(argv):
                raise UsageError('--align needs a mode (%s)'
                                 % ', '.join(ALIGN_MODES))
            try:
                align = parse_align_arg(argv[i])
            except ValueError as e:
                raise UsageError(str(e))
            i += 1
        elif name == '--align-scope':
            formatting = True
            if i >= len(argv):
                raise UsageError('--align-scope needs a scope (%s)'
                                 % ', '.join(ALIGN_SCOPES))
            try:
                align_scope = parse_align_scope_arg(argv[i])
            except ValueError as e:
                raise UsageError(str(e))
            i += 1
        else:
            raise UsageError('unknown operation %r' % name)
    if not ops and not formatting:
        raise UsageError('no operations given')
    return ops, FormatOptions(bars_per_line, beam_groups, auto_beam, nesting,
                              align, align_scope)


def main():
    try:
        ops, options = build_ops(sys.argv[1:])
    except UsageError as e:
        sys.stderr.write('abc_transform.py: %s\n\n' % e)
        usage(sys.stderr)
        return 2
    document = parse(sys.stdin)
    Pipeline(ops).transform(document)
    render(document, sys.stdout, options)
    return 0


if __name__ == '__main__':
    sys.exit(main())
