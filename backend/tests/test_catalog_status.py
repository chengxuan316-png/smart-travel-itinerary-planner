from datetime import date
from app.catalog_status import snapshot


def test_catalog_boundaries():
    rows = [dict(checked="2026-12-01", expires=day)
            for day in ("2026-12-15", "2027-01-14", "2027-01-15")]
    rows.append(dict(checked="2027-01-01", expires="2027-01-10"))
    assert snapshot(rows, date(2026,12,15)) == dict(total=4, active=2, expired=1, due=1, ratio=.5)
    assert snapshot([], date(2026,12,15))["ratio"] == 0
