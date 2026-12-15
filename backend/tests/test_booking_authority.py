"""Scripted tool calls exercise the guard independently of the model's choice."""
from datetime import date

import pytest

from app.agent.tools import TripSession, run_tool
from app.api.schemas import ItineraryRequest
from tests.test_agent import model, tools, call, answer, ask


def pin(poi="senso-ji", day=1, time="10:00"):
    return {"poi_id": poi, "day": day, "time": time}


@pytest.mark.parametrize("message,args,allowed", [
    ("浅草寺第一天上午10点的门票还有吗？", pin(), False),
    ("第一天10点固定去浅草寺，第二天不要改", pin(), True),
    ("第一天10点固定去明治神宫", pin(), False),
    ("第一天10点固定去明治神宫", pin("meiji-shrine"), True),
    ("第一天10点固定去浅草寺", pin(day=2), False),
    ("第一天10点固定去浅草寺", pin(time="10:30"), False),
])
def test_model_cannot_expand_a_pin(model, message, args, allowed):
    model(tools(call("book", args)), answer("Booked."))
    response = ask(message)
    assert response.steps[0].ok is allowed
    assert response.changed is allowed and response.preview is allowed
    if allowed:
        assert [(b.poi_id, b.day_index, b.minute) for b in response.plan.bookings] == [
            (args["poi_id"], args["day"], 600)]
    else:
        assert response.steps[0].code == "unauthorized_booking"
        assert not response.plan.bookings and not response.plan.added
        assert "Booked" not in response.reply
        if "门票还有吗" in message:
            assert "无法确认实时余票" in response.reply


@pytest.mark.parametrize("message,args", [
    ("第一天10点去浅草寺还有票吗", pin()),
    ("第一天10点固定去浅草寺吗？", pin()),
    ("第一天10点可以预约浅草寺吗", pin()),
    ("如果第一天10点固定去浅草寺会怎样", pin()),
    ("浅草寺第一天10点有票", pin()),
    ("第一天不要在10点固定去浅草寺", pin()),
    ("第一天10点固定去浅草寺，取消这个安排", pin()),
    ("第一天10点固定去浅草寺，第一天不要改", pin()),
    ("第一天10点固定去浅草寺，第二天11点固定去明治神宫", pin(day=2, time="11:00")),
    ("第一天10点固定去浅草寺，第二天11点固定去明治神宫", pin("meiji-shrine")),
    ("第一天10点固定去浅草寺和明治神宫", pin()),
    ("第一天10点或11点固定去浅草寺", pin()),
    ("第一天10点固定去浅草寺，改为11点", pin()),
    ("第一天10点固定去浅草寺，第一天11点固定去浅草寺", pin()),
    ("第一天10点固定去浅草寺，或明治神宫", pin()),
    ("第一天10点左右去浅草寺", pin()),
    ("第一天10点到11点去浅草寺", pin()),
    ("第一天10:70固定去浅草寺", pin()),
    ("第一天上午10点半固定去浅草寺", pin()),
    ("第十一天10点固定去浅草寺", pin()),
    ("第一天10点固定去那里", pin()),
    ("10点固定去浅草寺", pin()),
    ("第一天固定去浅草寺", pin()),
    ("第二天上午10点固定去浅草寺，第一天也去看看", pin()),
    ("2026-12-21 10:00固定去浅草寺", pin()),
    ("Are tickets for Senso-ji still available at 10am on day 1?", pin()),
    ("Don't pin Senso-ji at 10am on day 1", pin()),
    ("Pin Senso-ji at 10pm on day 1", pin()),
    ("Pin Senso-ji at 10am on day 11", pin()),
    ("Pin Senso-jima at 10am on day 1", pin()),
    ("Pin Skytree at 10am on day 1", pin()),
    ("Pin Senso-ji on day 1 at 10am or 11am", pin()),
])
def test_rejects_ambiguous_or_mismatched_request_without_mutation(message, args):
    session = TripSession(ItineraryRequest(city="Tokyo", days=2, start_date="2026-12-20",
        bookings=[dict(poi_id="senso-ji", day_index=2, minute=720)]))
    before = session.request.model_dump()
    session.user_message = message
    ok, result = run_tool(session, "book", args)
    assert not ok and result["code"] == "unauthorized_booking"
    assert not session.changed and not session.dirty and session.request.model_dump() == before


@pytest.mark.parametrize("message,args", [
    ("第二天不要改，第一天10点固定去浅草寺", pin()),
    ("请把浅草寺固定在第1天上午１０：００", pin()),
    ("第一天上午十点半固定去浅草寺", pin(time="10:30")),
    ("第一天下午两点去涩谷十字路口", pin("shibuya-crossing", time="14:00")),
    ("浅草寺我想第二天早上9点去", pin(day=2, time="09:00")),
    ("我已订了第二天上午10点的浅草寺门票", pin(day=2)),
    ("2026-12-21 10:00固定去浅草寺", pin(day=2)),
    ("12月21日10点固定去浅草寺", pin(day=2)),
    ("第一天10点固定去浅草寺，第二天11点固定去明治神宫", pin("meiji-shrine",2,"11:00")),
    ("Pin Senso-ji at 10am on day 1", pin()),
    ("We have Skytree tickets for 3pm on the second day", pin("tokyo-skytree",2,"15:00")),
])
def test_authorized_time_and_venue(message, args):
    session = TripSession(ItineraryRequest(city="Tokyo", days=2, start_date="2026-12-20"))
    session.user_message = message
    ok, result = run_tool(session, "book", args)
    assert ok, result
    assert len(session.request.bookings) == 1


def test_unrelated_day_conflict_is_explicit_in_preview(model):
    model(tools(call("book", pin())), answer("第二天保持不变。"))
    response = ask("第一天10点固定去浅草寺，第二天不要改",
                   day_assignments=[{"poi_id": "senso-ji", "day_index": 2}])
    assert response.preview and response.steps[0].ok
    assert "第 2 天" in response.reply and "原行程未修改" in response.reply
    assert "第二天保持不变" not in response.reply


def test_bad_call_then_valid_correction(model):
    model(tools(call("book", pin("meiji-shrine"))),
          tools(call("book", pin(), "c2")), answer("请确认浅草寺安排。"))
    response = ask("第一天10点固定去浅草寺")
    assert response.steps[0].code == "unauthorized_booking"
    assert response.steps[1].ok and response.preview
    assert [b.poi_id for b in response.plan.bookings] == ["senso-ji"]
    assert "未设置固定时间" not in response.reply


def test_missing_current_message_cannot_authorize_a_booking():
    session = TripSession(ItineraryRequest(city="Tokyo", days=2))
    ok, error = run_tool(session, "book", pin())
    assert not ok and error["code"] == "unauthorized_booking"
    assert not session.changed


def test_no_date_inference_from_model_supplied_start_date():
    session = TripSession(ItineraryRequest(city="Tokyo", days=2))
    session.user_message = "12月21日10点固定去浅草寺"
    session.request.start_date = date(2026, 12, 21)
    ok, error = run_tool(session, "book", pin())
    assert not ok and error["code"] == "unauthorized_booking"
    assert not session.changed


def test_retrieval_alias_does_not_authorize_a_different_place():
    session = TripSession(ItineraryRequest(city="Tokyo", days=2))
    session.user_message = "第一天10点固定去雷门"
    ok, error = run_tool(session, "book", pin("nakamise-street"))
    assert not ok and error["code"] == "unauthorized_booking"
    assert not session.changed
