"""Calibration of the planning deck to reported GRMs: identities, not remembered numbers."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from refinery_design.assay import Slate, available_crudes, load_crude
from refinery_design.flowsheet import RefineryConfig, refine
from refinery_design.grm import PriceDeck, calibrate_deck
from refinery_design.planning import (SeasonalParams, Specs, assert_all, check_plan, crude_yield, default_capacity, seasonal_markets, solve)
from refinery_design.planning import market
from refinery_design.planning.calibrate import (calibrate, check_targets_data, load_targets, plan_grm_usd_bbl, reference_grm_usd_bbl,
                                                reference_slate, scaled_params, target_markets)
from refinery_design.planning.market import PRODUCTS

DATA = Path(__file__).parent.parent / "refinery_design" / "data"


@pytest.fixture(scope="module")
def ys():
    return [crude_yield(k) for k in available_crudes()]


@pytest.fixture(scope="module")
def cap(ys):
    return default_capacity([y for y in ys if y.key in ("bakken", "dalia", "upper_zakum")])


@pytest.fixture
def repo_densities(monkeypatch):
    monkeypatch.setitem(market.PRODUCT_DENSITY_KG_M3, "naphtha", 730.0)
    monkeypatch.setitem(market.PRODUCT_DENSITY_KG_M3, "jet", 850.0)


FLAT = replace(SeasonalParams(), gasoline_crack_amp=0.0, distillate_crack_amp=0.0, naphtha_crack_offset=0.0, jet_crack_offset=0.0)


# ---------------------------------------------------------------- data
def test_target_data_checks_pass():
    assert_all(check_targets_data())


def test_targets_come_from_the_comparison_file_and_cover_the_right_months():
    cmp = json.loads((DATA / "grm_comparison_2026.json").read_text())
    ts = {t.key: t for t in load_targets()}
    assert len(ts) == 9 and len(load_targets(include_net_of_levies=True)) == 10
    assert ts["HPCL/fy2025_26"].grm_usd_bbl == cmp["ppac_grm"]["fy2025_26"]["HPCL"]
    assert ts["CPCL/h1_fy2026_27"].grm_usd_bbl == cmp["ppac_grm"]["h1_fy2026_27_apr_sep_2026"]["CPCL"]
    assert ts["BPCL/q2_fy2026_27"].grm_usd_bbl == cmp["company_reported_q2_fy2026_27_jul_sep_2026"]["BPCL"]["grm"]
    assert [len(ts[k].months) for k in ("HPCL/fy2025_26", "HPCL/q2_fy2026_27", "HPCL/h1_fy2026_27")] == [12, 3, 6]
    assert ts["HPCL/fy2025_26"].months[0] == (2025, 4) and ts["HPCL/fy2025_26"].months[-1] == (2026, 3)


def test_reference_slate_is_the_ppac_basket_formula():
    w = reference_slate()
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-12)
    assert w["upper_zakum"] == pytest.approx(0.7562) and w["azeri_btc"] == pytest.approx(0.2438)


# ---------------------------------------------------------------- calibration identities
@pytest.mark.parametrize("key", [t.key for t in load_targets(include_net_of_levies=True)])
def test_reference_grm_equals_target_and_is_linear_in_scale(ys, key):
    t = next(x for x in load_targets(include_net_of_levies=True) if x.key == key)
    c = calibrate(ys, t)
    assert c.reference_grm == pytest.approx(t.grm_usd_bbl, abs=1e-9)
    assert c.linearity_gap < 1e-9
    assert c.scale > 0


def test_higher_target_needs_larger_crack_scale(ys):
    ts = {t.key: calibrate(ys, t).scale for t in load_targets()}
    assert ts["HPCL/fy2025_26"] < ts["CPCL/fy2025_26"] < ts["BPCL/fy2025_26"]
    assert ts["CPCL/h1_fy2026_27"] < ts["HPCL/h1_fy2026_27"] < ts["BPCL/h1_fy2026_27"]


def test_target_below_zero_crack_margin_is_refused(ys):
    t = replace(load_targets()[0], grm_usd_bbl=-50.0)
    with pytest.raises(ValueError):
        calibrate(ys, t)


def test_single_crude_zero_features_reproduces_grm_calibrate_deck_exactly(ys, repo_densities):
    """Second route: grm.calibrate_deck on refine(crude) with the same prices must give the same cracks (single crude, no seasonality/offsets)."""
    t = load_targets()[1]                                                        # HPCL FY2025-26, flat benchmark
    c = calibrate(ys, t, replace(FLAT, differential_anchor={"bakken": 1.0}), weights={"bakken": 1.0})
    bench = sum(t.benchmark.values()) / len(t.benchmark)
    d = calibrate_deck(refine(load_crude("bakken"), 200_000, RefineryConfig()), PriceDeck(bench), t.grm_usd_bbl)
    assert c.cracks_usd_bbl["gasoline"] == pytest.approx(d.cracks_usd_bbl["gasoline_range"], rel=1e-9)
    assert c.cracks_usd_bbl["diesel"] == pytest.approx(d.cracks_usd_bbl["middle_distillate"], rel=1e-9)


def test_reference_slate_matches_repo_calibration_within_one_percent_on_the_same_basis(ys, repo_densities):
    """Blending per-crude runs differs slightly from running the blend through the FCC; the gap must stay small."""
    w = reference_slate()
    res = refine(Slate([(load_crude(k), v) for k, v in w.items()]), 200_000, RefineryConfig())
    t = next(x for x in load_targets() if x.key == "HPCL/fy2025_26")
    c = calibrate(ys, t, FLAT)
    d = calibrate_deck(res, PriceDeck(sum(t.benchmark.values()) / len(t.benchmark)), t.grm_usd_bbl).cracks_usd_bbl
    assert abs(c.cracks_usd_bbl["diesel"] / d["middle_distillate"] - 1) < 0.01
    assert abs(c.cracks_usd_bbl["gasoline"] / d["gasoline_range"] - 1) < 0.01


# ---------------------------------------------------------------- deck mechanics
def test_anchor_makes_the_reference_slate_cost_exactly_the_benchmark(ys, cap):
    w = reference_slate()
    mk = seasonal_markets(ys, 2026, [5], cap, replace(SeasonalParams(), brent_usd_bbl=77.0, differential_anchor=w))[0]
    assert sum(w[k] * mk.crude_usd_bbl[k] for k in w) == pytest.approx(77.0, abs=1e-9)


def test_without_anchor_the_sour_discount_would_lower_reference_cost(ys, cap):
    w = reference_slate()
    mk = seasonal_markets(ys, 2026, [5], cap, replace(SeasonalParams(), brent_usd_bbl=77.0))[0]
    assert sum(w[k] * mk.crude_usd_bbl[k] for k in w) < 77.0 - 1.0


def test_brent_by_month_overrides_only_its_month(ys, cap):
    p = replace(SeasonalParams(), brent_usd_bbl=80.0, brent_by_month={3: 100.0})
    mk = {m.month: m for m in seasonal_markets(ys, 2026, [2, 3, 4], cap, p)}
    assert mk[3].crude_usd_bbl["bakken"] - mk[2].crude_usd_bbl["bakken"] == pytest.approx(20.0, abs=1e-9)
    assert mk[4].crude_usd_bbl["bakken"] == pytest.approx(mk[2].crude_usd_bbl["bakken"], abs=1e-9)


def test_scaled_params_scale_every_crack_and_nothing_else():
    p = SeasonalParams()
    s = scaled_params(p, 2.0)
    assert s.gasoline_crack_usd_bbl == 2 * p.gasoline_crack_usd_bbl and s.distillate_crack_usd_bbl == 2 * p.distillate_crack_usd_bbl
    assert s.naphtha_crack_offset == 2 * p.naphtha_crack_offset and s.jet_crack_offset == 2 * p.jet_crack_offset
    assert s.brent_usd_bbl == p.brent_usd_bbl and s.butane_cap_mid == p.butane_cap_mid


# ---------------------------------------------------------------- the optimiser under a calibrated deck
def _plan(ys, cap, cal, specs=Specs(), **kw):
    mk = target_markets(ys, cal.target, cal.params, cap, reference=ys, demand_basis="max")
    mk = [replace(m, inventory_cap_t={p: 0.0 for p in PRODUCTS}) for m in mk]
    return solve(ys, mk, cap, specs, fcc_blocked=frozenset({"cold_lake_blend", "kearl"}), **kw)


def test_plan_grm_accounting_identity_with_imports(ys, cap):
    """No storage, no hydrotreating cost: objective = production worth - crude - import premium paid.  The production-basis GRM leaves the premium out."""
    cal = calibrate(ys, next(t for t in load_targets() if t.key == "HPCL/q2_fy2026_27"))
    plan = _plan(ys, cap, cal, Specs(diesel_sulfur_ppm=1e6, hdt_opex_usd_t=0.0, h2_usd_kg=0.0))
    kb = sum(plan.crude_kbbl(t) for t in range(len(plan.markets)))
    premium_k = sum(plan.v(f"imp[{t},{p}]") * m.import_premium_usd_t for t, m in enumerate(plan.markets) for p in PRODUCTS) / 1000.0
    assert plan_grm_usd_bbl(plan) * kb == pytest.approx(plan.profit_k + premium_k, rel=1e-9)


def test_plan_grm_equals_objective_per_barrel_when_floors_are_not_binding(ys, cap):
    cal = calibrate(ys, next(t for t in load_targets() if t.key == "HPCL/q2_fy2026_27"))
    mk = target_markets(ys, cal.target, cal.params, cap, reference=ys, demand_basis="max")
    mk = [replace(m, inventory_cap_t={p: 0.0 for p in PRODUCTS}, contract_min_t={p: 0.0 for p in PRODUCTS}) for m in mk]
    plan = solve(ys, mk, cap, Specs(diesel_sulfur_ppm=1e6, hdt_opex_usd_t=0.0, h2_usd_kg=0.0), fcc_blocked=frozenset({"cold_lake_blend", "kearl"}))
    assert sum(plan.v(f"imp[{t},{p}]") for t in range(len(mk)) for p in PRODUCTS) == pytest.approx(0.0, abs=1e-6)
    kb = sum(plan.crude_kbbl(t) for t in range(len(mk)))
    assert plan_grm_usd_bbl(plan) == pytest.approx(plan.profit_k / kb, rel=1e-9)


def test_plans_under_calibrated_decks_pass_checks_and_order_with_the_targets(ys, cap):
    cals = {t.key: calibrate(ys, t) for t in load_targets() if t.key.endswith("fy2025_26")}
    grm = {}
    for k, c in cals.items():
        plan = _plan(ys, cap, c)
        assert_all(check_plan(plan))
        grm[k] = plan_grm_usd_bbl(plan)
    assert grm["HPCL/fy2025_26"] < grm["CPCL/fy2025_26"] < grm["BPCL/fy2025_26"]


def test_reference_grm_function_rejects_weights_that_do_not_sum_to_one(ys, cap):
    t = load_targets()[0]
    with pytest.raises(ValueError):
        reference_grm_usd_bbl(ys, {"bakken": 0.5}, target_markets(ys, t, SeasonalParams(), cap))
