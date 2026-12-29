"""Calibrate the planning deck to reported GRMs (BPCL, HPCL, CPCL; FY2025-26, Q2 and H1 FY2026-27), then optimise under each calibrated deck.

Stages, each with progress and time to completion and followed by consistency checks:
  1 target data checks   2 yield vectors   3 calibration (exact linear solve)   4 cross-check against grm.calibrate_deck (asserted)
  5 optimiser under each calibrated deck   6 plausibility against independently reported cracks

Only the crack LEVEL is fitted.  Seasonal shape, gasoline:distillate ratio, differentials, demand and specs remain illustrative (planning/market.py).
All targets are grade C (search excerpts); see data/grm_comparison_2026.json.
Usage:  PYTHONPATH=. python examples/refinery_planning_calibrate.py
"""
import time
from dataclasses import replace

from refinery_design.assay import Slate, available_crudes, load_crude
from refinery_design.flowsheet import RefineryConfig, refine
from refinery_design.grm import PriceDeck, calibrate_deck
from refinery_design.planning import (Progress, SeasonalParams, assert_all, check_plan, check_yields, crude_yield, default_capacity, solve)
from refinery_design.planning.calibrate import (calibrate, check_targets_data, load_targets, plan_grm_usd_bbl, reference_slate, target_markets)
from refinery_design.planning.market import PRODUCTS, STATUS
from refinery_design.planning.yields import fcc_operability_flags

PILOT = ["bakken", "dalia", "upper_zakum"]


def main():
    t_start = time.perf_counter()
    print(f"Calibration of the planning deck to reported GRMs; deck shape is {STATUS}\n")
    chk = check_targets_data()
    print(f"[1 target data] {sum(c.passed for c in chk)}/{len(chk)} checks passed")
    assert_all(chk)

    keys = available_crudes()
    pr = Progress("2 yields", len(keys))
    ys = []
    for k in keys:
        ys.append(crude_yield(k))
        pr.update(note=k)
    assert_all(check_yields(ys))
    blocked = frozenset(y.key for y in ys if fcc_operability_flags(y))
    cap = default_capacity([y for y in ys if y.key in PILOT])

    targets = load_targets(include_net_of_levies=True)
    pr = Progress("3 calibrate", len(targets))
    cals = []
    for t in targets:
        cals.append(calibrate(ys, t))
        pr.update(note=t.key)
    bad = [c.target.key for c in cals if abs(c.reference_grm - c.target.grm_usd_bbl) > 1e-9 or c.linearity_gap > 1e-9]
    assert not bad, f"calibration not exact/linear for {bad}"
    print("\n target                     GRM   bench  scale | implied avg cracks USD/bbl: gasoline naphtha diesel   jet | zero-crack GRM")
    for c in cals:
        t = c.target
        bench = sum(t.benchmark.values()) / len(t.benchmark)
        k = c.cracks_usd_bbl
        print(f" {t.key:27s}{t.grm_usd_bbl:6.2f} {bench:6.1f} {c.scale:6.2f} |                           {k['gasoline']:7.1f} {k['naphtha']:7.1f} {k['diesel']:6.1f} {k['jet']:5.1f} | {c.zero_crack_grm:6.2f}")
    print(f"  all {len(cals)} reference GRMs equal their targets to 1e-9; GRM is linear in the crack scale (max gap {max(c.linearity_gap for c in cals):.1e})")

    # 4 cross-check against the repo's own calibration on the same reference slate
    w = reference_slate()
    res = refine(Slate([(load_crude(k), v) for k, v in w.items()]), 200_000, RefineryConfig())
    print("\n[4 cross-check vs grm.calibrate_deck on the same slate run through the flowsheet] implied distillate / gasoline crack, repo vs planning:")
    for c in cals:
        t = c.target
        bench = sum(t.benchmark.values()) / len(t.benchmark)
        d = calibrate_deck(res, PriceDeck(bench), t.grm_usd_bbl).cracks_usd_bbl
        print(f"   {t.key:27s} repo {d['middle_distillate']:5.1f} / {d['gasoline_range']:5.1f}   planning {c.cracks_usd_bbl['diesel']:5.1f} / {c.cracks_usd_bbl['gasoline']:5.1f}")
    from refinery_design.planning import market
    saved = dict(market.PRODUCT_DENSITY_KG_M3)
    market.PRODUCT_DENSITY_KG_M3.update({"naphtha": 730.0, "jet": 850.0})      # the repo's pooled densities
    try:
        t0 = next(t for t in targets if t.key == "HPCL/fy2025_26")
        flat = replace(SeasonalParams(), gasoline_crack_amp=0.0, distillate_crack_amp=0.0, naphtha_crack_offset=0.0, jet_crack_offset=0.0)
        mine = calibrate(ys, t0, flat)
        theirs = calibrate_deck(res, PriceDeck(sum(t0.benchmark.values()) / len(t0.benchmark)), t0.grm_usd_bbl).cracks_usd_bbl
    finally:
        market.PRODUCT_DENSITY_KG_M3.update(saved)
    gd = mine.cracks_usd_bbl["diesel"] / theirs["middle_distillate"] - 1.0
    gg = mine.cracks_usd_bbl["gasoline"] / theirs["gasoline_range"] - 1.0
    print(f"   same pricing basis (repo densities, no seasonality, no offsets), HPCL FY2025-26: distillate {mine.cracks_usd_bbl['diesel']:.2f} vs {theirs['middle_distillate']:.2f} "
          f"({100 * gd:+.2f}%), gasoline {mine.cracks_usd_bbl['gasoline']:.2f} vs {theirs['gasoline_range']:.2f} ({100 * gg:+.2f}%) -> {'PASS' if abs(gd) < 0.01 and abs(gg) < 0.01 else 'FAIL'}")
    print("   Differences in the real deck are explicit choices: physical densities (naphtha 700, jet 800), naphtha/jet offsets, and the seasonal crack shape inside half-year/quarter windows.")
    assert abs(gd) < 0.01 and abs(gg) < 0.01

    # 5 optimiser under each calibrated deck
    pr = Progress("5 optimise", len(cals))
    rows = []
    for c in cals:
        mk = target_markets(ys, c.target, c.params, cap, reference=ys, demand_basis="max")
        mk = [replace(m, inventory_cap_t={p: 0.0 for p in PRODUCTS}) for m in mk]     # no storage: production-basis GRM, no stock timing
        plan = solve(ys, mk, cap, fcc_blocked=blocked)
        assert_all(check_plan(plan))
        kb = sum(plan.crude_kbbl(t) for t in range(len(mk)))
        top = sorted(((sum(plan.crude_kbbl(t, k) for t in range(len(mk))) / kb, k) for k in keys), reverse=True)[:2]
        split = [plan.fcc_mode_split(t) for t in range(len(mk))]
        dm = sum(s["distillate"] for s in split) / max(1.0, sum(sum(s.values()) for s in split))
        imp_kt = sum(plan.v(f"imp[{t},{p}]") for t in range(len(mk)) for p in PRODUCTS) / 1000.0
        rows.append((c, plan_grm_usd_bbl(plan), top, dm, imp_kt))
        pr.update(note=c.target.key)
    print("\n target                     reference GRM  optimised GRM  uplift   top crudes                          distillate-mode FCC  floor imports kt")
    for c, g, top, dm, imp in rows:
        print(f" {c.target.key:27s}{c.reference_grm:10.2f} {g:14.2f} {g - c.reference_grm:+8.2f}   "
              + ", ".join(f"{k} {100 * s:.0f}%" for s, k in top) + f"{'':<8}{100 * dm:5.0f}%{imp:20.1f}")
    print("  floor imports: term-contract floors (60% of best-case demand) exceed what the optimised slate makes of some product, so the plan imports to cover them; the production-basis GRM leaves import premia out.")
    print("  optimised GRM is production-basis before opex and hydrotreating cost; uplift mixes true optimisation with the deck's illustrative differentials and availability caps.")

    # 6 plausibility
    print("\n[6 plausibility] implied Jul-Sep 2026 cracks vs Reliance's reported Q2 FY27 diesel crack 65.8 and ATF crack 59.3 USD/bbl (grade C, different basis):")
    for c in cals:
        if c.target.key.startswith(("BPCL/q2_fy2026_27", "HPCL/q2", "CPCL/q2")) and "net" not in c.target.key:
            print(f"   {c.target.key:27s} implied diesel {c.cracks_usd_bbl['diesel']:5.1f} ({100 * (c.cracks_usd_bbl['diesel'] / 65.8 - 1):+4.0f}%), jet {c.cracks_usd_bbl['jet']:5.1f} ({100 * (c.cracks_usd_bbl['jet'] / 59.3 - 1):+4.0f}%)")
    print(f"\nCalibration done in {time.perf_counter() - t_start:.1f}s.")


if __name__ == "__main__":
    main()
