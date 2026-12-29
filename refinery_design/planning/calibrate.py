"""Calibrate the planning deck's crack level to reported GRMs, the way ``grm.calibrate_deck`` does for the flowsheet.

Method.  A reference configuration (fixed slate, full conversion, FCC in gasoline mode, no optimisation) is valued at the deck's prices
over the months a reported GRM covers.  Its GRM is *exactly linear* in a scale ``s`` applied to every crack (gasoline, naphtha, distillate,
jet), so ``s = (target - GRM(0)) / (GRM(1) - GRM(0))`` is exact, with no iteration.  Only the crack *level* is fitted: the seasonal shape,
the gasoline-to-distillate ratio, crude differentials, demand and specs stay the (illustrative) deck's.

Because the benchmark is the Indian basket (already the price of a sour-weighted slate), crude differentials are re-centred on the reference slate
(``SeasonalParams.differential_anchor``) so that slate costs exactly the benchmark; otherwise the sour discount would be counted twice.

The reference slate follows PPAC's own Indian-basket formula (75.62% sour, 24.38% sweet); the assays standing in for those components are
named in ``data/grm_calibration_targets.json``.  GRM here is production-basis and before opex, as in ``grm.py``.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from ..grm import UNMODELLED_FUEL_LOSS_PCT
from ..properties import BBL_M3
from .checks import Check, recompute_supply
from .market import PRODUCT_DENSITY_KG_M3, PRODUCTS, Capacity, Market, SeasonalParams, seasonal_markets
from .model import Plan
from .yields import CrudeYield

_DATA = Path(__file__).resolve().parent.parent / "data"
CRACKED = ("gasoline", "naphtha", "diesel", "jet")


def _load(name: str) -> dict:
    return json.loads((_DATA / name).read_text())


def reference_slate() -> dict:
    return dict(_load("grm_calibration_targets.json")["reference_slate"]["volume_fractions"])


@dataclass(frozen=True)
class Target:
    key: str
    refiner: str
    period: str
    grm_usd_bbl: float
    months: tuple            # ((year, month), ...)
    benchmark: dict          # (year, month) -> USD/bbl
    source: str
    note: str = ""


def _ym(s: str) -> tuple:
    y, m = s.split("-")
    return int(y), int(m)


def load_targets(refiners=("BPCL", "HPCL", "CPCL"), include_net_of_levies: bool = False) -> list[Target]:
    cmp, tg = _load("grm_comparison_2026.json"), _load("grm_calibration_targets.json")
    ppac, q2 = cmp["ppac_grm"], cmp["company_reported_q2_fy2026_27_jul_sep_2026"]
    bm = tg["benchmark_usd_bbl"]
    monthly = {_ym(k): v for k, v in bm["indian_basket_monthly_2026"].items()}
    out = []
    for period, label, grms, src in (
            ("fy2025_26", "FY2025-26", {c: ppac["fy2025_26"][c] for c in refiners}, "PPAC Ready Reckoner FY2025-26 (Table 4.7)"),
            ("q2_fy2026_27", "Q2 FY2026-27 (Jul-Sep 2026)", {c: q2[c]["grm"] for c in refiners}, "company-reported, press (grade C)"),
            ("h1_fy2026_27", "H1 FY2026-27 (Apr-Sep 2026)", {c: ppac["h1_fy2026_27_apr_sep_2026"][c] for c in refiners},
             "PPAC Monthly Ready Reckoner Nov 2026 (last column, inferred)")):
        months = tuple(_ym(s) for s in tg["periods"][period]["months"])
        bench = {ym: (bm["indian_basket_fy2025_26_flat"] if period == "fy2025_26" else monthly[ym]) for ym in months}
        for c, g in grms.items():
            note = "headline GRM; excludes March-2026 levies (about 14 net)" if (c == "BPCL" and period == "q2_fy2026_27") else ""
            out.append(Target(f"{c}/{period}", c, label, float(g), months, bench, src, note))
            if include_net_of_levies and c == "BPCL" and period == "q2_fy2026_27":
                out.append(Target(f"{c}/{period}_net_of_levies", c, label + " net of March-2026 levies", float(q2[c]["net_of_levies_approx"]), months, bench,
                                  "PL India via press (grade C), approximate", "sensitivity: what 'GRM' means for BPCL"))
    return out


def check_targets_data() -> list[Check]:
    tg = _load("grm_calibration_targets.json")
    bm = tg["benchmark_usd_bbl"]
    out = [Check("reference slate fractions sum to 1", abs(sum(reference_slate().values()) - 1.0) < 1e-12,
                 sum(reference_slate().values()) - 1.0, 1e-12)]
    for k, brent in bm["brent_monthly_2026"].items():
        d = bm["indian_basket_monthly_2026"][k] - brent
        out.append(Check(f"basket within [-10, +0.5] USD/bbl of Brent in {k}", -10.0 <= d <= 0.5, d, 0.5, "Indian basket is sour-weighted so sits at or below Brent"))
    out.append(Check("monthly basket covers every month of H1 FY27", set(bm["indian_basket_monthly_2026"]) == set(tg["periods"]["h1_fy2026_27"]["months"]), 0.0, 0.0))
    out.append(Check("Q2 months are the last three of H1", tg["periods"]["q2_fy2026_27"]["months"] == tg["periods"]["h1_fy2026_27"]["months"][-3:], 0.0, 0.0))
    out.append(Check("FY2025-26 has 12 months", len(tg["periods"]["fy2025_26"]["months"]) == 12, float(len(tg["periods"]["fy2025_26"]["months"])), 12.0))
    return out


def scaled_params(p: SeasonalParams, s: float) -> SeasonalParams:
    return replace(p, gasoline_crack_usd_bbl=p.gasoline_crack_usd_bbl * s, distillate_crack_usd_bbl=p.distillate_crack_usd_bbl * s,
                   naphtha_crack_offset=p.naphtha_crack_offset * s, jet_crack_offset=p.jet_crack_offset * s)


def target_markets(yields: list[CrudeYield], target: Target, params: SeasonalParams, cap: Capacity, reference=None, demand_basis="mean") -> list[Market]:
    out = []
    for ym in target.months:
        p = replace(params, brent_usd_bbl=target.benchmark[ym], brent_by_month={}, differential_anchor=params.differential_anchor or reference_slate())
        out += seasonal_markets(yields, ym[0], [ym[1]], cap, p, reference=reference, demand_basis=demand_basis)
    return out


def reference_grm_usd_bbl(yields: list[CrudeYield], weights: dict, markets: list[Market], loss_pct: float | None = None) -> float:
    """Day-weighted production-basis GRM (USD/bbl) of the fixed reference configuration at the markets' prices."""
    if abs(sum(weights.values()) - 1.0) > 1e-9:
        raise ValueError("slate weights must sum to 1")
    Y = {y.key: y for y in yields}
    loss = (UNMODELLED_FUEL_LOSS_PCT if loss_pct is None else loss_pct) / 100.0
    num = den = 0.0
    for mk in markets:
        worth = cost = 0.0
        for k, w in weights.items():
            prods = Y[k].products_per_kbbl("gasoline")
            worth += w * sum(prods[p] * mk.prices_usd_t[p] for p in PRODUCTS) / 1000.0
            cost += w * mk.crude_usd_bbl[k] * (1.0 + loss)
        num += mk.days * (worth - cost)
        den += mk.days
    return num / den


def average_cracks_usd_bbl(markets: list[Market], benchmark: list[float]) -> dict:
    """Day-weighted average crack (product USD/bbl minus benchmark) for each cracked product."""
    out = {}
    for p in CRACKED:
        tot = sum(mk.days * (mk.prices_usd_t[p] * BBL_M3 * PRODUCT_DENSITY_KG_M3[p] / 1000.0 - b) for mk, b in zip(markets, benchmark))
        out[p] = tot / sum(mk.days for mk in markets)
    return out


@dataclass(frozen=True)
class Calibration:
    target: Target
    scale: float
    params: SeasonalParams
    reference_grm: float
    zero_crack_grm: float
    cracks_usd_bbl: dict
    linearity_gap: float


def calibrate(yields: list[CrudeYield], target: Target, base: SeasonalParams = SeasonalParams(), weights: dict | None = None,
              cap: Capacity | None = None) -> Calibration:
    from .market import default_capacity
    weights = weights or reference_slate()
    cap = cap or default_capacity(yields)
    f = lambda s: reference_grm_usd_bbl(yields, weights, target_markets(yields, target, scaled_params(base, s), cap))
    g0, g1 = f(0.0), f(1.0)
    if abs(g1 - g0) < 1e-12:
        raise ValueError("reference GRM does not respond to the cracks")
    s = (target.grm_usd_bbl - g0) / (g1 - g0)
    if s < 0:
        raise ValueError(f"{target.key}: target {target.grm_usd_bbl:.2f} is below the margin at zero cracks ({g0:.2f}); would need negative cracks")
    params = scaled_params(base, s)
    mk = target_markets(yields, target, params, cap)
    achieved = reference_grm_usd_bbl(yields, weights, mk)
    half = f(0.5)
    return Calibration(target, s, params, achieved, g0, average_cracks_usd_bbl(mk, [target.benchmark[ym] for ym in target.months]),
                       abs(half - 0.5 * (g0 + g1)))


def plan_grm_usd_bbl(plan: Plan, loss_pct: float | None = None) -> float:
    """Production-basis GRM of an optimised plan (same definition as the reference): product worth at production, minus crude and fuel-and-loss."""
    loss = (UNMODELLED_FUEL_LOSS_PCT if loss_pct is None else loss_pct) / 100.0
    num = den = 0.0
    for t, m in enumerate(plan.markets):
        sup = recompute_supply(plan, t)
        worth = sum(sup[p] * m.prices_usd_t[p] for p in PRODUCTS) / 1000.0
        cost = sum(plan.v(f"x[{t},{k}]") * m.crude_usd_bbl[k] for k in plan.yields) * (1.0 + loss)
        num += worth - cost
        den += plan.crude_kbbl(t)
    return num / den
