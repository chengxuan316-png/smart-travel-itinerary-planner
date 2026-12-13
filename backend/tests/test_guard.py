from unittest.mock import Mock
from app.agent import assistant as a
from app.config import settings
from app.trips.merge import three_way
from app.llm import gateway
from tests.test_agent import model,answer,tools,call,ask


def test_preflight_limit_never_sends(model,monkeypatch):
    monkeypatch.setattr(settings,'agent_token_budget',100)
    script=model()
    result=ask('帮我修改')
    assert result.stop_reason=='token_limit' and not script.calls
    assert result.rounds==0 and not result.changed and result.itinerary


def test_no_partial_edits(model,monkeypatch):
    monkeypatch.setattr(settings,'agent_token_budget',40000)
    first=tools(call('update_trip',{'days':3}))
    first.usage.update(prompt_tokens=36500)
    script=model(first)
    result=ask('make this three days')
    assert len(script.calls)==1 and result.steps[0].ok
    assert result.stop_reason=='token_limit' and result.rounds==1
    assert not result.changed and not result.preview and result.plan.days==2
    assert len(result.itinerary.day_plans)==2 and result.prompt_tokens==36500


def test_limit_on_final_summary(model,monkeypatch):
    monkeypatch.setattr(settings,'agent_max_steps',1)
    test_no_partial_edits(model,monkeypatch)


def test_output_cap(monkeypatch):
    messages=[dict(role='user',content='hello')]
    reserve=a._reserve([messages,a.TOOL_SPECS,'auto','example'])
    monkeypatch.setattr(settings,'agent_token_budget',reserve+350)
    chat=Mock(return_value=answer('ok'))
    monkeypatch.setattr(gateway,'chat',chat)
    usage=dict(prompt_tokens=0,completion_tokens=0,calls=0)
    assert a._call(messages,'example',usage,[],'auto')
    assert chat.call_args.kwargs['max_tokens']==350


def test_missing_usage(monkeypatch):
    response=answer('ok')
    response.usage.clear()
    monkeypatch.setattr(gateway,'chat',Mock(return_value=response))
    usage=dict(prompt_tokens=0,completion_tokens=0,calls=0)
    assert a._call([],'example',usage,[],'auto')
    assert usage['prompt_tokens']>0 and usage['completion_tokens']>0


def test_provider_overrun(model,monkeypatch):
    response=answer('done')
    response.usage.update(prompt_tokens=1000000)
    model(response)
    result=ask('hello')
    assert result.stop_reason=='token_limit' and result.rounds==1


def test_reverse_merge_keeps_newer_edits():
    before=dict(days=3,added=['a'],rainy_days=[],start_date=None)
    after=dict(before,added=['a','b'],rainy_days=[2])
    latest=dict(after,added=['a','b','c'],days=4)
    merged,conflicts=three_way(after,before,latest)
    assert not conflicts and merged['added']==['a','c'] and merged['days']==4 and not merged['rainy_days']


def test_reverse_merge_detects_overlap():
    before=dict(days=3,rainy_days=[])
    after=dict(before,rainy_days=[2])
    latest=dict(after,rainy_days=[3])
    merged,conflicts=three_way(after,before,latest)
    assert ('rainy_days',None) in conflicts and merged['rainy_days']==[3]
