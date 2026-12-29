"""Consistency checks on the transcribed Honeywell UOP Table 5 and on the derived implied economics."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("margin_ideas_check", ROOT / "examples" / "margin_ideas_check.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
D = json.loads(mod.DATA.read_text())


def test_cases_are_monotonic_in_capex_and_margin():
    c = D["cases"]
    for a, b in (("1", "2"), ("2", "3"), ("3", "4")):
        assert c[b]["capex_pct_of_base"] > c[a]["capex_pct_of_base"] and c[b]["ncm_musd_yr"] > c[a]["ncm_musd_yr"] and c[b]["npv_musd"] > c[a]["npv_musd"]


def test_implied_throughput_agrees_across_cases_within_one_percent():
    r = mod.analyse(D)["throughput_mmbbl_yr_range"]
    gap = max(lo for lo, _ in r.values()) / min(hi for _, hi in r.values()) - 1.0
    assert gap < 0.01                          # a single plant: the $/bbl and $MM/yr rows describe the same throughput (about 164 MMbbl/yr)


def test_text_ncm_claim_disagrees_with_table_and_npv_agrees():
    inc = mod.analyse(D)["increments"]["3-2"]
    assert inc["ncm"] == 2455 and D["text_claims"]["case3_vs_case2_ncm_musd_yr"] == 2550      # recorded inconsistency in the source
    assert abs(inc["npv"] - D["text_claims"]["case3_vs_case2_npv_musd"]) < 20


def test_implied_base_capex_cases_2_to_4_agree_within_15_percent():
    v = mod.analyse(D)["implied_base_capex_musd"]
    vals = [v["2"], v["3"], v["4"]]
    assert max(vals) / min(vals) < 1.15


def test_annuity_limits():
    assert abs(mod.annuity(1e-9, 20) - 20.0) < 1e-5 and mod.annuity(0.5, 20) < 2.0 + 1e-3


def test_main_prints(capsys):
    mod.main()
    out = capsys.readouterr().out
    assert "Implied base-case installed cost" in out and "GAP" in out
