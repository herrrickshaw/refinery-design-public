"""Queries on the refinery database: per-refinery summary and a Nelson complexity index computed from the unit capacities."""
from __future__ import annotations

import sqlite3

from ..complexity import nelson_complexity
from ..properties import BBL_M3

GROUPS = {
    "cdu": ("CDU",), "vdu": ("VDU",), "fcc": ("FCC",), "hcu": ("HCU_DISTILLATE", "HCU_GASOIL", "HCU_RESID"),
    "coker": ("COKER_DELAYED", "COKER_FLUID", "THERMAL_OTHER"), "visbreaker": ("VISBREAKER",), "reformer": ("REFORMER_HP", "REFORMER_LP"),
    "hds": ("HDS_NAPHTHA", "HDS_GASOLINE", "HDS_KERO_JET", "HDS_DIESEL", "HDS_OTHER_DISTILLATE", "HDS_HEAVY_GASOIL", "HDS_RESID", "HDS_OTHER"),
    "alkylation": ("ALKYLATION",), "isomerization": ("ISOMERIZATION_C4", "ISOMERIZATION_C5C6"), "aromatics": ("AROMATICS",), "lubes": ("LUBES",),
    "asphalt": ("ASPHALT",), "sda": ("SDA",),
}
GROUPS_T = {"cdu": ("CDU_T",), "fcc": ("FCC_INDIA",), "coker": ("THERMAL_COKER_T",), "reformer": ("REFORMER_T",),
            "hds": ("HDS_VGO", "HDS_DIESEL_T", "HDS_NAPHTHA_T")}


def _sum(conn, rid: str, codes, basis: str, source_id: str | None = None):
    q = (f"SELECT SUM(value), COUNT(*) FROM unit_capacity WHERE refinery_id=? AND horizon='current' AND basis=? AND unit_type IN ({','.join('?' * len(codes))})"
         + (" AND source_id=?" if source_id else ""))
    v, n = conn.execute(q, (rid, basis, *codes, *([source_id] if source_id else []))).fetchone()
    return v if n else None


def nelson_from_units(u: dict) -> float | None:
    """Nelson complexity index from a unit dict in the summary's keys (feed capacities in the CDU's unit); None without a CDU."""
    cdu = u.get("cdu")
    if not cdu:
        return None
    units = {"vacuum": u.get("vdu") or 0.0, "thermal": (u.get("coker") or 0.0) + (u.get("visbreaker") or 0.0), "hydrorefining": u.get("hds") or 0.0,
             "reforming": u.get("reformer") or 0.0, "fcc": u.get("fcc") or 0.0, "hydrocracking": u.get("hcu") or 0.0, "alkylation": u.get("alkylation") or 0.0,
             "aromatics_isomerisation": (u.get("aromatics") or 0.0) + (u.get("isomerization") or 0.0), "lubes": u.get("lubes") or 0.0, "asphalt": u.get("asphalt") or 0.0}
    return nelson_complexity(cdu, units)


def us_summary(conn: sqlite3.Connection, source_id: str = "EIA-820-2026") -> list[dict]:
    """One row per refinery with stream-day capacities (bbl/d) of the main unit groups, conversion ratio and computed NCI."""
    out = []
    for rid, name, op, area, region, status in conn.execute("SELECT refinery_id,name,operator,admin_area,region,status FROM refineries WHERE country='US' ORDER BY refinery_id"):
        u = {k: _sum(conn, rid, codes, "stream_day", source_id) for k, codes in GROUPS.items()}
        conv = sum((u[k] or 0.0) for k in ("fcc", "hcu", "coker"))
        out.append({"refinery_id": rid, "name": name, "operator": op, "state": area, "region": region, "status": status, **u,
                    "conversion_ratio": (conv / u["cdu"]) if u["cdu"] else None, "nci": nelson_from_units(u)})
    return out


def country_totals(conn: sqlite3.Connection, unit_type: str, basis: str) -> dict:
    return {c: v for c, v in conn.execute("SELECT r.country, SUM(c.value) FROM unit_capacity c JOIN refineries r USING(refinery_id) WHERE c.unit_type=? AND c.basis=? AND c.horizon='current' GROUP BY r.country", (unit_type, basis))}


def bbl_per_d_from_t_per_yr(t_per_yr: float, density_kg_m3: float = 870.0) -> float:
    """Approximate barrels per day from tonnes per year for a crude of the given density (default: the repo's illustrative 870 kg/m3)."""
    return t_per_yr * 1000.0 / density_kg_m3 / BBL_M3 / 365.0


GRADE_RANK = {"A": 0, "B": 1, "C": 2}


def preferred_capacity(conn: sqlite3.Connection, refinery_id: str, unit_type: str, basis: str) -> tuple | None:
    """The value to use when several sources report the same unit: highest source grade first, then the latest ``as_of``.  Returns (value, unit, source_id, as_of) or None.
    No value is ever overwritten in the database; this only chooses."""
    rows = conn.execute("""SELECT c.value, c.unit, c.source_id, c.as_of, s.grade FROM unit_capacity c JOIN sources s USING(source_id)
        WHERE c.refinery_id=? AND c.unit_type=? AND c.basis=? AND c.horizon='current'""", (refinery_id, unit_type, basis)).fetchall()
    if not rows:
        return None
    best = sorted(rows, key=lambda r: (GRADE_RANK[r[4]], tuple(-ord(ch) for ch in r[3])))[0]
    return best[:4]
