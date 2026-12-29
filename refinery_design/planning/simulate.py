"""Price-path simulation: does optimising help when prices are uncertain, and what is information worth?

Spec.  Months are independent (no storage), so each month is solved on its own.  For a calibrated deck (:mod:`calibrate`) the *forecast* is the deck
as calibrated; the *realised* prices are the forecast hit by mean-one lognormal shocks, AR(1) in time:

* benchmark (volatility estimated from PPAC's own Indian-basket history: data),
* gasoline and distillate cracks (correlated; volatility ILLUSTRATIVE),
* the sour-crude discount (volatility ILLUSTRATIVE).

Strategies, all scored on the same realised paths (common random numbers):

* ``S0 reference``     the calibration's fixed reference slate and configuration: production-basis GRM only (no specs, no costs, no caps).
* ``S1 plan``          decisions that are optimal on the forecast, held fixed (no recourse), re-priced at realised prices.
* ``S2 plan+recourse`` crude volumes as planned on the forecast (bought before prices are known), everything else re-optimised on realised prices.
* ``S1L``/``S2L``      the same two strategies with a LEARNING forecast: the plan is made on the conditional expectation of this month's prices given last
                       month's realised shocks (exact for AR(1) log shocks: factor = exp(phi * eps_prev - phi^2 sigma^2 / 2)); the first month has nothing to learn from.
* ``S3 foresight``     everything optimised on realised prices: the upper bound.

Pathwise S3 >= S2 >= S1 and S3 >= S2L >= S1L (S1's flows are feasible in S2's problem, S2's crude is a restriction of S3's): checked on every month of every path.
No ordering between a learning strategy and its static twin is guaranteed path by path; on average learning should not hurt (statistical check).
Net margin = the LP objective (after hydrotreating cost and import premia); GRM = production-basis, before opex, as in ``grm.py``.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .calibrate import (Calibration, Target, plan_grm_usd_bbl, reference_grm_usd_bbl, reference_slate)
from .checks import Check, assert_all, check_plan, recompute_profit_k
from .market import PRODUCTS, Capacity, Market, seasonal_markets
from .model import solve
from .progress import Progress
from .yields import CrudeYield

_DATA = Path(__file__).resolve().parent.parent / "data"
STRATEGIES = ("S0 reference", "S1 plan", "S2 plan+recourse", "S1L plan+learning", "S2L plan+learning+recourse", "S3 foresight")


def load_inputs() -> dict:
    return json.loads((_DATA / "price_simulation_inputs.json").read_text())


def historical_vols() -> dict:
    """Volatility of the Indian basket from PPAC's series: annual (24 years) scaled to a month, and the 2026 monthly series."""
    d = load_inputs()
    ann = list(d["basket_annual_usd_bbl"].values())
    mon = list(d["basket_monthly_2026_usd_bbl"].values())
    sd = lambda xs: float(np.std(np.diff(np.log(xs)), ddof=1))
    return {"annual_log_return_std": sd(ann), "monthly_from_annual": sd(ann) / math.sqrt(12.0), "monthly_2026": sd(mon),
            "n_annual": len(ann), "n_monthly_2026": len(mon)}


def check_inputs() -> list[Check]:
    d = load_inputs()
    cs = json.loads((_DATA / "crude_sourcing.json").read_text())
    tg = json.loads((_DATA / "grm_calibration_targets.json").read_text())["benchmark_usd_bbl"]
    mon, ann = d["basket_monthly_2026_usd_bbl"], d["basket_annual_usd_bbl"]
    v = historical_vols()
    out = [Check("monthly basket Jan-Jun 2026 agrees with crude_sourcing.json", all(mon[k] == cs["basket_2026_monthly_usd_bbl"][k] for k in cs["basket_2026_monthly_usd_bbl"]), 0.0, 0.0),
           Check("monthly basket Jul-Sep 2026 agrees with the calibration data", all(mon[k] == tg["indian_basket_monthly_2026"][k] for k in ("2026-07", "2026-08", "2026-09")), 0.0, 0.0),
           Check("annual basket 2024-25 and 2025-26 agree with crude_sourcing.json and the calibration data",
                 ann["2024-25"] == cs["basket_annual_usd_bbl"]["2024-25"] and ann["2025-26"] == cs["basket_annual_usd_bbl"]["2025-26"] == tg["indian_basket_fy2025_26_flat"], 0.0, 0.0),
           Check("annual series has 24 fiscal years in order", len(ann) == 24 and list(ann) == sorted(ann), float(len(ann)), 24.0),
           Check("basket volatility estimates are positive and the stress month is more volatile", 0 < v["monthly_from_annual"] < v["monthly_2026"], v["monthly_2026"], 1.0)]
    il = d["illustrative"]
    out.append(Check("persistence in (-1, 1) and correlation in [-1, 1]", abs(il["persistence_phi"]) < 1 and abs(il["crack_correlation_rho"]) <= 1, il["persistence_phi"], 1.0))
    return out


@dataclass(frozen=True)
class ShockSpec:
    sigma_benchmark: float
    sigma_gasoline: float
    sigma_distillate: float
    sigma_sulfur: float
    rho_cracks: float = 0.5
    phi: float = 0.5

    def scaled(self, k: float) -> "ShockSpec":
        return replace(self, sigma_benchmark=self.sigma_benchmark * k, sigma_gasoline=self.sigma_gasoline * k,
                       sigma_distillate=self.sigma_distillate * k, sigma_sulfur=self.sigma_sulfur * k)


def default_spec(stress: bool, crack_scale: float = 1.0) -> ShockSpec:
    il, v = load_inputs()["illustrative"], historical_vols()
    return ShockSpec(v["monthly_2026"] if stress else v["monthly_from_annual"], il["sigma_crack_monthly_log"] * crack_scale,
                     il["sigma_crack_monthly_log"] * crack_scale, il["sigma_sulfur_discount_monthly_log"], il["crack_correlation_rho"], il["persistence_phi"])


def draw_factors(spec: ShockSpec, n_paths: int, n_months: int, seed: int) -> dict:
    """Mean-one lognormal factors, shape (n_paths, n_months), AR(1) in time with stationary standard deviation sigma."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((4, n_paths, n_months))
    z_dist = spec.rho_cracks * z[1] + math.sqrt(1.0 - spec.rho_cracks ** 2) * z[2]
    out = {}
    for name, zz, sig in (("benchmark", z[0], spec.sigma_benchmark), ("gasoline", z[1], spec.sigma_gasoline),
                          ("distillate", z_dist, spec.sigma_distillate), ("sulfur", z[3], spec.sigma_sulfur)):
        eps = np.empty((n_paths, n_months))
        eps[:, 0] = sig * zz[:, 0]
        for t in range(1, n_months):
            eps[:, t] = spec.phi * eps[:, t - 1] + math.sqrt(1.0 - spec.phi ** 2) * sig * zz[:, t]
        out[name] = np.exp(eps - 0.5 * sig ** 2)
    return out


def check_shock_statistics(spec: ShockSpec, n_paths: int = 6000, n_months: int = 12, seed: int = 7) -> list[Check]:
    f = draw_factors(spec, n_paths, n_months, seed)
    out = []
    for name, sig in (("benchmark", spec.sigma_benchmark), ("gasoline", spec.sigma_gasoline), ("sulfur", spec.sigma_sulfur)):
        x = f[name]
        se = x.std() / math.sqrt(x.size)
        out.append(Check(f"{name} factor has mean 1", abs(x.mean() - 1.0) <= 4.0 * se, float(x.mean() - 1.0), 4.0 * se, "within 4 standard errors"))
        e = np.log(x) + 0.5 * sig ** 2
        out.append(Check(f"{name} log-shock std equals sigma", abs(e.std() / sig - 1.0) <= 0.05, float(e.std() / sig - 1.0), 0.05))
    e = np.log(f["gasoline"]) + 0.5 * spec.sigma_gasoline ** 2
    out.append(Check("gasoline shock lag-1 autocorrelation equals phi", abs(np.corrcoef(e[:, :-1].ravel(), e[:, 1:].ravel())[0, 1] - spec.phi) <= 0.03,
                     float(np.corrcoef(e[:, :-1].ravel(), e[:, 1:].ravel())[0, 1] - spec.phi), 0.03))
    d = np.log(f["distillate"]) + 0.5 * spec.sigma_distillate ** 2
    r = float(np.corrcoef(e.ravel(), d.ravel())[0, 1])
    out.append(Check("gasoline-distillate shock correlation equals rho", abs(r - spec.rho_cracks) <= 0.03, r - spec.rho_cracks, 0.03))
    return out


COMPONENTS = ("benchmark", "gasoline", "distillate", "sulfur")


def _sigmas(spec: ShockSpec) -> dict:
    return {"benchmark": spec.sigma_benchmark, "gasoline": spec.sigma_gasoline, "distillate": spec.sigma_distillate, "sulfur": spec.sigma_sulfur}


def conditional_factors(spec: ShockSpec, prev: dict | None) -> dict:
    """Expected factor for this month given last month's realised factors: E[exp(eps_t - sigma^2/2) | eps_{t-1}] = exp(phi eps_{t-1} - phi^2 sigma^2 / 2).
    ``prev=None`` (first month, nothing observed) gives the unconditional mean, 1."""
    sig = _sigmas(spec)
    if prev is None:
        return {k: 1.0 for k in COMPONENTS}
    out = {}
    for k in COMPONENTS:
        eps = math.log(prev[k]) + 0.5 * sig[k] ** 2
        out[k] = math.exp(spec.phi * eps - 0.5 * (spec.phi * sig[k]) ** 2)
    return out


def check_learning_forecast(spec: ShockSpec, n_paths: int = 6000, n_months: int = 12, seed: int = 17) -> list[Check]:
    """The conditional forecast must be unbiased (mean of realised / forecast = 1) and cut the variance of the log forecast error to (1 - phi^2) of the
    unconditional value, which is exactly what learning is supposed to buy."""
    f = draw_factors(spec, n_paths, n_months, seed)
    sig = _sigmas(spec)
    out = []
    for k in COMPONENTS:
        if sig[k] == 0.0:
            continue
        cond = np.array([[conditional_factors(spec, {c: f[c][i, t - 1] for c in COMPONENTS})[k] for t in range(1, n_months)] for i in range(n_paths)])
        ratio = f[k][:, 1:] / cond
        se = ratio.std() / math.sqrt(ratio.size)
        out.append(Check(f"{k}: realised / learning forecast has mean 1", abs(ratio.mean() - 1.0) <= 4.0 * se, float(ratio.mean() - 1.0), 4.0 * se, "within 4 standard errors"))
        e_static = np.log(f[k][:, 1:])
        e_learn = np.log(ratio)
        red = 1.0 - e_learn.var() / e_static.var()
        out.append(Check(f"{k}: learning cuts forecast-error variance by phi^2", abs(red - spec.phi ** 2) <= 0.03, float(red - spec.phi ** 2), 0.03))
    return out


def month_market(ys: list[CrudeYield], cap: Capacity, cal: Calibration, ym: tuple, factors: dict | None = None) -> Market:
    """The calibrated deck for one month, optionally hit by factors; storage off so months decouple."""
    p = replace(cal.params, brent_usd_bbl=cal.target.benchmark[ym], brent_by_month={}, differential_anchor=reference_slate())
    if factors:
        p = replace(p, brent_usd_bbl=p.brent_usd_bbl * factors["benchmark"], gasoline_crack_usd_bbl=p.gasoline_crack_usd_bbl * factors["gasoline"],
                    distillate_crack_usd_bbl=p.distillate_crack_usd_bbl * factors["distillate"],
                    sulfur_discount_usd_bbl_per_wtpct=p.sulfur_discount_usd_bbl_per_wtpct * factors["sulfur"])
    m = seasonal_markets(ys, ym[0], [ym[1]], cap, p, reference=ys, demand_basis="max")[0]
    return replace(m, inventory_cap_t={q: 0.0 for q in PRODUCTS})


@dataclass
class RegimeResult:
    target: Target
    n_paths: int
    months: tuple
    net: dict            # strategy -> (n_paths,) net margin USD/bbl crude (S0 has none)
    grm: dict            # strategy -> (n_paths,) production-basis GRM USD/bbl
    violations: int
    checks: list
    seconds: float
    forecast_net: float  # forecast plan net margin USD/bbl crude
    slate_changes: float  # share of path-months where the foresight crude slate differs from the static forecast plan's
    slate_changes_learn: float  # same, against the learning forecast's plan


def run_regime(ys: list[CrudeYield], cap: Capacity, cal: Calibration, spec: ShockSpec, n_paths: int, seed: int = 11,
               blocked: frozenset = frozenset(), progress: Progress | None = None, check_paths: int = 3) -> RegimeResult:
    t0 = time.perf_counter()
    months = cal.target.months
    T = len(months)
    fac = draw_factors(spec, n_paths, T, seed)
    w = reference_slate()
    F = [month_market(ys, cap, cal, ym) for ym in months]
    plans = [solve(ys, [m], cap, fcc_blocked=blocked) for m in F]
    kb_plan = [p.crude_kbbl(0) for p in plans]
    checks = [Check("forecast plans pass every plan check", all(c.passed for p in plans for c in check_plan(p)), 0.0, 0.0),
              Check("re-pricing a plan at its own forecast reproduces its objective", all(abs(recompute_profit_k(replace(p, markets=[m])) - p.profit_k) <= 1e-6 * max(1.0, abs(p.profit_k))
                                                                                        for p, m in zip(plans, F)), 0.0, 1e-6)]
    net = {s: np.zeros(n_paths) for s in STRATEGIES[1:]}
    grm = {s: np.zeros(n_paths) for s in STRATEGIES}
    kb = {s: np.zeros(n_paths) for s in STRATEGIES}
    keys = ys_keys(ys)
    violations = changed = changed_l = 0
    for i in range(n_paths):
        for t, ym in enumerate(months):
            R = month_market(ys, cap, cal, ym, {k: v[i, t] for k, v in fac.items()})
            prev = None if t == 0 else {k: v[i, t - 1] for k, v in fac.items()}
            PL = solve(ys, [month_market(ys, cap, cal, ym, conditional_factors(spec, prev))], cap, fcc_blocked=blocked) if prev is not None else plans[t]
            p1, p1l = replace(plans[t], markets=[R]), replace(PL, markets=[R])
            n1, n1l = recompute_profit_k(p1), recompute_profit_k(p1l)
            p2 = solve(ys, [R], cap, fcc_blocked=blocked, fixed_crude={(0, k): plans[t].v(f"x[0,{k}]") for k in keys})
            p2l = solve(ys, [R], cap, fcc_blocked=blocked, fixed_crude={(0, k): PL.v(f"x[0,{k}]") for k in keys})
            p3 = solve(ys, [R], cap, fcc_blocked=blocked)
            tol = 1e-6 * max(1.0, abs(p3.profit_k))
            violations += int(not (p3.profit_k >= p2.profit_k - tol and p2.profit_k >= n1 - tol and p3.profit_k >= p2l.profit_k - tol and p2l.profit_k >= n1l - tol))
            changed += int(any(abs(p3.v(f"x[0,{k}]") - plans[t].v(f"x[0,{k}]")) > 1e-3 for k in keys))
            changed_l += int(any(abs(p3.v(f"x[0,{k}]") - PL.v(f"x[0,{k}]")) > 1e-3 for k in keys))
            if i < check_paths:
                assert_all(check_plan(p2) + check_plan(p2l) + check_plan(p3) + check_plan(PL))
            for s, (pl, n) in zip(STRATEGIES[1:], ((p1, n1), (p2, p2.profit_k), (p1l, n1l), (p2l, p2l.profit_k), (p3, p3.profit_k))):
                net[s][i] += n
                grm[s][i] += plan_grm_usd_bbl(pl) * pl.crude_kbbl(0)
                kb[s][i] += pl.crude_kbbl(0)
            k0 = cap.cdu_kbd * R.days * cap.util_max
            grm["S0 reference"][i] += reference_grm_usd_bbl(ys, w, [R]) * k0
            kb["S0 reference"][i] += k0
        if progress:
            progress.update(note=f"{cal.target.key} path {i + 1}")
    for s in STRATEGIES[1:]:
        net[s] = net[s] / kb[s]
    for s in STRATEGIES:
        grm[s] = grm[s] / kb[s]
    return RegimeResult(cal.target, n_paths, months, net, grm, violations, checks, time.perf_counter() - t0,
                        sum(p.profit_k for p in plans) / sum(kb_plan), changed / (n_paths * T), changed_l / (n_paths * T))


def ys_keys(ys: list[CrudeYield]) -> list[str]:
    return [y.key for y in ys]


def summarise(x: np.ndarray) -> dict:
    k = max(1, int(math.ceil(0.05 * len(x))))
    srt = np.sort(x)
    return {"mean": float(x.mean()), "std": float(x.std(ddof=1)) if len(x) > 1 else 0.0, "p5": float(np.percentile(x, 5)),
            "p95": float(np.percentile(x, 95)), "cvar5": float(srt[:k].mean())}


def paired(a: np.ndarray, b: np.ndarray) -> tuple:
    """Mean and standard error of a - b over paths."""
    d = a - b
    return float(d.mean()), (float(d.std(ddof=1) / math.sqrt(len(d))) if len(d) > 1 else 0.0)


def check_regime(res: RegimeResult, zero_shock: bool = False) -> list[Check]:
    out = list(res.checks)
    out.append(Check("pathwise ordering S3 >= S2 >= S1 and S3 >= S2L >= S1L on every month of every path", res.violations == 0, float(res.violations), 0.0))
    if zero_shock:
        n = [res.net[s] for s in STRATEGIES[1:]]
        out.append(Check("zero shocks: all strategies equal the forecast plan", max(abs(x - res.forecast_net).max() for x in n) <= 1e-6, float(max(abs(x - res.forecast_net).max() for x in n)), 1e-6))
        out.append(Check("zero shocks: the reference GRM equals the calibration target", abs(res.grm["S0 reference"] - res.target.grm_usd_bbl).max() <= 1e-9,
                         float(abs(res.grm["S0 reference"] - res.target.grm_usd_bbl).max()), 1e-9))
    else:
        g = res.grm["S0 reference"]
        se = g.std(ddof=1) / math.sqrt(len(g))
        out.append(Check("mean reference GRM equals the calibration target (prices are mean-one and GRM is linear in them)", abs(g.mean() - res.target.grm_usd_bbl) <= 4.0 * se,
                         float(g.mean() - res.target.grm_usd_bbl), 4.0 * se, "within 4 standard errors"))
    for static, learn in (("S1 plan", "S1L plan+learning"), ("S2 plan+recourse", "S2L plan+learning+recourse")):
        m, se = paired(res.net[learn], res.net[static])
        out.append(Check(f"learning does not lower mean net margin ({learn} vs {static})", m >= -3.0 * se - 1e-9, m, -3.0 * se, "statistical: within 3 standard errors"))
    return out
