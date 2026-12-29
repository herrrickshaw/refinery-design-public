"""Consistency checks on the 2026 GRM comparison data (identities, not remembered values)."""
import json
from pathlib import Path

D = json.loads((Path(__file__).parent.parent / "refinery_design" / "data" / "grm_comparison_2026.json").read_text())
P = D["ppac_grm"]
Q2 = D["company_reported_q2_fy2026_27_jul_sep_2026"]


def test_h1_is_between_q1_and_q2_and_near_their_average():
    for co in ("BPCL", "HPCL", "CPCL"):
        q1, q2, h1 = P["q1_fy2026_27_apr_jun_2026"][co], Q2[co]["grm"], P["h1_fy2026_27_apr_sep_2026"][co]
        assert min(q1, q2) <= h1 <= max(q1, q2), co
        assert abs(h1 - (q1 + q2) / 2) < 1.0, co


def test_derived_nrl_q2_reproduces_h1_at_equal_weights():
    q1, h1 = P["q1_fy2026_27_apr_jun_2026"]["NRL"], P["h1_fy2026_27_apr_sep_2026"]["NRL"]
    assert Q2["NRL"]["derived_equal_weight_estimate"] == round(2 * h1 - q1, 1)
    assert Q2["NRL"]["grm"] is None and Q2["NRL"]["grade"] == "derived"


def test_h1_ranking():
    h1 = {k: v for k, v in P["h1_fy2026_27_apr_sep_2026"].items() if v is not None}
    assert list(sorted(h1, key=h1.get, reverse=True)) == ["BPCL", "NRL", "HPCL", "CPCL"]


def test_every_row_is_graded_and_nothing_overclaims():
    assert P["grade"] == "C"
    for co, r in Q2.items():
        if r.get("grm") is not None:
            assert r["grade"] in ("B", "C"), co
    assert all(b["grade"] in ("B", "C") for b in D["global_benchmarks"])


def test_no_published_value_for_stopped_reporters():
    for co in ("IOCL", "MRPL"):
        assert P["h1_fy2026_27_apr_sep_2026"][co] is None and P["fy2025_26"][co] is None


def test_bpcl_net_of_levies_is_below_headline():
    b = Q2["BPCL"]
    assert 0 < b["net_of_levies_approx"] < b["grm"]
