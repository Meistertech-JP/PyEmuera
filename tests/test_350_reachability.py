"""The prefilter belongs to reference discovery, never to ERB validation."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pyemuera.errors import EraError
from pyemuera.load_reachability import _expression_references, _function_references


class ReferenceScan(unittest.TestCase):
    def setUp(self):
        self.program = SimpleNamespace(functions={"FOO": [], "BAR": []}, debug=False,
                                       expand=lambda text: text.replace("MACRO", "Foo()"))

    def test_filter_only_in_tolerant_scan(self):
        with patch("pyemuera.load_reachability.tokenize") as tokenize:
            for text in ("A:2 + C", "FOO（1）", "", "BAR = 42"):
                self.assertEqual(_expression_references(self.program, text), [])
            tokenize.assert_not_called()
        with self.assertRaises(EraError):
            _expression_references(self.program, "BAR = 42", tolerate_error=False)

    def test_quoted_text_case_order_repeated_and_live_lookup(self):
        expr = '"BAR()" + Foo (Bar()) + FOO()'
        self.assertEqual(_expression_references(self.program, expr), ["FOO", "BAR", "FOO"])
        del self.program.functions["FOO"]
        self.assertEqual(_expression_references(self.program, expr), ["BAR"])
        self.assertEqual(_expression_references(self.program, "BAR() + $"), [])

    def test_expand_before_filter_and_stop_at_invalid_form_fragment(self):
        function = SimpleNamespace(uid=1, lines=[SimpleNamespace(text="PRINTV MACRO")])
        self.assertEqual(_function_references(self.program, function, set()), (["FOO"], False))
        function.lines = [SimpleNamespace(text="PRINTFORM A")]
        with patch("pyemuera.formatting.form_expression_sources",
                   return_value=[("BAR()", 0), ("=", 1), ("Foo()", 2)]):
            self.assertEqual(_function_references(self.program, function, set()), (["BAR"], False))
