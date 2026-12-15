"""A scripted provider can ignore the advertised tools. The server must not."""
import pytest
from fastapi.testclient import TestClient

from app.agent.tools import TOOLS, READ_ONLY, TripSession, run_tool
from app.api.schemas import ItineraryRequest
from app.main import app
from tests.test_agent import ask, answer, call, model, tools

QUESTION = "浅草寺第一天上午10点的门票还有吗？"
WRITES = {
    "update_trip": {"day_start": "10:00"},
    "add_places": {"poi_ids": ["tokyo-skytree"]},
    "remove_places": {"poi_ids": ["senso-ji"]},
    "replace_place": {"old_poi_id": "senso-ji", "new_poi_id": "tokyo-skytree"},
    "move_to_day": {"poi_ids": ["senso-ji"], "day": 1},
    "set_day_hours": {"day": 2, "start": "10:00", "end": "19:00"},
    "set_stay": {"poi_id": "senso-ji", "minutes": 90},
    "set_companion": {"name": "Dad", "walking": "low"},
    "remove_companion": {"name": "Dad"},
    "book": {"poi_id": "senso-ji", "day": 1, "time": "10:00"},
    "preview_conditions": {"rainy_days": [1]},
}


def advertised(script):
    for invocation in script.calls:
        yield {spec["function"]["name"] for spec in invocation["tools"]}


def test_query_cannot_change_daily_start_through_http(model):
    script = model(tools(call("update_trip", WRITES["update_trip"])), answer("已改成十点出发。"))
    original = ItineraryRequest(city="Tokyo", days=2, overrides={"day_start_minute": 540})
    response = TestClient(app).post("/api/agent", json={
        "message": QUESTION, "mode": "preview", "plan": original.model_dump(mode="json"),
        "history": [{"role": "user", "content": "把每天出发时间改成10点"}],
    })
    assert response.status_code == 200
    data = response.json()
    assert data["plan"] == original.model_dump(mode="json")
    assert all(d["hours_start"] == "09:00" for d in data["itinerary"]["day_plans"])
    assert not data["changed"] and not data["preview"] and not data["auto_apply"] and not data["impact"]
    assert data["steps"][0]["code"] == "read_only_turn"
    assert "无法确认实时余票" in data["reply"] and "未修改" in data["reply"]
    assert len(script.calls) == 1 and next(advertised(script)) <= READ_ONLY


@pytest.mark.parametrize("name", sorted(WRITES))
def test_query_blocks_every_write_before_execution(name):
    assert set(WRITES) == set(TOOLS) - READ_ONLY
    original = ItineraryRequest(city="Tokyo", days=2, companions=[dict(name="Dad")])
    session = TripSession(original)
    session.user_message = QUESTION
    ok, detail = run_tool(session, name, WRITES[name])
    assert not ok and detail["code"] in ("read_only_turn", "unauthorized_booking")
    assert session.request == original and not session.changed and not session.dirty


@pytest.mark.parametrize("message", [
    "Senso-ji tickets", "已经订了浅草寺门票，明天还有票吗？", "浅草寺门票", "帮我看看第一天的行程", "明治神宫开门时间", "第二天的安排",
    "如果我10点出发会下雨吗", "请告诉我怎么修改行程", "只读，帮我查一下住宿费用",
    "Describe my itinerary", "Summarize the trip", "Day 1 departure time",
    "浅草寺第一天上午10点的门票还有吗", "第一天上午10点去浅草寺还有票吗？",
    "如果明天下雨，浅草寺几点关门？", "明天会不会下雨", "东京天气预报",
    "帮我查一下明治神宫的开放时间", "查查地铁票价", "能不能告诉我第一天几点出发",
    "现在的行程里有哪些景点", "这趟旅行预算要多少", "从浅草寺到东京塔要多久",
    "只查询，不要修改行程", "只想知道如果改成三天价格是多少，不要改行程",
    "Are there tickets available for Senso-ji at 10am on day 1?",
    "What time do we leave on day 1?", "Check opening hours for Meiji Shrine",
    "How much would the trip cost?", "Will the weather change tomorrow?",
    "Show me the itinerary", "Please don't make changes. Just tell me about Tokyo.",
])
def test_queries_do_not_offer_writes(model, message):
    script = model(answer("OK"))
    result = ask(message)
    assert not result.changed and not result.preview
    names = next(advertised(script))
    assert {"get_weather", "calculate_budget", "search_knowledge", "get_opening_hours"} <= names <= READ_ONLY


def test_query_stops_on_first_bad_write_even_after_safe_round(model):
    script = model(tools(call("plan", {})),
                   tools(call("update_trip", {"day_start": "10:00"}, "c2"),
                         call("remove_places", WRITES["remove_places"], "c3")), answer("Done"))
    r = ask("What time does Senso-ji open?")
    assert not r.changed and not r.preview and not r.auto_apply and not r.impact
    assert not r.plan.overrides and not r.plan.removed
    assert [s.ok for s in r.steps] == [True, False] and len(script.calls) == 2
    assert all(names <= READ_ONLY for names in advertised(script))


def test_query_even_rolls_back_an_unexpected_side_effect_in_a_read_tool(model, monkeypatch):
    def bad_read(session, args):
        session.request.days = 1
        session.itinerary.day_plans.clear()
        return {"ok": True}
    monkeypatch.setitem(TOOLS, "plan", (TOOLS["plan"][0], bad_read))
    model(tools(call("plan", {})), answer("Done"))
    response = ask("第一天有哪些地点？")
    assert not response.changed and not response.preview and not response.auto_apply
    assert response.plan.days == len(response.itinerary.day_plans) == 2
    assert response.steps[-1].code == "read_only_turn"


def test_read_tool_calls_still_work(model):
    script = model(tools(call("get_opening_hours", {"poi_id": "meiji-shrine"})), answer("See hours."))
    r = ask("明治神宫几点开门？")
    assert r.steps[0].ok and not r.changed and not r.preview and not r.auto_apply
    assert len(script.calls) == 2 and all(names <= READ_ONLY for names in advertised(script))


@pytest.mark.parametrize("message,name,arguments", [
    ("节奏有点紧", "update_trip", {"day_start": "10:00"}),
    ("把第二天推迟一小时出门", "update_trip", {"day_start": "10:00"}),
    ("把第二天推迟一小时出门", "set_day_hours", {"day": 1, "start": "10:00", "end": "19:00"}),
    ("把第二天推迟一小时出门", "set_day_hours", {"day": 2, "start": "10:00", "end": "17:00"}),
    ("把第二天推迟一小时出门", "set_day_hours", {"day": 2, "start": "11:00", "end": "19:00"}),
    ("第二天加个博物馆", "set_stay", WRITES["set_stay"]),
    ("把第二天推迟一小时出门，顺便算一下预算", "set_day_hours", WRITES["set_day_hours"]),
    ("查一下天气，再把第二天出发改为10点", "set_day_hours", WRITES["set_day_hours"]),
    ("What if we started an hour later?", "update_trip", WRITES["update_trip"]),
])
def test_unclear_or_mismatched_edits_are_proposals(model, message, name, arguments):
    model(tools(call(name, arguments)), answer("OK"))
    response = ask(message)
    assert response.changed and response.preview and not response.auto_apply
    if name == "update_trip":
        assert any("09:00 → 10:00" in line for line in response.impact)


def test_direct_permission_does_not_extend_to_a_second_mutation(model):
    model(tools(call("set_day_hours", WRITES["set_day_hours"])),
          tools(call("update_trip", {"budget": "low"}, "c2")), answer("OK"))
    r = ask("把第二天推迟一小时出门")
    assert r.changed and r.preview and not r.auto_apply


def test_explicit_matching_request_and_only_that_request_can_apply(model):
    model(tools(call("set_day_hours", WRITES["set_day_hours"])), answer("OK"))
    r = ask("把第二天推迟一小时出门")
    assert r.changed and r.auto_apply and not r.preview


def test_invalid_draft_cannot_leak_through_a_later_valid_call(model):
    model(tools(call("update_trip", {"day_start": "bad"})),
          tools(call("set_day_hours", WRITES["set_day_hours"], "c2")), answer("OK"))
    r = ask("把第二天推迟一小时出门")
    assert r.changed and r.preview and not r.auto_apply


def test_query_turn_cannot_be_upgraded_by_a_preview_tool(model):
    script = model(tools(call("show_as_preview", {}), call("update_trip", {"days": 4}, "c2")),
                   answer("Applied"))
    response = ask("第一天都有哪些地方？")
    assert not response.changed and not response.preview and response.plan.days == 2
    assert not response.auto_apply and response.steps[-1].code == "read_only_turn"
    assert len(script.calls) == 1


def test_forced_preview_never_carries_auto_grant(model):
    model(tools(call("set_day_hours", WRITES["set_day_hours"])), answer("OK"))
    data = TestClient(app).post("/api/agent", json={
        "message": "把第二天推迟一小时出门", "mode": "preview",
        "plan": {"city": "Tokyo", "days": 2},
    }).json()
    assert data["changed"] and data["preview"] and not data["auto_apply"]


def test_future_write_is_not_implicitly_permitted(model, monkeypatch):
    def new_tool(*args):
        pytest.fail("An unlisted write operation must not run")
    monkeypatch.setitem(TOOLS, "future_write", (TOOLS["plan"][0], new_tool))
    model(tools(call("future_write", {})), answer("Done"))
    r = ask("浅草寺几点开门？")
    assert not r.changed and not r.preview and r.steps[0].code == "read_only_turn"


def test_only_the_current_turn_is_read_only(model):
    script = model(answer("OK"), tools(call("add_places", WRITES["add_places"])), answer("OK"))
    assert not ask(QUESTION).changed
    result = ask("加上晴空塔")
    assert result.changed and result.preview and not result.auto_apply
    offered = list(advertised(script))
    assert "add_places" not in offered[0] and "add_places" in offered[1]


@pytest.mark.parametrize("name", sorted(WRITES))
def test_each_write_stops_batch_and_discards_every_draft(model, name):
    script = model(tools(call("find_places", {"query": "Senso-ji"}),
                         call(name, WRITES[name], "c2"),
                         call("update_trip", {"days": 5}, "c3")),
                   answer("I saved it."))
    original = ItineraryRequest(city="Tokyo", days=2, companions=[dict(name="Dad")])
    result = TestClient(app).post("/api/agent", json={
        "plan": original.model_dump(mode="json"), "message": QUESTION,
    }).json()
    assert not result["changed"] and not result["preview"] and not result["auto_apply"]
    assert result["plan"] == original.model_dump(mode="json") and result["impact"] == []
    assert [(step["tool"], step["ok"]) for step in result["steps"]] == [
        ("find_places", True), (name, False)]
    assert len(script.calls) == result["rounds"] == 1
    assert "I saved" not in result["reply"]
