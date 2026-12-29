"""Parser for the EIA Refinery Capacity Report individual-refinery file (Form EIA-820, long format).

Input: an iterable of dicts with the columns CORPORATION, SURVEY, PERIOD, COMPANY_NAME, RDIST_LABEL, STATE_NAME, SITE, PADD, PRODUCT, SUPPLY, QUANTITY (the layout of
``refcap26.xlsx``).  Output: refinery records and capacity records ready for the database.  Nothing is dropped silently: unmapped labels raise.
Units: barrels per day (stream or calendar day as the SUPPLY text says), except hydrogen (MMcf/d) and sulfur (short tons/d).
Licence: U.S. Energy Information Administration publication, public domain; cite EIA.
"""
from __future__ import annotations

from .units import EIA_CDU_PRODUCT, EIA_PRODUCT, UNIT_TYPES, eia_supply, slug

REQUIRED = ("CORPORATION", "COMPANY_NAME", "RDIST_LABEL", "STATE_NAME", "SITE", "PADD", "PRODUCT", "SUPPLY", "QUANTITY", "PERIOD")
SOURCE_ID = "EIA-820-2026"


def refinery_id(row: dict) -> str:
    return f"US/{slug(row['COMPANY_NAME'])}/{slug(row['SITE'])}/{slug(row['STATE_NAME'])}"


def parse(rows, as_of: str = "2026-01-01") -> tuple[list[dict], list[dict]]:
    refs: dict[str, dict] = {}
    caps: list[dict] = []
    for r in rows:
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            raise ValueError(f"missing columns {missing}")
        rid = refinery_id(r)
        refs.setdefault(rid, {"refinery_id": rid, "name": str(r["SITE"]).title(), "operator": r["COMPANY_NAME"], "owner": r["CORPORATION"], "country": "US",
                              "admin_area": r["STATE_NAME"], "region": f"PADD {r['PADD']}", "district": r["RDIST_LABEL"], "status": "operable",
                              "commissioned_year": None, "latitude": None, "longitude": None, "source_id": SOURCE_ID, "notes": ""})
        prod = r["PRODUCT"]
        if prod in EIA_CDU_PRODUCT:
            code = EIA_CDU_PRODUCT[prod]
        elif prod in EIA_PRODUCT:
            code = EIA_PRODUCT[prod]
        else:
            raise ValueError(f"unmapped EIA PRODUCT label: {prod!r}")
        basis, horizon = eia_supply(str(r["SUPPLY"]))
        if prod == "TOTAL OPER CAP (PROJECTED, NEXT YEAR)":
            horizon = "next_year"
        q = r["QUANTITY"]
        if q is None or q <= 0:
            raise ValueError(f"non-positive capacity for {rid} {prod}: {q!r}")
        caps.append({"refinery_id": rid, "unit_type": code, "value": float(q), "unit": UNIT_TYPES[code][2], "basis": basis, "horizon": horizon,
                     "as_of": as_of, "source_id": SOURCE_ID, "status": "operable", "note": ""})
    for rid, rec in refs.items():
        idle = [c for c in caps if c["refinery_id"] == rid and c["unit_type"] == "CDU_IDLE"]
        op = [c for c in caps if c["refinery_id"] == rid and c["unit_type"] == "CDU_OPERATING"]
        total = [c for c in caps if c["refinery_id"] == rid and c["unit_type"] == "CDU"]
        rec["status"] = ("idle" if idle and not op else "partly idle" if idle else "operating" if op else "no crude unit" if not total else "operable")
    return list(refs.values()), caps
