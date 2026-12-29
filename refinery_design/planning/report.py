"""Plain-text summary of a plan."""
from __future__ import annotations

from .market import PRODUCTS
from .model import Plan


def format_plan(plan: Plan, top_duals: int = 6) -> str:
    lines = []
    Y, mk = plan.yields, plan.markets
    for t, m in enumerate(mk):
        kbbl = plan.crude_kbbl(t)
        crude = ", ".join(f"{k} {plan.crude_kbbl(t, k) / m.days:.0f}" for k in Y)
        split = plan.fcc_mode_split(t)
        tot = sum(split.values()) or 1.0
        sold = " ".join(f"{p} {plan.v(f'sold[{t},{p}]') / 1000:.0f}" for p in PRODUCTS)
        imp = " ".join(f"{p} {plan.v(f'imp[{t},{p}]') / 1000:.1f}" for p in PRODUCTS if plan.v(f"imp[{t},{p}]") > 1e-6) or "none"
        inv = " ".join(f"{p} {plan.v(f'inv[{t},{p}]') / 1000:.0f}" for p in ("gasoline", "diesel", "jet") if plan.v(f"inv[{t},{p}]") > 1e-6) or "none"
        lines += [f"{m.label}: crude kbd [{crude}] total {kbbl / m.days:.0f}",
                  f"   FCC: gasoline mode {100 * split['gasoline'] / tot:.0f}% / distillate mode {100 * split['distillate'] / tot:.0f}% of {tot / m.days:.0f} t/d",
                  f"   sold kt: {sold}", f"   imports kt: {imp}   closing stock kt: {inv}"]
    kb = sum(plan.crude_kbbl(t) for t in range(len(mk)))
    lines.append(f"net margin {plan.profit_k / 1000:.1f} USD m over {kb:.0f} kbbl = {plan.profit_k / kb:.2f} USD/bbl crude")
    bind = sorted(((v, k) for k, v in plan.shadow.items() if v > 1e-6 and k in plan.slack), reverse=True)[:top_duals]
    if bind:
        lines.append("binding limits, marginal value in USD k per unit of the limit (kbbl for CDU, t for FCC/coker/HDT, t of sulfur for the diesel spec): " + "; ".join(f"{k} {v:.3g}" for v, k in bind))
    return "\n".join(lines)
