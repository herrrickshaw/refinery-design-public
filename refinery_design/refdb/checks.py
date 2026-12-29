"""Consistency checks on the refinery database.  Each returns :class:`~refinery_design.planning.checks.Check` objects; ``assert_all`` raises on any failure.

The EIA reconciliation compares the database against the totals the publication itself prints (Table 1), so a parsing or mapping slip shows up as a failed check.
Thresholds that describe a *statistic* (not an identity) are stated with their reason where they are set.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

from ..planning.checks import Check, assert_all  # noqa: F401  (re-exported)
from .query import us_summary

_DATA = Path(__file__).resolve().parent.parent / "data"


ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}
# Rules for statistical checks were first written as guesses, then revised after the first build showed what the real data look like (see docs/REFINERY_DATABASE.md):
FEW_EXCEPTIONS = 0.05        # a check on a statistic may have up to 5% exceptions, and the exceptions are listed
STREAM_CAL_MEDIAN_TOL = 0.005
GROSS_DISAGREEMENT = 0.25    # sources disagreeing by more than this are inconsistent (unit confusion shows up as a factor of 2 or more); smaller gaps are listed


def published_totals() -> dict:
    return json.loads((_DATA / "refdb_eia_published_totals_2026.json").read_text())


def check_integrity(conn: sqlite3.Connection) -> list[Check]:
    q = lambda s: conn.execute(s).fetchone()[0]
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    return [
        Check("no orphan foreign keys", not fk, float(len(fk)), 0.0),
        Check("every refinery has at least one capacity row", q("SELECT COUNT(*) FROM refineries r WHERE NOT EXISTS (SELECT 1 FROM unit_capacity c WHERE c.refinery_id=r.refinery_id)") == 0,
              float(q("SELECT COUNT(*) FROM refineries r WHERE NOT EXISTS (SELECT 1 FROM unit_capacity c WHERE c.refinery_id=r.refinery_id)")), 0.0),
        Check("every capacity value is positive and finite", q("SELECT COUNT(*) FROM unit_capacity WHERE value <= 0") == 0 and
              all(math.isfinite(v) for (v,) in conn.execute("SELECT value FROM unit_capacity")), 0.0, 0.0),
        Check("every source has a grade and a title", q("SELECT COUNT(*) FROM sources WHERE grade IS NULL OR title = ''") == 0, 0.0, 0.0),
        Check("every unit type used is defined", q("SELECT COUNT(*) FROM unit_capacity WHERE unit_type NOT IN (SELECT unit_type FROM unit_types)") == 0, 0.0, 0.0),
        Check("unit of measure agrees with the unit-type default (bbl/d, t/yr, MMcf/d, short tons/d)",
              q("SELECT COUNT(*) FROM unit_capacity c JOIN unit_types t USING(unit_type) WHERE c.unit <> t.default_unit") == 0,
              float(q("SELECT COUNT(*) FROM unit_capacity c JOIN unit_types t USING(unit_type) WHERE c.unit <> t.default_unit")), 0.0),
    ]


def _cdu_by(conn, basis: str, field: str, where: str = "") -> dict:
    return {k: v for k, v in conn.execute(
        f"SELECT {field}, SUM(c.value) FROM unit_capacity c JOIN refineries r USING(refinery_id) WHERE c.unit_type=? AND c.basis=? AND c.horizon='current' AND r.country='US' {where} GROUP BY {field}",
        ("CDU", basis))}


def check_eia_reconciliation(conn: sqlite3.Connection, pub: dict | None = None) -> list[Check]:
    pub = pub or published_totals()
    out = []
    n = conn.execute("SELECT COUNT(*) FROM refineries WHERE country='US'").fetchone()[0]
    out.append(Check("US refinery count equals EIA Table 1", n == pub["us"]["refineries"], float(n - pub["us"]["refineries"]), 0.0))
    idle = conn.execute("SELECT COUNT(*) FROM refineries WHERE country='US' AND status = 'idle'").fetchone()[0]
    out.append(Check("US idle refinery count equals EIA Table 1", idle == pub["us"]["idle"], float(idle - pub["us"]["idle"]), 0.0))
    for basis, key in (("calendar_day", "cdu_calendar_day"), ("stream_day", "cdu_stream_day")):
        by = _cdu_by(conn, basis, "r.region")
        tot = sum(by.values())
        out.append(Check(f"US crude capacity ({basis}) equals EIA Table 1 total", abs(tot - pub["us"][key][0]) < 0.5, tot - pub["us"][key][0], 0.5))
        for padd, p in pub["padd"].items():
            v = by.get(f"PADD {ROMAN[padd]}", 0.0)
            out.append(Check(f"PADD {padd} crude capacity ({basis}) equals EIA Table 1", abs(v - p[key][0]) < 0.5, v - p[key][0], 0.5))
        op = sum(v for (v,) in conn.execute("SELECT SUM(value) FROM unit_capacity WHERE unit_type='CDU_OPERATING' AND basis=? AND horizon='current'", (basis,)) if v)
        out.append(Check(f"US operating crude capacity ({basis}) equals EIA Table 1", abs(op - pub["us"][key][1]) < 0.5, op - pub["us"][key][1], 0.5))
    for padd, p in pub["padd"].items():
        k = conn.execute("SELECT COUNT(*) FROM refineries WHERE country='US' AND region=?", (f"PADD {ROMAN[padd]}",)).fetchone()[0]
        out.append(Check(f"PADD {padd} refinery count equals EIA Table 1", k == p["refineries"], float(k - p["refineries"]), 0.0))
    return out


def check_cdu_identities(conn: sqlite3.Connection) -> list[Check]:
    """Operating + idle = total operable, per refinery and basis (identity), and the stream/calendar relation EIA states (statistic)."""
    rows = conn.execute("""SELECT t.refinery_id, t.basis, t.value, COALESCE(o.value,0), COALESCE(i.value,0)
        FROM unit_capacity t LEFT JOIN unit_capacity o ON o.refinery_id=t.refinery_id AND o.basis=t.basis AND o.horizon='current' AND o.unit_type='CDU_OPERATING'
        LEFT JOIN unit_capacity i ON i.refinery_id=t.refinery_id AND i.basis=t.basis AND i.horizon='current' AND i.unit_type='CDU_IDLE'
        WHERE t.unit_type='CDU' AND t.horizon='current' AND t.source_id='EIA-820-2026'""").fetchall()
    bad = [r for r in rows if abs(r[2] - r[3] - r[4]) > 0.5]
    out = [Check("operating + idle crude capacity = total operable, every refinery and basis", not bad, float(len(bad)), 0.0, "; ".join(f"{r[0]} {r[1]}" for r in bad[:3]))]
    pairs = conn.execute("""SELECT c.refinery_id, c.value, s.value FROM unit_capacity c JOIN unit_capacity s ON s.refinery_id=c.refinery_id AND s.unit_type='CDU' AND s.horizon='current'
        AND s.basis='stream_day' WHERE c.unit_type='CDU' AND c.horizon='current' AND c.basis='calendar_day'""").fetchall()
    ratios = [(c / s, rid) for rid, c, s in pairs]
    outside = [(round(r, 3), rid) for r, rid in ratios if not 0.8 < r <= 1.0]
    med = sorted(r for r, _ in ratios)[len(ratios) // 2] if ratios else 0.0
    out.append(Check("calendar-day / stream-day crude capacity: at most 5% of refineries outside (0.8, 1.0], exceptions listed", len(outside) <= FEW_EXCEPTIONS * len(ratios),
                     len(outside) / max(1, len(ratios)), FEW_EXCEPTIONS, f"{len(outside)} outside: {outside[:4]}"))
    out.append(Check("median calendar-day / stream-day crude capacity equals the 0.95 EIA states for imputed values", abs(med - 0.95) <= STREAM_CAL_MEDIAN_TOL, med - 0.95, STREAM_CAL_MEDIAN_TOL,
                     "values are rounded to 100 bbl, so individual ratios scatter; the median is the stable statistic"))
    return out


def check_unit_sanity(conn: sqlite3.Connection, max_exceptions_share: float = 0.05) -> list[Check]:
    """Conversion units larger than the crude unit are unusual but possible (imported feed); more than a few is a data problem.  Reported as a statistic."""
    s = us_summary(conn)
    cdu = [r for r in s if r["cdu"]]
    out = []
    for key in ("fcc", "hcu", "coker", "vdu"):
        ex = [r["refinery_id"] for r in cdu if (r[key] or 0.0) > 1.0 * r["cdu"]]
        out.append(Check(f"{key.upper()} capacity <= crude capacity in at least {100 * (1 - max_exceptions_share):.0f}% of refineries", len(ex) <= max_exceptions_share * len(cdu),
                         len(ex) / max(1, len(cdu)), max_exceptions_share, f"{len(ex)} exceptions: {', '.join(ex[:3])}"))
    nci = [r["nci"] for r in cdu if r["nci"] is not None]
    high = [r for r in cdu if r["nci"] is not None and r["nci"] > 30.0]
    out.append(Check("computed Nelson complexity index is at least 1 for every refinery with a crude unit", all(x >= 1.0 for x in nci), min(nci), 1.0))
    out.append(Check("an index above 30 occurs only where lubricants capacity is at least 10% of crude capacity (the index weights lubes 60x)",
                     all((r["lubes"] or 0.0) >= 0.10 * r["cdu"] for r in high), float(len(high)), 0.0, f"{len(high)} refineries: {[r['name'] for r in high][:4]}"))
    return out


def check_multi_source(conn: sqlite3.Connection, gross: float = GROSS_DISAGREEMENT) -> list[Check]:
    """Where several sources give the same unit of the same refinery (annual basis, current), the database keeps every value and this lists the spread.
    Gaps above ``gross`` mean a unit or scope confusion and fail; smaller gaps are reported, not hidden (e.g. Paradip coker 4.4 vs 4.1 Mt/yr)."""
    rows = conn.execute("""SELECT refinery_id, unit_type, MIN(value), MAX(value), COUNT(DISTINCT source_id) FROM unit_capacity
        WHERE horizon='current' AND basis = 'annual' GROUP BY refinery_id, unit_type HAVING COUNT(DISTINCT source_id) > 1""").fetchall()
    spreads = [(r[3] / r[2] - 1.0, r[0], r[1]) for r in rows]
    bad = [s for s in spreads if s[0] > gross]
    notable = sorted((s for s in spreads if s[0] > 0.02), reverse=True)
    return [Check(f"sources that report the same unit agree within {100 * gross:.0f}% (smaller gaps are listed)", not bad, max((s[0] for s in spreads), default=0.0), gross,
                  f"{len(rows)} unit(s) with several sources; gaps above 2%: {[(s[1], s[2], round(100 * s[0], 1)) for s in notable]}")]


def run_all(conn: sqlite3.Connection) -> list[Check]:
    return check_integrity(conn) + check_eia_reconciliation(conn) + check_cdu_identities(conn) + check_unit_sanity(conn) + check_multi_source(conn)
