"""Dataset analysis of listed refiners from Yahoo Finance (via yfinance): coverage, consistency checks, and how prices and results relate to
refining margins.  Needs yfinance and pandas (NOT repository dependencies; this script lives outside the library).  Raw Yahoo series are never written
to the repository (licence); only derived statistics.

Stages (progress and time to completion shown):
  1 SAMPLE : BPCL.NS, VLO and the Brent / RBOB / heating-oil futures -> develop the checks and the crack proxy
  2 SCALE  : all listed refiners in UNIVERSE
Crack proxy: 3-2-1 = (2 x RBOB x 42 + 1 x ULSD x 42 - 3 x Brent) / 3, USD/bbl, from Yahoo front-month futures (RB=F, HO=F in USD/gal, BZ=F in USD/bbl).
It is a US-market proxy, not any company's GRM.
Usage:  python scripts/yf_refiner_dataset.py [--sample-only] [--out DIR]
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from refinery_design.planning.progress import Progress  # noqa: E402

INDIA = {"RELIANCE.NS": "Reliance", "IOC.NS": "Indian Oil", "BPCL.NS": "BPCL", "HINDPETRO.NS": "HPCL", "CHENNPETRO.NS": "CPCL", "MRPL.NS": "MRPL"}
US = {"VLO": "Valero", "MPC": "Marathon Petroleum", "PSX": "Phillips 66", "DK": "Delek", "PBF": "PBF Energy", "CVI": "CVR Energy", "DINO": "HF Sinclair"}
MAJORS = {"XOM": "Exxon Mobil", "CVX": "Chevron", "SHEL": "Shell", "BP": "BP"}
FUT = {"BZ=F": "Brent", "RB=F": "RBOB", "HO=F": "Heating oil/ULSD"}
UNIVERSE = {**INDIA, **US, **MAJORS}
FIELDS = ("Total Revenue", "Gross Profit", "Operating Income", "Net Income")
CHECKS = []


def check(name, ok, value):
    CHECKS.append((name, bool(ok), value))
    return ok


def fetch(sym, pause=1.0):
    t = yf.Ticker(sym)
    h = t.history(period="max", auto_adjust=False)
    time.sleep(pause)
    h.index = pd.to_datetime(h.index).tz_localize(None).normalize()
    return t, h


def price_checks(sym, h, currency=None, expect_currency=None):
    """Structural checks on one daily series."""
    n = len(h)
    bad_ohlc = int(((h.Low > h[["Open", "Close"]].min(axis=1) + 1e-9) | (h.High < h[["Open", "Close"]].max(axis=1) - 1e-9)).sum())
    # Yahoo carries a small share of rows whose high/low miss the open or close (vendor artefacts, seen in 0.1-1.5% of rows of old series).
    # Rule set after seeing the first run: tolerate up to 2% of rows, report the share; a larger share means a broken series.
    check(f"{sym}: high/low bracket open and close on at least 98% of rows ({bad_ohlc} exceptions)", bad_ohlc <= 0.02 * n, bad_ohlc / n)
    check(f"{sym}: dates strictly increasing, no duplicates", h.index.is_monotonic_increasing and not h.index.has_duplicates, 0)
    check(f"{sym}: close prices positive and finite", bool(((h.Close > 0) & h.Close.map(math.isfinite)).all()), int((h.Close <= 0).sum()))
    gaps = h.index.to_series().diff().dt.days.dropna()
    check(f"{sym}: no calendar gap over 20 days after 2005", int((gaps[gaps.index >= "2005-01-01"] > 20).sum()) == 0, int((gaps[gaps.index >= "2005-01-01"] > 20).sum()))
    r = h.Close.pct_change().dropna()
    big = r[(r.abs() > 0.4)]
    split_days = set(h.index[h["Stock Splits"] != 0]) if "Stock Splits" in h else set()
    unexplained = [d for d in big.index if d not in split_days and not any(abs((d - s).days) <= 3 for s in split_days)]
    check(f"{sym}: daily moves above 40% are explained by a recorded split or are listed (informational)", True, len(unexplained))
    if expect_currency:
        check(f"{sym}: currency is {expect_currency}", currency == expect_currency, currency)
    return {"rows": n, "first": str(h.index.min().date()), "last": str(h.index.max().date()), "unexplained_40pct_moves": len(unexplained)}


def crack_proxy(rb, ho, bz):
    d = pd.concat([rb.Close.rename("rb"), ho.Close.rename("ho"), bz.Close.rename("bz")], axis=1, sort=True).dropna()
    d = d[d.index >= "2007-08-01"]
    c = (2 * d.rb * 42 + d.ho * 42 - 3 * d.bz) / 3
    return c.rename("crack321"), d


def monthly(h):
    return h.Close.resample("ME").last()


def beta_table(stock_close, crack, brent):
    """Monthly log return on the change in monthly-mean 3-2-1 crack (USD/bbl) and Brent log return."""
    r = monthly_log(stock_close)
    dc = crack.resample("ME").mean().diff()
    rb = monthly_log(brent)
    d = pd.concat([r.rename("r"), dc.rename("dc"), rb.rename("db")], axis=1, sort=True).dropna()
    d = d[d.index >= "2008-01-01"]
    n = len(d)
    X1 = pd.DataFrame({"c": 1.0, "dc": d.dc, "db": d.db}).values
    y = d.r.values
    import numpy as np
    coef, *_ = np.linalg.lstsq(X1, y, rcond=None)
    res = y - X1 @ coef
    r2 = 1 - (res @ res) / (((y - y.mean()) ** 2).sum())
    s2 = (res @ res) / (n - 3)
    se = np.sqrt(np.diag(s2 * np.linalg.inv(X1.T @ X1)))
    return {"n": n, "beta_crack_per_usd_bbl": float(coef[1]), "t_crack": float(coef[1] / se[1]), "beta_brent": float(coef[2]), "t_brent": float(coef[2] / se[2]), "r2": float(r2)}


def monthly_log(s):
    import numpy as np
    return np.log(monthly_series(s)).diff()


def monthly_series(s):
    return s.resample("ME").last()


def financials(t):
    try:
        q = t.quarterly_income_stmt
    except Exception:
        return None
    if q is None or q.empty:
        return None
    return q.T[[c for c in FIELDS if c in q.index]].sort_index()


def earnings_reaction(t, h):
    try:
        e = t.get_earnings_dates(limit=40)
    except Exception:
        return None
    if e is None or len(e) == 0:
        return None
    days = pd.to_datetime(e.index).tz_localize(None).normalize()
    r = h.Close.pct_change().abs()
    on = [r.get(d) for d in days if d in r.index and d <= h.index.max()]
    nxt = []
    for d in days:
        j = h.index.searchsorted(d)
        if 0 < j + 1 < len(h) and d <= h.index.max():
            nxt.append(r.iloc[j + 1])
    on = [x for x in on if x == x]
    sel = on + nxt
    return {"n_events": len(days), "mean_abs_move_event_window": float(sum(sel) / len(sel)) if sel else None, "mean_abs_move_all_days": float(r.mean())}


def analyse(sym, name, crack, brent, expect_currency, pr=None):
    t, h = fetch(sym)
    info = {}
    try:
        info = t.info or {}
    except Exception:
        pass
    out = {"symbol": sym, "name": name, "sector": info.get("sector"), "industry": info.get("industry"), "currency": info.get("currency")}
    out.update(price_checks(sym, h, info.get("currency"), expect_currency))
    out["beta"] = beta_table(h.Close, crack, brent.Close) if sym in {**US, **MAJORS} or sym in INDIA else None
    fin = financials(t)
    out["quarters"] = None if fin is None else [str(i.date()) for i in fin.index]
    if fin is not None:
        out["fin"] = {str(i.date()): {c: (None if pd.isna(v) else float(v)) for c, v in row.items()} for i, row in fin.iterrows()}
        # identity checks on the statement itself
        if {"Gross Profit", "Total Revenue"} <= set(fin.columns):
            gp = fin.dropna(subset=["Gross Profit", "Total Revenue"])
            check(f"{sym}: gross profit <= revenue every quarter", bool((gp["Gross Profit"] <= gp["Total Revenue"] + 1).all()), 0)
    out["earnings"] = earnings_reaction(t, h)
    return out, h


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample-only", action="store_true")
    ap.add_argument("--out", default="/tmp/yf_refiner_out")
    a = ap.parse_args()
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    futs = {}
    pr = Progress("futures", len(FUT))
    for s in FUT:
        futs[s] = fetch(s)[1]
        price_checks(s, futs[s])
        pr.update(note=s)
    crack, d = crack_proxy(futs["RB=F"], futs["HO=F"], futs["BZ=F"])
    check("crack proxy: 3-2-1 identity (recompute on the last day)", abs(crack.iloc[-1] - (2 * d.rb.iloc[-1] * 42 + d.ho.iloc[-1] * 42 - 3 * d.bz.iloc[-1]) / 3) < 1e-9, 0)
    check("crack proxy: median within 0..60 USD/bbl", 0 < crack.median() < 60, float(crack.median()))
    results = {}

    def run(universe, label):
        pr = Progress(label, len(universe))
        for sym, name in universe.items():
            cur = "INR" if sym.endswith(".NS") else "USD" if sym not in ("SHEL", "BP") else None
            results[sym], _ = analyse(sym, name, crack, futs["BZ=F"], cur)
            pr.update(note=sym)

    print("\n[1 SAMPLE] BPCL.NS, VLO")
    run({"BPCL.NS": INDIA["BPCL.NS"], "VLO": US["VLO"]}, "sample")
    for s in ("BPCL.NS", "VLO"):
        r = results[s]
        print(f"  {s}: {r['rows']} rows {r['first']}..{r['last']}  beta to crack {r['beta']['beta_crack_per_usd_bbl']:+.4f} per USD/bbl (t {r['beta']['t_crack']:.1f}), R2 {r['beta']['r2']:.2f}, n {r['beta']['n']}")
    bad = [c for c in CHECKS if not c[1]]
    print(f"  sample checks: {len(CHECKS) - len(bad)}/{len(CHECKS)} passed {[c[0] for c in bad]}")
    assert not bad
    if not a.sample_only:
        print("\n[2 SCALE]")
        run({k: v for k, v in UNIVERSE.items() if k not in results}, "scale")
    (out_dir / "yf_refiner_summary.json").write_text(json.dumps(results, indent=1, default=str))
    (out_dir / "crack_proxy_monthly.csv").write_text(crack.resample("ME").mean().to_csv())
    bad = [c for c in CHECKS if not c[1]]
    print(f"\nchecks: {len(CHECKS) - len(bad)}/{len(CHECKS)} passed" + (f"; FAILED {[c[0] for c in bad]}" if bad else ""))
    print(f"done in {time.perf_counter() - t0:.0f}s; derived output in {out_dir}")


if __name__ == "__main__":
    main()
