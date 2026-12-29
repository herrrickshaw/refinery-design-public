"""Consistency checks and implied economics for the Honeywell UOP Table 5 refinery-to-chemicals cases (see docs/MARGIN_IDEAS_COST_VS_ROI.md)."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "refinery_design" / "data" / "margin_ideas_honeywell_table5.json"
LIFE_Y = 20


def annuity(rate: float, years: int) -> float:
    return (1 - (1 + rate) ** -years) / rate


def analyse(d: dict) -> dict:
    c = d["cases"]
    out = {"throughput_mmbbl_yr_range": {}, "implied_base_capex_musd": {}, "increments": {}}
    for k, v in c.items():
        lo, hi = v["ncm_musd_yr"] / (v["ncm_usd_bbl"] + 0.5), v["ncm_musd_yr"] / (v["ncm_usd_bbl"] - 0.5)    # $/bbl is rounded to an integer
        out["throughput_mmbbl_yr_range"][k] = (lo, hi)
    keys = sorted(c)
    for a, b in zip(keys, keys[1:]):
        out["increments"][f"{b}-{a}"] = {"ncm": c[b]["ncm_musd_yr"] - c[a]["ncm_musd_yr"], "npv": c[b]["npv_musd"] - c[a]["npv_musd"],
                                           "capex_pct": c[b]["capex_pct_of_base"] - c[a]["capex_pct_of_base"]}
        # the paper's IRR for case n is relative to case n-1 (case 1: relative to base); implied base cost so a flat 20-y margin increment earns that IRR
        i = out["increments"][f"{b}-{a}"]
        out["implied_base_capex_musd"][b] = i["ncm"] * annuity(c[b]["incr_irr_pct"] / 100, LIFE_Y) / (i["capex_pct"] / 100)
    v1 = c[keys[0]]
    out["implied_base_capex_musd"][keys[0]] = v1["ncm_musd_yr"] * annuity(v1["incr_irr_pct"] / 100, LIFE_Y) / (v1["capex_pct_of_base"] / 100 - 1.0)
    return out


def main() -> None:
    d = json.loads(DATA.read_text())
    r = analyse(d)
    print("Throughput implied by NCM $MM/yr over NCM $/bbl (interval from rounding $/bbl), MMbbl/yr:")
    for k, (lo, hi) in r["throughput_mmbbl_yr_range"].items():
        print(f"  case {k}: {lo:6.0f} .. {hi:6.0f}")
    common = [max(lo for lo, _ in r["throughput_mmbbl_yr_range"].values()), min(hi for _, hi in r["throughput_mmbbl_yr_range"].values())]
    print(f"  common interval {common[0]:.0f} .. {common[1]:.0f}  -> {'CONSISTENT' if common[0] <= common[1] else 'GAP ' + format(100 * (common[0] / common[1] - 1), '.1f') + '%'} (one throughput for all cases; a small gap means the $/bbl is rounded or on a slightly different basis)")
    print("Increments between consecutive cases:")
    for k, v in r["increments"].items():
        print(f"  {k}: NCM {v['ncm']:+d} $MM/yr, NPV {v['npv']:+d} $MM, capex {v['capex_pct']:+d} % of base")
    print(f"  text says case 3 vs 2: NCM +{d['text_claims']['case3_vs_case2_ncm_musd_yr']}, NPV +{d['text_claims']['case3_vs_case2_npv_musd']} -> table gives +{r['increments']['3-2']['ncm']} / +{r['increments']['3-2']['npv']}")
    print(f"Implied base-case installed cost (so a flat {LIFE_Y}-y margin increment earns the stated incremental IRR; untaxed, no ramp-up) $MM:")
    vals = r["implied_base_capex_musd"]
    for k, v in vals.items():
        print(f"  case {k}: {v:8.0f}")
    print(f"  spread max/min = {max(vals.values()) / min(vals.values()):.2f} (a value near 1 supports the reading; the base cost itself is NOT in the paper)")


if __name__ == "__main__":
    main()
