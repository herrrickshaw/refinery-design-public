"""Pilot of the planning optimiser on a small sample: 3 crudes x 3 months, then a 12-month seasonal sweep.

Stages, each with progress and time to completion, and each followed by consistency checks:
  1 yield vectors  ->  2 yield checks  ->  3 pilot plan (Oct-Dec) + plan checks  ->  4 seasonal sweep (12 single months)  ->  5 GRM identity

All prices, demand, specs and differentials are ILLUSTRATIVE and UNSOURCED (see planning/market.py); the structure is what is being tested.
Usage:  python examples/refinery_planning_pilot.py [crude_key ...]
"""
import sys
import time

from refinery_design.assay import available_crudes
from refinery_design.planning import (Progress, assert_all, check_grm_identity, check_plan, check_yields, crude_yield,
                                      default_capacity, seasonal_markets, solve)
from refinery_design.planning.market import STATUS
from refinery_design.planning.report import format_plan

PILOT = ["bakken", "dalia", "upper_zakum"]


def main(keys):
    t_start = time.perf_counter()
    print(f"Pilot sample: {len(keys)} crudes {keys}; prices/specs are {STATUS}\n")

    pr = Progress("1 yields", len(keys))
    t0 = time.perf_counter()
    ys = []
    for k in keys:
        ys.append(crude_yield(k))
        pr.update(note=k)
    per_crude = (time.perf_counter() - t0) / len(keys)

    chk = check_yields(ys)
    print(f"[2 yield checks] {sum(c.passed for c in chk)}/{len(chk)} passed")
    assert_all(chk)
    for y in ys:
        if y.warnings:
            print(f"   note {y.key}: {y.warnings[0]}")

    cap = default_capacity(ys)
    mk = seasonal_markets(ys, 2026, [10, 11, 12], cap)
    t0 = time.perf_counter()
    plan = solve(ys, mk, cap)
    lp_s = time.perf_counter() - t0
    chk = check_plan(plan)
    print(f"\n[3 pilot plan Oct-Dec 2026] {plan.n_vars} variables, {plan.n_rows} rows, solved in {lp_s * 1000:.0f} ms; "
          f"checks {sum(c.passed for c in chk)}/{len(chk)} passed")
    print(format_plan(plan))
    for c in chk:
        print("  " + c.line())
    assert_all(chk)

    months = list(range(1, 13))
    pr = Progress("4 sweep", len(months))
    rows = []
    for m in months:
        mkt = seasonal_markets(ys, 2026, [m], cap)
        p = solve(ys, mkt, cap)
        assert_all(check_plan(p))
        split = p.fcc_mode_split(0)
        tot = sum(split.values())
        sold = lambda q: p.v(f"sold[0,{q}]") / 1000.0
        rows.append((mkt[0].label, p.profit_k / p.crude_kbbl(0), 100 * split["distillate"] / tot, sold("gasoline"), sold("diesel"), sold("jet"),
                     p.v("b[0]") / 1000.0, {k: p.crude_kbbl(0, k) / mkt[0].days for k in ys and p.yields}))
        pr.update(note=mkt[0].label)
    print("\nSeasonal sweep (single months, same plant): margin USD/bbl, distillate-mode FCC %, kt gasoline / diesel / jet sold, kt butane blended")
    for lab, g, dm, gs, ds, js, bu, cr in rows:
        print(f"  {lab}  {g:6.2f}  {dm:5.1f}%  {gs:6.0f} {ds:6.0f} {js:6.0f}  {bu:5.1f}   " + " ".join(f"{k} {v:.0f}" for k, v in cr.items()))

    ids = [check_grm_identity(y) for y in ys]
    print(f"\n[5 identity] LP margin equals grm.gross_refining_margin on single-crude cases: {sum(c.passed for c in ids)}/{len(ids)}")
    for c in ids:
        print("  " + c.line())
    assert_all(ids)

    total = time.perf_counter() - t_start
    n_all = len(available_crudes())
    print(f"\nPilot done in {total:.1f}s ({per_crude:.2f}s per crude for yields, {lp_s * 1000:.0f} ms per 3-month LP).")
    print(f"Scale-up estimate, all {n_all} crudes x 12 months: yields ~{per_crude * n_all:.1f}s; one 12-month LP is a few times larger "
          f"(variables scale with crudes x months), still seconds; Monte Carlo of N price paths ~ N x that.")


if __name__ == "__main__":
    main(sys.argv[1:] or PILOT)
