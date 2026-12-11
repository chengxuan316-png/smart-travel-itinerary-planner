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


def test_errors_are_not_counted_as_model_failures():
    attempts = [
        eval_agent.Attempt("a", "move", 1, True, [], [], 1.0),
        eval_agent.Attempt("b", "move", 1, False, [{"check": "call", "detail": "429"}], ["error"], 1.0,
                           error="GatewayRateLimited: 429"),
    ]
    report = eval_agent.summarise(attempts, "m", 1)
    assert "Passed 1/1 (100%)" in report
    assert "1 attempts errored" in report
    assert "Warning" in report


def test_rate_limited_calls_are_retried(monkeypatch):
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise gateway.GatewayRateLimited("429: slow down", 429)
        return "ok"

    monkeypatch.setattr(eval_agent.time, "sleep", lambda seconds: None)
    assert eval_agent.retry_rate_limits(flaky)() == "ok"
    assert len(calls) == 3


def test_an_account_out_of_credit_is_not_retried(monkeypatch):
    calls = []

    def broke(*args, **kwargs):
        calls.append(1)
        raise gateway.GatewayRateLimited("429: You have no credits remaining.", 429)

    monkeypatch.setattr(eval_agent.time, "sleep", lambda seconds: None)
    with pytest.raises(gateway.GatewayRateLimited):
        eval_agent.retry_rate_limits(broke)()
    assert len(calls) == 1
    monkeypatch.setattr(gateway, "chat", broke)
    with pytest.raises(SystemExit) as stop:
        eval_agent.preflight("gpt")
    assert "no credit" in str(stop.value)


def test_a_run_where_nothing_works_stops_early(scripted, monkeypatch):
    calls = []

    def down(*args, **kwargs):
        calls.append(1)
        raise gateway.GatewayUnavailable("503: All upstreams for this model are temporarily unavailable", 503)

    monkeypatch.setattr(gateway, "chat", down)
    attempts = eval_agent.evaluate(list(CASES.values()), repeat=1, workers=1)
    assert len(attempts) == len(CASES)
    assert len(calls) == eval_agent.ABORT_AFTER_ERRORS
    assert all(a.error for a in attempts)


def test_a_wrong_model_alias_stops_the_run_at_once(monkeypatch):
    def unknown(*args, **kwargs):
        raise gateway.GatewayBadRequest("404: The model 'gpt-5.6-luna' does not exist", 404)

    monkeypatch.setattr(gateway, "chat", unknown)
    monkeypatch.setattr(eval_agent.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    with pytest.raises(SystemExit) as stop:
        eval_agent.preflight("gpt-5.6-luna")
    assert "gpt-5.6-luna" in str(stop.value)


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


def test_more_food_accepts_either_reasonable_answer(scripted):
    as_interest = scripted("interest-food", tools(call("update_trip", {"interests": ["food"]})), answer("好的。"))
    assert as_interest.passed, as_interest.failures
    as_places = scripted("interest-food", tools(call("add_places", {"poi_ids": ["ameyoko-market"]})),
                         answer("加了阿美横丁。"))
    assert as_places.passed, as_places.failures
    unrelated = scripted("interest-food", tools(call("add_places", {"poi_ids": ["tokyo-national-museum"]})),
                         answer("加了博物馆。"))
    assert unrelated.labels == ["wrong_result"]


def test_changing_only_the_days_is_not_collateral(scripted):
    attempt = scripted("more-days", tools(call("update_trip", {"days": 3})), answer("改成三天了。"))
    assert attempt.passed, attempt.failures


def test_a_reply_naming_a_place_it_was_never_shown_is_flagged(scripted):
    attempt = scripted("multi-swap-place",
                       tools(call("remove_places", {"poi_ids": ["yoyogi-park"]}),
                             call("move_to_day", {"poi_ids": ["ueno-park"], "day": 1}, "c2")),
                       answer("已把代代木公园换成上野公园。中目黑一带的行程已经不在计划里了。"))
    assert attempt.ungrounded == ["outside:nakameguro"]


def test_places_from_the_plan_the_request_or_a_search_are_grounded(scripted):
    attempt = scripted("add-by-kind",
                       tools(call("find_places", {"query": "observatory"})),
                       tools(call("add_places", {"poi_ids": ["shibuya-sky"]}, "c2")),
                       answer("加了涩谷 Sky；也可以换成东京都厅展望台。浅草那天不变。"))
    assert attempt.ungrounded == []


def test_the_report_counts_ungrounded_replies():
    attempts = [eval_agent.Attempt("a", "move", 1, True, [], [], 1.0, reply="去中目黑", ungrounded=["outside:nakameguro"]),
                eval_agent.Attempt("b", "move", 1, True, [], [], 1.0)]
    report = eval_agent.summarise(attempts, "m", 1)
    assert "never shown: 1/2" in report
    assert "outside:nakameguro" in report
