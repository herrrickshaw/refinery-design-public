"""Linear yield vectors for planning: what one thousand barrels of a crude turns into, per FCC mode.

Built from the repo's own flowsheet (``flowsheet.refine``), not re-derived, so the planning LP and the whole-refinery balance agree
(tested).  The LP needs yields that are *linear in feed*: the CDU/VDU cuts are per kbbl of crude, the FCC yields per tonne of VGO
fed, the coker yields per tonne of vacuum residue fed.  Each is fixed per crude (and FCC mode), which is the standard planning-LP
simplification; the FCC kinetics themselves are calibrated to typical published ranges, not plant data (see the README caveat).

Modes
-----
``gasoline``    the base FCC case.
``distillate``  riser 11 degC cooler plus gasoline end point -50 degF (``rundown.distillate_mode``): gasoline moves into LCO.

Assumptions that are NOT from a source (flagged, adjustable):
* LCO and slurry carry feed sulfur at the same concentration (the FCC sulfur split gives their sum); in distillate mode the
  gasoline moved into LCO carries gasoline-range sulfur concentration.
* Coker gas oil sulfur = ``COKER_GO_SULFUR_RATIO`` x vacuum-residue sulfur concentration.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from functools import lru_cache

from ..assay import load_crude
from ..fcc import FccOperation
from ..flowsheet import RefineryConfig, refine
from ..rundown import gasoline_end_point_shift

MODES = ("gasoline", "distillate")
COKER_GO_SULFUR_RATIO = 0.7          # assumption, not sourced
DISTILLATE_ROT_DROP_C = 11.0         # rundown.distillate_mode default
DISTILLATE_END_POINT_SHIFT_C = 50.0 / 1.8
_REF_BPD = 100_000.0


@dataclass(frozen=True)
class FccYield:
    """Per tonne VGO fed (mass fractions) and LCO sulfur (kg S per kg LCO)."""
    mode: str
    dry_gas: float
    lpg: float
    gasoline: float
    lco: float
    slurry: float
    coke: float
    lco_sulfur: float

    def total(self) -> float:
        return self.dry_gas + self.lpg + self.gasoline + self.lco + self.slurry + self.coke


@dataclass(frozen=True)
class CokerYield:
    """Per tonne vacuum residue fed."""
    coke: float
    gas: float
    naphtha: float
    gas_oil: float
    gas_oil_sulfur: float

    def total(self) -> float:
        return self.coke + self.gas + self.naphtha + self.gas_oil


@dataclass(frozen=True)
class CrudeYield:
    """Tonnes per kbbl of crude for the straight-run streams; FCC and coker yields per tonne of their feed."""
    key: str
    name: str
    api: float
    sulfur_wt: float
    t_per_kbbl: float
    lpg: float
    naphtha: float
    kero: float
    diesel: float
    vgo: float
    vr: float
    diesel_sulfur: float          # kg S / kg
    fcc: dict = field(default_factory=dict)      # mode -> FccYield
    coker: CokerYield | None = None
    warnings: tuple = ()

    def straight_run_total(self) -> float:
        return self.lpg + self.naphtha + self.kero + self.diesel + self.vgo + self.vr

    def products_per_kbbl(self, mode: str = "gasoline") -> dict:
        """Full conversion (all VGO to the FCC, all residue to the coker), all LCO and coker gas oil into the diesel pool, no
        blending moves.  Tonnes per kbbl; ``fuel_gas`` and ``fcc_coke_burned`` are consumed, not saleable."""
        f, k = self.fcc[mode], self.coker
        vgo, vr = self.vgo, self.vr
        return {
            "lpg": self.lpg + vgo * f.lpg,
            "naphtha": self.naphtha,
            "gasoline": vgo * f.gasoline + vr * k.naphtha,
            "jet": self.kero,
            "diesel": self.diesel + vgo * f.lco + vr * k.gas_oil,
            "fuel_oil": vgo * f.slurry,
            "petcoke": vr * k.coke,
            "fuel_gas": vgo * f.dry_gas + vr * k.gas,
            "fcc_coke_burned": vgo * f.coke,
        }

    def closure(self, mode: str = "gasoline") -> float:
        """Sum of all product and consumed streams over crude mass; 1.0 when the balance closes."""
        return sum(self.products_per_kbbl(mode).values()) / self.t_per_kbbl


def _fcc_yield(res, vgo_kg_h: float, mode: str, shift_C: float = 0.0) -> FccYield:
    y = dict(res.yields_wt_pct)
    sd = res.sulfur_distribution
    lco0 = y["lco"] / 100.0
    slurry = y["slurry"] / 100.0
    gas0 = y["gasoline"] / 100.0
    s_ls = sd["LCO_slurry"]                           # kg S per kg FCC feed (sums to the feed sulfur: checked in tests)
    conc_ls = s_ls / (lco0 + slurry) if (lco0 + slurry) > 0 else 0.0
    conc_gas = sd["gasoline"] / gas0 if gas0 > 0 else 0.0
    moved = 0.0
    if shift_C > 0:
        moved = gasoline_end_point_shift(res, shift_C)["moved_wt_pct_of_feed"] / 100.0
    lco = lco0 + moved
    s_lco_total = conc_ls * lco0 + conc_gas * moved
    return FccYield(mode, y["dry_gas"] / 100.0, y["lpg"] / 100.0, gas0 - moved, lco, slurry, y["coke"] / 100.0,
                    s_lco_total / lco if lco > 0 else 0.0)


@lru_cache(maxsize=None)
def crude_yield(key: str) -> CrudeYield:
    """Yield vector for one assay crude (cached).  Raises if the FCC cannot be solved for the crude."""
    crude = load_crude(key)
    base = refine(crude, _REF_BPD, RefineryConfig())
    cool = refine(crude, _REF_BPD, RefineryConfig(fcc_operation=FccOperation(feed_rate_kg_s=1.0,
                                                  riser_outlet_C=FccOperation(feed_rate_kg_s=1.0).riser_outlet_C - DISTILLATE_ROT_DROP_C)))
    d = base.distillation
    S = d.streams
    t_kbbl = d.feed_kg_h / (_REF_BPD / 24.0)          # kg/h over bbl/h = kg/bbl, numerically = t per kbbl
    per_kbbl = lambda name: S[name].mass_kg_h / d.feed_kg_h * t_kbbl
    vgo_kg, vr_kg = S["vgo"].mass_kg_h, S["vacuum_residue"].mass_kg_h
    fcc = {"gasoline": _fcc_yield(base.fcc, vgo_kg, "gasoline"),
           "distillate": _fcc_yield(cool.fcc, vgo_kg, "distillate", DISTILLATE_END_POINT_SHIFT_C)}
    c = base.coker
    vr_s = (S["vacuum_residue"].cut.sulfur_wt or 0.0) / 100.0
    coker = CokerYield(c.coke_kg_h / vr_kg, c.gas_kg_h / vr_kg, c.naphtha_kg_h / vr_kg, c.gas_oil_kg_h / vr_kg,
                       COKER_GO_SULFUR_RATIO * vr_s)
    return CrudeYield(key, crude.name, crude.api, crude.sulfur_wt, t_kbbl, per_kbbl("lpg"), per_kbbl("naphtha"),
                      per_kbbl("kerosene"), per_kbbl("diesel"), per_kbbl("vgo"), per_kbbl("vacuum_residue"),
                      (S["diesel"].cut.sulfur_wt or 0.0) / 100.0, fcc, coker,
                      tuple(base.warnings) + tuple(f"distillate mode: {w}" for w in cool.warnings))


REGEN_LIMIT_C = 760.0           # the flowsheet's own warning threshold (fcc.py)
HARD_REGEN_EXCESS_C = 25.0      # planning policy (adjustable): beyond this the FCC needs equipment the plant is not assumed to have


def fcc_operability_flags(y: CrudeYield) -> list[str]:
    """Hard operability problems for cracking this crude's VGO in the assumed FCC: regenerator hotter than the limit by more than
    ``HARD_REGEN_EXCESS_C``, or a resid-type feed (catalyst cooler and two-stage regenerator needed).  Sizing notes such as a shallow
    dense bed are not operability flags: the flowsheet sizes the regenerator for the flow it is given."""
    flags = []
    for w in y.warnings:
        m = re.search(r"regenerator (\d+) C exceeds", w)
        if m and float(m.group(1)) - REGEN_LIMIT_C > HARD_REGEN_EXCESS_C:
            flags.append(w)
        elif "resid-type feed" in w:
            flags.append(w)
    return flags
