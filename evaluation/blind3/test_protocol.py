"""Synthetic rehearsal. All cases, outputs, HTTP calls and clocks are isolated."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import prepare
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / name / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


a = load("ablation")
r = load("retrieval")


class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.rows = [dict(id=str(i), message="test", expect=["answer", "partial", "refuse"][i % 3])
                     for i in range(48)]

    def simulate(self, args=(), failure=None):
        def call(row, config):
            if failure:
                return failure
            if row["id"] == "0" and config == "A":
                return dict(failures=["TimeoutError"], seconds=185), None
            return dict(reply="无法确认。请查询官网。", failures=[], seconds=1, tokens=1,
                        evidence_stages=config), None

        with contextlib.ExitStack() as stack:
            for obj, attr, value in [
                (sys, "argv", ["run", "--set", "blind3", *args]),
                (a, "HERE", self.path), (a, "cases", lambda _: self.rows),
                (a.agent_v2, "running_build", lambda: None),
                (a, "server_allows_overrides", lambda: None),
                (a.agent_v2, "run_once", call), (a.time, "sleep", lambda _: None)]:
                stack.enter_context(patch.object(obj, attr, value))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            a.main()

    def test_labels(self):
        agents = [dict(id=str(i), persona=i//6+1, message=str(i), context="", intent="test", expect="answer")
                  for i in range(48)]
        facts = [dict(id=str(i), persona=i//6+1, query=str(i), kind="fact", relevant=["doc"])
                 for i in range(48)]
        raw = {"agent": [dict(q) for q in agents],
               "facts": [dict(question=q["query"], persona=q["persona"]) for q in facts]}
        prepare.validate_labels(raw, agents, facts, {"doc"})
        with self.assertRaises(SystemExit):
            prepare.validate_labels(raw, agents, facts, set())
        agents[1]["message"] = "modified"
        with self.assertRaises(SystemExit):
            prepare.validate_labels(raw, agents, facts, {"doc"})

    def test_protocol_schedule(self):
        self.simulate()
        results = [json.loads(s) for s in (self.path/"results-blind3.jsonl").read_text().splitlines()]
        expected = [(n, str(i), config) for n in (1, 2, 3) for i in range(48)
                    for config in ("AD" if i % 2 == 0 else "DA")]
        self.assertEqual([(t["run"], t["case"], t["config"]) for t in results], expected)
        self.assertEqual(sum("TimeoutError" in t["failures"] for t in results), 3)
        self.assertIn("主要终点", (self.path/"report-blind3.md").read_text())
        with self.assertRaises(SystemExit):
            self.simulate()

    def test_invalid_round(self):
        for status, detail in [(401, ""), (403, ""), (402, ""), (429, "Out of credit"),
                               (502, "The LLM gateway rejected this app's key.")]:
            with self.assertRaises(SystemExit):
                self.simulate(failure=(dict(failures=["http"], seconds=1, error=detail), status))
            self.assertFalse(list(self.path.iterdir()))
        self.assertFalse(a.agent_v2.invalid_gateway_run(502, dict(error="upstream EOF")))
        self.assertFalse(a.agent_v2.invalid_gateway_run(429, dict(error="busy")))

    def test_bad_arguments(self):
        for args in [("--repeat", "2"), ("--configs", "D"), ("--configs", "A", "B"), ("--tag", "retry")]:
            with self.assertRaises(SystemExit):
                self.simulate(args=args)
        self.assertFalse(list(self.path.iterdir()))

    def test_gate_boundaries(self):
        for intervals, n, last in [
            ([(0, 0, .1, 48)], 1, "未达到"),
            ([(.1, .01, .2, 48), (-.1, -.2, 0, 12)], 2, "未证实"),
            ([(.1, .01, .2, 48), (-.1, -.2, -.01, 12), (0, -.1, .05, 18)], 3, "未能证明"),
            ([(.1, .01, .2, 48), (-.1, -.2, -.01, 12), (0, -.1, .049, 18)], 3, "通过")]:
            with patch.object(a, "bootstrap", side_effect=intervals) as boot:
                self.assertIn(last, a.registered_endpoints([], [])[-1])
                self.assertEqual(boot.call_count, n)

    def test_retrieval(self):
        self.assertEqual(list(r.configs_for("blind3")), ["full", "full+coverage"])
        self.assertEqual(len(r.configs_for("blind2")), 7)
        rows = [dict(id=i, relevant=[]) for i in range(6)]
        by = {(i, name): dict(ids=[] if name == "D" else ["x"]) for i in range(6) for name in "AD"}
        self.assertEqual(r.mcnemar(rows, by, "A", "D"), (0, 6, .03125))


if __name__ == "__main__":
    unittest.main()
