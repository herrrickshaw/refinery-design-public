"""Size the H2S (amine and sulfur-recovery) limit from the reference slate, and cost the solvent charge that would lift it.

The sulfur load is the model's own (hydrotreater sulfur removal plus ``Specs.h2s_other_frac`` of crude sulfur).  Sizing the limit from the reference
slate (``size_h2s_capacity``) gives a limit the optimum never reaches (the optimum runs sweeter than the reference), so the value of relieving
the limit is reported against ``tightness``: the limit as a fraction of the unconstrained optimum's own peak load.

Solvent charge from stoichiometry: kmol H2S/h divided by working loading (mol H2S per mol amine) and amine molarity gives circulation (m3/h);
inventory is circulation times a hold-up time.  **Working loading and hold-up are inputs (assumptions), not sourced values**; the solvent price per m3
comes from ``examples/solvent_cost_check.py``.  Only the solvent is costed, not equipment changes, licence fees or reclaiming.
"""
from __future__ import annotations

from dataclasses import replace

from ..hydrotreater import MW_S
from .calibrate import reference_slate
from .checks import h2s_load_t
from .market import Capacity, Market, Specs
from .model import solve

MW_MDEA = 5 * 12.011 + 13 * 1.008 + 14.007 + 2 * 15.999       # C5H13NO2 from atomic weights, 119.16


def size_h2s_capacity(yields, markets: list[Market], cap: Capacity, specs: Specs = Specs(), *, blocked=frozenset(), headroom: float = 1.10,
                      weights: dict | None = None) -> float:
    """Capacity (t S/day) = headroom x the highest monthly daily load when the reference slate runs at full CDU rate, optimised otherwise."""
    if headroom < 1.0:
        raise ValueError("headroom must be at least 1")
    w = weights or reference_slate()
    unlimited = replace(cap, h2s_t_per_day=None)
    fixed = {(t, k): wk * cap.cdu_kbd * m.days * cap.util_max for t, m in enumerate(markets) for k, wk in w.items()}
    plan = solve(yields, markets, unlimited, specs, fcc_blocked=blocked, fixed_crude=fixed)
    return headroom * max(h2s_load_t(plan, t) / m.days for t, m in enumerate(plan.markets))


def peak_h2s_load(yields, markets: list[Market], cap: Capacity, specs: Specs = Specs(), *, blocked=frozenset()) -> float:
    """Highest monthly daily sulfur load (t S/day) of the unconstrained optimum: what the plant would send to the sulfur train if it could."""
    plan = solve(yields, markets, replace(cap, h2s_t_per_day=None), specs, fcc_blocked=blocked)
    return max(h2s_load_t(plan, t) / m.days for t, m in enumerate(plan.markets))


def tight_capacity(peak_load: float, tightness: float) -> float:
    """Sulfur-train limit as a fraction of what the optimum wants: 1.0 never binds, 0.7 cuts 30% off the peak."""
    if not 0.0 < tightness <= 1.0:
        raise ValueError("tightness must be in (0, 1]")
    return peak_load * tightness


def circulation_m3_h(h2s_t_per_day: float, loading_mol_mol: float, amine_wt_frac: float, solution_kg_m3: float = 1040.0, mw_amine: float = MW_MDEA) -> float:
    """Solvent circulation to carry ``h2s_t_per_day`` of sulfur at a working loading (mol H2S / mol amine)."""
    if not (0 < loading_mol_mol <= 1 and 0 < amine_wt_frac < 1):
        raise ValueError("loading must be in (0, 1] and amine fraction in (0, 1)")
    kmol_h = h2s_t_per_day * 1000.0 / MW_S / 24.0                    # t S/day -> kmol/h (MW_S in g/mol)
    molarity = amine_wt_frac * solution_kg_m3 / mw_amine              # kmol amine per m3
    return kmol_h / (loading_mol_mol * molarity)


def solvent_charge_musd(h2s_t_per_day: float, loading_mol_mol: float, amine_wt_frac: float, holdup_h: float, usd_per_m3: float) -> float:
    """First fill of the solvent in USD million: circulation x hold-up x price."""
    return circulation_m3_h(h2s_t_per_day, loading_mol_mol, amine_wt_frac) * holdup_h * usd_per_m3 / 1e6
