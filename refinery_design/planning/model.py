"""Multi-period refinery planning LP: which crudes to buy, how to run the FCC, what to blend and sell, in each month.

Spec (what it takes, returns and refuses)
-----------------------------------------
Takes: yield vectors (:mod:`yields`), one :class:`~market.Market` per period, unit :class:`~market.Capacity`, blend/spec
:class:`~market.Specs`.  Returns a :class:`Plan` (flows, duals, objective).  Raises if the LP is infeasible or unbounded: it never
returns a partial plan as if it were optimal.

``fixed_crude`` ({(period index, grade): kbbl}) pins crude volumes (a crude purchase made before prices are known); everything else stays free.

Decisions per period: crude run by grade (kbbl); VGO fed to the FCC by mode (t); residue to the coker (t); LCO and coker gas oil
blended into diesel; diesel-range hydrotreating by source stream (t); butane and straight-run naphtha routed into gasoline; sales
(bounded by seasonal demand, floored by term contracts); product imports (only ever used to cover a floor); product inventory.

Objective (maximised, USD thousand): product sales - crude (x (1 + fuel-and-loss %)) - variable opex - hydrotreating (opex + hydrogen) -
imports - inventory carry.  With no opex, hydrotreating, imports or carry active this is the repo's GRM definition (``grm.py``);
tested against ``grm.gross_refining_margin`` on single-crude cases.

Units: crude kbbl, products tonnes, money USD thousand.  Linear throughout: yields are fixed per crude and FCC mode; the sulfur and
blend-share limits are linear in the flows; hydrotreating is mass-neutral (the check reports the neglected sulfur mass).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linprog

from ..grm import UNMODELLED_FUEL_LOSS_PCT
from ..hydrotreater import MW_H2, MW_S
from .market import PRODUCTS, Capacity, Market, Specs
from .yields import MODES, CrudeYield

H2_PER_S_MOL = 3.0         # hydrotreater.hydrotreat default (desulfurisation stoichiometry)
H2_LOSS_FRAC = 0.25        # hydrotreater.hydrotreat default (make-up over chemical consumption)


# HiGHS dual simplex with presolve can report a feasible LP as infeasible (seen with many fixed columns and extreme simulated price vectors; interior point
# and presolve-off both solve it).  A genuinely infeasible LP fails every attempt, so it still raises.
SOLVER_ATTEMPTS = (('highs', None), ('highs', {'presolve': False}), ('highs-ipm', None))


class PlanningError(RuntimeError):
    pass


def hdt_cost_usd_t(s_in: float, specs: Specs) -> float:
    """Hydrotreating cost per tonne of a stream with sulfur ``s_in`` (kg/kg): fixed opex + hydrogen for the sulfur removed."""
    s_rm = max(0.0, s_in - specs.treated_sulfur_ppm * 1e-6)
    h2_kg = H2_PER_S_MOL * s_rm * 1000.0 / MW_S * MW_H2 / (1.0 - H2_LOSS_FRAC)
    return specs.hdt_opex_usd_t + specs.h2_usd_kg * h2_kg


def h2s_row(Y: dict, t: int, specs: Specs, s_t: float) -> dict:
    """Sulfur (t S) sent to the amine/sulfur-recovery train in month ``t`` per unit of each decision variable: sulfur removed by the modelled
    hydrotreaters (stream sulfur minus treated sulfur, kg/kg) plus ``h2s_other_frac`` of the crude sulfur (units the LP does not model)."""
    row = {}
    for k, y in Y.items():
        if (y.diesel_sulfur - s_t) > 0:
            row[f"thd[{t},{k}]"] = y.diesel_sulfur - s_t
        if (y.coker.gas_oil_sulfur - s_t) > 0:
            row[f"thc[{t},{k}]"] = y.coker.gas_oil_sulfur - s_t
        for m in MODES:
            if (y.fcc[m].lco_sulfur - s_t) > 0:
                row[f"thl[{t},{k},{m}]"] = y.fcc[m].lco_sulfur - s_t
        if specs.h2s_other_frac:
            row[f"x[{t},{k}]"] = specs.h2s_other_frac * y.t_per_kbbl * y.sulfur_wt / 100.0
    return row


class _LP:
    def __init__(self):
        self.names, self.cost, self.lb, self.ub = [], [], [], []
        self.index = {}
        self.le_rows, self.eq_rows = [], []

    def var(self, name, cost=0.0, lb=0.0, ub=None):
        if name in self.index:
            raise KeyError(name)
        self.index[name] = len(self.names)
        self.names.append(name)
        self.cost.append(cost)
        self.lb.append(lb)
        self.ub.append(ub)

    def le(self, name, coefs, rhs):
        self.le_rows.append((name, coefs, rhs))

    def eq(self, name, coefs, rhs):
        self.eq_rows.append((name, coefs, rhs))

    def _mat(self, rows):
        A = np.zeros((len(rows), len(self.names)))
        for r, (_, coefs, _) in enumerate(rows):
            for k, c in coefs.items():
                A[r, self.index[k]] += c
        return A, np.array([r[2] for r in rows], dtype=float)


@dataclass
class Plan:
    success: bool
    message: str
    profit_k: float
    values: dict
    shadow: dict
    slack: dict
    markets: list
    yields: dict
    capacity: Capacity
    specs: Specs
    options: dict = field(default_factory=dict)
    le_residual_max: float = 0.0
    eq_residual_max: float = 0.0
    n_vars: int = 0
    n_rows: int = 0

    def v(self, name: str) -> float:
        return self.values.get(name, 0.0)

    def crude_kbbl(self, t: int, key: str | None = None) -> float:
        keys = [key] if key else list(self.yields)
        return sum(self.v(f"x[{t},{k}]") for k in keys)

    def fcc_mode_split(self, t: int) -> dict:
        return {m: sum(self.v(f"v[{t},{k},{m}]") for k in self.yields) for m in MODES}


def solve(yields: list[CrudeYield], markets: list[Market], cap: Capacity, specs: Specs = Specs(), *, full_conversion: bool = False,
          gasoline_mode_only: bool = False, opening_inventory: dict | None = None, fcc_blocked: frozenset = frozenset(),
          cyclic_inventory: bool = False, fixed_crude: dict | None = None) -> Plan:
    Y = {y.key: y for y in yields}
    loss = (UNMODELLED_FUEL_LOSS_PCT if specs.fuel_loss_pct is None else specs.fuel_loss_pct) / 100.0
    spec = specs.diesel_sulfur_ppm * 1e-6
    s_t = specs.treated_sulfur_ppm * 1e-6
    opening = opening_inventory or {}
    lp = _LP()
    T = range(len(markets))
    if cyclic_inventory:
        if opening_inventory:
            raise ValueError("cyclic_inventory and opening_inventory are mutually exclusive")
        for p in PRODUCTS:
            lp.var(f"inv0[{p}]", ub=markets[0].inventory_cap_t[p])

    for t in T:
        mk = markets[t]
        for k, y in Y.items():
            fx = (fixed_crude or {}).get((t, k))
            lp.var(f"x[{t},{k}]", cost=mk.crude_usd_bbl[k] * (1.0 + loss) + specs.opex_usd_bbl,
                   lb=0.0 if fx is None else fx, ub=mk.crude_avail_kbbl[k] if fx is None else fx)
            lp.var(f"c[{t},{k}]")
            lp.var(f"cgi[{t},{k}]")
            if (y.diesel_sulfur - s_t) > 0:
                lp.var(f"thd[{t},{k}]", cost=hdt_cost_usd_t(y.diesel_sulfur, specs) / 1000.0)
            if (y.coker.gas_oil_sulfur - s_t) > 0:
                lp.var(f"thc[{t},{k}]", cost=hdt_cost_usd_t(y.coker.gas_oil_sulfur, specs) / 1000.0)
            for m in MODES:
                lp.var(f"v[{t},{k},{m}]", ub=0.0 if ((gasoline_mode_only and m != "gasoline") or k in fcc_blocked) else None)
                lp.var(f"lci[{t},{k},{m}]")
                if (y.fcc[m].lco_sulfur - s_t) > 0:
                    lp.var(f"thl[{t},{k},{m}]", cost=hdt_cost_usd_t(y.fcc[m].lco_sulfur, specs) / 1000.0)
        lp.var(f"b[{t}]")
        lp.var(f"ng[{t}]")
        for p in PRODUCTS:
            price = mk.prices_usd_t[p]
            lp.var(f"sold[{t},{p}]", cost=-price / 1000.0, lb=mk.contract_min_t[p], ub=mk.demand_cap_t[p])
            lp.var(f"imp[{t},{p}]", cost=(price + mk.import_premium_usd_t) / 1000.0, ub=mk.import_cap_t[p])
            lp.var(f"inv[{t},{p}]", cost=mk.carry_frac * price / 1000.0, ub=mk.inventory_cap_t[p])

    def supply(t, p):
        c = {}
        add = lambda k, v: c.__setitem__(k, c.get(k, 0.0) + v)
        for k, y in Y.items():
            x, cc, cgi = f"x[{t},{k}]", f"c[{t},{k}]", f"cgi[{t},{k}]"
            if p == "lpg":
                add(x, y.lpg)
                for m in MODES:
                    add(f"v[{t},{k},{m}]", y.fcc[m].lpg)
            elif p == "naphtha":
                add(x, y.naphtha)
            elif p == "gasoline":
                add(cc, y.coker.naphtha)
                for m in MODES:
                    add(f"v[{t},{k},{m}]", y.fcc[m].gasoline)
            elif p == "jet":
                add(x, y.kero)
            elif p == "diesel":
                add(x, y.diesel)
                add(cgi, 1.0)
                for m in MODES:
                    add(f"lci[{t},{k},{m}]", 1.0)
            elif p == "fuel_oil":
                add(x, y.vgo + y.vr)
                add(cc, -1.0 + y.coker.gas_oil)
                add(cgi, -1.0)
                for m in MODES:
                    add(f"v[{t},{k},{m}]", -1.0 + y.fcc[m].slurry + y.fcc[m].lco)
                    add(f"lci[{t},{k},{m}]", -1.0)
            elif p == "petcoke":
                add(cc, y.coker.coke)
        if p == "lpg":
            add(f"b[{t}]", -1.0)
        elif p == "naphtha":
            add(f"ng[{t}]", -1.0)
        elif p == "gasoline":
            add(f"ng[{t}]", 1.0)
            add(f"b[{t}]", 1.0)
        return c

    for t in T:
        mk = markets[t]
        L = mk.label
        lp.le(f"cdu_max[{L}]", {f"x[{t},{k}]": 1.0 for k in Y}, cap.cdu_kbd * mk.days * cap.util_max)
        lp.le(f"cdu_min[{L}]", {f"x[{t},{k}]": -1.0 for k in Y}, -cap.cdu_kbd * mk.days * cap.util_min)
        lp.le(f"fcc_cap[{L}]", {f"v[{t},{k},{m}]": 1.0 for k in Y for m in MODES}, cap.fcc_t_per_day * mk.days)
        lp.le(f"coker_cap[{L}]", {f"c[{t},{k}]": 1.0 for k in Y}, cap.coker_t_per_day * mk.days)
        th = {n: 1.0 for n in lp.names if n.split("[")[0] in ("thd", "thl", "thc") and n.split("[")[1].split(",")[0] == str(t)}
        lp.le(f"hdt_cap[{L}]", th, cap.hdt_t_per_day * mk.days)
        if cap.h2s_t_per_day is not None:
            lp.le(f"h2s_cap[{L}]", h2s_row(Y, t, specs, s_t), cap.h2s_t_per_day * mk.days)
        for k, y in Y.items():
            x, c, cgi = f"x[{t},{k}]", f"c[{t},{k}]", f"cgi[{t},{k}]"
            vs = {m: f"v[{t},{k},{m}]" for m in MODES}
            if full_conversion:
                lp.eq(f"vgo_full[{L},{k}]", {**{vs[m]: 1.0 for m in MODES}, x: -y.vgo}, 0.0)
                lp.eq(f"vr_full[{L},{k}]", {c: 1.0, x: -y.vr}, 0.0)
                lp.eq(f"cgo_full[{L},{k}]", {cgi: 1.0, c: -y.coker.gas_oil}, 0.0)
                for m in MODES:
                    lp.eq(f"lco_full[{L},{k},{m}]", {f"lci[{t},{k},{m}]": 1.0, vs[m]: -y.fcc[m].lco}, 0.0)
            else:
                lp.le(f"vgo_split[{L},{k}]", {**{vs[m]: 1.0 for m in MODES}, x: -y.vgo}, 0.0)
                lp.le(f"vr_split[{L},{k}]", {c: 1.0, x: -y.vr}, 0.0)
                lp.le(f"cgo_make[{L},{k}]", {cgi: 1.0, c: -y.coker.gas_oil}, 0.0)
                for m in MODES:
                    lp.le(f"lco_make[{L},{k},{m}]", {f"lci[{t},{k},{m}]": 1.0, vs[m]: -y.fcc[m].lco}, 0.0)
            if f"thd[{t},{k}]" in lp.index:
                lp.le(f"thd_le[{L},{k}]", {f"thd[{t},{k}]": 1.0, x: -y.diesel}, 0.0)
            if f"thc[{t},{k}]" in lp.index:
                lp.le(f"thc_le[{L},{k}]", {f"thc[{t},{k}]": 1.0, cgi: -1.0}, 0.0)
            for m in MODES:
                if f"thl[{t},{k},{m}]" in lp.index:
                    lp.le(f"thl_le[{L},{k},{m}]", {f"thl[{t},{k},{m}]": 1.0, f"lci[{t},{k},{m}]": -1.0}, 0.0)
        # diesel sulfur blend limit (imports assumed on spec)
        S = {}
        for k, y in Y.items():
            S[f"x[{t},{k}]"] = (y.diesel_sulfur - spec) * y.diesel
            S[f"cgi[{t},{k}]"] = y.coker.gas_oil_sulfur - spec
            if f"thd[{t},{k}]" in lp.index:
                S[f"thd[{t},{k}]"] = -(y.diesel_sulfur - s_t)
            if f"thc[{t},{k}]" in lp.index:
                S[f"thc[{t},{k}]"] = -(y.coker.gas_oil_sulfur - s_t)
            for m in MODES:
                S[f"lci[{t},{k},{m}]"] = y.fcc[m].lco_sulfur - spec
                if f"thl[{t},{k},{m}]" in lp.index:
                    S[f"thl[{t},{k},{m}]"] = -(y.fcc[m].lco_sulfur - s_t)
        lp.le(f"diesel_sulfur[{L}]", S, 0.0)
        # blends
        gas = supply(t, "gasoline")
        g_other = {k_: v_ for k_, v_ in gas.items() if k_ not in (f"ng[{t}]", f"b[{t}]")}
        f_n, f_b = specs.naphtha_max_frac_of_gasoline, mk.butane_cap_frac
        lp.le(f"naphtha_share[{L}]", {**{k_: -f_n * v_ for k_, v_ in g_other.items()}, f"ng[{t}]": 1.0 - f_n, f"b[{t}]": -f_n}, 0.0)
        lp.le(f"butane_share[{L}]", {**{k_: -f_b * v_ for k_, v_ in g_other.items()}, f"b[{t}]": 1.0 - f_b, f"ng[{t}]": -f_b}, 0.0)
        lp.le(f"naphtha_avail[{L}]", {f"ng[{t}]": 1.0, **{f"x[{t},{k}]": -y.naphtha for k, y in Y.items()}}, 0.0)
        lpg_make = {**{f"x[{t},{k}]": y.lpg for k, y in Y.items()},
                    **{f"v[{t},{k},{m}]": y.fcc[m].lpg for k, y in Y.items() for m in MODES}}
        lp.le(f"butane_avail[{L}]", {f"b[{t}]": 1.0, **{k_: -specs.butane_fraction_of_lpg * v_ for k_, v_ in lpg_make.items()}}, 0.0)
        pool = {**{f"x[{t},{k}]": y.diesel for k, y in Y.items()}, **{f"cgi[{t},{k}]": 1.0 for k in Y},
                **{f"lci[{t},{k},{m}]": 1.0 for k in Y for m in MODES}}
        lp.le(f"lco_share[{L}]", {**{k_: -specs.lco_max_frac_of_diesel * v_ for k_, v_ in pool.items()},
                                  **{f"lci[{t},{k},{m}]": 1.0 - specs.lco_max_frac_of_diesel for k in Y for m in MODES}}, 0.0)
        # inventory balance
        for p in PRODUCTS:
            row = {f"inv[{t},{p}]": 1.0, f"imp[{t},{p}]": -1.0, f"sold[{t},{p}]": 1.0}
            for k_, v_ in supply(t, p).items():
                row[k_] = row.get(k_, 0.0) - v_
            if t > 0:
                row[f"inv[{t - 1},{p}]"] = -1.0
            elif cyclic_inventory:
                row[f"inv0[{p}]"] = -1.0
            lp.eq(f"bal[{L},{p}]", row, float(opening.get(p, 0.0)) if t == 0 else 0.0)
    if cyclic_inventory:
        for p in PRODUCTS:
            lp.eq(f"cycle[{p}]", {f"inv[{len(markets) - 1},{p}]": 1.0, f"inv0[{p}]": -1.0}, 0.0)

    A_ub, b_ub = lp._mat(lp.le_rows)
    A_eq, b_eq = lp._mat(lp.eq_rows)
    bounds = [(lo, hi) for lo, hi in zip(lp.lb, lp.ub)]
    note = ""
    for attempt, (method, options) in enumerate(SOLVER_ATTEMPTS):
        res = linprog(np.array(lp.cost), A_ub=A_ub, b_ub=b_ub, A_eq=A_eq if len(b_eq) else None, b_eq=b_eq if len(b_eq) else None,
                      bounds=bounds, method=method, options=options)
        if res.status == 0:
            note = f" [retried: attempt {attempt + 1}, {method} {options or ''}]" if attempt else ""
            break
        if res.status not in (2, 4):         # only "infeasible" and "numerical difficulties" are retried; unbounded or iteration limits are real
            break
    if res.status != 0:
        raise PlanningError(f"LP not optimal after {attempt + 1} solver attempt(s): status {res.status}: {res.message}")
    xv = res.x
    values = {n: float(v) for n, v in zip(lp.names, xv)}
    shadow = {r[0]: -float(m) for r, m in zip(lp.le_rows, res.ineqlin.marginals)}
    shadow.update({r[0]: -float(m) for r, m in zip(lp.eq_rows, res.eqlin.marginals)} if len(b_eq) else {})
    slack = {r[0]: float(sl) for r, sl in zip(lp.le_rows, res.ineqlin.residual)}
    le_res = float(np.max(A_ub @ xv - b_ub)) if len(b_ub) else 0.0
    eq_res = float(np.max(np.abs(A_eq @ xv - b_eq))) if len(b_eq) else 0.0
    return Plan(True, res.message + note, -float(res.fun), values, shadow, slack, markets, Y, cap, specs,
                {"full_conversion": full_conversion, "gasoline_mode_only": gasoline_mode_only, "opening": dict(opening),
                 "fcc_blocked": sorted(fcc_blocked), "cyclic_inventory": cyclic_inventory},
                le_res, eq_res, len(lp.names), len(b_ub) + len(b_eq))
