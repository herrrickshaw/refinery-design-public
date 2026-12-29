"""Planning layer: identities and behaviour, not remembered numbers."""
import io
from dataclasses import replace

import pytest

from refinery_design.assay import available_crudes, load_crude
from refinery_design.flowsheet import refine
from refinery_design.planning import (Progress, PlanningError, SeasonalParams, Specs, assert_all, check_grm_identity, check_plan,
                                      check_yields, crude_yield, default_capacity, seasonal_markets, solve)
from refinery_design.properties import BBL_M3

PILOT = ["bakken", "dalia", "upper_zakum"]


@pytest.fixture(scope="module")
def ys():
    return [crude_yield(k) for k in PILOT]


@pytest.fixture(scope="module")
def cap(ys):
    return default_capacity(ys)


def plan_for(ys, cap, months=(10, 11, 12), params=SeasonalParams(), specs=Specs(), **kw):
    return solve(ys, seasonal_markets(ys, 2026, list(months), cap, params), cap, specs, **kw)


# ---------------------------------------------------------------- yield vectors
@pytest.mark.parametrize("key", available_crudes())
def test_yield_vector_closes_for_every_crude_and_mode(key):
    assert_all(check_yields([crude_yield(key)]))


@pytest.mark.parametrize("key", PILOT)
def test_vector_reproduces_flowsheet_pools(key):
    """products_per_kbbl (full conversion) must equal refine()'s pools: the planning layer adds nothing to the balance."""
    y, r = crude_yield(key), refine(load_crude(key), 100_000)
    pools = r.pools_wt_pct()
    p = y.products_per_kbbl("gasoline")
    tk = y.t_per_kbbl
    assert p["lpg"] / tk * 100 == pytest.approx(pools["lpg"], rel=1e-9)
    assert (p["naphtha"] + p["gasoline"]) / tk * 100 == pytest.approx(pools["gasoline_range"], rel=1e-9)
    assert (p["jet"] + p["diesel"]) / tk * 100 == pytest.approx(pools["middle_distillate"], rel=1e-9)
    assert p["petcoke"] / tk * 100 == pytest.approx(pools["petcoke"], rel=1e-9)
    assert (p["fuel_gas"]) / tk * 100 == pytest.approx(pools["fuel_gas"], rel=1e-9)
    assert p["fcc_coke_burned"] / tk * 100 == pytest.approx(pools["fcc_coke_burned"], rel=1e-9)


def test_tonnes_per_kbbl_is_density_times_barrel():
    y = crude_yield("bakken")
    assert y.t_per_kbbl == pytest.approx(load_crude("bakken").as_slate().density_kg_m3 * BBL_M3, rel=1e-9)


@pytest.mark.parametrize("key", PILOT)
def test_distillate_mode_moves_gasoline_to_lco_without_changing_total(key):
    g, d = crude_yield(key).fcc["gasoline"], crude_yield(key).fcc["distillate"]
    assert d.lco > g.lco
    assert d.gasoline < g.gasoline
    assert (g.gasoline - d.gasoline) > 0.02       # a material shift, not rounding
    assert d.total() == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------- model identities
@pytest.mark.parametrize("key", PILOT)
def test_lp_margin_equals_repo_grm_on_single_crude(key):
    assert check_grm_identity(crude_yield(key)).passed


def test_all_plan_checks_pass_on_pilot(ys, cap):
    chk = check_plan(plan_for(ys, cap))
    assert_all(chk)
    assert len(chk) >= 12


def test_infeasible_plan_raises_not_returns(ys, cap):
    p = SeasonalParams(import_cap_frac=0.0, contract_min_frac=5.0)       # floors far above anything producible, no imports
    with pytest.raises(PlanningError):
        plan_for(ys, cap, params=p)


# ---------------------------------------------------------------- economics: monotonic behaviour
def test_higher_diesel_price_never_lowers_margin(ys, cap):
    base = plan_for(ys, cap, months=(1,))
    mk = seasonal_markets(ys, 2026, [1], cap)
    hi = [replace(m, prices_usd_t={**m.prices_usd_t, "diesel": m.prices_usd_t["diesel"] * 1.10}) for m in mk]
    assert solve(ys, hi, cap).profit_k >= base.profit_k - 1e-6


def test_higher_crude_price_never_raises_margin(ys, cap):
    base = plan_for(ys, cap, months=(5,))
    mk = seasonal_markets(ys, 2026, [5], cap)
    hi = [replace(m, crude_usd_bbl={k: v + 5.0 for k, v in m.crude_usd_bbl.items()}) for m in mk]
    assert solve(ys, hi, cap).profit_k <= base.profit_k + 1e-6


def test_more_cdu_capacity_never_lowers_margin(ys, cap):
    m = seasonal_markets(ys, 2026, [3], cap)
    assert solve(ys, m, replace(cap, cdu_kbd=cap.cdu_kbd * 1.1)).profit_k >= solve(ys, m, cap).profit_k - 1e-6


def test_shadow_price_of_cdu_capacity_matches_finite_difference(ys, cap):
    mk = seasonal_markets(ys, 2026, [3], cap)
    p0 = solve(ys, mk, cap)
    d = 1e-3      # kbbl/d
    p1 = solve(ys, mk, replace(cap, cdu_kbd=cap.cdu_kbd + d))
    fd = (p1.profit_k - p0.profit_k) / (d * mk[0].days * cap.util_max)
    assert p0.shadow["cdu_max[2026-03]"] == pytest.approx(fd, rel=1e-4)


# ---------------------------------------------------------------- seasonality
def test_fcc_runs_distillate_mode_more_in_winter_than_summer(ys, cap):
    def dist_share(m):
        p = plan_for(ys, cap, months=(m,))
        s = p.fcc_mode_split(0)
        return s["distillate"] / sum(s.values())
    assert dist_share(1) > dist_share(7)


def test_butane_blended_more_in_winter_than_summer(ys, cap):
    assert plan_for(ys, cap, months=(1,)).v("b[0]") > plan_for(ys, cap, months=(7,)).v("b[0]")


def test_stock_built_ahead_of_a_peak_month(ys, cap):
    p = plan_for(ys, cap, months=(10, 11, 12))
    assert p.v("inv[0,diesel]") + p.v("inv[1,diesel]") > 0.0
    assert p.v("inv[2,diesel]") == pytest.approx(0.0, abs=1e-6)        # nothing worth carrying past the last period


def test_sour_crude_pays_for_hydrotreating(ys, cap):
    """With hydrogen made free and hydrotreating free, the sour grade becomes more attractive: cost shows up in crude choice."""
    mk = seasonal_markets(ys, 2026, [6], cap)
    dear = solve(ys, mk, cap, Specs(h2_usd_kg=8.0))
    free = solve(ys, mk, cap, Specs(h2_usd_kg=0.0, hdt_opex_usd_t=0.0))
    assert free.profit_k > dear.profit_k
    assert free.crude_kbbl(0, "upper_zakum") >= dear.crude_kbbl(0, "upper_zakum") - 1e-6


# ---------------------------------------------------------------- the checks themselves must catch errors
def _corrupt(plan, name, factor):
    new = dict(plan.values)
    new[name] = new[name] * factor if new[name] else 1.0
    return replace(plan, values=new)


def test_checks_catch_a_capacity_violation(ys, cap):
    p = plan_for(ys, cap, months=(3,))
    bad = _corrupt(p, "x[0,bakken]", 1.5)
    assert any(not c.passed for c in check_plan(bad))


def test_checks_catch_a_mass_leak(ys, cap):
    p = plan_for(ys, cap, months=(3,))
    bad = _corrupt(p, "sold[0,diesel]", 0.9)
    assert any(not c.passed for c in check_plan(bad) if "mass" in c.name or "margin" in c.name)


def test_checks_catch_a_sulfur_spec_violation(ys, cap):
    p = plan_for(ys, cap, months=(3,))
    names = [n for n in p.values if n.startswith(("thd[", "thl[", "thc["))]
    new = {**p.values, **{n: 0.0 for n in names}}
    assert any(not c.passed for c in check_plan(replace(p, values=new)) if "sulfur" in c.name)


# ---------------------------------------------------------------- progress
def test_progress_reports_percent_and_eta():
    s = io.StringIO()
    pr = Progress("t", 4, stream=s)
    pr.update()
    pr.update(2, note="x")
    assert pr.done == 3 and "3/4" in s.getvalue() and "75%" in s.getvalue() and "ETA" in s.getvalue()
    pr.update(5)
    assert pr.done == 4 and pr.eta_s() == pytest.approx(0.0, abs=1e-9)
    with pytest.raises(ValueError):
        Progress("bad", 0)


def test_hydrogen_cost_matches_the_repo_hydrotreater_sizing():
    """Second route: hydrotreater.hydrotreat gives make-up H2 for the same sulfur removal; the LP's per-tonne hydrogen cost must equal it."""
    from refinery_design.hydrotreater import hydrotreat
    from refinery_design.planning.model import hdt_cost_usd_t
    s_in, ppm_out = 0.0124, 8.0                        # kg S/kg feed, product ppm
    r = hydrotreat(1000.0, 850.0, s_in * 100.0, ppm_out, service="diesel", nitrogen_ppm_in=0.0)
    per_tonne_h2 = r.h2_makeup_kg_h                    # per 1000 kg/h feed = per tonne
    ours = hdt_cost_usd_t(s_in, Specs(treated_sulfur_ppm=ppm_out, h2_usd_kg=1.0, hdt_opex_usd_t=0.0))
    assert ours == pytest.approx(per_tonne_h2, rel=1e-9)


def test_hdt_cost_is_zero_extra_when_stream_already_below_treated_level():
    from refinery_design.planning.model import hdt_cost_usd_t
    assert hdt_cost_usd_t(1e-6, Specs(treated_sulfur_ppm=8.0, hdt_opex_usd_t=0.0)) == 0.0


# ---------------------------------------------------------------- scale-up: all crudes, annual, cyclic stock
ALL = available_crudes()


@pytest.fixture(scope="module")
def all_ys():
    return [crude_yield(k) for k in ALL]


@pytest.fixture(scope="module")
def annual(all_ys, cap):
    from refinery_design.planning.yields import fcc_operability_flags
    blocked = frozenset(y.key for y in all_ys if fcc_operability_flags(y))
    mk = seasonal_markets(all_ys, 2026, list(range(1, 13)), cap, reference=all_ys, demand_basis="max")
    return solve(all_ys, mk, cap, fcc_blocked=blocked, cyclic_inventory=True), mk, blocked


def test_fcc_operability_flags_identify_the_resid_type_crudes():
    from refinery_design.planning.yields import fcc_operability_flags
    flagged = {k for k in ALL if fcc_operability_flags(crude_yield(k))}
    assert flagged == {"cold_lake_blend", "kearl"}
    assert not fcc_operability_flags(crude_yield("bakken"))


def test_annual_plan_passes_all_checks_and_cycle_closes(annual):
    plan, mk, _ = annual
    chk = check_plan(plan)
    assert_all(chk)
    assert any("inventory cycle" in c.name for c in chk)
    assert plan.n_vars > 1000


def test_blocked_crudes_carry_no_fcc_feed_and_check_catches_a_violation(annual):
    plan, mk, blocked = annual
    assert all(plan.v(f"v[{t},{k},{m}]") == 0.0 for t in range(len(mk)) for k in blocked for m in ("gasoline", "distillate"))
    bad_values = {**plan.values, "v[0,kearl,gasoline]": 1.0}
    assert any(not c.passed for c in check_plan(replace(plan, values=bad_values)) if "FCC-blocked" in c.name)


def test_wider_choice_never_lowers_margin_and_restriction_reproduces_the_small_problem(all_ys, cap):
    pilot = [y for y in all_ys if y.key in PILOT]
    months = list(range(1, 13))
    mk_all = seasonal_markets(all_ys, 2026, months, cap, reference=pilot)
    small = solve(pilot, seasonal_markets(pilot, 2026, months, cap), cap, cyclic_inventory=True)
    big = solve(all_ys, mk_all, cap, fcc_blocked=frozenset({"cold_lake_blend", "kearl"}), cyclic_inventory=True)
    assert big.profit_k >= small.profit_k - 1e-6
    restricted = [replace(m, crude_avail_kbbl={k: (v if k in PILOT else 0.0) for k, v in m.crude_avail_kbbl.items()}) for m in mk_all]
    same = solve(all_ys, restricted, cap, fcc_blocked=frozenset({"cold_lake_blend", "kearl"}), cyclic_inventory=True)
    assert same.profit_k == pytest.approx(small.profit_k, rel=1e-7)


def test_removing_a_crude_never_raises_margin(annual, all_ys, cap):
    plan, mk, blocked = annual
    for k in ("dalia", "qua_iboe", "kearl"):
        sub = [y for y in all_ys if y.key != k]
        p = solve(sub, mk, cap, fcc_blocked=blocked - {k}, cyclic_inventory=True)
        assert p.profit_k <= plan.profit_k + 1e-6


def test_cyclic_inventory_never_worse_than_ending_empty_and_rejects_opening_stock(all_ys, cap):
    mk = seasonal_markets(all_ys, 2026, list(range(1, 13)), cap, reference=all_ys, demand_basis="max")
    blocked = frozenset({"cold_lake_blend", "kearl"})
    cyc = solve(all_ys, mk, cap, fcc_blocked=blocked, cyclic_inventory=True)
    open_ = solve(all_ys, mk, cap, fcc_blocked=blocked)
    assert cyc.profit_k >= open_.profit_k - 1e-6        # a free choice of the carried stock can only help
    with pytest.raises(ValueError):
        solve(all_ys, mk, cap, cyclic_inventory=True, opening_inventory={"diesel": 1.0})


def test_demand_basis_max_dominates_mean_and_diagnostic_reports_market_limit(all_ys, cap):
    from refinery_design.planning import demand_diagnostics
    from refinery_design.planning.market import reference_supply_t_per_day
    mean, mx = reference_supply_t_per_day(all_ys, 200.0), reference_supply_t_per_day(all_ys, 200.0, basis="max")
    assert all(mx[p] >= mean[p] - 1e-9 for p in mean)
    with pytest.raises(ValueError):
        reference_supply_t_per_day(all_ys, 200.0, basis="median")
    pilot = [y for y in all_ys if y.key in PILOT]
    blocked = frozenset({"cold_lake_blend", "kearl"})
    tight = solve(all_ys, seasonal_markets(all_ys, 2026, list(range(1, 13)), cap, reference=pilot), cap, fcc_blocked=blocked, cyclic_inventory=True)
    wide = solve(all_ys, seasonal_markets(all_ys, 2026, list(range(1, 13)), cap, reference=all_ys, demand_basis="max"), cap,
                 fcc_blocked=blocked, cyclic_inventory=True)
    assert demand_diagnostics(tight)["share_at_cap"] > demand_diagnostics(wide)["share_at_cap"]
    assert wide.profit_k >= tight.profit_k - 1e-6       # more room to sell never lowers margin
