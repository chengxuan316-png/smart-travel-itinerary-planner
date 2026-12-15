"""The trip assistant's loop and tools, with a scripted model.

The model is replaced by a queue of canned gateway replies, so each test
states exactly which tools the "model" calls and checks what the planner
did with them. The solver, the dataset and the tools are all real.
"""

import json
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from app.agent import assistant
from app.api.schemas import AgentRequest, ItineraryRequest
from app.config import settings
from app.llm import gateway
from app.main import app


def call(name: str, args: Dict[str, Any], call_id: str = "call_1") -> Dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def tools(*calls) -> gateway.ChatResult:
    return gateway.ChatResult(
        message={"role": "assistant", "content": None, "tool_calls": list(calls)},
        finish_reason="tool_calls",
        usage={"prompt_tokens": 1000, "completion_tokens": 20},
        request_id="req-tools",
    )


def answer(text: str) -> gateway.ChatResult:
    return gateway.ChatResult(
        message={"role": "assistant", "content": text},
        finish_reason="stop",
        usage={"prompt_tokens": 1200, "completion_tokens": 30},
        request_id="req-answer",
    )


class ScriptedModel:
    """Stands in for gateway.chat: replays replies and records every call."""

    def __init__(self, replies: List[gateway.ChatResult]):
        self.replies = list(replies)
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, messages, model, **kwargs):
        self.calls.append({"messages": json.loads(json.dumps(messages)), "model": model, **kwargs})
        if not self.replies:
            raise AssertionError("the loop asked the model more times than the script allows")
        return self.replies.pop(0)

    def tool_results(self, call_index: int) -> List[Dict[str, Any]]:
        """The tool messages the model was shown in a given call."""
        return [json.loads(m["content"]) for m in self.calls[call_index]["messages"] if m["role"] == "tool"]


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(settings, "llm_gateway_url", "http://gateway.test/v1")
    monkeypatch.setattr(settings, "llm_gateway_key", "sk-gw-test")
    monkeypatch.setattr(settings, "agent_model", "deepseek-flash")
    monkeypatch.setattr(settings, "agent_max_steps", 6)

    def install(*replies):
        scripted = ScriptedModel(list(replies))
        monkeypatch.setattr(gateway, "chat", scripted)
        return scripted

    return install


def ask(message: str, **plan) -> Any:
    fields = {"days": 2, "city": "Tokyo"}
    fields.update(plan)
    return assistant.run(AgentRequest(message=message, plan=ItineraryRequest(**fields)))


def stops(response, day: int) -> List[str]:
    return [s.poi_id for s in response.itinerary.day_plans[day - 1].stops]


def test_adding_a_place_goes_through_tools_and_the_solver_places_it(model):
    scripted = model(
        tools(call("find_places", {"query": "Skytree"})),
        tools(call("add_places", {"poi_ids": ["tokyo-skytree"]}, "c2"), call("plan", {}, "c3")),
        answer("Added Tokyo Skytree to day 2."),
    )

    response = ask("Can we fit in Skytree?")

    assert "tokyo-skytree" in response.plan.added
    assert any("tokyo-skytree" in stops(response, d) for d in (1, 2))  # the solver chose where
    assert response.reply == "Added Tokyo Skytree to day 2."
    assert [s.tool for s in response.steps] == ["find_places", "add_places", "plan"]
    assert all(s.ok for s in response.steps)
    assert response.changed
    # The model saw real search results, and every call went out with the tools.
    found = scripted.tool_results(1)[0]["places"]
    assert found[0]["poi_id"] == "tokyo-skytree"
    assert all(c["tools"] and c["model"] == "deepseek-flash" for c in scripted.calls)
    assert response.gateway_request_ids == ["req-tools", "req-tools", "req-answer"]
    assert response.prompt_tokens == 3200


def test_the_model_starts_from_the_current_plan(model):
    scripted = model(answer("Day 1 is around Harajuku."))

    ask("What's on day 1?")

    system = scripted.calls[0]["messages"][0]["content"]
    assert "meiji-shrine" in system  # the solved days are in front of the model
    assert '"days": 2' in system


def test_a_made_up_id_is_reported_back_and_the_model_can_correct_it(model):
    scripted = model(
        tools(call("add_places", {"poi_ids": ["skytree"]})),
        tools(call("add_places", {"poi_ids": ["tokyo-skytree"]}, "c2")),
        answer("Done."),
    )

    response = ask("Add Skytree")

    assert [s.ok for s in response.steps] == [False, True]
    assert "Unknown poi_id 'skytree'" in scripted.tool_results(1)[0]["error"]
    assert response.plan.added == ["tokyo-skytree"]


def test_a_booking_holds_the_place_at_that_time(model):
    model(
        tools(call("book", {"poi_id": "tokyo-skytree", "day": 2, "time": "15:00"}), call("plan", {}, "c2")),
        answer("Skytree is booked for 15:00 on day 2."),
    )

    response = ask("We have Skytree tickets for 3pm on the second day")

    held = [s for s in response.itinerary.day_plans[1].stops if s.poi_id == "tokyo-skytree"]
    assert held and held[0].booked and held[0].arrival_time == "15:00"


def test_an_edit_without_a_final_plan_call_is_still_solved(model):
    # The model removes a stop and answers without calling `plan`; the plan
    # sent back must still match the request sent back.
    model(
        tools(call("remove_places", {"poi_ids": ["meiji-shrine"]})),
        answer("Removed Meiji Shrine."),
    )

    response = ask("Skip Meiji Shrine")

    assert "meiji-shrine" in response.plan.removed
    assert all("meiji-shrine" not in stops(response, d) for d in (1, 2))


def test_trip_wide_changes_reach_the_solver(model):
    model(
        tools(call("update_trip", {"stops_per_day": 3, "day_start": "11:00", "interests": ["cafe"]})),
        answer("Slower days from 11:00."),
    )

    response = ask("Make it chill, we're not morning people, and we love cafes")

    overrides = response.plan.overrides
    assert overrides.daily_intensity_cap == 3
    assert overrides.day_start_minute == 660
    assert overrides.tag_weights == {"cafe": 2.0}
    for day in response.itinerary.day_plans:
        assert len([s for s in day.stops if not s.meal]) <= 3
        assert day.stops[0].arrival_time >= "11:00"


@pytest.mark.parametrize(
    "bad_call, error",
    [
        (call("update_trip", {"interests": ["coffee-shops"]}), "Unknown interests"),
        (call("set_day_hours", {"day": 1, "start": "18:00", "end": "09:00"}), "end must be after start"),
        (call("book", {"poi_id": "senso-ji", "day": 5, "time": "10:00"}), "no day 5"),
        (call("book", {"poi_id": "senso-ji", "day": 1, "time": "3pm"}), "time like 09:30"),
        (call("fly_to_moon", {}), "No tool named"),
        ({"id": "x", "type": "function", "function": {"name": "plan", "arguments": "{not json"}}, "not valid JSON"),
    ],
)
def test_bad_calls_come_back_as_errors_not_crashes(model, bad_call, error):
    scripted = model(tools(bad_call), answer("Sorry, let me fix that."))

    response = ask("whatever")

    assert response.steps[0].ok is False
    assert error in scripted.tool_results(1)[0]["error"]
    assert not response.changed


def test_the_step_limit_stops_a_looping_model(model, monkeypatch):
    monkeypatch.setattr(settings, "agent_max_steps", 3)
    scripted = model(
        tools(call("find_places", {"query": "ramen"})),
        tools(call("find_places", {"query": "ramen"})),
        tools(call("find_places", {"query": "ramen"})),
        answer("I couldn't settle on a ramen place yet."),
    )

    response = ask("Find the best ramen")

    assert response.stop_reason == "step_limit"
    assert len(scripted.calls) == 4
    assert scripted.calls[-1]["tool_choice"] == "none"  # the last call cannot start another change
    assert response.reply.startswith("I couldn't")


def test_history_is_sent_and_trimmed(model):
    scripted = model(answer("ok"))
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(12)]

    assistant.run(AgentRequest(message="now", plan=ItineraryRequest(days=2, city="Tokyo"), history=history))

    sent = [m["content"] for m in scripted.calls[0]["messages"][1:]]
    assert sent == [f"turn {i}" for i in range(4, 12)] + ["now"]


# ---------------------------------------------------------------- the HTTP route


def test_route_needs_the_gateway():
    client = TestClient(app)

    response = client.post("/api/agent", json={"message": "hi", "plan": {"days": 2, "city": "Tokyo"}})

    assert response.status_code == 422
    assert "LLM_GATEWAY_URL" in response.json()["detail"]


def test_a_rate_limit_tells_the_page_how_long_to_wait(model, monkeypatch):
    def limited(*args, **kwargs):
        raise gateway.GatewayRateLimited("429: Rate limit reached for requests", 429, "rate_limit_exceeded", 12)

    monkeypatch.setattr(gateway, "chat", limited)
    client = TestClient(app)

    response = client.post("/api/agent", json={"message": "hi", "plan": {"days": 2, "city": "Tokyo"}})

    assert response.status_code == 429
    assert response.json()["detail"]["retry_after"] == 12
    assert "12 s" in response.json()["detail"]["message"]
    assert response.headers["retry-after"] == "12"


def test_out_of_credit_says_waiting_will_not_help(model, monkeypatch):
    def broke(*args, **kwargs):
        raise gateway.GatewayRateLimited("429: You exceeded your current quota", 429, "insufficient_quota", None)

    monkeypatch.setattr(gateway, "chat", broke)
    response = TestClient(app).post("/api/agent", json={"message": "hi", "plan": {"days": 2, "city": "Tokyo"}})

    assert response.status_code == 429
    assert response.json()["detail"]["retry_after"] is None
    assert "out of credit" in response.json()["detail"]["message"]
    assert "retry-after" not in response.headers


def test_a_request_too_big_for_the_token_limit_is_explained(model, monkeypatch):
    def too_big(*args, **kwargs):
        raise gateway.GatewayBadRequest("400: needs more tokens", 400, "request_exceeds_rate_limit")

    monkeypatch.setattr(gateway, "chat", too_big)
    response = TestClient(app).post("/api/agent", json={"message": "hi", "plan": {"days": 2, "city": "Tokyo"}})

    assert response.status_code == 400
    assert "per-minute token limit" in response.json()["detail"]


def test_route_returns_the_new_plan_and_its_solve(model):
    model(tools(call("remove_places", {"poi_ids": ["senso-ji"]})), answer("Removed."))
    client = TestClient(app)

    response = client.post("/api/agent", json={"message": "no Senso-ji", "plan": {"days": 2, "city": "Tokyo"}})

    body = response.json()
    assert response.status_code == 200
    assert body["plan"]["removed"] == ["senso-ji"]
    assert body["itinerary"]["day_plans"]
    assert body["steps"][0]["summary"] == "Removed Senso-ji Temple"


# ---------------------------------------------------------------- days and replies


def test_putting_a_place_on_a_day_without_a_time(model):
    # The request that first failed against the real model: "第二天想去涩谷".
    model(
        tools(call("find_places", {"query": "Shibuya"})),
        tools(call("move_to_day", {"poi_ids": ["shibuya-crossing"], "day": 2}), call("plan", {}, "c2")),
        answer("涩谷十字路口放到第二天了。"),
    )

    response = ask("第二天想去涩谷")

    assert "shibuya-crossing" in stops(response, 2)
    assert "shibuya-crossing" not in stops(response, 1)
    assert response.steps[1].summary == "Moved Shibuya Crossing to day 2"


def test_a_booking_wins_over_a_day_assignment():
    from app.api.planning import solve_request
    from app.api.schemas import Booking, DayAssignment

    plan = solve_request(ItineraryRequest(
        days=2, city="Tokyo",
        bookings=[Booking(poi_id="senso-ji", day_index=1, minute=600)],
        day_assignments=[DayAssignment(poi_id="senso-ji", day_index=2)],
    ))

    day1 = {s.poi_id: s for s in plan.day_plans[0].stops}
    assert day1["senso-ji"].booked and day1["senso-ji"].arrival_time == "10:00"


def test_moving_a_booked_place_lets_its_booking_go(model):
    model(
        tools(call("book", {"poi_id": "senso-ji", "day": 1, "time": "10:00"})),
        tools(call("move_to_day", {"poi_ids": ["senso-ji"], "day": 2}, "c2")),
        answer("Moved."),
    )

    response = ask("Actually do Senso-ji on day 2, any time")

    assert response.plan.bookings == []
    assert "senso-ji" in stops(response, 2)


def test_a_reply_cut_off_by_the_token_limit_is_asked_to_finish(model):
    cut = gateway.ChatResult(message={"role": "assistant", "content": ""}, finish_reason="length",
                             usage={}, request_id="req-cut")
    scripted = model(cut, answer("Here is what I changed."))

    response = ask("Make day 1 lighter")

    assert response.reply == "Here is what I changed."
    assert len(scripted.calls) == 2
    assert "cut off" in scripted.calls[1]["messages"][-1]["content"]


def test_reasoning_content_goes_back_with_the_tool_turn(model):
    thinking = gateway.ChatResult(
        message={"role": "assistant", "content": None, "reasoning_content": "The traveller wants...",
                 "tool_calls": [call("find_places", {"query": "Shibuya"})]},
        finish_reason="tool_calls", usage={}, request_id="r1",
    )
    scripted = model(thinking, answer("ok"))

    ask("第二天想去涩谷")

    echoed = [m for m in scripted.calls[1]["messages"] if m["role"] == "assistant"][0]
    assert echoed["reasoning_content"] == "The traveller wants..."
    assert echoed["tool_calls"][0]["function"]["name"] == "find_places"


def test_an_empty_reply_gets_an_honest_fallback_in_the_travellers_language(model):
    model(answer(""))

    response = ask("第二天想去涩谷")

    assert response.reply == "这次没能改动行程。能换个说法，或者说得更具体一点吗？"
    assert response.reply != "Done."


def test_a_companion_is_planned_for(model):
    scripted = model(
        tools(call("set_companion", {"name": "Mum", "interests": ["shrine_temple"], "stops_per_day": 3,
                                     "must_visit": ["senso-ji"]}),
              call("plan", {}, "c2")),
        answer("Added Mum: shrines, three stops a day, and Senso-ji."),
    )

    response = ask("My mum is coming, she loves temples, walks slowly and must see Senso-ji")

    assert [c.name for c in response.plan.companions] == ["Mum"]
    assert "senso-ji" in stops(response, 1) + stops(response, 2)
    assert any(t.name == "Mum" for t in response.itinerary.travellers)
    plan_result = scripted.tool_results(1)[-1]
    assert any("Mum" in line for line in plan_result["travellers"])
    assert any("[for" in stop for day in plan_result["days"] for stop in day["stops"])


def test_updating_a_companion_keeps_what_was_not_mentioned(model):
    from app.api.schemas import Companion

    model(tools(call("set_companion", {"name": "ann", "stops_per_day": 3})), answer("ok"))
    response = assistant.run(AgentRequest(
        message="Ann is tired, fewer stops for her",
        plan=ItineraryRequest(days=2, city="Tokyo",
                              companions=[Companion(name="Ann", interests=["cafe"], must_visit=["tokyo-skytree"])]),
    ))

    ann = response.plan.companions[0]
    assert (ann.interests, ann.must_visit, ann.stops_per_day) == (["cafe"], ["tokyo-skytree"], 3)


# ---------------------------------------------------------------- what-ifs


def test_a_what_if_question_comes_back_as_a_preview(model):
    model(
        tools(call("set_day_hours", {"day": 2, "start": "10:00", "end": "19:00"}), call("plan", {}, "c2")),
        answer("如果第二天 10:00 出门，……"),
    )

    response = ask("如果第二天晚一小时出门，会错过什么？")

    assert response.preview is True
    assert response.changed is True
    assert response.plan.day_hours[0].start_minute == 600  # the proposal, for the client to apply or not
    assert any(line.startswith("Day 2 runs 10:00") for line in response.impact)


def test_a_request_is_applied_directly(model):
    model(
        tools(call("set_day_hours", {"day": 2, "start": "10:00", "end": "19:00"}), call("plan", {}, "c2")),
        answer("第二天改成 10:00 出门了。"),
    )

    response = ask("把第二天推迟一小时出门")

    assert response.preview is False and response.changed is True


def test_the_model_can_mark_a_what_if_the_wording_did_not_show(model):
    model(
        tools(call("show_as_preview", {}), call("remove_places", {"poi_ids": ["meiji-shrine"]}, "c2"),
              call("plan", {}, "c3")),
        answer("Without Meiji Shrine, day 1 ..."),
    )

    response = ask("Is day 1 better without Meiji Shrine?")

    assert response.preview is True
    assert any("Meiji Shrine drops out" in line for line in response.impact)


def test_the_preview_says_whether_bookings_hold(model):
    from app.api.schemas import Booking

    model(tools(call("set_day_hours", {"day": 2, "start": "16:00", "end": "19:00"}), call("plan", {}, "c2")),
          answer("ok"))

    response = assistant.run(AgentRequest(
        message="What if day 2 started at 4pm?",
        plan=ItineraryRequest(days=2, city="Tokyo", bookings=[Booking(poi_id="tokyo-skytree", day_index=2, minute=900)]),
    ))

    assert response.preview
    assert any(line.startswith("The booking at Tokyo Skytree, day 2 at 15:00") for line in response.impact)


def test_preview_mode_can_be_asked_for_outright(model):
    model(tools(call("remove_places", {"poi_ids": ["senso-ji"]})), answer("ok"))

    response = assistant.run(AgentRequest(message="drop Senso-ji", mode="preview",
                                          plan=ItineraryRequest(days=2, city="Tokyo")))

    assert response.preview is True


def test_a_search_that_finds_nothing_says_what_can_be_found(model):
    scripted = model(tools(call("find_places", {"query": "ramen"})), answer("No ramen here."))
    ask("Add a ramen place")
    result = scripted.tool_results(1)[0]
    assert result["places"] == []
    assert "shrine_temple" in result["hint"] and "food" in result["hint"]


def test_changing_the_days_leaves_overrides_alone(model):
    model(tools(call("update_trip", {"days": 3})), answer("Three days now."))
    response = ask("Make it three days")
    assert response.plan.days == 3
    assert response.plan.overrides is None


def test_at_the_step_limit_the_model_is_told_the_trip_is_already_replanned(model, monkeypatch):
    monkeypatch.setattr(settings, "agent_max_steps", 1)
    scripted = model(
        tools(call("move_to_day", {"poi_ids": ["senso-ji"], "day": 1})),
        answer("Moved Senso-ji to day 1."),
    )
    response = ask("Senso-ji on day 1, and then something else")
    assert response.stop_reason == "step_limit"
    final_instruction = scripted.calls[-1]["messages"][-1]["content"]
    assert "has been re-planned" in final_instruction and "senso-ji" in final_instruction.lower()
    assert any("senso-ji" in [s.poi_id for s in d.stops] for d in response.itinerary.day_plans if d.day_index == 1)


@pytest.mark.parametrize("name,args", [
    ("add_places", {"poi_ids": ["not-scheduled"]}),
    ("move_to_day", {"poi_ids": ["not-scheduled"], "day": 2}),
    ("book", {"poi_id": "not-scheduled", "day": 2, "time": "10:00"}),
    ("replace_place", {"old_poi_id": "senso-ji", "new_poi_id": "not-scheduled"}),
])
def test_missing_move_rolls_back_the_whole_turn(model, name, args):
    model(tools(call("remove_places", {"poi_ids": ["senso-ji"]}), call(name, args, "c2")))
    r = ask("把吉卜力美术馆移动到第二天上午")
    assert r.steps[-1].code == "confirm_add"
    assert not r.changed and not r.preview and not r.plan.removed and not r.plan.bookings
    assert "添加" in r.reply


def test_implicit_morning_does_not_create_booking(model):
    model(tools(call("book", {"poi_id": "senso-ji", "day": 1, "time": "10:00"})), answer("Booked"))
    r = ask("第一天上午想去浅草寺")
    assert not r.changed and not r.plan.bookings and r.steps[0].code == "unauthorized_booking"
    assert "Booked" not in r.reply


def test_fixed_time_must_match(model):
    model(tools(call("book", {"poi_id": "senso-ji", "day": 1, "time": "10:00"})), answer("Booked"))
    r = ask("固定第一天上午9点去浅草寺")
    assert not r.changed and not r.plan.bookings


def test_large_change_requires_confirmation(model):
    model(tools(call("update_trip", {"days": 3})), answer("Done"))
    r = ask("多玩一天")
    assert r.preview and r.changed and r.plan.days == 3


def test_empty_day_even_one_stop_needs_preview():
    from app.agent.scope import broad
    from types import SimpleNamespace as Obj
    def trip(a,b):
        return Obj(day_plans=[Obj(day_index=i, stops=[Obj(poi_id=p) for p in ids])
                              for i,ids in enumerate([a,b],1)])
    assert broad(trip("a","b"),trip("","ba"))
    assert not broad(trip("ab","c"),trip("a","bc"))


def test_missing_move_search_then_add_then_pin_never_reaches_pin(model):
    model(tools(call("find_places", {"query": "Ghibli Museum"})),
          tools(call("add_places", {"poi_ids": ["ghibli-museum-5bv4u0"]}, "c2"),
                call("book", {"poi_id": "ghibli-museum-5bv4u0", "day": 4, "time": "10:00"}, "c3")))
    r = ask("can u move ghibli to day 4 morning? also how do i even get tix", days=4)
    assert [s.tool for s in r.steps] == ["find_places", "add_places"]
    assert not r.changed and r.steps[-1].code == "confirm_add"
    assert not r.plan.bookings and not r.plan.added


def test_confirmed_add_is_still_a_preview(model):
    model(tools(call("add_places", {"poi_ids": ["tokyo-skytree"]})), answer("Added."))
    r = ask("Yes, add Skytree")
    assert r.changed and r.preview and r.impact


def test_move_search_without_scheduled_match_asks_before_add(model):
    model(tools(call("find_places", {"query": "nonexistent-place"})),
          answer("Try a different shop instead."))
    r = ask("把没排进去的美术馆移到第二天")
    assert not r.changed and "添加" in r.reply and "shop" not in r.reply


def test_simple_move_describes_solved_preview_conditionally(model):
    model(tools(call("move_to_day", {"poi_ids": ["meiji-shrine"], "day": 2})),
          answer("已移到第二天。"))
    r = ask("把明治神宫移到第二天", days=4)
    assert r.changed and r.preview and "确认后" in r.reply and "已移到" not in r.reply
    stop = next(s for s in r.itinerary.day_plans[1].stops if s.poi_id == "meiji-shrine")
    assert stop.name in r.reply and stop.arrival_time in r.reply and not r.plan.bookings


def test_move_with_separate_lookup_keeps_the_answer(model):
    model(tools(call("move_to_day", {"poi_ids": ["meiji-shrine"], "day": 2}),
                call("calculate_budget", {"adults": 1}, "c2")), answer("保留预算说明。"))
    r = ask("把明治神宫移到第二天，顺便估算预算", days=4)
    assert r.preview and "保留预算说明" in r.reply

@pytest.mark.parametrize("config,enabled,expected", [("A", True, "A"), ("D", True, "D"), ("A", False, "D")])
@pytest.mark.parametrize("reason", ["token_limit", "confirm_add"])
def test_early_exit_reports_effective_stages(model, monkeypatch, config, enabled, expected, reason):
    monkeypatch.setenv("TRAVEL_EVAL_OVERRIDES", str(enabled).lower())
    monkeypatch.setenv("TRAVEL_EVIDENCE_COVERAGE", "true")
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "true")
    if reason == "token_limit":
        monkeypatch.setattr(settings, "agent_token_budget", 40000)
        monkeypatch.setattr(settings, "agent_max_steps", 1)
        first = tools(call("update_trip", {"days": 3}))
        first.usage.update(prompt_tokens=36500)
        script = model(first)
        message = "Make this three days."
    else:
        script = model(tools(call("add_places", {"poi_ids": ["not-scheduled"]})))
        message = "把吉卜力美术馆移动到第二天上午"
    response = TestClient(app).post(
        "/api/agent", headers={"X-Eval-Config": config},
        json={"message": message, "plan": {"city": "Tokyo", "days": 2}},
    )
    assert response.status_code == 200
    result = response.json()
    assert len(script.calls) == 1
    if reason == "token_limit":
        assert result["stop_reason"] == reason
    else:
        assert result["steps"][-1]["code"] == reason
    assert not result["changed"] and not result["preview"]
    assert result["plan"]["days"] == 2 and not result["plan"]["added"]
    assert result["evidence_stages"] == expected
