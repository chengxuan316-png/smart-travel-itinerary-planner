"""An assistant preview remains private until applied to the latest shared trip."""

from fastapi.testclient import TestClient

from app.main import app
from tests.test_agent import answer, call, model, tools


def test_preview_keeps_teammate_edit_when_applied(model):
    model(tools(call("add_places", {"poi_ids": ["tokyo-skytree"]})), answer("Preview ready."))
    client = TestClient(app)
    base = {"city": "Tokyo", "days": 2}
    created = client.post("/api/trips", json={"plan": base, "author": "Ann"})
    assert created.status_code == 201
    trip = created.json()
    url = f"/api/trips/{trip['trip_id']}"
    headers = {"X-Trip-Key": trip["edit_key"]}

    preview = client.post("/api/agent", json={
        "mode": "preview", "message": "Add Tokyo Skytree", "plan": base,
    })
    assert preview.status_code == 200
    proposal = preview.json()
    assert proposal["preview"] and proposal["changed"]
    assert client.get(url, headers=headers).json()["version"] == 1

    def save(plan, version, author):
        response = client.put(url, headers=headers, json={
            "plan": plan, "base_version": version, "author": author,
        })
        assert response.status_code == 200
        return response.json()

    teammate = save(dict(base, added=["senso-ji"]), 1, "Bo")
    merged = client.post("/api/plans/merge", json={
        "base": base, "mine": proposal["plan"], "theirs": teammate["plan"],
        "whose": "the assistant's change",
    })
    assert merged.status_code == 200
    assert merged.json()["conflicts"] == []
    save(merged.json()["plan"], teammate["version"], "Ann")
    reopened = client.get(url, headers=headers).json()
    assert reopened["version"] == 3
    assert set(reopened["plan"]["added"]) == {"senso-ji", "tokyo-skytree"}
