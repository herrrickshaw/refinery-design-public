"""Price-path simulation under the calibrated decks: what is optimising and knowing prices worth when prices are uncertain?

Stages (each with progress and time to completion, each followed by consistency checks):
  1 input data + shock-process statistics   2 yields + calibration   3 PILOT sample (few paths, one regime, every plan checked, zero-shock and reproducibility runs)
  4 scaled run on all calibrated regimes   5 sensitivity: shock size and spare hydrotreating capacity

Benchmark volatility comes from PPAC's Indian-basket history; crack, sour-discount, persistence and correlation parameters are ILLUSTRATIVE (planning/market.py,
data/price_simulation_inputs.json).  Strategies and what they mean: see planning/simulate.py.
Usage:  PYTHONPATH=. python examples/refinery_planning_simulate.py [--paths N] [--quick]
"""
import sys
import time
from dataclasses import replace

import numpy as np

from refinery_design.assay import available_crudes
from refinery_design.planning import Progress, assert_all, check_yields, crude_yield, default_capacity
from refinery_design.planning.calibrate import calibrate, load_targets
from refinery_design.planning.market import STATUS
from refinery_design.planning.simulate import (STRATEGIES, check_inputs, check_learning_forecast, check_regime, check_shock_statistics, default_spec,
                                               historical_vols, paired, run_regime, summarise)
from refinery_design.planning.yields import fcc_operability_flags

PILOT = ["bakken", "dalia", "upper_zakum"]


def show(res):
    t = res.target
    print(f"\n {t.key}  (GRM target {t.grm_usd_bbl:.2f}, {len(res.months)} months, {res.n_paths} paths, {res.seconds:.0f}s)   USD/bbl crude")
    print("   production-basis GRM:            mean    std     P5    P95  CVaR5%")
    for s in STRATEGIES:
        x = summarise(res.grm[s])
        print(f"     {s:18s}          {x['mean']:7.2f} {x['std']:6.2f} {x['p5']:6.2f} {x['p95']:6.2f} {x['cvar5']:7.2f}")
    print("   net margin (after hydrotreating, imports):")
    for s in STRATEGIES[1:]:
        x = summarise(res.net[s])
        print(f"     {s:18s}          {x['mean']:7.2f} {x['std']:6.2f} {x['p5']:6.2f} {x['p95']:6.2f} {x['cvar5']:7.2f}")
    opt = paired(res.grm["S1 plan"], res.grm["S0 reference"])
    rec, recl = paired(res.net["S2 plan+recourse"], res.net["S1 plan"]), paired(res.net["S2L plan+learning+recourse"], res.net["S1L plan+learning"])
    lrn, lrn2 = paired(res.net["S1L plan+learning"], res.net["S1 plan"]), paired(res.net["S2L plan+learning+recourse"], res.net["S2 plan+recourse"])
    inf, infl = paired(res.net["S3 foresight"], res.net["S2 plan+recourse"]), paired(res.net["S3 foresight"], res.net["S2L plan+learning+recourse"])
    print(f"   forecast plan over the reference slate, GRM basis: {opt[0]:+.2f} +/- {opt[1]:.2f}  (reference has no sulfur limit or availability cap, and a different crude slate)")
    print(f"   value of LEARNING: plan {lrn[0]:+.3f} +/- {lrn[1]:.3f}, plan+recourse {lrn2[0]:+.3f} +/- {lrn2[1]:.3f}")
    print(f"   recourse (static / learning): {rec[0]:+.3f} / {recl[0]:+.3f}   foresight left on crude, S3 over S2 (static / after learning): {inf[0]:+.3f} +/- {inf[1]:.3f} / {infl[0]:+.3f} +/- {infl[1]:.3f}")
    print(f"   crude slate differs from the plan in {100 * res.slate_changes:.0f}% of path-months (static) / {100 * res.slate_changes_learn:.0f}% (learning forecast)")


def main(n_paths=300, quick=False):
    t_start = time.perf_counter()
    print(f"Price-path simulation under calibrated decks; deck shape and crack/sour volatilities are {STATUS}\n")

    chk = check_inputs()
    v = historical_vols()
    print(f"[1 inputs] {sum(c.passed for c in chk)}/{len(chk)} checks; basket volatility from PPAC series: "
          f"{v['monthly_from_annual']:.3f}/month from {v['n_annual']} fiscal years, {v['monthly_2026']:.3f}/month from {v['n_monthly_2026']} months of 2026 (stress)")
    assert_all(chk)
    for stress in (False, True):
        sc = check_shock_statistics(default_spec(stress)) + check_learning_forecast(default_spec(stress))
        print(f"   shock and learning-forecast statistics ({'stress' if stress else 'normal'}): {sum(c.passed for c in sc)}/{len(sc)} checks passed "
              f"(forecast unbiased; error variance cut by phi^2)")
        assert_all(sc)

    keys = available_crudes()
    pr = Progress("2 yields", len(keys))
    ys = []
    for k in keys:
        ys.append(crude_yield(k))
        pr.update(note=k)
    assert_all(check_yields(ys))
    blocked = frozenset(y.key for y in ys if fcc_operability_flags(y))
    cap = default_capacity([y for y in ys if y.key in PILOT])
    targets = {t.key: t for t in load_targets()}
    cals = {k: calibrate(ys, t) for k, t in targets.items()}
    print(f"   calibrated {len(cals)} decks (reference GRM equals target to 1e-9 for each)")

    # 3 pilot sample
    print("\n[3 pilot sample] HPCL Q2 FY27 deck, 10 paths, every plan checked")
    cal = cals["HPCL/q2_fy2026_27"]
    spec = default_spec(True)
    pilot = run_regime(ys, cap, cal, spec, 10, blocked=blocked, progress=Progress("3 pilot", 10, quiet=True), check_paths=10)
    for c in check_regime(pilot):
        print("  " + c.line())
    assert_all(check_regime(pilot))
    z = run_regime(ys, cap, cal, spec.scaled(0.0), 2, blocked=blocked)
    for c in check_regime(z, zero_shock=True):
        if c.name.startswith("zero shocks"):
            print("  " + c.line())
    assert_all(check_regime(z, zero_shock=True))
    again = run_regime(ys, cap, cal, spec, 10, blocked=blocked, check_paths=0)
    same = all(np.array_equal(pilot.net[s], again.net[s]) for s in STRATEGIES[1:])
    print(f"  [{'PASS' if same else 'FAIL'}] same seed reproduces identical paths and results")
    assert same
    per_path_month = pilot.seconds / (10 * len(pilot.months))
    show(pilot)

    # 4 scaled
    regimes = [k for k in targets if "net_of" not in k]
    months = {k: len(targets[k].months) for k in regimes}
    est = per_path_month * n_paths * sum(months.values())
    print(f"\n[4 scaled run] {len(regimes)} regimes x {n_paths} paths; pilot speed {per_path_month * 1000:.0f} ms per path-month -> estimated {est:.0f}s")
    pr = Progress("4 scaled", n_paths * len(regimes), quiet=True)
    results = {}
    for k in regimes:
        results[k] = run_regime(ys, cap, cals[k], default_spec("fy2025_26" not in k), n_paths, seed=21, blocked=blocked, progress=pr, check_paths=3)
        assert_all(check_regime(results[k]))
        print(pr.line(note=f"{k} done ({results[k].seconds:.0f}s)"), flush=True)
    for k in ("HPCL/fy2025_26", "HPCL/q2_fy2026_27", "HPCL/h1_fy2026_27"):
        show(results[k])
    print("\n   across refiners: net margin mean S1 plan / S1L plan+learning / S3 foresight, value of learning, foresight left after learning:")
    for k in regimes:
        r = results[k]
        d, l = paired(r.net["S3 foresight"], r.net["S2L plan+learning+recourse"]), paired(r.net["S1L plan+learning"], r.net["S1 plan"])
        print(f"     {k:22s} {summarise(r.net['S1 plan'])['mean']:7.2f} / {summarise(r.net['S1L plan+learning'])['mean']:7.2f} / {summarise(r.net['S3 foresight'])['mean']:7.2f}"
              f"   learning {l[0]:+.3f} +/- {l[1]:.3f}   foresight left {d[0]:+.3f} +/- {d[1]:.3f}")

    # 5 sensitivity
    n_s = max(30, n_paths // 3)
    cases = [(k, vs, hd) for k in ("HPCL/fy2025_26", "HPCL/h1_fy2026_27") for hd in (1.0, 1.2) for vs in ((1.0, 4.0) if quick else (0.5, 1.0, 2.0, 4.0))]
    pr = Progress("5 sensitivity", len(cases))
    print(f"\n[5 sensitivity] {len(cases)} cases x {n_s} paths: shock size (all volatilities x) and spare hydrotreating capacity (x1.0 or x1.2)")
    rows = []
    for k, vs, hd in cases:
        cp = replace(cap, hdt_t_per_day=cap.hdt_t_per_day * hd)
        r = run_regime(ys, cp, cals[k], default_spec("fy2025_26" not in k).scaled(vs), n_s, seed=31, blocked=blocked, check_paths=0)
        assert_all(check_regime(r, zero_shock=False)[:3])
        rows.append((k, vs, hd, paired(r.net["S1L plan+learning"], r.net["S1 plan"]), paired(r.net["S2L plan+learning+recourse"], r.net["S1L plan+learning"]),
                     paired(r.net["S3 foresight"], r.net["S2L plan+learning+recourse"]), r.slate_changes_learn))
        pr.update(note=f"{k} vol x{vs} hdt x{hd}")
    print("\n   regime               vol x  HDT x   learning S1L-S1       recourse S2L-S1L      foresight left S3-S2L   slate changed")
    for k, vs, hd, lrn, rec, inf, sc in rows:
        print(f"   {k:20s} {vs:5.1f} {hd:6.1f}   {lrn[0]:+8.3f} +/- {lrn[1]:.3f}   {rec[0]:+8.3f} +/- {rec[1]:.3f}   {inf[0]:+8.3f} +/- {inf[1]:.3f}   {100 * sc:5.0f}%")
    print(f"\nSimulation done in {time.perf_counter() - t_start:.0f}s.")


if __name__ == "__main__":
    a = sys.argv[1:]
    n = int(a[a.index("--paths") + 1]) if "--paths" in a else 300
    main(n_paths=40 if "--quick" in a else n, quick="--quick" in a)
