"""Freshness of the reviewed catalog on the same Tokyo clock as retrieval."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


def snapshot(rows, day=None):
    today = day or datetime.now(ZoneInfo("Asia/Tokyo")).date()
    active = [r for r in rows if r["checked"] <= today.isoformat() < r["expires"]]
    return {
        "total": len(rows),
        "active": len(active),
        "expired": sum(r["expires"] <= today.isoformat() for r in rows),
        "due": sum(r["expires"] <= (today + timedelta(days=30)).isoformat() for r in active),
        "ratio": len(active) / len(rows) if rows else 0,
    }
