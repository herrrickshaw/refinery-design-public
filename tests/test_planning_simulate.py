"""Price-path simulation: shock process, market construction, strategy ordering, identities."""
import math
from dataclasses import replace

import numpy as np
import pytest

from refinery_design.assay import available_crudes
from refinery_design.planning import Progress, assert_all, check_plan, crude_yield, default_capacity, solve
from refinery_design.planning import simulate
from refinery_design.planning.calibrate import calibrate, load_targets, reference_slate
from refinery_design.planning.simulate import (COMPONENTS, STRATEGIES, ShockSpec, check_inputs, check_learning_forecast, check_regime, check_shock_statistics,
                                               conditional_factors, default_spec, draw_factors, historical_vols, load_inputs, month_market, paired,
                                               run_regime, summarise, ys_keys)
from refinery_design.planning.yields import fcc_operability_flags

BLOCKED = frozenset({"cold_lake_blend", "kearl"})


@pytest.fixture(scope="module")
def ys():
    return [crude_yield(k) for k in available_crudes()]


@pytest.fixture(scope="module")
def cap(ys):
    return default_capacity([y for y in ys if y.key in ("bakken", "dalia", "upper_zakum")])


@pytest.fixture(scope="module")
def cal(ys):
    return calibrate(ys, next(t for t in load_targets() if t.key == "HPCL/q2_fy2026_27"))


# ---------------------------------------------------------------- inputs and volatility
def test_input_checks_pass():
    assert_all(check_inputs())


def test_historical_vol_matches_an_independent_calculation():
    d = load_inputs()
    ann = list(d["basket_annual_usd_bbl"].values())
    r = [math.log(b / a) for a, b in zip(ann, ann[1:])]
    mean = sum(r) / len(r)
    sd = math.sqrt(sum((x - mean) ** 2 for x in r) / (len(r) - 1))
    v = historical_vols()
    assert v["annual_log_return_std"] == pytest.approx(sd, rel=1e-12)
    assert v["monthly_from_annual"] == pytest.approx(sd / math.sqrt(12), rel=1e-12) and v["n_annual"] == 24 and v["n_monthly_2026"] == 10


def test_input_check_catches_a_disagreement_between_files(monkeypatch):
    d = load_inputs()
    d["basket_monthly_2026_usd_bbl"]["2026-03"] += 1.0
    monkeypatch.setattr(simulate, "load_inputs", lambda: d)
    assert any(not c.passed for c in check_inputs())


def test_default_spec_uses_data_volatility_and_stress_is_larger():
    n, s = default_spec(False), default_spec(True)
    v = historical_vols()
    assert n.sigma_benchmark == pytest.approx(v["monthly_from_annual"]) and s.sigma_benchmark == pytest.approx(v["monthly_2026"])
    assert default_spec(False, crack_scale=2.0).sigma_gasoline == pytest.approx(2.0 * n.sigma_gasoline)


# ---------------------------------------------------------------- shock process
def test_factors_have_the_right_shape_are_reproducible_and_seed_dependent():
    spec = default_spec(True)
    a, b, c = draw_factors(spec, 7, 5, 1), draw_factors(spec, 7, 5, 1), draw_factors(spec, 7, 5, 2)
    assert set(a) == {"benchmark", "gasoline", "distillate", "sulfur"} and all(x.shape == (7, 5) for x in a.values())
    assert all(np.array_equal(a[k], b[k]) for k in a) and not np.array_equal(a["gasoline"], c["gasoline"])
    assert all((x > 0).all() for x in a.values())


def test_zero_sigma_gives_exactly_one_and_scaled_zero_matches():
    f = draw_factors(default_spec(True).scaled(0.0), 4, 6, 3)
    assert all(np.all(x == 1.0) for x in f.values())


def test_rho_one_makes_cracks_move_together_and_phi_zero_removes_persistence():
    spec = ShockSpec(0.1, 0.3, 0.3, 0.3, rho_cracks=1.0, phi=0.0)
    f = draw_factors(spec, 2000, 8, 5)
    assert np.allclose(f["gasoline"], f["distillate"])
    e = np.log(f["benchmark"])
    assert abs(np.corrcoef(e[:, :-1].ravel(), e[:, 1:].ravel())[0, 1]) < 0.05


def test_shock_statistics_pass_and_catch_a_biased_generator(monkeypatch):
    assert_all(check_shock_statistics(default_spec(False)))
    real = simulate.draw_factors
    monkeypatch.setattr(simulate, "draw_factors", lambda *a, **k: {n: x * 1.05 for n, x in real(*a, **k).items()})
    assert any(not c.passed for c in check_shock_statistics(default_spec(False)))


# ---------------------------------------------------------------- one month of market
def test_month_market_applies_factors_and_keeps_storage_off(ys, cap, cal):
    ym = cal.target.months[0]
    base = month_market(ys, cap, cal, ym)
    f = {"benchmark": 1.10, "gasoline": 1.0, "distillate": 1.0, "sulfur": 1.0}
    up = month_market(ys, cap, cal, ym, f)
    w = reference_slate()
    assert sum(w[k] * base.crude_usd_bbl[k] for k in w) == pytest.approx(cal.target.benchmark[ym], abs=1e-9)
    assert sum(w[k] * up.crude_usd_bbl[k] for k in w) == pytest.approx(1.10 * cal.target.benchmark[ym], abs=1e-9)
    assert all(v == 0.0 for v in base.inventory_cap_t.values())
    dist = month_market(ys, cap, cal, ym, {**f, "benchmark": 1.0, "distillate": 1.5})
    assert dist.prices_usd_t["diesel"] > base.prices_usd_t["diesel"] and dist.prices_usd_t["gasoline"] == pytest.approx(base.prices_usd_t["gasoline"])
    sour = month_market(ys, cap, cal, ym, {**f, "benchmark": 1.0, "sulfur": 2.0})
    assert sour.crude_usd_bbl["upper_zakum"] < base.crude_usd_bbl["upper_zakum"]       # a wider sour discount cheapens the sour grade


# ---------------------------------------------------------------- fixed crude (a purchase made before prices are known)
def test_fixed_crude_pins_volumes_and_cannot_beat_the_free_plan(ys, cap, cal):
    m = [month_market(ys, cap, cal, cal.target.months[0])]
    free = solve(ys, m, cap, fcc_blocked=BLOCKED)
    again = solve(ys, m, cap, fcc_blocked=BLOCKED, fixed_crude={(0, k): free.v(f"x[0,{k}]") for k in ys_keys(ys)})
    assert again.profit_k == pytest.approx(free.profit_k, rel=1e-9)
    shifted = {(0, k): free.v(f"x[0,{k}]") for k in ys_keys(ys)}
    shifted[(0, "dalia")] -= 100.0                          # kbbl per month: move 100 kbbl from Dalia to Bakken
    shifted[(0, "bakken")] += 100.0
    pin = solve(ys, m, cap, fcc_blocked=BLOCKED, fixed_crude=shifted)
    assert pin.v("x[0,bakken]") == pytest.approx(shifted[(0, "bakken")]) and pin.v("x[0,dalia]") == pytest.approx(shifted[(0, "dalia")])
    assert pin.profit_k < free.profit_k                      # a worse crude mix, with everything else re-optimised, earns strictly less here


# ---------------------------------------------------------------- regimes
def test_small_regime_passes_every_check_and_orders_the_strategies(ys, cap, cal):
    prog = Progress("t", 4, quiet=True)
    res = run_regime(ys, cap, cal, default_spec(True), 4, blocked=BLOCKED, progress=prog, check_paths=4)
    assert prog.done == 4 and res.n_paths == 4 and res.violations == 0
    assert_all(check_regime(res))
    assert set(res.grm) == set(STRATEGIES) and set(res.net) == set(STRATEGIES[1:]) and len(STRATEGIES) == 6
    assert all(x.shape == (4,) for x in res.grm.values())
    assert (res.net["S3 foresight"] >= res.net["S2 plan+recourse"] - 1e-6).all() and (res.net["S2 plan+recourse"] >= res.net["S1 plan"] - 1e-6).all()
    assert (res.net["S3 foresight"] >= res.net["S2L plan+learning+recourse"] - 1e-6).all()
    assert (res.net["S2L plan+learning+recourse"] >= res.net["S1L plan+learning"] - 1e-6).all()
    assert (res.grm["S1 plan"] > res.grm["S0 reference"]).all() or res.grm["S1 plan"].mean() > res.grm["S0 reference"].mean()
    assert all(res.net[s].mean() < res.grm[s].mean() for s in STRATEGIES[1:])           # net is after hydrotreating cost and import premia


def test_zero_shocks_collapse_the_strategies_and_recover_the_calibration_target(ys, cap, cal):
    res = run_regime(ys, cap, cal, default_spec(True).scaled(0.0), 2, blocked=BLOCKED)
    assert_all(check_regime(res, zero_shock=True))
    assert res.slate_changes == 0.0
    for s in STRATEGIES[1:]:
        assert res.net[s] == pytest.approx(res.forecast_net, abs=1e-6)
    assert res.grm["S0 reference"] == pytest.approx(cal.target.grm_usd_bbl, abs=1e-9)


def test_same_seed_reproduces_and_different_seed_changes_results(ys, cap, cal):
    a = run_regime(ys, cap, cal, default_spec(True), 3, seed=5, blocked=BLOCKED, check_paths=0)
    b = run_regime(ys, cap, cal, default_spec(True), 3, seed=5, blocked=BLOCKED, check_paths=0)
    c = run_regime(ys, cap, cal, default_spec(True), 3, seed=6, blocked=BLOCKED, check_paths=0)
    assert all(np.array_equal(a.net[s], b.net[s]) for s in STRATEGIES[1:]) and not np.array_equal(a.net["S1 plan"], c.net["S1 plan"])


def test_larger_shocks_raise_the_value_of_foresight(ys, cap, cal):
    lo = run_regime(ys, cap, cal, default_spec(True), 20, seed=9, blocked=BLOCKED, check_paths=0)
    hi = run_regime(ys, cap, cal, default_spec(True).scaled(3.0), 20, seed=9, blocked=BLOCKED, check_paths=0)
    gain = lambda r: float((r.net["S3 foresight"] - r.net["S1 plan"]).mean())
    assert gain(hi) > gain(lo) >= -1e-9


def test_regime_check_catches_an_ordering_violation_and_a_wrong_mean(ys, cap, cal):
    res = run_regime(ys, cap, cal, default_spec(True), 3, blocked=BLOCKED, check_paths=0)
    assert any(not c.passed for c in check_regime(replace(res, violations=2)))
    shifted = replace(res, grm={**res.grm, "S0 reference": res.grm["S0 reference"] + 50.0})
    assert any(not c.passed for c in check_regime(shifted))
    assert any(not c.passed for c in check_regime(res, zero_shock=True))              # shocked paths are not equal across strategies


# ---------------------------------------------------------------- statistics helpers
def test_summarise_and_paired_on_known_arrays():
    x = np.arange(1.0, 101.0)
    s = summarise(x)
    assert s["mean"] == pytest.approx(50.5) and s["p5"] == pytest.approx(np.percentile(x, 5)) and s["cvar5"] == pytest.approx(3.0)
    assert s["std"] == pytest.approx(x.std(ddof=1))
    assert summarise(np.array([2.0]))["std"] == 0.0
    m, se = paired(x + 1.0, x)
    assert m == pytest.approx(1.0) and se == 0.0
    m, se = paired(np.array([3.0, 5.0]), np.array([1.0, 1.0]))
    assert m == pytest.approx(3.0) and se == pytest.approx(math.sqrt(2.0) / math.sqrt(2))
    assert paired(np.array([1.0]), np.array([0.5])) == (0.5, 0.0)


def test_forecast_plans_are_blocked_for_the_resid_type_crudes(ys):
    assert {y.key for y in ys if fcc_operability_flags(y)} == set(BLOCKED)


# ---------------------------------------------------------------- learning forecast
def test_conditional_factor_formula_matches_a_brute_force_expectation():
    """E[exp(eps_t - sigma^2/2) | eps_{t-1}] with eps_t = phi eps_{t-1} + sqrt(1-phi^2) sigma z, by direct sampling."""
    spec = ShockSpec(0.1, 0.3, 0.2, 0.4, rho_cracks=0.5, phi=0.6)
    sig = {"benchmark": 0.1, "gasoline": 0.3, "distillate": 0.2, "sulfur": 0.4}
    eps_prev = {"benchmark": 0.15, "gasoline": -0.4, "distillate": 0.25, "sulfur": 0.5}
    prev = {k: math.exp(eps_prev[k] - 0.5 * sig[k] ** 2) for k in COMPONENTS}
    got = conditional_factors(spec, prev)
    z = np.random.default_rng(3).standard_normal(400_000)
    for k in COMPONENTS:
        eps = 0.6 * eps_prev[k] + math.sqrt(1 - 0.36) * sig[k] * z
        mc = np.exp(eps - 0.5 * sig[k] ** 2)
        assert got[k] == pytest.approx(mc.mean(), rel=4 * mc.std() / math.sqrt(len(z)) / mc.mean())


def test_nothing_to_learn_from_gives_the_unconditional_mean_and_zero_sigma_gives_one():
    spec = default_spec(True)
    assert conditional_factors(spec, None) == {k: 1.0 for k in COMPONENTS}
    assert conditional_factors(spec.scaled(0.0), {k: 1.0 for k in COMPONENTS}) == {k: 1.0 for k in COMPONENTS}


def test_a_high_realised_shock_raises_next_months_expected_factor_when_phi_is_positive():
    spec = default_spec(False)
    hi = conditional_factors(spec, {k: 1.4 for k in COMPONENTS})
    lo = conditional_factors(spec, {k: 0.7 for k in COMPONENTS})
    assert all(hi[k] > 1.0 > lo[k] for k in COMPONENTS)
    flat = conditional_factors(replace(spec, phi=0.0), {k: 1.4 for k in COMPONENTS})
    assert all(flat[k] == pytest.approx(math.exp(0.0)) for k in COMPONENTS)


def test_learning_forecast_is_unbiased_and_cuts_error_variance_by_phi_squared_and_the_check_catches_a_bias(monkeypatch):
    assert_all(check_learning_forecast(default_spec(False)))
    real = simulate.conditional_factors
    monkeypatch.setattr(simulate, "conditional_factors", lambda spec, prev: {k: v * 1.1 for k, v in real(spec, prev).items()})
    assert any(not c.passed for c in check_learning_forecast(default_spec(False)))


def test_learning_changes_prices_and_sometimes_the_plan_but_never_in_the_first_month(ys, cap):
    cal = calibrate(ys, next(t for t in load_targets() if t.key == "HPCL/fy2025_26"))
    res = run_regime(ys, cap, cal, default_spec(False), 6, blocked=BLOCKED, check_paths=0)
    assert 0.0 < res.slate_changes_learn <= 1.0 and res.slate_changes_learn != res.slate_changes     # the learning plan is a different plan from the static one
    assert_all(check_regime(res))


def test_hydrotreating_mass_bound_still_bites_when_treated_volumes_are_inflated(ys, cap, cal):
    f = {"benchmark": 1.0, "gasoline": 1.0, "distillate": 1.0, "sulfur": 2.0}
    m = [month_market(ys, cap, cal, cal.target.months[0], f)]
    plan = solve(ys, m, cap, fcc_blocked=BLOCKED)
    th = {n: v * 6.0 for n, v in plan.values.items() if n.startswith(("thd[", "thl[", "thc["))}
    bad = replace(plan, values={**plan.values, **th})
    assert [c for c in check_plan(plan) if "hydrotreating mass" in c.name][0].passed
    assert not [c for c in check_plan(bad) if "hydrotreating mass" in c.name][0].passed


def test_learning_check_skips_a_component_with_zero_volatility():
    spec = replace(default_spec(False), sigma_sulfur=0.0)
    names = [c.name for c in check_learning_forecast(spec, n_paths=2000)]
    assert not any(n.startswith("sulfur") for n in names) and any(n.startswith("benchmark") for n in names)


# ---------------------------------------------------------------- solver robustness
def test_pinned_crude_case_that_highs_first_reported_infeasible_now_solves(ys, cap, cal_h1):
    """Regression: HPCL H1 deck, shocks x4, path 23 month 3 of the sensitivity grid.  The pinned problem is feasible (same constraints as the forecast
    market, where it solves) but HiGHS dual simplex with presolve reported it infeasible."""
    real = {"benchmark": 0.5307931419938235, "gasoline": 0.23362923967713453, "distillate": 0.09811620016611339, "sulfur": 4.442555883605911}
    cond = {"benchmark": 0.8556455625165036, "gasoline": 0.6568739642918032, "distillate": 0.3595527926548168, "sulfur": 3.9813607684447847}
    ym = cal_h1.target.months[2]
    forecast = solve(ys, [month_market(ys, cap, cal_h1, ym, cond)], cap, fcc_blocked=BLOCKED)
    pins = {(0, k): forecast.v(f"x[0,{k}]") for k in ys_keys(ys)}
    plan = solve(ys, [month_market(ys, cap, cal_h1, ym, real)], cap, fcc_blocked=BLOCKED, fixed_crude=pins)
    free = solve(ys, [month_market(ys, cap, cal_h1, ym, real)], cap, fcc_blocked=BLOCKED)
    assert plan.success and plan.profit_k <= free.profit_k + 1e-6
    assert_all(check_plan(plan))


@pytest.fixture(scope="module")
def cal_h1(ys):
    return calibrate(ys, next(t for t in load_targets() if t.key == "HPCL/h1_fy2026_27"))


def test_solver_retries_a_false_infeasible_report_and_records_it(ys, cap, cal, monkeypatch):
    from refinery_design.planning import model
    real, calls = model.linprog, []

    def flaky(*a, **k):
        calls.append(k.get("method"))
        if len(calls) == 1:
            r = real(*a, **k)
            r.status, r.message = 2, "fake infeasible"
            return r
        return real(*a, **k)
    monkeypatch.setattr(model, "linprog", flaky)
    m = [month_market(ys, cap, cal, cal.target.months[0])]
    plan = solve(ys, m, cap, fcc_blocked=BLOCKED)
    assert len(calls) == 2 and plan.success and "retried: attempt 2" in plan.message
    monkeypatch.undo()
    assert plan.profit_k == pytest.approx(solve(ys, m, cap, fcc_blocked=BLOCKED).profit_k, rel=1e-9)


def test_a_really_infeasible_problem_fails_every_attempt_and_still_raises(ys, cap, cal, monkeypatch):
    from refinery_design.planning import model
    from refinery_design.planning.model import PlanningError
    calls = []
    real = model.linprog
    monkeypatch.setattr(model, "linprog", lambda *a, **k: (calls.append(k.get("method")), real(*a, **k))[1])
    m = month_market(ys, cap, cal, cal.target.months[0])
    impossible = replace(m, contract_min_t={**m.contract_min_t, "diesel": 1e9}, import_cap_t={**m.import_cap_t, "diesel": 0.0})
    with pytest.raises(PlanningError, match="after 3 solver attempt"):
        solve(ys, [impossible], cap, fcc_blocked=BLOCKED)
    assert calls == ["highs", "highs", "highs-ipm"]


def test_solver_does_not_retry_unbounded_or_iteration_limit_statuses(ys, cap, cal, monkeypatch):
    from refinery_design.planning import model
    from refinery_design.planning.model import PlanningError
    real, calls = model.linprog, []

    def limit(*a, **k):
        calls.append(1)
        r = real(*a, **k)
        r.status, r.message = 1, "iteration limit"
        return r
    monkeypatch.setattr(model, "linprog", limit)
    with pytest.raises(PlanningError, match="after 1 solver attempt"):
        solve(ys, [month_market(ys, cap, cal, cal.target.months[0])], cap, fcc_blocked=BLOCKED)
    assert len(calls) == 1
