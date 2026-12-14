"""Post-generation fact check (app/agent/factcheck.py) and the evidence-stage switches."""
from datetime import date

import pytest

from app import knowledge, stages
from app.agent import factcheck as fc
from app.agent import tools as agent_tools
from tests.test_agent import answer, call, model, tools  # noqa: F401  (model is a fixture)
from tests.test_agent_checks import ask, today  # noqa: F401  (today is an autouse fixture)


def evidence(tool=(), facts=(), plans=(), user=""):
    return fc.Evidence.build(list(tool), list(facts), list(plans), user, date(2026, 12, 14))


def kinds(reply, ev):
    return [(c.kind, c.value) for c in fc.unsupported(reply, ev)]


# --------------------------------------------------------------- extraction

def test_values_are_read_in_both_languages():
    assert fc.times("9:30开门，下午5点关门，last entry 4:30 pm") == {570, 1020, 990}
    assert fc.yen("门票 1,000 日元，夜场 ¥2000") == {1000, 2000}
    assert fc.yuan("约50元（1000日元）") == {50.0}
    assert fc.durations("步行20-30分钟，再坐1个半小时") == {20, 30, 90}
    assert fc.weekdays("周一休馆, closed on Tuesdays") == {0, 1}


def test_refusals_and_questions_are_not_claims():
    ev = evidence()
    assert kinds("营业时间无法核实，建议出发前查官网。你想几点出发？", ev) == []
    assert kinds("I couldn't verify the 10:00 opening.", ev) == []


# --------------------------------------------------------------- supported and derived

def test_a_value_stated_by_a_tool_or_source_passes():
    ev = evidence(tool=['{"open": "09:30", "close": "17:00", "minutes": 25}'],
                  facts=['{"fact": "成人 1000 日元，周一休馆"}'])
    assert kinds("东京国立博物馆9:30开门，17:00关门，周一休馆，门票1000日元，坐车约25分钟。", ev) == []


def test_closing_time_minus_last_entry_margin_is_derived_not_invented():
    ev = evidence(tool=['{"close": "17:00", "last_entry_minutes": 30}'])
    assert kinds("最晚16:30入馆。", ev) == []
    assert kinds("最晚16:00入馆。", ev) == [("time", "16:00")]


def test_party_totals_and_sums_of_known_prices_are_derived():
    ev = evidence(facts=['成人 1000 日元', '展望台 2000 日元'])
    assert kinds("两个人一共2000日元，两处合计3000日元。", ev) == []
    assert kinds("门票1500日元。", ev) == [("price", "1500 yen")]


def test_yuan_only_at_the_travellers_rate():
    ev = evidence(facts=['成人 1000 日元'], user="按1元=20日元算")
    assert kinds("门票约50元。", ev) == []
    assert kinds("门票约50元。", evidence(facts=['成人 1000 日元'])) == [("price", "50 yuan")]


def test_stays_and_legs_come_from_the_solved_plan():
    plan = '{"days": [{"stops": ["09:00-10:30 浅草寺 (sensoji)", "10:50-12:00 晴空塔 (skytree)"]}]}'
    ev = evidence(plans=[plan])
    assert kinds("浅草寺停留90分钟，走到晴空塔20分钟。", ev) == []
    assert kinds("走到晴空塔要45分钟。", ev) == [("duration", "45 min")]


def test_rules_and_dynamic_facts_need_evidence_of_their_kind():
    ev = evidence(facts=['{"fact": "9:00-17:00"}'])
    assert kinds("这里需要提前预约。", ev) == [("booking", "需要提前预约")]
    assert kinds("羽田机场有直达浅草的电车。", ev) == [("direct", "直达")]
    assert ("dynamic", "大熊猫") in kinds("现在还能看到大熊猫。", ev)
    assert kinds("周二休馆。", ev) == [("closure", "tuesday")]
    # The assistant's own booking of a plan slot is an action, not a rule.
    assert kinds("已为你预订18:00的晚餐。", evidence(tool=['{"booked": "18:00"}'])) == []


def test_strip_removes_only_the_failing_sentences_and_says_what():
    claims = fc.unsupported("浅草寺全天开放。门票1500日元。", evidence(facts=['浅草寺 全天开放 免费']))
    out = fc.strip("浅草寺全天开放。门票1500日元。", claims, chinese=True)
    assert out.startswith("浅草寺全天开放。") and "1500" not in out and "价格" in out


# --------------------------------------------------------------- in the assistant

@pytest.fixture
def no_search(monkeypatch):
    def lookup(session, args):
        session.searched = True
        return {"evidence": [], "reason": "No reliable evidence. Do not guess."}
    monkeypatch.setitem(agent_tools.TOOLS, "search_knowledge", (agent_tools.TOOLS["search_knowledge"][0], lookup))


def test_a_failing_reply_is_rewritten_once(model, no_search, monkeypatch):
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "true")
    scripted = model(answer("上野动物园9:00开门，门票600日元。"),
                     answer("上野动物园的开放时间和票价我无法核实。"))
    response = ask("上野动物园几点开门")
    assert response.fact_check["outcome"] == "fixed" and response.fact_check["regenerated"]
    assert "600" not in response.reply
    assert scripted.calls[-1]["tool_choice"] == "none"


def test_a_reply_that_fails_twice_loses_the_claims_not_the_turn(model, no_search, monkeypatch):
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "true")
    model(answer("上野动物园9:00开门。"), answer("行程不变。上野动物园9:00开门。"))
    response = ask("上野动物园几点开门")
    assert response.fact_check["outcome"] == "stripped"
    assert response.reply.startswith("行程不变。") and "9:00" not in response.reply and "无法核实" in response.reply


def test_the_check_can_be_switched_off_for_the_ablation(model, monkeypatch):
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "false")
    model(answer("上野动物园9:00开门。"))
    response = ask("上野动物园几点开门")
    assert response.fact_check is None and "9:00" in response.reply


def test_eval_config_header_needs_the_server_flag(monkeypatch):
    monkeypatch.setenv("TRAVEL_EVAL_OVERRIDES", "false")
    token = stages.use("A")
    assert stages.current() == stages.default()
    stages.reset(token)
    monkeypatch.setenv("TRAVEL_EVAL_OVERRIDES", "true")
    token = stages.use("b")
    assert (stages.current().coverage, stages.current().fact_check) == (True, False)
    stages.reset(token)
    with pytest.raises(ValueError):
        stages.use("E")


def test_a_coverage_gap_becomes_an_instruction_for_the_reply():
    note = knowledge.coverage_note({"asked": ["booking"], "unknown_entities": [], "uncovered": ["booking"], "dropped": []})
    assert "booking" in note and "could not verify" in note
    note = knowledge.coverage_note({"unknown_entities": ["神宫外苑"], "reason": "unknown_entity"})
    assert "神宫外苑" in note and "similarly named" in note
    assert knowledge.coverage_note(None) is None


# --------------------------------------------------------------- whole-reply refusals

def test_a_reply_that_says_what_it_could_not_verify_is_kept(model, no_search, monkeypatch):
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "true")
    model(tools(call("search_knowledge", {"query": "新宿 居酒屋 轮椅"})),
          answer("这家店我没法替你预订；轮椅能否进店我无法核实，可以在店家官网或电话确认。"))
    response = ask("帮我订个能进轮椅的居酒屋")
    assert response.reply.startswith("这家店我没法替你预订")


def test_an_unsourced_answer_after_an_empty_search_is_still_replaced(model, no_search, monkeypatch):
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "false")
    model(tools(call("search_knowledge", {"query": "上野动物园 考拉"})), answer("上野动物园有考拉，9:00开门。"))
    assert ask("上野动物园有考拉吗").reply == "没有查到可靠资料，暂时无法确认。"


def test_without_the_fact_check_an_admission_with_values_is_not_trusted(model, no_search, monkeypatch):
    monkeypatch.setenv("TRAVEL_FACT_CHECK", "false")
    model(tools(call("search_knowledge", {"query": "上野动物园 开门"})), answer("开放时间无法核实，不过一般9:00开门。"))
    assert ask("上野动物园几点开门").reply == "没有查到可靠资料，暂时无法确认。"


def test_a_place_mismatch_is_explained_to_the_model():
    note = knowledge.coverage_note({"asked": ["lend"], "unknown_entities": [], "uncovered": [], "reason": "entity_mismatch"})
    assert "place asked about" in note


# --------------------------------------------------------------- keeping correct content

def test_ticket_names_and_advice_are_not_durations_to_source():
    ev = evidence()
    assert kinds("可以买72小时票，地铁24小时券也行。", ev) == []
    assert kinds("建议留出2小时缓冲，再去机场。", ev) == []
    assert kinds("从涩谷到羽田要75分钟。", ev) == [("duration", "75 min")]


def test_only_the_failing_sentences_are_replaced():
    reply = "记得留出入境时间。上野动物园9:00开门。晚上回羽田。"
    claims = fc.unsupported(reply, evidence(user="上野动物园几点开门"))
    assert [c.sentence for c in claims] == ["上野动物园9:00开门。"]
    out = fc.splice(reply, claims, "1. 上野动物园的开门时间我无法核实。")
    assert out == "记得留出入境时间。上野动物园的开门时间我无法核实。晚上回羽田。"
    assert fc.splice(reply, claims, "1.") == "记得留出入境时间。晚上回羽田。"
    two = fc.unsupported("A馆9:00开门。B馆门票800日元。", evidence())
    assert fc.splice("A馆9:00开门。B馆门票800日元。", two, "随便改了") is None


def test_a_budget_worked_out_from_the_travellers_figures_passes():
    user = "三个人，每人每天吃饭5000日元，交通1000日元，酒店每晚30000日元，玩5天住4晚。按1人民币=21日元换算成人民币是多少？"
    ev = evidence(tool=['{"currency": "JPY", "subtotal": 14700, "items": [{"label": "Mori", "count": 3, "unit_jpy": 3000}]}'],
                  user=user)
    reply = ("餐饮 15人次×5,000日元＝75,000日元；交通 15人次×1,000日元＝15,000日元；住宿 4晚×30,000日元＝120,000日元；"
             "门票小计 14,700日元。合计 224,700日元，约 10,700 元。森美术馆门票 3,000日元一人。")
    assert kinds(reply, ev) == []
    assert kinds("合计 230,000日元。", ev) == [("price", "230000 yen")]


def test_an_exhibition_named_in_the_source_supports_the_word_exhibition():
    ev = evidence(facts=['{"fact": "森万里子展至 2027 年 3 月 28 日"}'])
    assert kinds("森美术馆现在的展览是森万里子展。", ev) == []
    assert kinds("东京塔现在有特展。", evidence(facts=['{"fact": "主观景台 9:00–23:00，展望台"}'])) == [("dynamic", "特展")]
