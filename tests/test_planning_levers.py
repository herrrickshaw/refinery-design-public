"""Plant levers: value = re-optimised margin gain; affordable capex = gain / CRF.  Identities, monotonicity and limits (no remembered numbers)."""
import math
from dataclasses import replace

import pytest

from refinery_design.assay import available_crudes
from refinery_design.petrochemical import PetchemAssumptions, capital_recovery_factor
from refinery_design.planning import check_plan, crude_yield, default_capacity, solve
from refinery_design.planning.calibrate import calibrate, load_targets, target_markets
from refinery_design.planning.levers import LEVERS, Lever, added_capacity, affordable_capex_musd, annual_margin_musd, apply, base_markets, evaluate
from refinery_design.planning.yields import fcc_operability_flags


@pytest.fixture(scope="module")
def deck():
    ys = [crude_yield(k) for k in available_crudes()]
    cap = default_capacity([y for y in ys if y.key in ("bakken", "dalia", "upper_zakum")])
    t = next(t for t in load_targets() if t.key == "HPCL/q2_fy2026_27")
    cal = calibrate(ys, t)
    mk = target_markets(ys, t, cal.params, cap, reference=ys, demand_basis="max")
    blocked = frozenset(y.key for y in ys if fcc_operability_flags(y))
    base = solve(ys, base_markets(mk), cap, fcc_blocked=blocked)
    return ys, cap, mk, blocked, base


def test_every_lever_gain_is_nonnegative_and_plans_pass_checks(deck):
    ys, cap, mk, blocked, base = deck
    assert all(c.passed for c in check_plan(base))
    for lv in LEVERS:
        r, plan = evaluate(lv, ys, cap, mk, base, blocked=blocked, cyclic=True)
        assert r.gain_musd_yr >= -1e-6 and all(c.passed for c in check_plan(plan))
        assert r.affordable_musd == pytest.approx(r.gain_musd_yr / capital_recovery_factor(0.12, 20), rel=1e-12)
        assert r.affordable_overrun_musd == pytest.approx(r.affordable_musd / 1.19, rel=1e-12)


def test_factor_one_reproduces_base_and_value_is_concave(deck):
    ys, cap, mk, blocked, base = deck
    c, m = apply(Lever("none", "hdt", 1.0), cap, mk)
    assert annual_margin_musd(solve(ys, m, c, fcc_blocked=blocked)) == pytest.approx(annual_margin_musd(base), abs=1e-9)
    g = []
    for f in (1.1, 1.2, 1.4):
        c, m = apply(Lever("h", "hdt", f), cap, mk)
        g.append(annual_margin_musd(solve(ys, m, c, fcc_blocked=blocked)) - annual_margin_musd(base))
    assert 0 <= g[0] <= g[1] <= g[2] and g[1] <= 2 * g[0] + 1e-6 and g[2] <= 2 * g[1] + 1e-6


def test_apply_touches_only_the_named_constraint(deck):
    ys, cap, mk, blocked, base = deck
    c, m = apply(Lever("x", "fcc", 1.5), cap, mk)
    assert c.fcc_t_per_day == cap.fcc_t_per_day * 1.5 and c.hdt_t_per_day == cap.hdt_t_per_day and c.cdu_kbd == cap.cdu_kbd
    assert all(sum(x.inventory_cap_t.values()) == 0.0 for x in m)
    c, m = apply(Lever("x", "coker", 1.5), cap, mk)
    assert c.coker_t_per_day == cap.coker_t_per_day * 1.5
    c, m = apply(Lever("x", "cdu", 1.05), cap, mk)
    assert c.cdu_kbd == cap.cdu_kbd * 1.05 and m[0].crude_avail_kbbl["dalia"] == pytest.approx(base_markets(mk)[0].crude_avail_kbbl["dalia"] * 1.05)
    c, m = apply(Lever("x", "avail", 2.0), cap, mk)
    assert c == cap and m[0].crude_avail_kbbl["dalia"] == pytest.approx(mk[0].crude_avail_kbbl["dalia"] * 2.0)
    c, m = apply(Lever("x", "storage", 1.0), cap, mk)
    assert c == cap and [x.inventory_cap_t for x in m] == [x.inventory_cap_t for x in mk]
    with pytest.raises(ValueError, match="unknown lever"):
        apply(Lever("x", "magic", 1.0), cap, mk)


def test_added_capacity_units(deck):
    ys, cap, mk, blocked, base = deck
    assert added_capacity(Lever("h", "hdt", 1.2), cap, mk) == (pytest.approx(cap.hdt_t_per_day * 0.2), "t/d")
    assert added_capacity(Lever("c", "cdu", 1.05), cap, mk)[1] == "kbbl/d"
    assert added_capacity(Lever("a", "avail", 1.3), cap, mk) == (0.0, "")
    amt, unit = added_capacity(Lever("s", "storage", 1.0), cap, mk)
    assert unit == "t of tank" and amt == sum(mk[0].inventory_cap_t.values()) > 0


def test_affordable_capex_limits():
    assert affordable_capex_musd(0.0) == 0.0
    a = PetchemAssumptions(hurdle_rate=0.12, life_years=20)
    assert affordable_capex_musd(10.0, a) == pytest.approx(10.0 / capital_recovery_factor(0.12, 20))
    assert affordable_capex_musd(10.0, a, 1.0) == pytest.approx(affordable_capex_musd(10.0, a) / 2.0)
    assert affordable_capex_musd(10.0, replace(a, life_years=40)) > affordable_capex_musd(10.0, a)       # longer life affords more
    with pytest.raises(ValueError):
        affordable_capex_musd(1.0, a, -1.0)


def test_annualisation_is_per_day_scaled(deck):
    ys, cap, mk, blocked, base = deck
    days = sum(m.days for m in base.markets)
    assert annual_margin_musd(base) == pytest.approx(base.profit_k / 1000.0 * 365.0 / days) and math.isfinite(annual_margin_musd(base))
