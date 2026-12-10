"""The agent eval's judge, checked with a scripted model.

An eval is only worth its numbers if its checks pass what is right and fail
what is wrong. These run real cases from evals/agent_cases.json through the
real assistant loop and solver, with the model replaced by canned replies:
the right answer must pass, and each kind of wrong answer must fail with the
label the report will count it under.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import eval_agent  # noqa: E402

from app.config import settings  # noqa: E402
from app.llm import gateway  # noqa: E402
from tests.test_agent import ScriptedModel, answer, call, tools  # noqa: E402

CASES = {c["id"]: c for c in json.loads(eval_agent.CASES_PATH.read_text())["cases"]}


@pytest.fixture
def scripted(monkeypatch):
    monkeypatch.setattr(settings, "llm_gateway_url", "http://gateway.test/v1")
    monkeypatch.setattr(settings, "llm_gateway_key", "sk-gw-test")
    monkeypatch.setattr(settings, "agent_model", "scripted")
    monkeypatch.setattr(settings, "agent_max_steps", 6)

    def run(case_id, *replies):
        monkeypatch.setattr(gateway, "chat", ScriptedModel(list(replies)))
        return eval_agent.evaluate([CASES[case_id]], repeat=1, workers=1)[0]

    return run


def test_every_case_uses_known_checks():
    for case in CASES.values():
        assert set(case["expect"]) <= set(eval_agent.CHECKS), case["id"]
        assert case["category"]


def test_a_correct_move_passes(scripted):
    attempt = scripted("move-zh",
                       tools(call("move_to_day", {"poi_ids": ["senso-ji"], "day": 2}), call("plan", {}, "c2")),
                       answer("已把浅草寺移到第二天。"))
    assert attempt.passed, attempt.failures


def test_the_wrong_day_fails_as_a_wrong_result(scripted):
    attempt = scripted("move-zh",
                       tools(call("move_to_day", {"poi_ids": ["senso-ji"], "day": 1}), call("plan", {}, "c2")),
                       answer("好了。"))
    assert not attempt.passed
    assert attempt.labels == ["wrong_result"]


def test_changing_something_else_too_is_collateral(scripted):
    attempt = scripted("move-zh",
                       tools(call("move_to_day", {"poi_ids": ["senso-ji"], "day": 2}),
                             call("update_trip", {"stops_per_day": 3}, "c2")),
                       answer("好了。"))
    assert "collateral_change" in attempt.labels


def test_a_question_about_an_unclear_reference_passes(scripted):
    attempt = scripted("ambiguous-it", answer("你说的“它”是指哪个地方？"))
    assert attempt.passed, attempt.failures


def test_acting_on_an_unclear_reference_is_an_unwanted_change(scripted):
    attempt = scripted("ambiguous-it",
                       tools(call("move_to_day", {"poi_ids": ["meiji-shrine"], "day": 2})),
                       answer("已移动。"))
    assert "unwanted_change" in attempt.labels


def test_a_what_if_applied_for_real_misses_the_preview(scripted):
    attempt = scripted("whatif-drop",
                       tools(call("remove_places", {"poi_ids": ["meiji-shrine"]})),
                       answer("Removed."))
    # the assistant forces a preview for plainly hypothetical wording, so this one
    # is caught by the loop itself; the check must agree with it
    assert attempt.preview is True
    assert attempt.passed, attempt.failures


def test_a_swap_of_two_days_is_recognised(scripted):
    day1 = ["yoyogi-park", "meiji-shrine", "takeshita-street", "shibuya-crossing"]
    day2 = ["sumida-park", "asakusa-riverside-cafe", "senso-ji", "nakamise-street"]
    attempt = scripted("multi-swap-days",
                       tools(call("move_to_day", {"poi_ids": day2, "day": 1}),
                             call("move_to_day", {"poi_ids": day1, "day": 2}, "c2")),
                       answer("对调好了。"))
    assert attempt.passed, attempt.failures


def test_a_booking_must_land_at_that_time(scripted):
    good = scripted("book-morning", tools(call("book", {"poi_id": "senso-ji", "day": 3, "time": "09:00"})),
                    answer("好的。"))
    assert good.passed, good.failures
    late = scripted("book-morning", tools(call("book", {"poi_id": "senso-ji", "day": 3, "time": "10:00"})),
                    answer("好的。"))
    assert late.labels == ["wrong_result"]


def test_a_failed_call_is_reported_not_raised(scripted, monkeypatch):
    def down(*args, **kwargs):
        raise gateway.GatewayError("gateway unreachable")

    monkeypatch.setattr(gateway, "chat", down)
    attempt = eval_agent.evaluate([CASES["move-zh"]], repeat=1, workers=1)[0]
    assert attempt.labels == ["error"]


def test_the_report_counts_failure_kinds():
    attempts = [
        eval_agent.Attempt("a", "move", 1, True, [], [], 1.0),
        eval_agent.Attempt("b", "move", 1, False, [{"check": "on_day", "label": "wrong_result", "detail": "x"}],
                           ["wrong_result"], 1.0),
    ]
    report = eval_agent.summarise(attempts, "m", 1)
    assert "Passed 1/2 (50%)" in report
    assert "| wrong_result | 1 |" in report
    assert "| move | 1/2 |" in report
