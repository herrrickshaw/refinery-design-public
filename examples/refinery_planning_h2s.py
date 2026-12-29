"""Value solvent upgrades (and any sulfur-train debottleneck) through an H2S limit in the planning model.

The limit is the sulfur sent to the amine/sulfur-recovery train: sulfur removed in the modelled hydrotreaters (plus ``Specs.h2s_other_frac`` of crude
sulfur, 0 here).  Its value depends on how tight it is, so it is swept as a fraction ('tightness') of what the unconstrained optimum wants.
Solvent scenarios scale the limit by the H2S-absorption gains in a published natural-gas simulation (docs/H2S_SOLVENTS_LITERATURE.md, grade C):
reading an absorption gain as a capacity gain is an ASSUMPTION.  Solvent first-fill cost uses stoichiometry with a working loading and hold-up that
are INPUTS (not sourced), and listed solvent prices (examples/solvent_cost_check.py).  Equipment, licence and reclaiming costs are not known.

Stages (progress and ETA; consistency checks in each):  1 SAMPLE one deck (HPCL FY2025-26)   2 SCALE every calibrated deck.
Usage:  PYTHONPATH=. python examples/refinery_planning_h2s.py [--sample-only]
"""
import sys
import time
from dataclasses import replace

from refinery_design.assay import available_crudes
from refinery_design.planning import Progress, Specs, assert_all, check_plan, check_yields, crude_yield, default_capacity, solve
from refinery_design.planning.calibrate import calibrate, load_targets, target_markets
from refinery_design.planning.levers import SOLVENT_LEVERS, annual_margin_musd, base_markets, evaluate
from refinery_design.planning.sulfur import peak_h2s_load, solvent_charge_musd, tight_capacity
from refinery_design.planning.yields import fcc_operability_flags

PILOT = ["bakken", "dalia", "upper_zakum"]
TIGHTNESS = (1.0, 0.9, 0.8, 0.7)
HOLDUP_H = 20.0                     # ASSUMPTION: solvent hold-up (circulation x hours)
LOADING = (0.2, 0.3, 0.4)           # ASSUMPTION: working loading, mol H2S per mol amine
AMINE_WT = {1.10: 0.45, 1.282: 0.40, 1.4818: 0.40}
PRICE_USD_M3 = {1.10: (0.0, 0.0), 1.282: (1900.0, 2600.0), 1.4818: (860.0, 1000.0)}   # first fill of the new solvent (solvent_cost_check.py); debottleneck: none


def run_deck(ys, cap, blocked, target, label):
    cal = calibrate(ys, target)
    mk = target_markets(ys, target, cal.params, cap, reference=ys, demand_basis="max")
    specs = Specs()
    peak = peak_h2s_load(ys, base_markets(mk), cap, specs, blocked=blocked)
    free = annual_margin_musd(solve(ys, base_markets(mk), replace(cap, h2s_t_per_day=None), specs, fcc_blocked=blocked))
    rows, checks, prev_margin = [], [], None
    for tt in TIGHTNESS:
        cap0 = replace(cap, h2s_t_per_day=tight_capacity(peak, tt))
        base = solve(ys, base_markets(mk), cap0, specs, fcc_blocked=blocked)
        assert_all(check_plan(base))
        m0 = annual_margin_musd(base)
        gains = []
        for lv in SOLVENT_LEVERS:
            r, plan = evaluate(lv, ys, cap0, mk, base, blocked=blocked)
            assert_all(check_plan(plan))
            gains.append(r)
            checks.append((f"{label} tight {tt}: '{lv.name}' gain >= 0 and <= margin lost to the limit", -1e-6 <= r.gain_musd_yr <= free - m0 + 1e-6, r.gain_musd_yr))
        checks.append((f"{label} tight {tt}: gains rise with the size of the relief", gains[0].gain_musd_yr <= gains[1].gain_musd_yr + 1e-6 <= gains[2].gain_musd_yr + 2e-6, gains[2].gain_musd_yr))
        checks.append((f"{label} tight {tt}: tighter limit never raises margin", prev_margin is None or m0 <= prev_margin + 1e-6, m0))
        prev_margin = m0
        rows.append((tt, cap0.h2s_t_per_day, m0, gains))
    checks.append((f"{label}: limit at 100% of the optimum's own load costs nothing", abs(rows[0][2] - free) < 1e-6, rows[0][2] - free))
    return peak, free, rows, checks


def show(label, peak, free, rows):
    print(f"\n {label}   unconstrained margin {free:,.1f} USD MM/yr; the optimum wants {peak:.1f} t S/day at its peak month")
    print(f"   {'tightness':>9s}{'limit tS/d':>11s}{'margin lost':>12s}  | gain MM/yr: {'train +10%':>10s}{'PZ-MDEA':>9s}{'Sulfinol-M':>11s} | first-fill solvent MM (loading 0.2-0.4)  payback, months (PZ / sulfolane)")
    for tt, c, m0, g in rows:
        pz, sf = g[1], g[2]
        fill = {}
        for lv, key in ((pz, 1.282), (sf, 1.4818)):
            lo, hi = PRICE_USD_M3[key]
            cap1 = c * key
            fill[key] = (solvent_charge_musd(cap1, LOADING[2], AMINE_WT[key], HOLDUP_H, lo), solvent_charge_musd(cap1, LOADING[0], AMINE_WT[key], HOLDUP_H, hi))
        pay = [f"{12 * fill[k][1] / x.gain_musd_yr:.1f}" if x.gain_musd_yr > 1e-6 else "n/a" for k, x in ((1.282, pz), (1.4818, sf))]
        print(f"   {tt:9.1f}{c:11.1f}{free - m0:12.1f}  | {g[0].gain_musd_yr:21.1f}{pz.gain_musd_yr:9.1f}{sf.gain_musd_yr:11.1f} | "
              f"PZ {fill[1.282][0]:.1f}-{fill[1.282][1]:.1f}, sulfolane {fill[1.4818][0]:.1f}-{fill[1.4818][1]:.1f}   {pay[0]} / {pay[1]}  (worst-case fill)")


def main():
    t0 = time.perf_counter()
    keys = available_crudes()
    ys = []
    pr = Progress("yields", len(keys))
    for k in keys:
        ys.append(crude_yield(k))
        pr.update(note=k)
    assert_all(check_yields(ys))
    blocked = frozenset(y.key for y in ys if fcc_operability_flags(y))
    cap = default_capacity([y for y in ys if y.key in PILOT])
    targets = {t.key: t for t in load_targets()}
    print("\n[1 SAMPLE] HPCL FY2025-26")
    peak, free, rows, checks = run_deck(ys, cap, blocked, targets["HPCL/fy2025_26"], "sample")
    show("sample HPCL/fy2025_26", peak, free, rows)
    for n, ok, v in checks:
        print(f"   [{'PASS' if ok else 'FAIL'}] {n}: {v:.3g}")
    assert all(ok for _, ok, _ in checks)
    if "--sample-only" in sys.argv:
        return
    print("\n[2 SCALE] every calibrated deck")
    pr = Progress("decks", len(targets))
    allchecks = []
    for key, t in targets.items():
        peak, free, rows, checks = run_deck(ys, cap, blocked, t, key)
        allchecks += checks
        pr.update(note=key)
        show(key, peak, free, rows)
    bad = [n for n, ok, _ in allchecks if not ok]
    print(f"\n consistency: {len(allchecks) - len(bad)}/{len(allchecks)} checks passed" + (f"; FAILED {bad}" if bad else ""))
    assert not bad
    print(f"Done in {time.perf_counter() - t0:.1f}s.")


if __name__ == "__main__":
    main()
