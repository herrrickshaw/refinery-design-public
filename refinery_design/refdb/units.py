"""Canonical process-unit dictionary for the refinery database, and the mapping from EIA-820 labels.

One row per unit type: (code, label, category, canonical unit).  Capacities are stored in the unit the source reports, never silently converted: the ``unit`` and
``basis`` columns say what a number is (barrels per stream day vs per calendar day vs tonnes per year).  ``category`` groups units for summaries.
"""
from __future__ import annotations

import re

# code -> (label, category, default unit)
UNIT_TYPES = {
    "CDU": ("Atmospheric crude distillation, total operable", "distillation", "bbl/d"),
    "CDU_OPERATING": ("Atmospheric crude distillation, operating", "distillation", "bbl/d"),
    "CDU_IDLE": ("Atmospheric crude distillation, idle", "distillation", "bbl/d"),
    "VDU": ("Vacuum distillation", "distillation", "bbl/d"),
    "FCC": ("Catalytic cracking, fresh feed", "conversion", "bbl/d"),
    "FCC_RECYCLE": ("Catalytic cracking, recycled feed", "conversion", "bbl/d"),
    "HCU_DISTILLATE": ("Catalytic hydrocracking, distillate", "conversion", "bbl/d"),
    "HCU_GASOIL": ("Catalytic hydrocracking, gas oil", "conversion", "bbl/d"),
    "HCU_RESID": ("Catalytic hydrocracking, residual", "conversion", "bbl/d"),
    "COKER_DELAYED": ("Delayed coking", "conversion", "bbl/d"),
    "COKER_FLUID": ("Fluid coking", "conversion", "bbl/d"),
    "THERMAL_OTHER": ("Other thermal cracking (incl. gas oil)", "conversion", "bbl/d"),
    "VISBREAKER": ("Visbreaking", "conversion", "bbl/d"),
    "SDA": ("Fuels solvent deasphalting", "conversion", "bbl/d"),
    "REFORMER_HP": ("Catalytic reforming, high pressure", "upgrading", "bbl/d"),
    "REFORMER_LP": ("Catalytic reforming, low pressure", "upgrading", "bbl/d"),
    "HDS_NAPHTHA": ("Desulfurisation, naphtha / reformer feed", "treating", "bbl/d"),
    "HDS_GASOLINE": ("Desulfurisation, gasoline", "treating", "bbl/d"),
    "HDS_KERO_JET": ("Desulfurisation, kerosene and jet", "treating", "bbl/d"),
    "HDS_DIESEL": ("Desulfurisation, diesel fuel", "treating", "bbl/d"),
    "HDS_OTHER_DISTILLATE": ("Desulfurisation, other distillate", "treating", "bbl/d"),
    "HDS_HEAVY_GASOIL": ("Desulfurisation, heavy gas oil", "treating", "bbl/d"),
    "HDS_RESID": ("Desulfurisation, residual", "treating", "bbl/d"),
    "HDS_OTHER": ("Desulfurisation, other", "treating", "bbl/d"),
    "ALKYLATION": ("Alkylates production", "upgrading", "bbl/d"),
    "ISOMERIZATION_C4": ("Isomerisation, isobutane", "upgrading", "bbl/d"),
    "ISOMERIZATION_C5C6": ("Isomerisation, isopentane / isohexane", "upgrading", "bbl/d"),
    "AROMATICS": ("Aromatics production", "upgrading", "bbl/d"),
    "LUBES": ("Lubricants production", "other products", "bbl/d"),
    "ASPHALT": ("Asphalt and road oil production", "other products", "bbl/d"),
    "PETCOKE_MARKET": ("Marketable petroleum coke production", "other products", "bbl/d"),
    "HYDROGEN": ("Hydrogen production", "utilities", "MMcf/d"),
    "SULFUR": ("Sulfur recovery", "utilities", "short tons/d"),
    "FCC_INDIA": ("Catalytic cracking (any type: FCC, RFCC, INDMAX, PFCC)", "conversion", "t/yr"),
    "FCC_GENERIC": ("Catalytic cracking unit capacity as published (feed basis not stated)", "conversion", "t/yr"),
    "HDS_VGO": ("VGO hydrotreating", "treating", "t/yr"),
    "HDS_DIESEL_T": ("Diesel hydrotreating", "treating", "t/yr"),
    "HDS_NAPHTHA_T": ("Naphtha hydrotreating", "treating", "t/yr"),
    "THERMAL_COKER_T": ("Coker / thermal conversion (feed basis as published)", "conversion", "t/yr"),
    "REFORMER_T": ("Catalytic reforming (tonnes per year)", "upgrading", "t/yr"),
    "CDU_T": ("Atmospheric crude distillation (tonnes per year)", "distillation", "t/yr"),
}

# EIA-820 PRODUCT label -> unit code (CDU labels are handled separately because their SUPPLY text carries the basis)
EIA_PRODUCT = {
    "VACUUM DISTILLATION": "VDU", "CAT CRACKING: FRESH FEED": "FCC", "CAT CRACKING: RECYCLED FEED": "FCC_RECYCLE",
    "CAT HYDROCRACKING, DISTILLATE": "HCU_DISTILLATE", "CAT HYDROCRACKING, GAS OIL": "HCU_GASOIL", "CAT HYDROCRACKING, RESIDUAL": "HCU_RESID",
    "THERM CRACKING, DELAYED COKING": "COKER_DELAYED", "THERM CRACKING, FLUID COKING": "COKER_FLUID",
    "THERM CRACKING, OTHER (INCLDNG GAS OIL)": "THERMAL_OTHER", "THERM CRACKING, VISBREAKING": "VISBREAKER",
    "FUELS SOLVENT DEASPHALTING": "SDA", "CAT REFORMING: HIGH PRESSURE": "REFORMER_HP", "CAT REFORMING: LOW PRESSURE": "REFORMER_LP",
    "DESULFURIZATION, NAPHTHA/REFORMER FEED": "HDS_NAPHTHA", "DESULFURIZATION, GASOLINE": "HDS_GASOLINE",
    "DESULFURIZATION, KEROSENE AND JET": "HDS_KERO_JET", "DESULFURIZATION, DIESEL FUEL": "HDS_DIESEL",
    "DESULFURIZATION, OTHER DISTILLATE": "HDS_OTHER_DISTILLATE", "DESULFURIZATION, HEAVY GAS OIL": "HDS_HEAVY_GASOIL",
    "DESULFURIZATION, RESIDUAL": "HDS_RESID", "DESULFURIZATION, OTHER": "HDS_OTHER",
    "ALKYLATES": "ALKYLATION", "ISOMERIZATION (ISOBUTANE)": "ISOMERIZATION_C4", "ISOMERIZATION (ISOPENTANE/ISOHEXANE)": "ISOMERIZATION_C5C6",
    "AROMATICS": "AROMATICS", "LUBRICANTS": "LUBES", "ASPHALT & ROAD OIL": "ASPHALT", "PETCOKE,MARKET": "PETCOKE_MARKET",
    "HYDROGEN (MMCFD)": "HYDROGEN", "SULFUR (SHORT TONS/DAY)": "SULFUR",
}
EIA_CDU_PRODUCT = {"TOTAL OPERABLE CAPACITY": "CDU", "OPERATING CAPACITY": "CDU_OPERATING", "IDLE CAPACITY": "CDU_IDLE",
                   "TOTAL OPER CAP (PROJECTED, NEXT YEAR)": "CDU"}

CATEGORIES = ("distillation", "conversion", "upgrading", "treating", "other products", "utilities")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def eia_supply(text: str) -> tuple[str, str]:
    """(basis, horizon) from an EIA-820 SUPPLY label: 'calendar_day' or 'stream_day'; 'current' or 'next_year'."""
    t = text.lower()
    return ("calendar_day" if "calendar day" in t else "stream_day", "next_year" if "next year" in t else "current")
