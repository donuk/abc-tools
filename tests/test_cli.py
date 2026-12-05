"""End-to-end tests for the ABC command-line tools.

Run from the repository root:

    python3 -m unittest discover -s tests -v

Most tests are table driven: each case is an input tune, the CLI arguments,
and the exact expected output. Larger sample checks compare transformations
against each other instead of storing a second copy of the output.
"""
import io
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.model import Bar, VoiceField  # noqa: E402
from lib.parser import parse  # noqa: E402


def abc(text):
    """Strip the leading newline from a triple-quoted ABC fixture."""
    return textwrap.dedent(text).lstrip('\n')


BASIC = abc("""
    X:1
    T:Scale
    M:4/4
    L:1/8
    K:C
    CDEF GABc | cBAG FEDC |
""")

BASIC_DEFAULT = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: C
    CD EF GA Bc |
    cB AG FE DC |
""")

BASIC_BARS_PER_LINE_2 = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: C
    CD EF GA Bc | cB AG FE DC |
""")

BASIC_NO_BEAM = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: C
    C D E F G A B c |
    c B A G F E D C |
""")

BASIC_BEAM_2_2 = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: C
    CDEF GABc |
    cBAG FEDC |
""")

BASIC_TRANSPOSE_2 = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: D
    DE FG AB cd |
    dc BA GF ED |
""")

BASIC_TRANSPOSE_DIATONIC = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: C
    DE FG AB cd |
    dc BA GF ED |
""")

BASIC_REKEY_G = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: G
    CD E=F GA Bc |
    cB AG =FE DC |
""")

BASIC_PIPELINE = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: G
    DE FG AB ^cd |
    d^c BA GF ED |
""")

BASIC_BAR_RAMP = abc("""
    X: 1
    T: Scale
    M: 4/4
    L: 1/8
    K: C
    CD EF GA Bc |
    ^c=c ^A^G ^F=F ^D^C |
""")

VOICES = abc("""
    X:1
    T:Voices
    M:4/4
    L:1/8
    K:C
    P:A
    V:1
    CDEF GABc |
    V:2
    C2C2 C2C2 |
    P:B
    V:1
    GABc defg |
    V:2
    G,2G,2 G,2G,2 |
""")

VOICES_DEFAULT = abc("""
    X: 1
    T: Voices
    M: 4/4
    L: 1/8
    K: C
    P: A
    V: 1
    CD EF GA Bc |
    V: 2
    C2 C2 C2 C2 |
    P: B
    V: 1
    GA Bc de fg |
    V: 2
    G,2 G,2 G,2 G,2 |
""")

VOICES_IN_PARTS = VOICES_DEFAULT

PARTS_IN_VOICES = abc("""
    X: 1
    T: Voices
    M: 4/4
    L: 1/8
    K: C
    V: 1
    P: A
    CD EF GA Bc |
    P: B
    GA Bc de fg |
    V: 2
    P: A
    C2 C2 C2 C2 |
    P: B
    G,2 G,2 G,2 G,2 |
""")

VOICES_INTERLEAVED = abc("""
    X: 1
    T: Voices
    M: 4/4
    L: 1/8
    K: C
    P: A
    [V: 1] CD EF GA Bc |
    [V: 2] C2 C2 C2 C2 |
    P: B
    [V: 1] GA Bc de fg |
    [V: 2] G,2 G,2 G,2 G,2 |
""")

DEFINITIONS = abc("""
    X:1
    T:Definitions
    M:4/4
    L:1/8
    V:1 clef=treble name="One"
    V:2 clef=bass name="Two"
    K:C
    P:A
    V:1
    CDEF GABc |
    V:2
    C2C2 C2C2 |
""")

DEFINITIONS_INTERLEAVED = abc("""
    X: 1
    T: Definitions
    M: 4/4
    L: 1/8
    V: 1 clef=treble name="One"
    V: 2 clef=bass name="Two"
    K: C
    P: A
    [V: 1] CD EF GA Bc |
    [V: 2] C2 C2 C2 C2 |
""")

DEFINITIONS_PARTS_IN_VOICES = abc("""
    X: 1
    T: Definitions
    M: 4/4
    L: 1/8
    V: 1 clef=treble name="One"
    V: 2 clef=bass name="Two"
    K: C
    V: 1
    P: A
    CD EF GA Bc |
    V: 2
    P: A
    C2 C2 C2 C2 |
""")

SHORT_BARS = abc("""
    X:1
    T:Rebar
    M:4/4
    L:1/8
    K:C
    CDEF | GABc | cBAG | FEDC |
""")

SHORT_BARS_REBARBED = abc("""
    X: 1
    T: Rebar
    M: 4/4
    L: 1/8
    K: C
    CD EF GA Bc |
    cB AG FE DC |
""")

TWO_BARS = abc("""
    X:1
    T:Two bars
    M:4/4
    L:1/8
    K:C
    P:A
    V:1
    CDEF GABc | cBAG FEDC |
    V:2
    C2C2 C2C2 | C8 |
""")

TWO_BARS_INTERLEAVED_BPL2 = abc("""
    X: 1
    T: Two bars
    M: 4/4
    L: 1/8
    K: C
    P: A
    [V: 1] CD EF GA Bc | cB AG FE DC |
    [V: 2] C2 C2 C2 C2 | C8 |
""")

REPEATED_PARTS = abc("""
    X:1
    T:Repeated parts
    M:4/4
    L:1/8
    V:1 clef=treble name="One"
    V:2 clef=bass name="Two"
    K:C
    P:A
    V:1
    %%MIDI program 73
    CDEF GABc |
    V:2
    C,2C,2 C,2C,2 |
    P:B
    V:1
    GABc defg |
    V:2
    G,2G,2 G,2G,2 |
    P:A
    V:1
    cBAG FEDC |
    V:2
    C,8 |
""")


ALIGN_PARTS = abc("""
    X:1
    T:Align
    M:4/4
    L:1/8
    K:C
    P:A
    V:1
    CDEF GABc | c2c2 c2c2 |
    CDEF G2G2 | C8 |
    P:B
    V:1
    c8 | G8 |
""")

ALIGN_PARTS_BARS = abc("""
    X: 1
    T: Align
    M: 4/4
    L: 1/8
    K: C
    P: A
    V: 1
    CD EF GA Bc | c2 c2 c2 c2 |
    CD EF G2 G2 | C8          |
    P: B
    V: 1
    c8 | G8 |
""")

ALIGN_PARTS_BARS_GLOBAL = abc("""
    X: 1
    T: Align
    M: 4/4
    L: 1/8
    K: C
    P: A
    V: 1
    CD EF GA Bc | c2 c2 c2 c2 |
    CD EF G2 G2 | C8          |
    P: B
    V: 1
    c8          | G8          |
""")

ALIGN_VOICES = abc("""
    X:1
    T:Voices
    M:4/4
    L:1/8
    K:C
    V:Sop
    V:B
    P:A
    V:Sop
    CDEF GABc | c8 |
    V:B
    C2C2 C2C2 | G,8 |
""")

ALIGN_VOICES_BARS = abc("""
    X: 1
    T: Voices
    M: 4/4
    L: 1/8
    K: C
    P: A
    [V: Sop] CD EF GA Bc | c8  |
    [V: B]   C2 C2 C2 C2 | G,8 |
""")

ALIGN_GROUPS = abc("""
    X:1
    T:Groups
    M:6/8
    L:1/8
    K:C
    V:1
    CDEFGA | cdefga |
    V:2
    C2DEFG | c3 d3 |
""")

ALIGN_GROUPS_BARS = abc("""
    X: 1
    T: Groups
    M: 6/8
    L: 1/8
    K: C
    [V: 1] CDE FGA | cde fga |
    [V: 2] C2D EFG | c3 d3   |
""")

ALIGN_GROUPS_BEAT_GROUP = abc("""
    X: 1
    T: Groups
    M: 6/8
    L: 1/8
    K: C
    [V: 1] CDE FGA | cde fga |
    [V: 2] C2D EFG | c3  d3  |
""")

ALIGN_REPEATS = abc("""
    X:1
    T:Repeats
    M:4/4
    L:1/8
    K:C
    CDEF GABc :| cBAG F2 E2 |
    C2C2 C2C2 | CCCC CCCC |]
    CDEF GABc |: C2C2 C2C2 |
""")

ALIGN_REPEATS_BARS = abc("""
    X: 1
    T: Repeats
    M: 4/4
    L: 1/8
    K: C
    CD EF GA Bc :| cB AG F2 E2 |
    C2 C2 C2 C2 |  CC CC CC CC |]
    CD EF GA Bc |: C2 C2 C2 C2 |
""")


def invoke_raw(script, *args, stdin):
    return subprocess.run(
        [sys.executable, str(ROOT / script), *[str(arg) for arg in args]],
        input=stdin, text=True, capture_output=True, cwd=ROOT)


def invoke(script, *args, stdin):
    result = invoke_raw(script, *args, stdin=stdin)
    if result.returncode:
        raise AssertionError(
            '%s %s failed with exit code %d\n%s'
            % (script, ' '.join(str(arg) for arg in args),
               result.returncode, result.stderr))
    return result.stdout


FORMAT_CASES = [
    ('default formatting', (), BASIC, BASIC_DEFAULT),
    ('two bars per line', ('--bars-per-line', 2), BASIC,
     BASIC_BARS_PER_LINE_2),
    ('no beam grouping', ('--no-beam',), BASIC, BASIC_NO_BEAM),
    ('beam override', ('--beam', '4/4:2,2'), BASIC, BASIC_BEAM_2_2),
    ('voices in parts', ('--nest', 'voices-in-parts'), VOICES,
     VOICES_IN_PARTS),
    ('parts in voices', ('--nest', 'parts-in-voices'), VOICES,
     PARTS_IN_VOICES),
    ('interleaved', ('--nest', 'interleaved'), VOICES, VOICES_INTERLEAVED),
    ('interleaved with two bars per line',
     ('--nest', 'interleaved', '--bars-per-line', 2), TWO_BARS,
     TWO_BARS_INTERLEAVED_BPL2),
    ('interleaved keeps definitions once', ('--nest', 'interleaved'),
     DEFINITIONS, DEFINITIONS_INTERLEAVED),
    ('parts in voices keeps definitions once',
     ('--nest', 'parts-in-voices'), DEFINITIONS,
     DEFINITIONS_PARTS_IN_VOICES),
]

ALIGN_CASES = [
    ('bars in consecutive lines',
     ('--bars-per-line', 2, '--align', 'bars'), ALIGN_PARTS,
     ALIGN_PARTS_BARS),
    ('bars across the whole tune',
     ('--bars-per-line', 2, '--align', 'bars', '--align-scope', 'global'),
     ALIGN_PARTS, ALIGN_PARTS_BARS_GLOBAL),
    ('interleaved voices pad the voice tag',
     ('--nest', 'interleaved', '--bars-per-line', 2, '--align', 'bars'),
     ALIGN_VOICES, ALIGN_VOICES_BARS),
    ('bars alignment leaves beat groups alone',
     ('--nest', 'interleaved', '--bars-per-line', 2, '--align', 'bars'),
     ALIGN_GROUPS, ALIGN_GROUPS_BARS),
    ('beat groups',
     ('--nest', 'interleaved', '--bars-per-line', 2, '--align',
      'beat-group'), ALIGN_GROUPS, ALIGN_GROUPS_BEAT_GROUP),
    ('closing barlines of different widths',
     ('--bars-per-line', 2, '--align', 'bars'), ALIGN_REPEATS,
     ALIGN_REPEATS_BARS),
    ('align none changes nothing', ('--bars-per-line', 2, '--align', 'none'),
     ALIGN_PARTS, None),
]


class AlignTests(unittest.TestCase):
    def test_align_cases(self):
        for name, args, source, expected in ALIGN_CASES:
            with self.subTest(name=name):
                if expected is None:
                    expected = invoke('abc_format.py', '--bars-per-line', 2,
                                      stdin=source)
                self.assertEqual(
                    invoke('abc_format.py', *args, stdin=source), expected)

    def test_default_scope_is_consecutive(self):
        self.assertEqual(
            invoke('abc_format.py', '--bars-per-line', 2, '--align', 'bars',
                   '--align-scope', 'consecutive', stdin=ALIGN_PARTS),
            invoke('abc_format.py', '--bars-per-line', 2, '--align', 'bars',
                   stdin=ALIGN_PARTS))

    def test_aligned_output_is_stable_and_keeps_the_music(self):
        sources = (ALIGN_PARTS, ALIGN_VOICES, ALIGN_GROUPS, ALIGN_REPEATS,
                   REPEATED_PARTS)
        for source in sources:
            for align in ('bars', 'beat-group'):
                for scope in ('consecutive', 'global'):
                    for nest in ('as-is', 'interleaved'):
                        options = ('--bars-per-line', 2, '--nest', nest)
                        aligned = ('--align', align, '--align-scope', scope)
                        with self.subTest(align=align, scope=scope,
                                          nest=nest):
                            once = invoke('abc_format.py', *options,
                                          *aligned, stdin=source)
                            self.assertEqual(
                                invoke('abc_format.py', *options, *aligned,
                                       stdin=once), once)
                            self.assertEqual(
                                invoke('abc_format.py', *options, stdin=once),
                                invoke('abc_format.py', *options,
                                       stdin=source))
                            self.assertFalse(
                                [line for line in once.splitlines()
                                 if line != line.rstrip()])

    def test_abc_transform_takes_the_same_options(self):
        self.assertEqual(
            invoke('abc_transform.py', '--bars-per-line', 2, '--align',
                   'bars', '--align-scope', 'global', stdin=ALIGN_PARTS),
            ALIGN_PARTS_BARS_GLOBAL)
        self.assertEqual(
            invoke('abc_transform.py', 'transpose', 0, '--align', 'bars',
                   '--bars-per-line', 2, stdin=ALIGN_PARTS),
            ALIGN_PARTS_BARS)

    def test_invalid_values(self):
        cases = [
            ('abc_format.py', ('--align', 'nope'), 'invalid choice'),
            ('abc_format.py', ('--align-scope', 'nope'), 'invalid choice'),
            ('abc_transform.py', ('--align', 'nope'),
             'align mode must be one of'),
            ('abc_transform.py', ('--align-scope', 'nope'),
             'align scope must be one of'),
            ('abc_transform.py', ('--align',), '--align needs a mode'),
            ('abc_transform.py', ('--align-scope',),
             '--align-scope needs a scope'),
        ]
        for script, args, message in cases:
            with self.subTest(script=script, args=args):
                result = invoke_raw(script, *args, stdin=ALIGN_PARTS)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)


TRANSFORM_CASES = [
    ('abc_transform transpose', 'abc_transform.py', ('transpose', 2), BASIC,
     BASIC_TRANSPOSE_2),
    ('abc_transform diatonic transpose', 'abc_transform.py',
     ('transpose', '-d', 1), BASIC, BASIC_TRANSPOSE_DIATONIC),
    ('abc_transform rekey', 'abc_transform.py', ('rekey', 'G'), BASIC,
     BASIC_REKEY_G),
    ('abc_transform rebar', 'abc_transform.py', ('rebar', 4), SHORT_BARS,
     SHORT_BARS_REBARBED),
    ('abc_transform formatting only', 'abc_transform.py',
     ('--nest', 'interleaved'), VOICES, VOICES_INTERLEAVED),
    ('abc_transform pipeline', 'abc_transform.py',
     ('transpose', 2, 'rekey', 'G'), BASIC, BASIC_PIPELINE),
    ('abc_transform custom loader', 'abc_transform.py',
     ('--load', 'custom/bar_ramp.py'), BASIC, BASIC_BAR_RAMP),
    ('abc_transpose', 'abc_transpose.py', (2,), BASIC, BASIC_TRANSPOSE_2),
    ('abc_rekey', 'abc_rekey.py', ('G',), BASIC, BASIC_REKEY_G),
]


class FormatTests(unittest.TestCase):
    def test_format_cases(self):
        for name, args, source, expected in FORMAT_CASES:
            with self.subTest(name=name):
                self.assertEqual(
                    invoke('abc_format.py', *args, stdin=source), expected)

    def test_as_is_matches_default(self):
        self.assertEqual(
            invoke('abc_format.py', '--nest', 'as-is', stdin=VOICES),
            invoke('abc_format.py', stdin=VOICES))

    def test_invalid_nest_mode(self):
        result = invoke_raw('abc_format.py', '--nest', 'nope', stdin=VOICES)
        self.assertEqual(result.returncode, 2)
        self.assertIn('invalid choice', result.stderr)


class TransformTests(unittest.TestCase):
    def test_transform_cases(self):
        for name, script, args, source, expected in TRANSFORM_CASES:
            with self.subTest(name=name):
                self.assertEqual(
                    invoke(script, *args, stdin=source), expected)

    def test_invalid_rebar_beats(self):
        result = invoke_raw('abc_transform.py', 'rebar', '0', stdin=BASIC)
        self.assertEqual(result.returncode, 2)
        self.assertIn('bar length must be positive', result.stderr)


class InlineVoiceTests(unittest.TestCase):
    def test_inline_voice_becomes_a_tune_item(self):
        document = parse(io.StringIO(
            'X:1\nK:C\n[V:1] CDEF |\n[V:2] C2C2 |\n'))
        items = document.tunes[0].items
        voices = [item.voice.name for item in items
                  if isinstance(item, VoiceField)]
        self.assertEqual(voices, ['1', '2'])

    def test_inline_voice_labels_the_following_bars(self):
        document = parse(io.StringIO(
            'X:1\nK:C\n[V:1] CDEF |\n[V:2] C2C2 |\n[V:1] GABc |\n'))
        bars = [item for item in document.tunes[0].items
                if isinstance(item, Bar)]
        self.assertEqual([bar.voice for bar in bars], ['1', '2', '1'])


class RoundTripTests(unittest.TestCase):
    def test_default_format_is_idempotent(self):
        once = invoke('abc_format.py', stdin=REPEATED_PARTS)
        twice = invoke('abc_format.py', stdin=once)
        self.assertEqual(once, twice)

    def test_as_is_matches_default(self):
        self.assertEqual(
            invoke('abc_format.py', '--nest', 'as-is',
                   stdin=REPEATED_PARTS),
            invoke('abc_format.py', stdin=REPEATED_PARTS))

    def test_repeated_part_labels_stay_separate(self):
        output = invoke('abc_format.py', '--nest', 'voices-in-parts',
                        stdin=REPEATED_PARTS)
        self.assertEqual(output.count('P: A'), 2)

    def test_interleaved_round_trips_to_nested_layouts(self):
        for bars_per_line in (1, 2):
            for target in ('voices-in-parts', 'parts-in-voices',
                           'interleaved'):
                with self.subTest(bars_per_line=bars_per_line,
                                  target=target):
                    options = ('--bars-per-line', bars_per_line,
                               '--nest', target)
                    direct = invoke('abc_format.py', *options,
                                    stdin=REPEATED_PARTS)
                    interleaved = invoke(
                        'abc_format.py', '--bars-per-line', bars_per_line,
                        '--nest', 'interleaved', stdin=REPEATED_PARTS)
                    via_inline = invoke('abc_format.py', *options,
                                        stdin=interleaved)
                    self.assertEqual(direct, via_inline)

    def test_interleaved_output_is_stable(self):
        once = invoke('abc_format.py', '--nest', 'interleaved',
                      '--bars-per-line', 2, stdin=REPEATED_PARTS)
        twice = invoke('abc_format.py', '--nest', 'interleaved',
                       '--bars-per-line', 2, stdin=once)
        self.assertEqual(once, twice)
        self.assertIn('[V: 2] C,2 C,2 C,2 C,2 |', once)


if __name__ == '__main__':
    unittest.main()
