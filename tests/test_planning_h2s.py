"""H2S limit in the planning model: constraint, identities, monotonicity, solvent stoichiometry.  Assumption-labelled inputs are not asserted as facts."""
import math
from dataclasses import replace

import pytest

from refinery_design.assay import available_crudes
from refinery_design.hydrotreater import MW_S
from refinery_design.planning import Specs, check_plan, crude_yield, default_capacity, solve
from refinery_design.planning.calibrate import calibrate, load_targets, target_markets
from refinery_design.planning.checks import h2s_load_t
from refinery_design.planning.levers import SOLVENT_LEVERS, Lever, added_capacity, annual_margin_musd, apply, base_markets
from refinery_design.planning.sulfur import MW_MDEA, circulation_m3_h, peak_h2s_load, size_h2s_capacity, solvent_charge_musd, tight_capacity
from refinery_design.planning.yields import fcc_operability_flags


@pytest.fixture(scope="module")
def deck():
    ys = [crude_yield(k) for k in available_crudes()]
    cap = default_capacity([y for y in ys if y.key in ("bakken", "dalia", "upper_zakum")])
    t = next(t for t in load_targets() if t.key == "HPCL/q2_fy2026_27")
    mk = base_markets(target_markets(ys, t, calibrate(ys, t).params, cap, reference=ys, demand_basis="max"))
    blocked = frozenset(y.key for y in ys if fcc_operability_flags(y))
    return ys, cap, mk, blocked


def test_no_limit_leaves_results_unchanged_and_limit_at_peak_costs_nothing(deck):
    ys, cap, mk, blocked = deck
    free = solve(ys, mk, cap, fcc_blocked=blocked)
    peak = peak_h2s_load(ys, mk, cap, blocked=blocked)
    at_peak = solve(ys, mk, replace(cap, h2s_t_per_day=tight_capacity(peak, 1.0) * (1 + 1e-9)), fcc_blocked=blocked)
    assert at_peak.profit_k == pytest.approx(free.profit_k, rel=1e-9)
    assert all(c.passed for c in check_plan(free))                    # includes the vacuous H2S check


def test_tighter_limit_lowers_margin_monotonically_and_plan_respects_it(deck):
    ys, cap, mk, blocked = deck
    peak = peak_h2s_load(ys, mk, cap, blocked=blocked)
    m = []
    for tt in (1.0, 0.9, 0.7):
        c = replace(cap, h2s_t_per_day=tight_capacity(peak, tt) * (1 + 1e-9 if tt == 1.0 else 1.0))
        p = solve(ys, mk, c, fcc_blocked=blocked)
        assert all(x.passed for x in check_plan(p))
        assert all(h2s_load_t(p, t) / mkt.days <= c.h2s_t_per_day + 1e-6 for t, mkt in enumerate(p.markets))
        m.append(annual_margin_musd(p))
    assert m[0] >= m[1] >= m[2] and m[0] > m[2]
    shadow = [v for k, v in p.shadow.items() if k.startswith("h2s_cap")]
    assert shadow and max(shadow) > 0 and min(shadow) >= -1e-7        # the limit binds and a barrel of relief has positive value


def test_other_fraction_adds_load_and_check_catches_a_violated_limit(deck):
    ys, cap, mk, blocked = deck
    s0, s1 = Specs(), Specs(h2s_other_frac=0.25)
    p0 = solve(ys, mk, cap, s0, fcc_blocked=blocked)
    p1 = solve(ys, mk, cap, s1, fcc_blocked=blocked)
    assert h2s_load_t(p1, 0) > h2s_load_t(p0, 0)
    # hand check of one crude's share: 0.25 x crude sulfur mass
    k = next(k for k in p1.yields if p1.v(f"x[0,{k}]") > 0)
    y = p1.yields[k]
    extra = 0.25 * p1.v(f"x[0,{k}]") * y.t_per_kbbl * y.sulfur_wt / 100.0
    assert extra > 0 and h2s_load_t(p1, 0) >= extra
    cap1 = replace(cap, h2s_t_per_day=0.5 * max(h2s_load_t(p1, t) / m.days for t, m in enumerate(p1.markets)))
    lim = solve(ys, mk, cap1, s1, fcc_blocked=blocked)                  # the limit row includes the other-fraction term
    assert all(h2s_load_t(lim, t) / m.days <= cap1.h2s_t_per_day + 1e-6 for t, m in enumerate(lim.markets)) and lim.profit_k <= p1.profit_k + 1e-6
    bad = replace(p0, capacity=replace(p0.capacity, h2s_t_per_day=0.1 * max(h2s_load_t(p0, t) / m.days for t, m in enumerate(p0.markets))))
    assert not all(c.passed for c in check_plan(bad))


def test_size_from_reference_slate_and_headroom_validation(deck):
    ys, cap, mk, blocked = deck
    c = size_h2s_capacity(ys, mk, cap, blocked=blocked)
    assert c == pytest.approx(1.10 * size_h2s_capacity(ys, mk, cap, blocked=blocked, headroom=1.0), rel=1e-9) and c > 0
    with pytest.raises(ValueError):
        size_h2s_capacity(ys, mk, cap, headroom=0.9)
    with pytest.raises(ValueError):
        tight_capacity(10.0, 0.0)
    with pytest.raises(ValueError):
        tight_capacity(10.0, 1.1)


def test_solvent_levers_scale_the_limit_and_need_one(deck):
    ys, cap, mk, blocked = deck
    c0 = replace(cap, h2s_t_per_day=20.0)
    c1, _ = apply(SOLVENT_LEVERS[1], c0, mk)
    assert c1.h2s_t_per_day == pytest.approx(20.0 * SOLVENT_LEVERS[1].factor)
    assert added_capacity(SOLVENT_LEVERS[1], c0, mk) == (pytest.approx(20.0 * (SOLVENT_LEVERS[1].factor - 1)), "t S/d")
    with pytest.raises(ValueError, match="H2S limit"):
        apply(Lever("x", "h2s", 1.2), cap, mk)
    f = [lv.factor for lv in SOLVENT_LEVERS]
    assert f[0] < f[1] < f[2]


def test_stoichiometry_of_circulation_and_charge():
    assert MW_MDEA == pytest.approx(119.16, abs=0.01)
    q = circulation_m3_h(24.0 * MW_S / 1000.0, 0.5, 0.40)             # exactly 1 kmol H2S/h
    assert q == pytest.approx(1.0 / (0.5 * 0.40 * 1040.0 / MW_MDEA), rel=1e-12)
    assert circulation_m3_h(10, 0.2, 0.4) == pytest.approx(2 * circulation_m3_h(10, 0.4, 0.4), rel=1e-12)       # halving the loading doubles circulation
    assert solvent_charge_musd(10, 0.3, 0.4, 20.0, 1000.0) == pytest.approx(circulation_m3_h(10, 0.3, 0.4) * 20.0 * 1000.0 / 1e6)
    assert math.isfinite(q)
    for bad in ((10, 0.0, 0.4), (10, 1.5, 0.4), (10, 0.3, 0.0), (10, 0.3, 1.0)):
        with pytest.raises(ValueError):
            circulation_m3_h(*bad)
