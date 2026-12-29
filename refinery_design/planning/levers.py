"""Value of capacity and access levers in the planning model, and the capex each could afford.

A lever relaxes one constraint of the base plant (a unit capacity, crude availability or tank room).  Its value is the re-optimised margin gain
over the base, annualised.  The most the owner could pay is that gain times the annuity factor ``1 / CRF`` (hurdle rate and life from
``petrochemical.PetchemAssumptions``): any installed cost below it has a positive NPV at the hurdle.  No capex is assumed here; compare the result
with a quote.  Gains are for the model plant (CDU rate in ``Capacity``) and are only as good as the deck's illustrative differentials and limits.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..petrochemical import PetchemAssumptions, capital_recovery_factor
from .market import Capacity, Market
from .model import Plan, solve


@dataclass(frozen=True)
class Lever:
    name: str
    kind: str            # hdt | fcc | coker | cdu | avail | storage
    factor: float        # multiplier on the constrained quantity (storage: base is none, factor unused)


LEVERS = (Lever("Hydrotreating +20%", "hdt", 1.20), Lever("FCC feed +10%", "fcc", 1.10), Lever("Coker feed +10%", "coker", 1.10),
          Lever("Crude distillation +5%", "cdu", 1.05), Lever("Crude availability x1.33 (60% -> 80% of CDU per grade)", "avail", 0.80 / 0.60),
          Lever("Product tanks (10 days, cyclic stock)", "storage", 1.0))
# Solvent scenarios scale the H2S limit by the "H2S absorption" gain reported in a natural-gas plant simulation (5% piperazine +28.2%, 5% sulfolane
# +48.18%; doc: docs/H2S_SOLVENTS_LITERATURE.md, grade C).  Reading an absorption gain as a capacity gain is an assumption, not a result of that paper.
SOLVENT_LEVERS = (Lever("Sulfur train +10% (any debottleneck)", "h2s", 1.10), Lever("Piperazine-promoted MDEA (H2S x1.282)", "h2s", 1.282),
                  Lever("Sulfolane-MDEA / Sulfinol-M (H2S x1.4818)", "h2s", 1.4818))
UNITS = {"hdt": "t/d", "fcc": "t/d", "coker": "t/d", "cdu": "kbbl/d", "h2s": "t S/d"}


def base_markets(markets: list[Market]) -> list[Market]:
    """The base plant has no product tanks (production-basis margin); the storage lever restores the deck's tank room."""
    return [replace(m, inventory_cap_t={p: 0.0 for p in m.inventory_cap_t}) for m in markets]


def apply(lever: Lever, cap: Capacity, markets: list[Market]) -> tuple[Capacity, list[Market]]:
    """Return the capacity and (base, no-tank) markets with the lever applied; ``markets`` are the deck's markets with tank room."""
    mk = base_markets(markets)
    if lever.kind == "hdt":
        return replace(cap, hdt_t_per_day=cap.hdt_t_per_day * lever.factor), mk
    if lever.kind == "fcc":
        return replace(cap, fcc_t_per_day=cap.fcc_t_per_day * lever.factor), mk
    if lever.kind == "h2s":
        if cap.h2s_t_per_day is None:
            raise ValueError("the H2S lever needs a capacity with an H2S limit (planning.sulfur.size_h2s_capacity)")
        return replace(cap, h2s_t_per_day=cap.h2s_t_per_day * lever.factor), mk
    if lever.kind == "coker":
        return replace(cap, coker_t_per_day=cap.coker_t_per_day * lever.factor), mk
    if lever.kind in ("cdu", "avail"):
        scaled = [replace(m, crude_avail_kbbl={k: v * lever.factor for k, v in m.crude_avail_kbbl.items()}) for m in mk]
        return (replace(cap, cdu_kbd=cap.cdu_kbd * lever.factor), scaled) if lever.kind == "cdu" else (cap, scaled)
    if lever.kind == "storage":
        return cap, [replace(m, inventory_cap_t=dict(orig.inventory_cap_t)) for m, orig in zip(mk, markets)]
    raise ValueError(f"unknown lever kind {lever.kind}")


def added_capacity(lever: Lever, cap: Capacity, markets: list[Market]) -> tuple[float, str]:
    """Physical size added by the lever: (amount, unit).  Availability adds no plant (0)."""
    if lever.kind == "storage":
        return sum(markets[0].inventory_cap_t.values()), "t of tank"
    if lever.kind == "avail":
        return 0.0, ""
    attr = {"hdt": cap.hdt_t_per_day, "fcc": cap.fcc_t_per_day, "coker": cap.coker_t_per_day, "cdu": cap.cdu_kbd, "h2s": cap.h2s_t_per_day}[lever.kind]
    return attr * (lever.factor - 1.0), UNITS[lever.kind]


def annual_margin_musd(plan: Plan) -> float:
    """Net margin of the plan (after hydrotreating, imports, stock carry), annualised to USD million per year."""
    days = sum(m.days for m in plan.markets)
    return plan.profit_k / 1000.0 * 365.0 / days


def affordable_capex_musd(gain_musd_yr: float, a: PetchemAssumptions = PetchemAssumptions(), overrun: float = 0.0) -> float:
    """Installed cost at which NPV = 0 at the hurdle rate; ``overrun`` is the fractional cost growth the budget must absorb."""
    if overrun <= -1.0:
        raise ValueError("overrun must exceed -100%")
    return gain_musd_yr / capital_recovery_factor(a.hurdle_rate, a.life_years) / (1.0 + overrun)


@dataclass(frozen=True)
class LeverResult:
    lever: Lever
    base_musd_yr: float
    lever_musd_yr: float
    gain_musd_yr: float
    added: float
    unit: str
    affordable_musd: float
    affordable_overrun_musd: float


def evaluate(lever: Lever, yields, cap: Capacity, markets: list[Market], base: Plan, *, blocked=frozenset(), overrun: float = 0.19,
             a: PetchemAssumptions = PetchemAssumptions(), cyclic: bool = False) -> tuple[LeverResult, Plan]:
    cap2, mk2 = apply(lever, cap, markets)
    plan = solve(yields, mk2, cap2, fcc_blocked=blocked, cyclic_inventory=cyclic and lever.kind == "storage")
    gain = annual_margin_musd(plan) - annual_margin_musd(base)
    amount, unit = added_capacity(lever, cap, markets)
    return LeverResult(lever, annual_margin_musd(base), annual_margin_musd(plan), gain, amount, unit, affordable_capex_musd(gain, a),
                       affordable_capex_musd(gain, a, overrun)), plan
