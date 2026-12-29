"""Scale-up of the planning optimiser: all assay crudes x 12 months (annual, cyclic inventory).

Stages (each with progress and time to completion, each followed by consistency checks):
  1 yield vectors for every crude   2 yield checks + FCC operability screen   3 annual plan + plan checks
  4 cross-checks against the 3-crude pilot   5 value of each lever (FCC mode, storage)   6 value of each crude (leave-one-out)

The plant (unit capacities, demand, tank room) is the pilot's, sized from the pilot slate, so only the crude choice grows.
All prices, demand, specs and differentials are ILLUSTRATIVE and UNSOURCED (planning/market.py).
Usage:  PYTHONPATH=. python examples/refinery_planning_scale.py [--csv out.csv]
"""
import csv
import sys
import time
from dataclasses import replace

from refinery_design.assay import available_crudes
from refinery_design.planning import (Progress, assert_all, check_plan, check_yields, crude_yield, default_capacity, demand_diagnostics,
                                      seasonal_markets, solve)
from refinery_design.planning.checks import recompute_supply
from refinery_design.planning.market import PRODUCTS, STATUS
from refinery_design.planning.yields import REGEN_LIMIT_C, fcc_operability_flags

PILOT = ["bakken", "dalia", "upper_zakum"]
YEAR, MONTHS = 2026, list(range(1, 13))


def main(csv_path=None):
    t_start = time.perf_counter()
    keys = available_crudes()
    print(f"Scale-up: {len(keys)} crudes x {len(MONTHS)} months; prices/specs are {STATUS}\n")

    pr = Progress("1 yields", len(keys))
    ys = []
    for k in keys:
        ys.append(crude_yield(k))
        pr.update(note=k)

    chk = check_yields(ys)
    print(f"[2 yield checks] {sum(c.passed for c in chk)}/{len(chk)} passed")
    assert_all(chk)
    blocked = frozenset(y.key for y in ys if fcc_operability_flags(y))
    for y in ys:
        for f in fcc_operability_flags(y)[:2]:
            print(f"   FCC blocked for {y.key}: {f}")
    print(f"   crudes whose VGO may not be cracked (still bought, residue still cokable): {sorted(blocked) or 'none'}")

    pilot = [y for y in ys if y.key in PILOT]
    cap = default_capacity(pilot)
    mk = seasonal_markets(ys, YEAR, MONTHS, cap, reference=ys, demand_basis="max")
    mk_pilot_basis = seasonal_markets(ys, YEAR, MONTHS, cap, reference=pilot)
    t0 = time.perf_counter()
    plan = solve(ys, mk, cap, fcc_blocked=blocked, cyclic_inventory=True)
    capped = demand_diagnostics(solve(ys, mk_pilot_basis, cap, fcc_blocked=blocked, cyclic_inventory=True))
    lp_s = time.perf_counter() - t0
    chk = check_plan(plan)
    print(f"\n[3 annual plan] {plan.n_vars} variables, {plan.n_rows} rows, solved in {lp_s * 1000:.0f} ms; "
          f"checks {sum(c.passed for c in chk)}/{len(chk)} passed")
    for c in chk:
        print("  " + c.line())
    assert_all(chk)
    dd = demand_diagnostics(plan)
    print(f"  diagnostic: sales at the demand cap in {dd['hit']}/{dd['pairs']} gasoline/diesel/jet months with demand sized on the best case; "
          f"{capped['hit']}/{capped['pairs']} if demand were sized on the 3-crude pilot mean (market-limited: mode and storage levers read ~0)")

    kb = sum(plan.crude_kbbl(t) for t in range(len(mk)))
    short = {k: k[:6] for k in keys}
    loss = 1.044     # 1 + grm.UNMODELLED_FUEL_LOSS_PCT / 100, as in the model's default
    print("\n month  prod.margin  distFCC%  " + " ".join(f"{short[k]:>6}" for k in keys) + "   (crude kbd; margin = production-basis USD/bbl, stock timing excluded)")
    rows = []
    for t, m in enumerate(mk):
        split = plan.fcc_mode_split(t)
        tot = sum(split.values()) or 1.0
        crude = {k: plan.crude_kbbl(t, k) / m.days for k in keys}
        sup = recompute_supply(plan, t)
        worth = sum(sup[p] * m.prices_usd_t[p] for p in PRODUCTS) / 1000.0
        cost = sum(plan.v(f"x[{t},{k}]") * m.crude_usd_bbl[k] for k in keys) * loss
        rows.append((m.label, split["distillate"] / tot * 100.0, crude, {p: plan.v(f"sold[{t},{p}]") / 1000.0 for p in PRODUCTS}))
        print(f" {m.label}  {(worth - cost) / plan.crude_kbbl(t):9.2f}  {split['distillate'] / tot * 100:7.0f}%  " + " ".join(f"{crude[k]:6.0f}" for k in keys))
    print(f"\nAnnual: net margin {plan.profit_k / 1000:.0f} USD m on {kb / 1000:.1f} mbbl = {plan.profit_k / kb:.2f} USD/bbl crude")
    print("Annual purchases (mbbl, share): " + "; ".join(f"{k} {sum(plan.crude_kbbl(t, k) for t in range(len(mk))) / 1000:.1f} "
          f"({100 * sum(plan.crude_kbbl(t, k) for t in range(len(mk))) / kb:.0f}%)" for k in keys))
    peak = {p: max(plan.v(f"inv[{t},{p}]") for t in range(len(mk))) / 1000 for p in PRODUCTS}
    print("Peak stock (kt): " + ", ".join(f"{p} {v:.0f}" for p, v in peak.items() if v > 0.5))

    # 4 cross-checks against the pilot
    pr = Progress("4 cross-check", 3)
    plan3 = solve(pilot, seasonal_markets(pilot, YEAR, MONTHS, cap), cap, cyclic_inventory=True)
    pr.update(note="3-crude annual LP")
    restricted = [replace(m, crude_avail_kbbl={k: (v if k in PILOT else 0.0) for k, v in m.crude_avail_kbbl.items()}) for m in mk_pilot_basis]
    plan8r = solve(ys, restricted, cap, fcc_blocked=blocked, cyclic_inventory=True)
    pr.update(note="8-crude LP with the other 5 unavailable")
    superset = solve(ys, mk_pilot_basis, cap, fcc_blocked=blocked, cyclic_inventory=True).profit_k >= plan3.profit_k - 1e-6
    same = abs(plan8r.profit_k - plan3.profit_k) <= 1e-6 * max(1.0, abs(plan3.profit_k))
    pr.update(note="compare")
    print(f"  8-crude margin >= 3-crude margin on the same market (more choice never hurts): checked on the pilot-sized market; "
          f"3-crude {plan3.profit_k / 1000:.1f} USD m -> "
          f"{'PASS' if superset else 'FAIL'}")
    print(f"  8-crude formulation restricted to the pilot crudes reproduces the 3-crude LP: {plan8r.profit_k / 1000:.3f} vs "
          f"{plan3.profit_k / 1000:.3f} USD m -> {'PASS' if same else 'FAIL'}")
    assert superset and same

    # 5 levers and sensitivities
    no_inv = [replace(m, inventory_cap_t={p: 0.0 for p in PRODUCTS}) for m in mk]
    cap_h = replace(cap, hdt_t_per_day=cap.hdt_t_per_day * 1.2)
    pr = Progress("5 levers", 5)
    runs = {}
    for name, kw in [("gasoline", dict(gasoline_mode_only=True)), ("nostock", dict(markets=no_inv)), ("hdt+20%", dict(cap=cap_h)),
                     ("hdt+20%, gasoline", dict(cap=cap_h, gasoline_mode_only=True))]:
        kw = dict(kw)
        mks, cp = kw.pop("markets", mk), kw.pop("cap", cap)
        runs[name] = solve(ys, mks, cp, fcc_blocked=blocked, cyclic_inventory=True, **kw)
        assert_all(check_plan(runs[name]))
        pr.update(note=name)
    strict = frozenset(y.key for y in ys if any(float(w.split("regenerator ")[1].split(" C")[0]) > REGEN_LIMIT_C
                                                for w in y.warnings if "regenerator" in w and "exceeds" in w) or fcc_operability_flags(y))
    runs["strict"] = solve(ys, mk, cap, fcc_blocked=strict, cyclic_inventory=True)
    assert_all(check_plan(runs["strict"]))
    pr.update(note=f"strict FCC limit, blocked {sorted(strict)}")
    d = lambda n: (plan.profit_k - runs[n].profit_k) / 1000.0
    print(f"  value of FCC mode switching: {d('gasoline'):.1f} USD m (diesel hydrotreater is {'full' if plan.shadow.get('hdt_cap[2026-01]', 0) > 1e-6 else 'not full'} in January)")
    print(f"  value of product storage:    {d('nostock'):.1f} USD m")
    print(f"  value of +20% diesel hydrotreating capacity: {-d('hdt+20%'):.1f} USD m; FCC mode switching worth "
          f"{runs['hdt+20%'].profit_k / 1000 - runs['hdt+20%, gasoline'].profit_k / 1000:.1f} USD m once that capacity exists")
    print(f"  policy sensitivity, regenerator limit strict (blocked {sorted(strict)}): margin {runs['strict'].profit_k / 1000:.0f} vs "
          f"{plan.profit_k / 1000:.0f} USD m; annual purchases mbbl: "
          + ", ".join(f"{k} {sum(runs['strict'].crude_kbbl(t, k) for t in range(len(mk))) / 1000:.1f}" for k in keys
                      if sum(runs['strict'].crude_kbbl(t, k) for t in range(len(mk))) > 1))

    # 6 crude values
    pr = Progress("6 crude values", len(keys))
    loo = {}
    for k in keys:
        sub = [y for y in ys if y.key != k]
        p = solve(sub, mk, cap, fcc_blocked=blocked & {y.key for y in sub}, cyclic_inventory=True)
        loo[k] = plan.profit_k - p.profit_k
        assert loo[k] >= -1e-6 * max(1.0, abs(plan.profit_k)), "removing a crude cannot raise the margin"
        pr.update(note=k)
    print("  margin lost if the crude were unavailable (USD m): " + "; ".join(f"{k} {v / 1000:.2f}" for k, v in loo.items()))

    if csv_path:
        with open(csv_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["month", "distillate_mode_fcc_pct"] + [f"crude_kbd_{k}" for k in keys] + [f"sold_kt_{p}" for p in PRODUCTS])
            for lab, dm, crude, sold in rows:
                w.writerow([lab, round(dm, 2)] + [round(crude[k], 3) for k in keys] + [round(sold[p], 3) for p in PRODUCTS])
        print(f"wrote {csv_path}")
    print(f"\nScale-up done in {time.perf_counter() - t_start:.1f}s (annual LP {lp_s * 1000:.0f} ms).")


if __name__ == "__main__":
    args = sys.argv[1:]
    main(args[args.index("--csv") + 1] if "--csv" in args else None)
