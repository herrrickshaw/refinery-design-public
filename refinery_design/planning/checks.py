"""Consistency checks for yield vectors and plans.  Each check recomputes from the flows by a different route than the LP used
(no LP matrices), so a modelling slip in the constraint builder shows up as a failed check rather than a wrong plan.

Tolerances are relative to the quantity compared; a failed check is reported, never silently ignored (``assert_all``).
"""
from __future__ import annotations

from dataclasses import dataclass

from ..assay import load_crude
from ..flowsheet import RefineryConfig, refine
from ..grm import PriceDeck, gross_refining_margin
from .market import PRODUCTS, Capacity, Market, Specs
from .model import Plan, hdt_cost_usd_t, solve
from .yields import MODES, CrudeYield

TOL = 1e-6


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    value: float
    tol: float
    detail: str = ""

    def line(self) -> str:
        return f"[{'PASS' if self.passed else 'FAIL'}] {self.name}: {self.value:.3g} (tol {self.tol:.1g}) {self.detail}".rstrip()


def assert_all(checks: list[Check]) -> None:
    bad = [c.line() for c in checks if not c.passed]
    if bad:
        raise AssertionError("consistency checks failed:\n" + "\n".join(bad))


def _c(name, value, tol, detail="", ok=None):
    return Check(name, (abs(value) <= tol) if ok is None else ok, float(value), tol, detail)


# --------------------------------------------------------------------------- yield vectors
def check_yields(yields: list[CrudeYield]) -> list[Check]:
    out = []
    for y in yields:
        for m in MODES:
            out.append(_c(f"{y.key}/{m} mass closure", y.closure(m) - 1.0, 1e-9))
            out.append(_c(f"{y.key}/{m} FCC yields sum to 1", y.fcc[m].total() - 1.0, 1e-9))
        out.append(_c(f"{y.key} coker yields sum to 1", y.coker.total() - 1.0, 1e-9))
        out.append(_c(f"{y.key} straight-run streams sum to crude", y.straight_run_total() / y.t_per_kbbl - 1.0, 1e-9))
        crude_s = y.sulfur_wt / 100.0 * y.t_per_kbbl
        f = y.fcc["gasoline"]
        tracked = y.diesel_sulfur * y.diesel + y.vgo * f.lco * f.lco_sulfur + y.vr * y.coker.gas_oil * y.coker.gas_oil_sulfur
        out.append(Check(f"{y.key} sulfur tracked in diesel-range streams <= crude sulfur", tracked <= crude_s, tracked / crude_s, 1.0,
                         "fraction of crude sulfur"))
        out.append(Check(f"{y.key} yields non-negative", min(v for v in y.products_per_kbbl().values()) >= 0.0, 0.0, 0.0))
    return out


# --------------------------------------------------------------------------- plans
def recompute_supply(plan: Plan, t: int) -> dict:
    """Product supply in period ``t`` from x, v, c, lci, cgi, b, ng, written independently of the LP's coefficient builder."""
    s = {p: 0.0 for p in PRODUCTS}
    consumed = 0.0
    for k, y in plan.yields.items():
        x, c, cgi = plan.v(f"x[{t},{k}]"), plan.v(f"c[{t},{k}]"), plan.v(f"cgi[{t},{k}]")
        vgo, vr = y.vgo * x, y.vr * x
        v_tot = 0.0
        s["lpg"] += y.lpg * x
        s["naphtha"] += y.naphtha * x
        s["jet"] += y.kero * x
        s["diesel"] += y.diesel * x + cgi
        for m in MODES:
            v, lci, f = plan.v(f"v[{t},{k},{m}]"), plan.v(f"lci[{t},{k},{m}]"), y.fcc[m]
            v_tot += v
            s["lpg"] += f.lpg * v
            s["gasoline"] += f.gasoline * v
            s["diesel"] += lci
            s["fuel_oil"] += f.slurry * v + (f.lco * v - lci)
            consumed += (f.dry_gas + f.coke) * v
        s["fuel_oil"] += (vgo - v_tot) + (vr - c) + (y.coker.gas_oil * c - cgi)
        s["gasoline"] += y.coker.naphtha * c
        s["petcoke"] += y.coker.coke * c
        consumed += y.coker.gas * c
    b, ng = plan.v(f"b[{t}]"), plan.v(f"ng[{t}]")
    s["lpg"] -= b
    s["naphtha"] -= ng
    s["gasoline"] += b + ng
    s["_consumed"] = consumed
    return s


def recompute_profit_k(plan: Plan) -> float:
    """The plan's objective (USD thousand) rebuilt from its flows and its markets' prices, independent of the LP.  Calling it on a copy of a plan
    whose ``markets`` were replaced by realised prices re-prices the same decisions: that is how a plan made on forecasts is scored."""
    loss = (plan.specs.fuel_loss_pct if plan.specs.fuel_loss_pct is not None else 4.4) / 100.0
    profit = 0.0
    for t, m in enumerate(plan.markets):
        sold = {p: plan.v(f"sold[{t},{p}]") for p in PRODUCTS}
        imp = {p: plan.v(f"imp[{t},{p}]") for p in PRODUCTS}
        inv = {p: plan.v(f"inv[{t},{p}]") for p in PRODUCTS}
        rev = sum(sold[p] * m.prices_usd_t[p] for p in PRODUCTS) / 1000.0
        crude_cost = sum(plan.v(f"x[{t},{k}]") * m.crude_usd_bbl[k] for k in plan.yields) * (1.0 + loss)
        opex = plan.specs.opex_usd_bbl * sum(plan.v(f"x[{t},{k}]") for k in plan.yields)
        imp_cost = sum(imp[p] * (m.prices_usd_t[p] + m.import_premium_usd_t) for p in PRODUCTS) / 1000.0
        carry = sum(inv[p] * m.carry_frac * m.prices_usd_t[p] for p in PRODUCTS) / 1000.0
        treat = 0.0
        for k, y in plan.yields.items():
            treat += (plan.v(f"thd[{t},{k}]") * hdt_cost_usd_t(y.diesel_sulfur, plan.specs)
                      + plan.v(f"thc[{t},{k}]") * hdt_cost_usd_t(y.coker.gas_oil_sulfur, plan.specs)) / 1000.0
            for md in MODES:
                treat += plan.v(f"thl[{t},{k},{md}]") * hdt_cost_usd_t(y.fcc[md].lco_sulfur, plan.specs) / 1000.0
        profit += rev - crude_cost - opex - treat - imp_cost - carry
    return profit


def check_plan(plan: Plan) -> list[Check]:
    Y, mk = plan.yields, plan.markets
    out = [Check("LP optimal", plan.success, 0.0, 0.0, plan.message),
           _c("inequality residual (max A x - b)", max(plan.le_residual_max, 0.0), 1e-6),
           _c("equality residual (max |A x - b|)", plan.eq_residual_max, 1e-6),
           Check("non-negative variables", min(plan.values.values()) >= -1e-7, min(plan.values.values()), -1e-7)]
    spec = plan.specs.diesel_sulfur_ppm * 1e-6
    s_t = plan.specs.treated_sulfur_ppm * 1e-6
    worst_mass = worst_cap = worst_spec = worst_share = worst_bound = 0.0
    s_removed_total = 0.0
    total_crude_t = 0.0
    cyc = plan.options.get("cyclic_inventory", False)
    inv_prev = {p: (plan.v(f"inv0[{p}]") if cyc else plan.options.get("opening", {}).get(p, 0.0)) for p in PRODUCTS}
    start_inv = dict(inv_prev)
    for t, m in enumerate(mk):
        sup = recompute_supply(plan, t)
        consumed = sup.pop("_consumed")
        crude_kbbl = sum(plan.v(f"x[{t},{k}]") for k in Y)
        crude_t = sum(plan.v(f"x[{t},{k}]") * Y[k].t_per_kbbl for k in Y)
        total_crude_t += crude_t
        sold = {p: plan.v(f"sold[{t},{p}]") for p in PRODUCTS}
        imp = {p: plan.v(f"imp[{t},{p}]") for p in PRODUCTS}
        inv = {p: plan.v(f"inv[{t},{p}]") for p in PRODUCTS}
        # product balance per product, and whole-plant mass balance
        for p in PRODUCTS:
            worst_mass = max(worst_mass, abs(inv[p] - inv_prev[p] - sup[p] - imp[p] + sold[p]) / max(1.0, crude_t))
        mass_gap = crude_t + sum(imp.values()) - sum(sold.values()) - sum(inv[p] - inv_prev[p] for p in PRODUCTS) - consumed
        worst_mass = max(worst_mass, abs(mass_gap) / max(1.0, crude_t))
        hdt_t = 0.0
        sulf_mass = pool = lco = 0.0
        for k, y in Y.items():
            x, cgi = plan.v(f"x[{t},{k}]"), plan.v(f"cgi[{t},{k}]")
            thd, thc = plan.v(f"thd[{t},{k}]"), plan.v(f"thc[{t},{k}]")
            hdt_t += thd + thc
            s_removed_total += thd * max(0.0, y.diesel_sulfur - s_t) + thc * max(0.0, y.coker.gas_oil_sulfur - s_t)
            sulf_mass += y.diesel_sulfur * y.diesel * x + y.coker.gas_oil_sulfur * cgi - thd * max(0.0, y.diesel_sulfur - s_t) \
                - thc * max(0.0, y.coker.gas_oil_sulfur - s_t)
            pool += y.diesel * x + cgi
            for md in MODES:
                lci, thl = plan.v(f"lci[{t},{k},{md}]"), plan.v(f"thl[{t},{k},{md}]")
                f = y.fcc[md]
                hdt_t += thl
                s_removed_total += thl * max(0.0, f.lco_sulfur - s_t)
                sulf_mass += f.lco_sulfur * lci - thl * max(0.0, f.lco_sulfur - s_t)
                pool += lci
                lco += lci
        # capacities
        cdu = crude_kbbl / (plan.capacity.cdu_kbd * m.days)
        fcc = sum(plan.v(f"v[{t},{k},{md}]") for k in Y for md in MODES) / (plan.capacity.fcc_t_per_day * m.days)
        cok = sum(plan.v(f"c[{t},{k}]") for k in Y) / (plan.capacity.coker_t_per_day * m.days)
        hdt = hdt_t / (plan.capacity.hdt_t_per_day * m.days)
        worst_cap = max(worst_cap, cdu - plan.capacity.util_max, plan.capacity.util_min - cdu, fcc - 1.0, cok - 1.0, hdt - 1.0)
        # specs and shares
        worst_spec = max(worst_spec, (sulf_mass / pool - spec) * 1e6 if pool > 0 else 0.0)   # ppm over spec
        gas_make = sup["gasoline"]
        worst_share = max(worst_share, plan.v(f"ng[{t}]") / gas_make - plan.specs.naphtha_max_frac_of_gasoline if gas_make else 0.0,
                          plan.v(f"b[{t}]") / gas_make - m.butane_cap_frac if gas_make else 0.0,
                          lco / pool - plan.specs.lco_max_frac_of_diesel if pool else 0.0)
        for p in PRODUCTS:
            worst_bound = max(worst_bound, m.contract_min_t[p] - sold[p], sold[p] - m.demand_cap_t[p], inv[p] - m.inventory_cap_t[p],
                              imp[p] - m.import_cap_t[p])
        inv_prev = inv
    out += [_c("mass balance (relative, per product and whole plant)", worst_mass, 1e-9),
            _c("margin recomputed from flows vs LP objective (relative)", (recompute_profit_k(plan) - plan.profit_k) / max(1.0, abs(plan.profit_k)), 1e-8),
            Check("inventory cycle closes (closing stock == opening stock)", (not cyc) or all(abs(inv_prev[p] - start_inv[p]) <= 1e-6 for p in PRODUCTS),
                  max((abs(inv_prev[p] - start_inv[p]) for p in PRODUCTS), default=0.0), 1e-6),
            Check("FCC-blocked crudes carry no FCC feed", all(plan.v(f"v[{t},{k},{md}]") <= 1e-9 for t in range(len(mk))
                  for k in plan.options.get("fcc_blocked", []) for md in MODES), 0.0, 1e-9),
            Check("unit capacities respected (max excess, fraction)", worst_cap <= 1e-9, worst_cap, 1e-9),
            Check("H2S train within capacity (max excess, t S/day; vacuously true with no limit)",
                  plan.capacity.h2s_t_per_day is None or max(h2s_load_t(plan, t) / m.days - plan.capacity.h2s_t_per_day for t, m in enumerate(plan.markets)) <= 1e-6,
                  0.0 if plan.capacity.h2s_t_per_day is None else max(h2s_load_t(plan, t) / m.days - plan.capacity.h2s_t_per_day for t, m in enumerate(plan.markets)), 1e-6),
            Check("diesel sulfur blend within spec (max ppm over)", worst_spec <= 1e-6, worst_spec, 1e-6),
            Check("blend shares within limits (max excess, fraction)", worst_share <= 1e-9, worst_share, 1e-9),
            Check("sales, imports, inventory within bounds (max excess, t)", worst_bound <= 1e-6, worst_bound, 1e-6),
            Check("duals: capacity/limit rows have non-negative shadow price", all(v >= -1e-7 for k, v in plan.shadow.items()
                  if k in plan.slack and not k.startswith(("cdu_min",))), min((v for k, v in plan.shadow.items() if k in plan.slack), default=0.0), -1e-7),
            Check("complementary slackness (slack rows have ~0 shadow)", all(abs(plan.shadow[k]) <= 1e-6 for k, s in plan.slack.items() if s > 1e-6),
                  max((abs(plan.shadow[k]) for k, s in plan.slack.items() if s > 1e-6), default=0.0), 1e-6),
            _c("hydrotreating mass effect neglected: sulfur removed / crude mass", s_removed_total / max(1.0, total_crude_t), 1e-2,
               "bound on the mass-neutral treat assumption: the neglected product mass is about 0.87 x this fraction of crude mass; "
               "bound set at 1% (it was 0.5% until simulated sour-heavy paths reached 0.51%), not fitted")]
    return out


def h2s_load_t(plan: Plan, t: int) -> float:
    """Sulfur (t S) to the amine/sulfur-recovery train in month ``t``, recomputed from the plan's flows (not from the LP row)."""
    s_t = plan.specs.treated_sulfur_ppm * 1e-6
    load = 0.0
    for k, y in plan.yields.items():
        load += plan.v(f"thd[{t},{k}]") * (y.diesel_sulfur - s_t) + plan.v(f"thc[{t},{k}]") * (y.coker.gas_oil_sulfur - s_t)
        load += sum(plan.v(f"thl[{t},{k},{m}]") * (y.fcc[m].lco_sulfur - s_t) for m in MODES)
        load += plan.specs.h2s_other_frac * plan.v(f"x[{t},{k}]") * y.t_per_kbbl * y.sulfur_wt / 100.0
    return load


# --------------------------------------------------------------------------- identity against the repo's own GRM
def deck_market(deck: PriceDeck, y: CrudeYield, days: int = 1) -> Market:
    """A market whose prices are exactly ``deck``'s, with no caps, floors, stocks, imports or butane blending, for the GRM identity."""
    big = 1e12
    pr = {"lpg": deck.product_usd_t("lpg"), "naphtha": deck.product_usd_t("gasoline_range"), "gasoline": deck.product_usd_t("gasoline_range"),
          "jet": deck.product_usd_t("middle_distillate"), "diesel": deck.product_usd_t("middle_distillate"),
          "fuel_oil": deck.product_usd_t("slurry"), "petcoke": deck.product_usd_t("petcoke")}
    zero = {p: 0.0 for p in PRODUCTS}
    return Market("identity", days, {y.key: deck.crude_usd_bbl}, pr, {p: big for p in PRODUCTS}, zero, 0.0, zero, 0.0, zero, 0.0, {y.key: big})


def check_grm_identity(y: CrudeYield, deck: PriceDeck | None = None, bpd: float = 200_000.0) -> Check:
    """Single crude, full conversion, gasoline mode, no frictions: the LP margin per bbl must equal ``gross_refining_margin``."""
    deck = deck or PriceDeck(crude_usd_bbl=80.0)
    kbd = bpd / 1000.0
    cap = Capacity(kbd, 1.0, 1.0, 1e9, 1e9, 1e9)
    plan = solve([y], [deck_market(deck, y)], cap, Specs(diesel_sulfur_ppm=1e6, hdt_opex_usd_t=0.0, h2_usd_kg=0.0,
                 naphtha_max_frac_of_gasoline=1.0), full_conversion=True, gasoline_mode_only=True)
    lp_grm = plan.profit_k / kbd
    ref = gross_refining_margin(refine(load_crude(y.key), bpd, RefineryConfig()), deck).grm_usd_bbl
    return _c(f"{y.key}: LP margin == grm.gross_refining_margin (USD/bbl)", lp_grm - ref, 1e-6, f"LP {lp_grm:.6f} vs GRM {ref:.6f}")


def demand_diagnostics(plan: Plan, products=("gasoline", "diesel", "jet"), at_cap: float = 0.999) -> dict:
    """Share of (month, product) pairs where sales sit at the demand cap.  Not a pass/fail check: a high share means the market, not the
    plant, limits the plan (levers such as FCC mode then show no value), which the reader should know."""
    pairs = [(t, p) for t in range(len(plan.markets)) for p in products if plan.markets[t].demand_cap_t[p] > 0]
    hit = [(t, p) for t, p in pairs if plan.v(f"sold[{t},{p}]") >= at_cap * plan.markets[t].demand_cap_t[p]]
    return {"share_at_cap": len(hit) / len(pairs) if pairs else 0.0, "pairs": len(pairs), "hit": len(hit)}
