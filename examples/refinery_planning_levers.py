"""Value each plant lever in the planning model and the installed cost it could afford (NPV = 0 at the hurdle rate).

Stages (progress and time to completion shown; every stage ends with consistency checks):
  1 SAMPLE  : one calibrated deck (HPCL FY2025-26) -> develop and check the lever machinery
  2 SCALE   : every calibrated deck (BPCL/HPCL/CPCL x FY2025-26, Q2 FY27, H1 FY27)
No capex is assumed: compare 'affordable' with a quote.  Gains are USD million per year for the model plant (200 kbbl/d CDU) and rest on the deck's
illustrative differentials and limits; 3- and 6-month windows are annualised as if the window persisted all year, so use FY2025-26 for sizing.
Usage:  PYTHONPATH=. python examples/refinery_planning_levers.py [--sample-only]
"""
import sys
import time

from refinery_design.assay import available_crudes
from refinery_design.planning import Progress, assert_all, check_plan, check_yields, crude_yield, default_capacity, solve
from refinery_design.planning.calibrate import calibrate, load_targets, target_markets
from refinery_design.planning.levers import LEVERS, Lever, annual_margin_musd, apply, base_markets, evaluate
from refinery_design.planning.yields import fcc_operability_flags

PILOT = ["bakken", "dalia", "upper_zakum"]


def run_deck(ys, cap, blocked, target, label):
    cal = calibrate(ys, target)
    mk = target_markets(ys, target, cal.params, cap, reference=ys, demand_basis="max")
    base = solve(ys, base_markets(mk), cap, fcc_blocked=blocked)
    assert_all(check_plan(base))
    rows, checks = [], []
    for lv in LEVERS:
        r, plan = evaluate(lv, ys, cap, mk, base, blocked=blocked, cyclic=True)
        assert_all(check_plan(plan))
        rows.append(r)
        checks.append((f"{label}: '{lv.name}' never lowers margin", r.gain_musd_yr >= -1e-6, r.gain_musd_yr))
    # zero lever reproduces the base exactly; HDT value is concave in size (LP value is concave in a right-hand side)
    c0, m0 = apply(Lever("none", "hdt", 1.0), cap, mk)
    checks.append((f"{label}: factor 1.0 reproduces the base margin", abs(annual_margin_musd(solve(ys, m0, c0, fcc_blocked=blocked)) - annual_margin_musd(base)) < 1e-9, 0.0))
    g = {}
    for f in (1.1, 1.2, 1.4):
        c1, m1 = apply(Lever("h", "hdt", f), cap, mk)
        g[f] = annual_margin_musd(solve(ys, m1, c1, fcc_blocked=blocked)) - annual_margin_musd(base)
    checks.append((f"{label}: HDT value concave (gain 1.2 <= 2 x gain 1.1 and 1.4 <= 2 x gain 1.2, monotone)",
                   -1e-9 <= g[1.1] <= g[1.2] + 1e-9 <= g[1.4] + 2e-9 and g[1.2] <= 2 * g[1.1] + 1e-6 and g[1.4] <= 2 * g[1.2] + 1e-6, g[1.4]))
    return base, rows, checks


def show(rows, label):
    print(f"\n {label}   base margin {rows[0].base_musd_yr:,.1f} USD MM/yr")
    print(f"   {'lever':58s}{'gain MM/yr':>11s}{'added':>18s}{'affordable MM':>15s}{'(+19% overrun)':>16s}  USD per added unit")
    for r in sorted(rows, key=lambda r: -r.gain_musd_yr):
        scale, unit = (1000.0, "bbl/d") if r.unit == "kbbl/d" else (1.0, r.unit)
        per = f"{r.affordable_musd * 1e6 / (r.added * scale):,.0f} per {unit}" if r.added else "n/a (no plant)"
        added = f"{r.added:,.0f} {r.unit}" if r.added else "-"
        print(f"   {r.lever.name:58s}{r.gain_musd_yr:11.2f}  {added:>16s}{r.affordable_musd:15.1f}{r.affordable_overrun_musd:16.1f}   {per}")


def main():
    t0 = time.perf_counter()
    sample_only = "--sample-only" in sys.argv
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

    print("\n[1 SAMPLE] HPCL FY2025-26 deck only")
    base, rows, checks = run_deck(ys, cap, blocked, targets["HPCL/fy2025_26"], "sample")
    show(rows, "sample HPCL/fy2025_26")
    for n, ok, v in checks:
        print(f"   [{'PASS' if ok else 'FAIL'}] {n}: {v:.3g}")
    assert all(ok for _, ok, _ in checks)
    print(f"   sample took {time.perf_counter() - t0:.1f}s")
    if sample_only:
        return

    print("\n[2 SCALE] every calibrated deck")
    pr = Progress("decks", len(targets))
    allrows, allchecks = {}, []
    for key, t in targets.items():
        _, rows, checks = run_deck(ys, cap, blocked, t, key)
        allrows[key] = rows
        allchecks += checks
        pr.update(note=key)
    for key, rows in allrows.items():
        show(rows, key)
    bad = [n for n, ok, _ in allchecks if not ok]
    print(f"\n consistency: {len(allchecks) - len(bad)}/{len(allchecks)} checks passed" + (f"; FAILED: {bad}" if bad else ""))
    assert not bad
    print(f"\nDone in {time.perf_counter() - t0:.1f}s.")


if __name__ == "__main__":
    main()
