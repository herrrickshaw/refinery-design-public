"""Indian refineries from data already in this repo (``data/india_companies.json``, compiled from PPAC and company reports) plus unit nameplates for Paradip.

CDU capacity: the latest installed capacity in the file for each refinery, as published (million tonnes per year, stored in t/yr).  FCC units: the ``fcc_units``
records that carry a capacity (million tonnes per year); planned and commissioning units are stored with horizon 'planned'.  Paradip: unit nameplates read from
IOCL's On-Site Emergency Plan (grade A, via this project's Paradip validation) and the OGJ commissioning report (grade B); both are kept, so disagreement is visible.
"""
from __future__ import annotations

import json
from pathlib import Path

from .units import slug

_DATA = Path(__file__).resolve().parent.parent / "data"
SRC_PPAC = "IN-PPAC-COMPILED"
SRC_OSEP = "IOCL-PARADIP-OSEP"
SRC_OGJ = "OGJ-PARADIP-2016"

SOURCES = [
    dict(source_id=SRC_PPAC, title="PPAC installed refining capacity by refinery and company FCC unit records, as compiled in refinery_design/data/india_companies.json",
         grade="B", publisher="Petroleum Planning & Analysis Cell (PPAC), MoPNG, via this repository's research pass of 2026-09-21",
         url="https://ppac.gov.in/", licence="Government of India publication; values compiled with source ids in india_companies.json", retrieved="2026-09-21",
         notes="Capacities are installed capacity on 1 April of the stated fiscal year (million tonnes per year)."),
    dict(source_id=SRC_OSEP, title="IOCL Paradip On-Site Emergency Plan, section 1.2 Major Units (PDF p.4)", grade="A", publisher="Indian Oil Corporation Ltd (hosted by Jagatsinghpur district)",
         url="https://jagatsinghpur.odisha.gov.in/sites/default/files/2023-05/2021033030.pdf", licence="Public document; no open licence stated", retrieved="2026-11-11",
         notes="Read by this project's Paradip P&ID validation (process-safety-design-toolkit docs/pid/validation/REFINERY_comparisons.csv, grade A rows)."),
    dict(source_id=SRC_OGJ, title="Oil & Gas Journal, Indian Oil commissions Paradip refinery", grade="B", publisher="Oil & Gas Journal",
         url="https://www.ogj.com/refining-processing/refining/operations/article/17246528/indian-oil-commissions-paradip-refinery", licence="Publisher's copyright; facts only",
         retrieved="2026-09-01", notes="Unit capacities as in refinery_design/benchmarks.py (unambiguous entries only)."),
]

# (unit_type, Mt/yr, note) - Mt/yr as published in each source
PARADIP_OSEP = [("CDU_T", 15.0, "AVU nameplate (15,000 kt/yr)"), ("THERMAL_COKER_T", 4.4, "DCU nameplate, unit 030"), ("FCC_INDIA", 4.17, "FCC INDMAX nameplate, unit 023"),
                ("HDS_VGO", 5.4, "VGOHT nameplate, units 020-022"), ("HDS_DIESEL_T", 5.2, "DHDT nameplate, units 013-015"), ("HDS_NAPHTHA_T", 3.96, "NHT nameplate, unit 040")]
PARADIP_OGJ = [("CDU_T", 15.0, "AVU"), ("FCC_INDIA", 4.2, "FCC"), ("THERMAL_COKER_T", 4.1, "thermal (coker)"), ("REFORMER_T", 2.9, "reforming"), ("HDS_NAPHTHA_T", 3.9, "naphtha hydrotreater")]


def refinery_id(rec_id: str) -> str:
    return "IN/" + slug(rec_id)


def _fy_start(fy: str) -> str:
    return f"{fy.split('-')[0]}-04-01"


def load(path: Path | None = None) -> tuple[list[dict], list[dict]]:
    d = json.loads((path or _DATA / "india_companies.json").read_text())
    refs, caps = [], []
    for r in d["refineries"]:
        rid = refinery_id(r["id"])
        refs.append({"refinery_id": rid, "name": r["name"], "operator": r["company"], "owner": r["company"], "country": "IN", "admin_area": None, "region": None,
                     "district": None, "status": "operating", "commissioned_year": r.get("commissioned") if isinstance(r.get("commissioned"), int) else None,
                     "latitude": None, "longitude": None, "source_id": SRC_PPAC, "notes": ""})
        series = {fy: v for fy, v in (r.get("capacity_mmtpa") or {}).items() if isinstance(v, dict) and v.get("value")}
        if series:
            fy = max(series)
            caps.append({"refinery_id": rid, "unit_type": "CDU_T", "value": series[fy]["value"] * 1e6, "unit": "t/yr", "basis": "annual", "horizon": "current",
                         "as_of": _fy_start(fy), "source_id": SRC_PPAC, "status": "operating", "note": f"installed capacity FY{fy}"})
        for u in r.get("fcc_units") or []:
            if u.get("capacity"):
                planned = u.get("status") in ("planned", "commissioning")
                caps.append({"refinery_id": rid, "unit_type": "FCC_INDIA", "value": u["capacity"] * 1e6, "unit": "t/yr", "basis": "annual",
                             "horizon": "planned" if planned else "current", "as_of": d["research_date"], "source_id": SRC_PPAC, "status": u.get("status"),
                             "note": f"{u.get('unit')} ({u.get('kind')}), year {u.get('year')}"})
    pid = refinery_id("IOCL/Paradip")
    for src, rows, as_of in ((SRC_OSEP, PARADIP_OSEP, "2023-05-01"), (SRC_OGJ, PARADIP_OGJ, "2016-02-01")):
        for code, mt, note in rows:
            caps.append({"refinery_id": pid, "unit_type": code, "value": mt * 1e6, "unit": "t/yr", "basis": "annual", "horizon": "current", "as_of": as_of,
                         "source_id": src, "status": "operating", "note": note})
    return refs, caps
