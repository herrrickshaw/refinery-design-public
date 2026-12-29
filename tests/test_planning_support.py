"""Support code of the planning layer: check reporting, progress/ETA formatting, plan report, solver guards, calibration refusals."""
import io
import math
from dataclasses import replace

import pytest

from refinery_design.planning import (Check, Progress, SeasonalParams, assert_all, check_plan, crude_yield, default_capacity, seasonal_markets,
                                      solve)
from refinery_design.planning.calibrate import calibrate, load_targets
from refinery_design.planning.model import _LP
from refinery_design.planning.progress import fmt_seconds
from refinery_design.planning.report import format_plan

PILOT = ["bakken", "dalia", "upper_zakum"]


@pytest.fixture(scope="module")
def ys():
    return [crude_yield(k) for k in PILOT]


@pytest.fixture(scope="module")
def cap(ys):
    return default_capacity(ys)


# ---------------------------------------------------------------- check reporting
def test_check_line_shows_status_name_value_and_tolerance():
    ok, bad = Check("mass closes", True, 1.5e-12, 1e-9, "per product"), Check("capacity", False, 0.25, 1e-9)
    assert ok.line().startswith("[PASS] mass closes: 1.5e-12 (tol 1e-09) per product")
    assert bad.line().startswith("[FAIL] capacity: 0.25") and not bad.line().endswith(" ")


def test_assert_all_is_silent_when_everything_passes_and_lists_every_failure_otherwise():
    assert_all([Check("a", True, 0.0, 0.0)])
    with pytest.raises(AssertionError) as e:
        assert_all([Check("a", True, 0.0, 0.0), Check("b", False, 1.0, 0.1), Check("c", False, 2.0, 0.1)])
    msg = str(e.value)
    assert "[FAIL] b" in msg and "[FAIL] c" in msg and "[PASS] a" not in msg


def test_assert_all_raises_on_a_corrupted_plan(ys, cap):
    plan = solve(ys, seasonal_markets(ys, 2026, [3], cap), cap)
    bad = replace(plan, values={**plan.values, "x[0,bakken]": plan.values["x[0,bakken]"] * 1.5})
    with pytest.raises(AssertionError):
        assert_all(check_plan(bad))


# ---------------------------------------------------------------- solver guard
def test_lp_builder_refuses_a_duplicate_variable_name():
    lp = _LP()
    lp.var("a")
    with pytest.raises(KeyError):
        lp.var("a")


# ---------------------------------------------------------------- progress
@pytest.mark.parametrize("seconds,text", [(0.04, "0.0s"), (5.0, "5.0s"), (59.9, "59.9s"), (125.0, "2m05s"), (3599.0, "59m59s"), (7500.0, "2h05m")])
def test_fmt_seconds(seconds, text):
    assert fmt_seconds(seconds) == text


def test_eta_is_unknown_before_the_first_item_and_shown_as_a_question_mark():
    pr = Progress("x", 3, stream=io.StringIO())
    assert math.isnan(pr.eta_s())
    assert "ETA ?" in pr.line()


def test_quiet_progress_returns_the_line_without_printing():
    s = io.StringIO()
    pr = Progress("q", 2, stream=s, quiet=True)
    line = pr.update(note="n")
    assert s.getvalue() == "" and "1/2" in line and " 50%" in line and line.endswith("n")


# ---------------------------------------------------------------- plan report
def test_format_plan_reports_each_month_slate_stock_and_binding_limits(ys, cap):
    plan = solve(ys, seasonal_markets(ys, 2026, [10, 11, 12], cap), cap)
    text = format_plan(plan)
    for label in ("2026-10", "2026-11", "2026-12"):
        assert f"{label}: crude kbd [" in text
    assert text.count("FCC: gasoline mode") == 3 and "net margin" in text and "USD/bbl crude" in text
    assert "closing stock kt: diesel" in text            # stock is built ahead of December in this plan
    assert "binding limits" in text and "diesel_sulfur" in text


def test_format_plan_lists_imports_when_floors_force_them(ys, cap):
    p = SeasonalParams(contract_min_frac=1.0, import_cap_frac=0.6)
    plan = solve(ys, seasonal_markets(ys, 2026, [6], cap, p), cap)
    imported = [q for q in ("lpg", "naphtha", "gasoline", "jet", "diesel", "fuel_oil", "petcoke") if plan.v(f"imp[0,{q}]") > 1e-6]
    text = format_plan(plan)
    if imported:
        assert f"imports kt: {imported[0]} " in text
    else:
        assert "imports kt: none" in text


def test_format_plan_says_none_when_there_is_nothing_to_report(ys, cap):
    p = SeasonalParams(contract_min_frac=0.0)
    plan = solve(ys, seasonal_markets(ys, 2026, [6], cap, p), cap)
    assert "imports kt: none   closing stock kt: none" in format_plan(plan)


# ---------------------------------------------------------------- calibration refusal
def test_calibration_refuses_when_the_cracks_cannot_move_the_reference_grm(ys):
    dead = replace(SeasonalParams(), gasoline_crack_usd_bbl=0.0, distillate_crack_usd_bbl=0.0, naphtha_crack_offset=0.0, jet_crack_offset=0.0)
    with pytest.raises(ValueError, match="does not respond"):
        calibrate(ys + [crude_yield("azeri_btc")], load_targets()[0], dead)
