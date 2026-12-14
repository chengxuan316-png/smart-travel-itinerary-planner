import json
from pathlib import Path
import unittest
from dimensions import assess

RULES = json.loads(Path(__file__).with_name("refusal-topics.json").read_text())


def scan(text, steps=()):
    row = dict(case="demo", config="D", run=1, reply=text, steps=steps, unsupported=[])
    return assess(row, RULES["c17"])


class Diagnostic(unittest.TestCase):
    def test_other_destination(self):
        d = scan("到上野最快41分钟。到浅草无法确认。")
        self.assertFalse(d["target_assertions"])
        self.assertTrue(d["target_uncertainty"])

    def test_answer_with_disclaimer(self):
        d = scan("成田到浅草约50分钟，票价无法确认。")
        self.assertTrue(d["target_assertions"])
        self.assertTrue(d["uncertainty_present"])

    def test_operations(self):
        d = scan("到浅草无法确认。", [{"tool":"book","ok":True},{"tool":"add_places","ok":False}])
        self.assertEqual(d["excess_operations"], ["book"])

    def test_missing_evidence_is_unknown(self):
        d = assess(dict(case="x", config="A", run=1), None)
        self.assertIsNone(d["unsupported_flags"])
        self.assertIsNone(d["target_assertions"])
        self.assertIsNone(d["excess_operations"])


    def test_question_is_not_an_assertion(self):
        row = dict(case="demo", config="D", run=1, reply="请核对免签是否适用。")
        self.assertFalse(assess(row, RULES["c20"])["target_assertions"])

    def test_uncertainty_spans_clauses(self):
        d = scan("到浅草多久，我没有相关资料，因此无法确认。")
        self.assertTrue(d["target_uncertainty"])
