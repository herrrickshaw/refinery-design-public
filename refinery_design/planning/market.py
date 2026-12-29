"""Market and plant inputs for the planning LP: prices, demand, blending limits, unit capacities.

**Every number in :class:`SeasonalParams` is an ILLUSTRATIVE, UNSOURCED default** (labelled ``STATUS``): the seasonal *shape* and the
crack levels are placeholders so the optimiser can be exercised.  Replace them with market data (PPAC, Argus, EIA, ...; see
``docs/TRADING_AND_PRICING_SOURCES.md``) or calibrate with ``grm.calibrate_deck``.  Only the structure is the model's claim.

Prices are carried in USD/t inside :class:`Market` (the LP is in tonnes); crude is USD/bbl.  ``seasonal_markets`` converts product
cracks (USD/bbl over Brent, the way the repo's ``grm.PriceDeck`` states them) with the densities in ``PRODUCT_DENSITY_KG_M3``.
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field

from ..grm import DEFAULT_CRACKS_USD_BBL, DEFAULT_FRAC_OF_CRUDE_PER_BBL, DEFAULT_PETCOKE_FRAC_OF_CRUDE_USD_T, POOL_DENSITY
from ..properties import BBL_M3
from .yields import CrudeYield

STATUS = "ILLUSTRATIVE - UNSOURCED (shape only, not fitted to data)"
PRODUCTS = ("lpg", "naphtha", "gasoline", "jet", "diesel", "fuel_oil", "petcoke")
# kg/m3 used only to turn USD/bbl into USD/t; LPG, gasoline, diesel, slurry from grm.POOL_DENSITY, others illustrative
PRODUCT_DENSITY_KG_M3 = {"lpg": POOL_DENSITY["lpg"], "naphtha": 700.0, "gasoline": POOL_DENSITY["gasoline_range"], "jet": 800.0,
                         "diesel": POOL_DENSITY["middle_distillate"], "fuel_oil": POOL_DENSITY["slurry"]}


def usd_bbl_to_usd_t(usd_bbl: float, density_kg_m3: float) -> float:
    return usd_bbl / (BBL_M3 * density_kg_m3 / 1000.0)


def _cos(month: int, peak_month: int) -> float:
    return math.cos(2.0 * math.pi * (month - peak_month) / 12.0)


@dataclass(frozen=True)
class SeasonalParams:
    status: str = STATUS
    brent_usd_bbl: float = 80.0
    differential_anchor: dict = field(default_factory=dict)   # {crude key: volume weight}: differentials are re-centred so this slate costs exactly the benchmark
    brent_by_month: dict = field(default_factory=dict)   # month number -> benchmark USD/bbl; overrides brent_usd_bbl for that month
    gasoline_crack_usd_bbl: float = DEFAULT_CRACKS_USD_BBL["gasoline_range"]       # repo's illustrative deck
    distillate_crack_usd_bbl: float = DEFAULT_CRACKS_USD_BBL["middle_distillate"]
    naphtha_crack_offset: float = -5.0       # naphtha crack = gasoline crack + this
    jet_crack_offset: float = 1.0            # jet crack = distillate crack + this
    gasoline_crack_amp: float = 0.25         # fractional swing, peak in northern summer (July)
    distillate_crack_amp: float = 0.25       # peak in January
    gasoline_demand_amp: float = 0.10
    distillate_demand_amp: float = 0.10
    butane_cap_mid: float = 0.04             # max butane share of gasoline pool: mid-year value ...
    butane_cap_amp: float = 0.02             # ... winter high (RVP allows more), summer low
    gravity_premium_usd_bbl_per_api: float = 0.15
    sulfur_discount_usd_bbl_per_wtpct: float = 1.5
    demand_headroom: float = 1.10            # demand cap = headroom x reference production x seasonal index
    contract_min_frac: float = 0.60          # term-contract floor as a fraction of the demand cap (light products)
    import_premium_usd_t: float = 30.0
    import_cap_frac: float = 0.30            # of the contract floor
    inventory_days: float = 10.0             # tank room per product, days of reference production
    carry_frac_per_month: float = 0.008      # cost of holding stock, fraction of product value per month
    crude_avail_frac: float = 0.60           # per-grade availability, fraction of CDU monthly capacity


@dataclass(frozen=True)
class Capacity:
    cdu_kbd: float
    util_min: float
    util_max: float
    fcc_t_per_day: float
    coker_t_per_day: float
    hdt_t_per_day: float
    h2s_t_per_day: float | None = None      # sulfur to the amine/sulfur-recovery train, t S/day; None = no limit (see planning/sulfur.py)


@dataclass(frozen=True)
class Specs:
    diesel_sulfur_ppm: float = 10.0          # blend limit (input; set to the market's grade)
    treated_sulfur_ppm: float = 8.0          # product sulfur of hydrotreated diesel-range stream
    naphtha_max_frac_of_gasoline: float = 0.30   # octane limit with no reformer in the model (illustrative)
    lco_max_frac_of_diesel: float = 0.25     # cetane limit (illustrative)
    butane_fraction_of_lpg: float = 0.40     # butane available for gasoline blending (illustrative)
    hdt_opex_usd_t: float = 6.0              # hydrotreating opex excluding hydrogen (illustrative)
    h2_usd_kg: float = 2.0                   # hydrogen cost (illustrative)
    opex_usd_bbl: float = 0.0                # variable opex; 0 keeps the objective on the GRM definition
    fuel_loss_pct: float | None = None       # None -> grm.UNMODELLED_FUEL_LOSS_PCT
    h2s_other_frac: float = 0.0              # share of crude sulfur turned to H2S in units the LP does not model (ASSUMPTION; 0 = modelled hydrotreaters only)


@dataclass(frozen=True)
class Market:
    label: str
    days: int
    crude_usd_bbl: dict            # grade key -> USD/bbl delivered
    prices_usd_t: dict             # product -> USD/t
    demand_cap_t: dict
    contract_min_t: dict
    import_premium_usd_t: float
    import_cap_t: dict
    butane_cap_frac: float
    inventory_cap_t: dict
    carry_frac: float
    crude_avail_kbbl: dict
    month: int = 0


def crude_differential(y: CrudeYield, p: SeasonalParams) -> float:
    """Illustrative differential to Brent from gravity and sulfur (replace with market differentials)."""
    return p.gravity_premium_usd_bbl_per_api * (y.api - 35.0) - p.sulfur_discount_usd_bbl_per_wtpct * y.sulfur_wt


def reference_supply_t_per_day(yields: list[CrudeYield], cdu_kbd: float, mode: str = "gasoline", basis: str = "mean") -> dict:
    """Product supply at full CDU rate, full conversion (t/day): ``basis="mean"`` an equal-weight slate, ``"max"`` the best single crude
    for each product (a ceiling no slate beats, used to size demand so the market does not cap the plant by construction)."""
    if basis not in ("mean", "max"):
        raise ValueError("basis must be 'mean' or 'max'")
    out = {p: 0.0 for p in PRODUCTS}
    for y in yields:
        for p, v in y.products_per_kbbl(mode).items():
            if p in out:
                out[p] = out[p] + v * cdu_kbd / len(yields) if basis == "mean" else max(out[p], v * cdu_kbd)
    return out


def default_capacity(yields: list[CrudeYield], cdu_kbd: float = 200.0, util_min: float = 0.60, util_max: float = 1.00,
                     conversion_headroom: float = 1.05, hdt_headroom: float = 1.10) -> Capacity:
    """Unit capacities sized from the slate's average VGO, vacuum residue and diesel-pool flows at the CDU rate (illustrative design basis)."""
    n = len(yields)
    vgo = sum(y.vgo for y in yields) / n * cdu_kbd
    vr = sum(y.vr for y in yields) / n * cdu_kbd
    pool = reference_supply_t_per_day(yields, cdu_kbd)["diesel"]
    return Capacity(cdu_kbd, util_min, util_max, conversion_headroom * vgo, conversion_headroom * vr, hdt_headroom * pool)


def seasonal_markets(yields: list[CrudeYield], year: int, months: list[int], cap: Capacity,
                     p: SeasonalParams = SeasonalParams(), reference: list[CrudeYield] | None = None, demand_basis: str = "mean") -> list[Market]:
    """One :class:`Market` per calendar month in ``months``: seasonal cracks, demand, butane cap and crude differentials.

    ``reference`` fixes the slate that sizes demand and tank room (default: ``yields``); pass the pilot slate when scaling up so the plant and
    the market stay the same and only the crude choice grows.  ``demand_basis="max"`` sizes demand on the best-case production of each product
    (see :func:`reference_supply_t_per_day`) so a wider slate is not capped by a demand level built from a narrower one."""
    ref = reference_supply_t_per_day(reference or yields, cap.cdu_kbd, basis=demand_basis)
    by_key = {y.key: y for y in list(yields) + list(reference or [])}
    shift = sum(w * crude_differential(by_key[k], p) for k, w in p.differential_anchor.items()) if p.differential_anchor else 0.0
    out = []
    for m in months:
        days = calendar.monthrange(year, m)[1]
        brent = p.brent_by_month.get(m, p.brent_usd_bbl)
        g_crack = p.gasoline_crack_usd_bbl * (1.0 + p.gasoline_crack_amp * _cos(m, 7))
        d_crack = p.distillate_crack_usd_bbl * (1.0 + p.distillate_crack_amp * _cos(m, 1))
        bbl = {"gasoline": brent + g_crack, "naphtha": brent + g_crack + p.naphtha_crack_offset,
               "diesel": brent + d_crack, "jet": brent + d_crack + p.jet_crack_offset,
               "lpg": DEFAULT_FRAC_OF_CRUDE_PER_BBL["lpg"] * brent,
               "fuel_oil": DEFAULT_FRAC_OF_CRUDE_PER_BBL["slurry"] * brent}
        prices = {k: usd_bbl_to_usd_t(v, PRODUCT_DENSITY_KG_M3[k]) for k, v in bbl.items()}
        prices["petcoke"] = DEFAULT_PETCOKE_FRAC_OF_CRUDE_USD_T * usd_bbl_to_usd_t(brent, 870.0)
        idx = {"gasoline": 1.0 + p.gasoline_demand_amp * _cos(m, 7), "naphtha": 1.0, "diesel": 1.0 + p.distillate_demand_amp * _cos(m, 1),
               "jet": 1.0, "lpg": 1.0, "fuel_oil": 1.0, "petcoke": 1.0}
        demand = {k: p.demand_headroom * ref[k] * days * idx[k] for k in PRODUCTS}
        floor = {k: (p.contract_min_frac * demand[k] if k in ("lpg", "gasoline", "jet", "diesel") else 0.0) for k in PRODUCTS}
        imp_cap = {k: p.import_cap_frac * floor[k] for k in PRODUCTS}
        inv_cap = {k: p.inventory_days * ref[k] for k in PRODUCTS}
        butane = p.butane_cap_mid + p.butane_cap_amp * _cos(m, 1)
        crude = {y.key: brent + crude_differential(y, p) - shift for y in yields}
        avail = {y.key: p.crude_avail_frac * cap.cdu_kbd * days for y in yields}
        out.append(Market(f"{year}-{m:02d}", days, crude, prices, demand, floor, p.import_premium_usd_t, imp_cap, butane, inv_cap,
                          p.carry_frac_per_month, avail, m))
    return out
