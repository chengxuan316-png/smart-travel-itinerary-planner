"""Bounded read-only tool. No provider keys or trip history sent to retrieval."""
from datetime import date
from app.venue_rules import DOCS, calendar, current
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

class Lookup(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    visit: Optional[date] = None

class Request(Lookup):
    city: str = Field(default="Tokyo", max_length=100)

def reviewed_results(rows, city, visit):
    """Retrieval supplies IDs only. Reconstruct evidence from the approved snapshot."""
    if not isinstance(rows, list) or len(rows)>5:
        raise ValueError("Unexpected result shape")
    if (city or "").lower().split(",")[0].strip() not in ("tokyo","东京","東京"):
        return []
    results = {}
    for item in rows:
        if not isinstance(item,dict) or not isinstance(item.get("id"),str):
            raise ValueError("Invalid record identifier")
        key = item["id"]
        if key not in DOCS or not current(key,visit):
            continue
        doc = dict(DOCS[key])
        # Drop different revisions rather than combining facts from two deployments.
        if any(item.get(field)!=doc[field] for field in ("fact","title","source","checked","expires","place")):
            continue
        doc.pop("terms",None)
        if visit:
            status,hours,margin=calendar(doc["place"],visit)
            if status!="unknown":
                doc.update(visit_status=status,visit_hours=hours,last_entry_margin=margin)
        results[key] = doc
    return list(results.values())

def lookup(city, args):
    try:
        response = httpx.post("http://knowledge:8010/search", timeout=8, trust_env=False,
                              json={**args.model_dump(mode="json"), "city":city})
        response.raise_for_status()
        return reviewed_results(response.json()["results"],city,args.visit)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Knowledge service unavailable") from exc

@router.post("/api/knowledge")
def search(req: Request):
    results = lookup(req.city,req)
    return {"results":results,"reason":None if results else "No reliable matching Tokyo records"}

def tool(session, args):
    session.searched = True
    try:
        rows = lookup(session.request.city, args)
    except HTTPException:
        return {"evidence": [], "reason":"Knowledge service unavailable. Say you cannot verify."}
    evidence = []
    for row in rows:
        key = row["id"]
        if key not in session.sources:
            session.sources[key] = {k:row[k] for k in ("title","source","checked")}
        evidence.append({"ref":list(session.sources).index(key)+1, "fact":row["fact"],
                         "place":row["place"],"visit_status":row.get("visit_status"),"visit_hours":row.get("visit_hours")})
    if not evidence:
        return {"evidence": [], "reason":"No reliable evidence. Do not guess."}
    return {"evidence":evidence}

from app.api.schemas import ItineraryRequest, AgentResponse, AgentStep
from app.preview_tool import Conditions, description

@router.post("/api/conditions", response_model=AgentResponse)
def conditions(plan: ItineraryRequest, settings: Conditions):
    from app.agent.impact import impact
    from app.agent.tools import TripSession, run_tool, ToolError
    session = TripSession(plan)
    try:
        session.plan(None)
    except ToolError:
        pass  # A changed date can also fix an existing conflict.
    before = session.itinerary
    args = settings.model_dump(exclude_unset=True, mode="json")
    ok, result = run_tool(session,"preview_conditions",args)
    if not ok:
        raise HTTPException(422,result["error"])
    changes = [description(session.request)] + impact(before,session.itinerary,session.request)
    from app.preview_tool import summary
    return AgentResponse(reply=summary(session.request,session.itinerary),
        plan=session.request, itinerary=session.itinerary, preview=True, changed=True,
        impact=changes, model="local-solver", sources=list(session.sources.values()),
        steps=[AgentStep(tool="preview_conditions",arguments=args,ok=True,summary="Checked dates and indoor alternatives")])
