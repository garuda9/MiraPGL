"""Text formatting must stay inside the sandbox: no host objects, no unbounded padding."""

import itertools
import os
import sys
import unittest
from unittest import mock

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mirapgl import Interpreter, MiraPGLError, MiraPGLVM


def run(engine, source):
    out = []
    engine(output_fn=out.append).run_source(source)
    return "\n".join(out)


ENGINES = (Interpreter, MiraPGLVM)


class SandboxEscapeTests(unittest.TestCase):
    def both(self, source):
        results = [run(engine, source) for engine in ENGINES]
        self.assertEqual(results[0], results[1])
        return results[0]

    def refused(self, source, text):
        for engine in ENGINES:
            with self.subTest(engine=engine.__name__, source=source):
                with self.assertRaises(MiraPGLError) as caught:
                    run(engine, source)
                self.assertIn(text, str(caught.exception))

    def test_fmt_cannot_reach_host_objects(self):
        routes = (
            "{0.__class__}",
            "{0.__class__.__init__.__globals__}",
            "{0.__class__.__init__.__globals__[os].environ[MIRA_PROBE]}",
            "{0.__class__.__init__.__globals__[json].codecs.sys.modules[os].environ[MIRA_PROBE]}",
            "{0.__init__}",
            "{0.to_dict}",
            "{0.node}",
            "{0.closure}",
            "{0.chunk}",
            "{0.mod_scope}",
        )
        values = ("1 m", "2 m +- 1 m", "f", "1", '"a"', "[1]", '{"a": 1}', "ok(1)", "P()", "P", "none", "len")
        with mock.patch.dict(os.environ, {"MIRA_PROBE": "host-value"}):
            for route, value in itertools.product(routes, values):
                source = (
                    "struct P:\n    x = 1\nfn f(x):\n    return x\n"
                    f'print(fmt("{route}", {value}))\n'
                )
                self.refused(source, "is not available on")
            self.refused('print(fmt("{0[0].__class__}", [1 m]))\n', "is not available on")

    def test_fmt_ordinary_use_is_unchanged(self):
        source = (
            'print(fmt("{}-{} {{x}}", 1, "a"))\n'
            'print(fmt("{1}{0}", 1, 2), fmt("{:.2f}|{:>6}|{:,}", 1.234, "a", 12345))\n'
            'print(fmt("{0[a]} {0[b][1]}", {"a": 3, "b": [4, 5]}), fmt("{!r}", "q"))\n'
            'print(fmt("{0.value} {0.min}", 5 +- 1), fmt("{:{}}|", "a", 4))\n'
        )
        self.assertEqual(self.both(source), "1-a {x}\n21 1.23|     a|12,345\n3 5 'q'\n5 4 a   |")

    def test_padding_is_bounded(self):
        self.refused('print(len(fmt("{:>999999999}", 1)))\n', "padding exceeds")
        self.refused('print(len(fmt("{:.999999999f}", 1.5)))\n', "padding exceeds")
        self.refused('print(len(fmt("{:{}}", "a", 999999999)))\n', "padding exceeds")
        self.refused('print(len("%999999999d" % 1))\n', "padding exceeds")
        self.refused('print(len("%.999999999f" % 1.5))\n', "padding exceeds")
        self.refused('print(len(pad_left("a", 999999999)))\n', "width exceeds")
        self.refused('print(len(pad_right("a", 999999999, "x")))\n', "width exceeds")
        self.assertEqual(self.both('print(len(pad_left("a", 2000000)), "%5d|" % 42)\n'), "2000000    42|")

    def test_fmt_plain_data_fields_still_work(self):
        source = (
            "struct P:\n    x = 1\n"
            'print(fmt("{0.replicas} {0.label} {0.healed_count} {0.unrecoverable_count}", tmr(4, "t")))\n'
            'print(fmt("{0.dim} {0.si_value} {0.number} {0.display_unit}", 5 m))\n'
            'print(fmt("{0.name} {0.field_names} {0.field_specs[0][0]}", P), fmt("{0.real} {0.denominator}", 7))\n'
        )
        self.assertEqual(self.both(source), "[4, 4, 4] t 0 0\n(1, 0, 0, 0, 0) 5.0 5.0 m\nP ['x'] x 7 1")

    def test_percent_literal_digits_are_not_padding(self):
        self.assertEqual(self.both('print("%d%%99999999" % 5, "%%99999999 %s" % "x")\n'), "5%99999999 %99999999 x")
        self.refused('print("%%%999999999d" % 1)\n', "padding exceeds")

    def test_fstring_padding_is_bounded(self):
        for spec in (">999999999", ".999999999f"):
            self.refused(f'let x = 1.5\nprint(len(f"{{x:{spec}}}"))\n', "f-string padding exceeds")
        self.refused('let x = 1.5 m\nprint(len(f"{x:.999999999f}"))\n', "f-string padding exceeds")
        self.refused('let x = 1\nprint(len(f"{x:>9000000}{x:>9000000}"))\n', "f-string padding exceeds")
        self.assertEqual(
            self.both('let x = 1.5\nlet m = 2 m\nprint(f"{x:>6.2f}|{m:.1f}", len(f"{x:>2000000}"))\n'),
            "  1.50|2.0 m 2000000",
        )

    def test_percent_formats_zero(self):
        self.assertEqual(self.both('print("%d items" % 0, "%s" % 0.0, 7 % 4)\n'), "0 items 0.0 3")
        self.refused("print(7 % 0)\n", "Modulo by zero")


if __name__ == "__main__":
    unittest.main()
