"""The assistant's checking tools, structured errors and context handling.

Same scripted-model harness as test_agent.py; the solver, dataset and venue rules are real.
The clock is fixed so the reviewed rules (checked 2026-12-13) are in force.
"""

import json
from datetime import date, datetime
from unittest.mock import patch

import pytest

from app import trip_tools
from app.agent import assistant, tools as agent_tools
from app.agent.tools import TripSession, run_tool
from app.api.schemas import AgentRequest, Booking, Companion, DayAssignment, ItineraryRequest
from app.preview_tool import conflict_reply
from tests.test_agent import answer, call, model, tools  # noqa: F401  (model is a fixture)


@pytest.fixture(autouse=True)
def today():
    with patch("app.venue_rules.datetime") as clock, \
            patch("app.agent.assistant._today", return_value=date(2026, 12, 13)):
        clock.now.return_value = datetime(2026, 12, 13, 12)
        yield


def session(**fields):
    return TripSession(ItineraryRequest(**{"days": 2, "city": "Tokyo", **fields}))


def ask(message, **fields):
    return assistant.run(AgentRequest(message=message, plan=ItineraryRequest(**{"days": 2, "city": "Tokyo", **fields})))


# ------------------------------------------------------------------ replace_place


def test_replace_place_keeps_the_day_and_hands_over_must_sees():
    s = session(day_assignments=[DayAssignment(poi_id="tokyo-skytree", day_index=2)],
                companions=[Companion(name="Dad", must_visit=["tokyo-skytree"])])
    ok, result = run_tool(s, "replace_place", {"old_poi_id": "tokyo-skytree", "new_poi_id": "tokyo-tower"})
    assert ok and result["day"] == 2
    assert "tokyo-skytree" in s.request.removed and "tokyo-tower" in s.request.added
    assert [(a.poi_id, a.day_index) for a in s.request.day_assignments] == [("tokyo-tower", 2)]
    assert s.request.companions[0].must_visit == ["tokyo-tower"]
    s.plan(None)
    assert "tokyo-tower" in [stop.poi_id for stop in s.itinerary.day_plans[1].stops]


def test_replacing_a_booked_place_keeps_the_day_but_not_the_time():
    s = session(bookings=[Booking(poi_id="tokyo-skytree", day_index=1, minute=600)])
    ok, result = run_tool(s, "replace_place", {"old_poi_id": "tokyo-skytree", "new_poi_id": "tokyo-tower"})
    assert ok and result["day"] == 1 and "not carried over" in result["note"]
    assert not s.request.bookings


def test_replace_place_rejects_an_unknown_id_with_a_code_and_a_next_step():
    ok, result = run_tool(session(), "replace_place", {"old_poi_id": "tokyo-skytree", "new_poi_id": "nowhere"})
    assert not ok and result["code"] == "unknown_place" and "find_places" in result["next"]


# ------------------------------------------------------------------ hours and travel


def test_opening_hours_come_from_the_reviewed_calendar_for_a_trip_day():
    s = session(start_date=date(2026, 12, 27))
    ok, result = run_tool(s, "get_opening_hours", {"poi_id": "tokyo-national-museum", "day": 2})
    assert ok and result["date"] == "2026-12-28" and result["status"] == "closed" and result["verified"]
    assert "calendar:tokyo-national-museum" in s.sources


def test_a_place_without_a_reviewed_calendar_is_unverified_not_open():
    ok, result = run_tool(session(), "get_opening_hours", {"poi_id": "cat-street-cafe", "date": "2026-12-17"})
    assert ok and result["verified"] is False and "unverified" in result["note"]


def test_a_trip_day_without_a_start_date_asks_for_one():
    ok, result = run_tool(session(), "get_opening_hours", {"poi_id": "tokyo-tower", "day": 1})
    assert not ok and result["code"] == "no_start_date" and "start date" in result["next"]


def test_transit_time_uses_the_planned_leg_when_there_is_one():
    s = session()
    s.plan(None)
    day = s.itinerary.day_plans[0]
    leg = day.legs[0]
    ok, result = run_tool(s, "get_transit_time", {"from_poi_id": leg.from_poi_id, "to_poi_id": leg.to_poi_id})
    assert ok and result["minutes"] == leg.minutes and "planned leg" in result["basis"]
    ok, result = run_tool(s, "get_transit_time", {"from_poi_id": "tokyo-tower", "to_poi_id": "senso-ji"})
    assert ok and result["minutes"] > 0 and result["km"] > 5


# ------------------------------------------------------------------ validate_itinerary


def test_validation_catches_a_plan_that_went_stale_against_the_calendar():
    s = session(added=["tokyo-national-museum"], days=1)
    s.plan(None)
    # The start date arrives after the solve: the plan was never checked against it.
    s.request = s.request.model_copy(update={"start_date": date(2026, 12, 28)})
    ok, result = run_tool(s, "validate_itinerary", {})
    assert ok and not result["ok"]
    assert any(i["code"] == "closed_on_date" and i["place"] == "tokyo-national-museum" for i in result["issues"])
    assert "replace_place" in result["next"]


def test_validation_flags_walking_kept_because_it_was_asked_for():
    s = session(days=1, added=["ueno-zoo"], companions=[Companion(name="Mum", walking="low")])
    ok, result = run_tool(s, "validate_itinerary", {})
    codes = {i["code"] for i in result["issues"]}
    assert "walking_kept" in codes and "too_much_walking" not in codes
    assert "no_start_date" in codes


def test_set_companion_records_a_walking_limit():
    s = session()
    ok, result = run_tool(s, "set_companion", {"name": "Mum", "walking": "low"})
    assert ok and s.state()["companions"][0]["walking"] == "low"


# ------------------------------------------------------------------ structured errors


def test_a_booking_outside_hours_comes_back_as_a_code_not_a_sentence(model):
    model(
        tools(call("preview_conditions", {"start_date": "2026-12-17"})),
        answer("Something went wrong."),
    )
    response = ask("如果 12 月 17 日出发会怎样？", bookings=[Booking(poi_id="tokyo-national-museum", day_index=1, minute=8 * 60)])
    step = response.steps[0]
    assert not step.ok and step.code == "booking_outside_hours"
    assert step.detail == {"day": 1, "place": "tokyo-national-museum", "hours": "09:30-17:00"}
    assert response.reply.startswith("第 1 天的预约与营业时间（09:30-17:00）冲突")
    assert conflict_reply(response.steps, "What if") .startswith("The day 1 booking")


def test_unsolved_reply_says_why_from_the_code():
    text = assistant._unsolved_reply("fixed_stop_closed", {"day": 3}, chinese=True)
    assert "第 3 天" in text and "换一天" in text
    assert "Fewer stops" in assistant._unsolved_reply("unsolvable", {}, chinese=False)


# ------------------------------------------------------------------ replies


def test_a_failed_lookup_does_not_erase_the_rest_of_the_answer(model, monkeypatch):
    def lookup(session, args):
        session.searched = True
        return {"evidence": [], "reason": "No reliable evidence. Do not guess."}

    def quote(session, args):
        return {"currency": "JPY", "subtotal": 12000, "items": [], "unpriced": [], "sources": []}

    monkeypatch.setitem(agent_tools.TOOLS, "search_knowledge", (agent_tools.TOOLS["search_knowledge"][0], lookup))
    monkeypatch.setitem(agent_tools.TOOLS, "calculate_budget", (agent_tools.TOOLS["calculate_budget"][0], quote))
    model(
        tools(call("search_knowledge", {"query": "teamLab Borderless price"}),
              call("calculate_budget", {"adults": 2}, "c2")),
        answer("预算小计 12,000 日元；teamLab Borderless 的票价查不到。"),
    )
    response = ask("算一下预算，顺便问 teamLab Borderless 多少钱")
    assert response.reply.startswith("没有查到可靠资料")
    assert "12,000" in response.reply


def test_yuan_only_with_the_travellers_rate():
    s = session(days=1, added=["tokyo-tower"])
    with_rate = trip_tools.calculate_budget(s, trip_tools.BudgetArgs(adults=2, jpy_per_cny=20))
    assert with_rate["subtotal_cny"] == round(with_rate["subtotal"] / 20)
    assert "given by the traveller" in with_rate["exchange_rate"]
    without = trip_tools.calculate_budget(s, trip_tools.BudgetArgs(adults=2))
    assert "subtotal_cny" not in without and "ask for the rate" in without["exchange_rate"]


# ------------------------------------------------------------------ context


def _round(call_id, name, content):
    return [{"role": "assistant", "content": "", "tool_calls": [{"id": call_id, "function": {"name": name}}]},
            {"role": "tool", "tool_call_id": call_id, "content": json.dumps(content)}]


def test_only_the_latest_plan_result_stays_in_the_context():
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    messages += _round("a", "plan", {"days": ["first"]}) + _round("b", "plan", {"days": ["second"]})
    assistant.compact(messages)
    assert "superseded" in messages[3]["content"] and "second" in messages[5]["content"]


def test_old_place_searches_shrink_only_when_the_context_is_large(monkeypatch):
    places = [{"poi_id": f"p{i}", "name": f"Place {i}", "hours": "09:00-17:00", "district": "x" * 50}
              for i in range(10)]
    messages = [{"role": "system", "content": "s"}] + _round("a", "find_places", {"places": places}) \
        + _round("b", "add_places", {"ok": True})
    assistant.compact(messages)
    assert "hours" in messages[2]["content"]
    monkeypatch.setattr(assistant, "_COMPACT_ABOVE", 10)
    assistant.compact(messages)
    shrunk = json.loads(messages[2]["content"])
    assert shrunk["compacted"] and shrunk["places"][0] == {"poi_id": "p0", "name": "Place 0"}


def test_old_history_turns_are_shortened(model):
    from app.api.schemas import AgentTurn as ChatTurn
    scripted = model(answer("ok"))
    long = "很长的一段话。" * 200
    history = [ChatTurn(role="user" if i % 2 == 0 else "assistant", content=long) for i in range(8)]
    assistant.run(AgentRequest(message="hi", history=history, plan=ItineraryRequest(days=2, city="Tokyo")))
    sent = [m["content"] for m in scripted.calls[0]["messages"][1:-1]]
    assert sum(text.endswith("(earlier turn shortened)") for text in sent) == 4
    assert sent[-1] == long


def test_token_reserve_no_longer_counts_a_chinese_character_as_three():
    text = "带父母去东京五日游，少走路" * 50
    estimate = assistant._reserve(text)
    assert len(text) < estimate < len(text.encode("utf8"))


def test_reviewed_venues_outside_the_place_list_can_be_checked_by_name():
    ok, result = run_tool(session(), "get_opening_hours", {"poi_id": "江户东京博物馆", "date": "2027-01-11"})
    assert ok and result["poi_id"] == "edo-tokyo-museum" and result["status"] == "regular"
    ok, result = run_tool(session(), "get_opening_hours", {"poi_id": "Edo-Tokyo Museum", "date": "2027-01-12"})
    assert ok and result["status"] == "closed"


def test_metrics_count_requests_by_route_template_and_turns_by_outcome(model):
    from fastapi.testclient import TestClient
    from app.main import app
    model(answer("好的。"))
    client = TestClient(app)
    client.post("/api/agent", json={"message": "你好", "plan": {"days": 1, "city": "Tokyo"}})
    text = client.get("/metrics").text
    assert 'travel_http_requests_total{method="POST",route="/api/agent",status="200"}' in text
    assert 'travel_assistant_turns_total{changed="false",stop_reason="answered"}' in text
    assert 'travel_solver_seconds_count{outcome="ok"}' in text
    assert "/metrics" not in [line.split('route="')[1].split('"')[0] for line in text.splitlines()
                              if line.startswith("travel_http_requests_total{")]



# ------------------------------------------------------------------ dates, searches, build


def test_a_guessed_past_year_is_sent_back_before_anything_runs(model):
    scripted = model(
        tools(call("preview_conditions", {"start_date": "2025-12-27"})),
        tools(call("preview_conditions", {"start_date": "2026-12-27"}, "c2")),
        answer("这是预览。"),
    )
    response = ask("12月27日出发会怎样？")
    assert [s.code for s in response.steps] == ["date_in_past", None]
    assert "Today in Tokyo is 2026-12-13" in scripted.calls[0]["messages"][0]["content"]
    assert response.plan.start_date == date(2026, 12, 27)


def test_repeated_and_excess_searches_are_capped_per_turn(monkeypatch):
    from app import knowledge
    calls = []
    monkeypatch.setattr(knowledge, "_search", lambda session, args: calls.append(args.query) or {"evidence": []})
    s = session()
    assert run_tool(s, "search_knowledge", {"query": "东京塔 营业时间"})[0]
    ok, again = run_tool(s, "search_knowledge", {"query": "东京塔  营业时间"})
    assert ok and "Same search" in again["note"] and len(calls) == 1
    for i in range(knowledge.SEARCHES_PER_TURN - 1):
        assert run_tool(s, "search_knowledge", {"query": f"q{i}"})[0]
    ok, result = run_tool(s, "search_knowledge", {"query": "one more"})
    assert not ok and result["code"] == "search_limit" and "validate_itinerary" in result["next"]


def test_health_reports_the_catalog_and_tools_this_process_runs():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.venue_rules import CATALOG_SHA256
    build = TestClient(app).get("/api/health").json()["build"]
    assert build["catalog"] == CATALOG_SHA256 and "validate_itinerary" in build["tools"]


def test_turn_latency_carries_the_trace_id_for_prometheus_exemplars(model):
    from fastapi.testclient import TestClient
    from app.main import app
    model(answer("好的。"))
    client = TestClient(app)
    trace = client.post("/api/agent", json={"message": "你好", "plan": {"days": 1, "city": "Tokyo"}}).json()["trace_id"]
    text = client.get("/metrics", headers={"Accept": "application/openmetrics-text; version=1.0.0"}).text
    assert f'trace_id="{trace}"' in text
    assert 'travel_assistant_tokens_total{direction="prompt",model=' in client.get("/metrics").text


# ------------------------------------------------------------------ walking in tool results


def test_tool_results_say_when_a_place_takes_more_walking_than_the_group_manages():
    s = session(start_date=date(2026, 12, 27), companions=[Companion(name="妈妈", walking="low")])
    ok, found = run_tool(s, "find_places", {"query": "zoo"})
    zoo = next(p for p in found["places"] if p["poi_id"] == "ueno-zoo")
    assert found["group_walking_limit"] == "low" and zoo["walking"] == "high" and zoo["too_much_walking"]
    ok, added = run_tool(s, "add_places", {"poi_ids": ["ueno-zoo"]})
    assert ok and "ueno-zoo" in s.request.added and "Kept because asked for" in added["walking_warning"]
    ok, hours = run_tool(s, "get_opening_hours", {"poi_id": "ueno-zoo", "day": 1})
    assert "walking_warning" in hours


def test_opening_hours_give_the_last_entry_as_a_time_and_cite_the_calendar_answer():
    s = session()
    ok, result = run_tool(s, "get_opening_hours", {"poi_id": "江户东京博物馆", "date": "2027-01-11"})
    assert ok and result["hours"] == "09:30-17:30" and result["last_entry"] == "17:00"
    assert s.sources["calendar:edo-tokyo-museum"]["fact"] .split(";")[0].endswith("2027-01-11: regular 09:30-17:30, last entry 17:00")



def test_a_closure_moved_by_a_holiday_is_named_with_its_date():
    s = session()
    ok, result = run_tool(s, "get_opening_hours", {"poi_id": "edo-tokyo-museum", "date": "2027-01-11"})
    assert ok and result["status"] == "regular" and result["closed_instead"] == "2027-01-12"
    assert s.sources["calendar:edo-tokyo-museum"]["fact"].endswith("closed on 2027-01-12 instead")
    ok, ordinary = run_tool(s, "get_opening_hours", {"poi_id": "edo-tokyo-museum", "date": "2027-01-18"})
    assert ok and ordinary["status"] == "closed" and "closed_instead" not in ordinary



def test_a_calendar_answer_does_not_replace_the_passage_already_cited(monkeypatch):
    from app import knowledge
    row = {"id": "edo-tokyo-museum", "title": "江户东京博物馆", "source": "https://x", "checked": "2026-12-13",
           "fact": "周六 9:30–19:30", "place": "edo-tokyo-museum"}
    monkeypatch.setattr(knowledge, "lookup", lambda city, args: [row])
    s = session()
    run_tool(s, "search_knowledge", {"query": "江户东京博物馆 周六"})
    run_tool(s, "get_opening_hours", {"poi_id": "edo-tokyo-museum", "date": "2026-12-19"})
    assert s.sources["edo-tokyo-museum"]["fact"] == "周六 9:30–19:30"
    assert list(s.sources)[0] == "edo-tokyo-museum" and "calendar:edo-tokyo-museum" in s.sources
