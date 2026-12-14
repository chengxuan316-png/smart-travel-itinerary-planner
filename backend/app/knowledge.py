"""Bounded read-only tool. No provider keys or trip history sent to retrieval."""
from datetime import date
import os
from app.venue_rules import DOCS, calendar, current
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()
#: The retrieval service (deploy/compose.yaml). Unreachable means the tool says it cannot verify.
KNOWLEDGE_URL = os.environ.get("KNOWLEDGE_URL", "http://knowledge:8010")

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
    return lookup_checked(city, args)[0]


def lookup_checked(city, args):
    """Reviewed evidence, and the knowledge service's coverage report (or None).

    Whether the coverage check runs is decided here, per request (app/stages.py), and
    always sent explicitly: the service's own default never decides an ablation run."""
    from app import stages
    try:
        response = httpx.post(KNOWLEDGE_URL + "/search", timeout=8, trust_env=False,
                              json={**args.model_dump(mode="json"), "city":city,
                                    "coverage": stages.current().coverage})
        response.raise_for_status()
        body = response.json()
        report = body.get("coverage")
        return reviewed_results(body["results"],city,args.visit), report if isinstance(report, dict) else None
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Knowledge service unavailable") from exc

@router.post("/api/knowledge")
def search(req: Request):
    results = lookup(req.city,req)
    return {"results":results,"reason":None if results else "No reliable matching Tokyo records"}


#: What the assistant is told when the coverage check found a gap. Plain instructions,
#: keyed by the kind of fact, so the reply says what it could not verify.
_KIND = {"price": "the price", "hours": "the opening hours", "closure": "whether it is open that day",
         "booking": "the booking or ticket-buying rules", "duration": "the travel time",
         "direct": "whether there is a direct (no-transfer) route", "dynamic": "the event, exhibition or animal asked about",
         "height": "the height", "rule": "the rule asked about",
         "access": "the accessibility details (wheelchair, pram, lifts, steps)",
         "lend": "whether wheelchairs or prams can be borrowed there",
         "exists": "whether that thing is there"}


def coverage_note(report):
    """One instruction for the model from a coverage report, or None."""
    if not report:
        return None
    if report.get("unknown_entities"):
        names = "、".join(report["unknown_entities"])
        return (f"No reviewed record is about {names}. Do not answer about it from a similarly named "
                f"place; say you cannot verify anything about {names}.")
    if report.get("reason") == "entity_mismatch":
        return ("No reviewed record about the place asked about covers this; records about Tokyo "
                "in general or about other places do not answer it. Say you cannot verify it for that place.")
    if report.get("reason") == "relation_unverified":
        return ("No reviewed record covers this route from one end to the other. Say you cannot "
                "verify the connection or its travel time; do not infer it from records about one end.")
    gaps = [_KIND.get(k, k) for k in report.get("uncovered") or []]
    if gaps:
        return ("The evidence does not state " + " or ".join(gaps) +
                ". Say you could not verify that part; answer only what the evidence states.")
    return None

from app.metrics import LOOKUPS


#: Searches per assistant turn. Evaluation showed turns spending 13 searches checking
#: each stop's hours one by one; validate_itinerary and get_opening_hours do that in one call.
SEARCHES_PER_TURN = 6


def tool(session, args):
    session.searched = True
    key = " ".join(args.query.lower().split()) + "|" + str(args.visit or "")
    lookups = getattr(session, "lookups", None)
    if lookups is not None:
        if key in lookups:
            return {**lookups[key], "note": "Same search as earlier this turn; same evidence."}
        if len(lookups) >= SEARCHES_PER_TURN:
            from app.agent.tools import ToolError
            raise ToolError(f"{SEARCHES_PER_TURN} knowledge searches already this turn.", "search_limit")
    result = _search(session, args)
    if lookups is not None:
        lookups[key] = result
    return result


def _search(session, args):
    try:
        rows, report = lookup_checked(session.request.city, args)
    except HTTPException:
        LOOKUPS.labels("unavailable").inc()
        return {"evidence": [], "reason":"Knowledge service unavailable. Say you cannot verify."}
    evidence = []
    for row in rows:
        key = row["id"]
        if key not in session.sources:
            # The fact travels with its source so a reply's cited numbers can be checked
            # against what was actually retrieved (evaluation/agent_v2).
            session.sources[key] = {k:row[k] for k in ("title","source","checked","fact")}
        evidence.append({"ref":list(session.sources).index(key)+1, "fact":row["fact"],
                         "place":row["place"],"visit_status":row.get("visit_status"),"visit_hours":row.get("visit_hours")})
    note = coverage_note(report)
    if not evidence:
        LOOKUPS.labels("uncovered" if note else "empty").inc()
        return {"evidence": [], "reason": note or "No reliable evidence. Do not guess."}
    LOOKUPS.labels("evidence").inc()
    return {"evidence":evidence, "coverage": note} if note else {"evidence":evidence}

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
