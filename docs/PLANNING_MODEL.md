# Planning optimiser (pilot): crude selection, FCC mode, blending and sales over seasons

Package `refinery_design/planning/`; runnable pilot `examples/refinery_planning_pilot.py`; tests `tests/test_planning.py`.
Status: **pilot (3 crudes x 3 months, plus a 12-month single-month sweep) and scale-up (all 8 assay crudes x 12 months, cyclic stock)**. Structure is the claim; every price, demand
level, spec and differential is an **illustrative, unsourced input** (`planning/market.py`, `STATUS`). Not investment advice, not a licensor design.

## What it decides (per month)
Crude run by grade; FCC feed by mode (gasoline / distillate); residue to the coker; LCO and coker gas oil into diesel; diesel-range
hydrotreating by source stream; butane and straight-run naphtha into gasoline; sales (seasonal demand cap, term-contract floor); product
imports (only ever used to cover a floor); product inventory (builds ahead of a seasonal peak). Linear programme solved with HiGHS (`scipy`).

## Objective
Product sales - crude x (1 + fuel-and-loss %) - variable opex - hydrotreating (opex + hydrogen) - imports - inventory carry.
With opex, hydrotreating, imports and carry at zero it is the repo's GRM definition: **tested equal to `grm.gross_refining_margin`**
(single crude, full conversion; agreement ~1e-14 USD/bbl).

## Where the yields come from
`yields.crude_yield(key)` calls the repo's own `refine()`; the distillate mode is `rundown.distillate_mode` (riser 11 degC cooler, gasoline end point -50 degF).
Yields are fixed per crude and mode (standard planning-LP simplification); FCC kinetics are calibrated to typical published ranges, not plant data.
Tested: the vector reproduces `refine()` pools exactly; mass closes to 1e-9 for all 8 assay crudes and both modes.

Assumptions not from a source (adjustable constants): LCO and slurry carry feed sulfur at equal concentration; gasoline moved into LCO in distillate mode carries
gasoline-range sulfur; coker gas oil sulfur = 0.7 x vacuum-residue sulfur; hydrotreating is mass-neutral; naphtha share in gasoline (no reformer in the model, so an octane
stand-in), LCO share in diesel (cetane stand-in), butane availability and the seasonal butane cap are illustrative.

## Consistency checks (every run)
Yield vectors: mass closure, FCC and coker sums, straight-run sums, tracked sulfur <= crude sulfur, non-negativity.
Plans: LP optimal; constraint residuals; non-negativity; whole-plant and per-product mass balance recomputed from flows by independent code; margin recomputed from
flows equals the LP objective; unit capacities; diesel sulfur blend; blend shares; sales/import/stock bounds; shadow-price signs; complementary slackness; and the neglected
hydrotreating mass: sulfur removed is 0.14% of crude mass in the pilot; the bound was set at 0.5% before the model was tuned and **raised to 1%** after simulated sour-heavy paths (maximum Upper Zakum with a doubled sour discount) reached 0.51%. The neglected product mass is about 0.87 x the sulfur removed (net of hydrogen added), so 1% bounds an error under 0.9% of crude mass; making hydrotreating mass exact would shift every earlier plan slightly and is left as a follow-up.
Also tested: monotonic behaviour (diesel price up, margin not down; crude price up, margin not up; more CDU capacity, margin not down), the CDU shadow price against a
finite difference, hydrogen cost against `hydrotreater.hydrotreat`, seasonality direction, infeasible input raises, and negative tests that corrupt a plan to prove the checks fail.

## Pilot behaviour (illustrative inputs; read as structure, not forecast)
Winter months push the FCC to distillate mode (0% distillate-mode in June-August, 100% in December-February), butane blending rises in winter, diesel and jet stock builds in
October-November ahead of December, and the diesel sulfur limit and CDU capacity are the binding limits. Margin per month follows the seasonal crack shape.

## Limits and known weaknesses inherited from the yield model
* From the Paradip validation in `process-safety-design-toolkit` (grade A document comparisons, `docs/pid/validation/REFINERY_VALIDATION.md`): coker coke is about +30% at high carbon residue,
  and the straight-run naphtha cut is narrow versus a real naphtha unit. The planning layer inherits both until the yield model is refitted; heavy crudes are the most affected.
* No reformer, isomerisation, alkylation or gasoline sulfur/octane/RVP blending: gasoline is a share-limited pool. No jet or fuel-oil sulfur limits. One diesel grade.
* No crude parcel sizes or lead times (continuous volumes), no price uncertainty yet (deterministic prices per month), no hedging.
* The pilot crude differentials (gravity and sulfur rule) replace market differentials; with real differentials the crude choice can change.

## Scale-up: 8 crudes x 12 months (`examples/refinery_planning_scale.py`, about 4 s end to end)
1339 variables, 1087 rows, 80-150 ms per annual solve; yield vectors 0.3 s per crude. 64 yield checks and 15 plan checks pass. Stage order, each with progress and ETA:
yields -> yield checks and FCC operability screen -> annual plan and checks -> cross-checks against the pilot -> lever values -> value of each crude.

Cross-checks that must hold (asserted): the 8-crude formulation with the other five crudes made unavailable reproduces the 3-crude LP to 1e-7; more crude choice never lowers
margin; removing any crude never raises it; cyclic stock is never worse than ending empty.

**What the run taught, in the order it was found (read before using any number):**
1. *Demand sizing.* The first run sized demand from the pilot's 3-crude average; the wider slate then produced more than the market could absorb, sales sat at the cap in 31 of 36
   gasoline/diesel/jet months and the FCC-mode lever read exactly zero. That was a mis-specified market, not a refining result. Demand is now sized on the best case across crudes
   (`demand_basis="max"`) and `demand_diagnostics` reports how often sales sit at the cap (7 of 36 now) so a market-limited run cannot pass unnoticed.
2. *Hydrotreater is the bottleneck.* With the plant fixed at the pilot's design basis (diesel hydrotreater 1.10 x the pilot slate's diesel pool), the hydrotreater is full in most months.
   FCC mode switching is then worth ~0; with +20% hydrotreating capacity it is worth about 2 USD m a year and the extra capacity itself about 22 USD m a year. These follow from the
   illustrative sizing, so treat them as sensitivities, not estimates.
3. *FCC operability policy decides the headline slate.* Cold Lake and Kearl need regenerators at 850-870 degC and are resid-type feeds, so their VGO is not allowed into the FCC (they can still be
   bought and coked). Qua Iboe sits 6 degC over the 760 degC limit and is allowed by the 25 degC tolerance (`HARD_REGEN_EXCESS_C`, a planning policy, not a source). It becomes 60% of the slate;
   with a strict limit it is blocked too and the plan moves to Azeri and Dalia at about 17 USD m (1.8%) lower margin.

Illustrative-input results (not forecasts): annual net margin about 953 USD m on 73 mbbl = 13.1 USD/bbl; slate 60% Qua Iboe, 34% Dalia, 5% Azeri, with the slate unchanged through the year because crude
differentials are static in the deck (only product cracks and demand are seasonal); production-basis margin 11.5 (July) to 15.3 USD/bbl (January); product storage worth about 10 USD m;
Dalia is the most valuable crude (about 85 USD m if unavailable), Upper Zakum, Alaska North Slope, Cold Lake and Kearl are never bought at these differentials.

## Calibration to reported GRMs (`planning/calibrate.py`, `examples/refinery_planning_calibrate.py`, about 3 s)
Method (same idea as `grm.calibrate_deck`): value a fixed reference configuration - PPAC's Indian-basket slate, 75.62% sour / 24.38% sweet, stood in by Upper Zakum and Azeri BTC, full
conversion, FCC in gasoline mode - at the deck's prices over the months a reported GRM covers. Its GRM is exactly linear in a scale on every crack, so the fit is one exact solve, no iteration.
Only the crack **level** is fitted: seasonal shape, gasoline-to-distillate ratio, differentials, demand and specs stay illustrative. Targets are read from `data/grm_comparison_2026.json`
(grade C), benchmark crude series from `data/grm_calibration_targets.json`. Ten targets: BPCL, HPCL, CPCL for FY2025-26, Q2 FY27 (Jul-Sep 2026) and H1 FY27 (Apr-Sep 2026), plus BPCL Q2 net of levies.

Implied average cracks, USD/bbl (gasoline / diesel): FY2025-26 BPCL 14.5 / 24.1, HPCL 11.9 / 19.8, CPCL 12.4 / 20.6 (crack scale 0.99-1.21, so the repo's illustrative 12 / 20 deck was already close to a normal year);
Q2 FY27 BPCL 44.7 / 49.8, HPCL 44.2 / 49.4, CPCL 30.9 / 34.5; H1 FY27 BPCL 47.1 / 57.3, HPCL 37.5 / 45.6, CPCL 22.9 / 27.8. BPCL Q2 net of the March-2026 levies (about 14, approximate) implies
23.6 / 26.3, which shows how much the definition of "GRM" moves the answer.

Checks (all asserted in the run and in `tests/test_planning_calibration.py`): every reference GRM equals its target to 1e-9 and is linear in the scale (gap 8e-15); the benchmark data are consistent
(basket within 0.5 USD/bbl above to 10 below Brent in July-September 2026, month counts 12 / 3 / 6, slate sums to 1); a target below the zero-crack margin is refused; with the repo's pooled densities, no seasonality and no
naphtha/jet offsets the planning calibration reproduces `grm.calibrate_deck` run on the same slate through the flowsheet to **0.3%** (distillate 21.11 vs 21.04, gasoline 12.66 vs 12.62 USD/bbl, HPCL FY2025-26), and for a single crude
exactly (1e-9). The 0.3% is blending per-crude runs versus running the blend through the FCC.

Two mistakes found by comparing with the repo's own calibration, now fixed: (1) the deck applied a sour-crude discount on top of a benchmark (the Indian basket) that is already the price of a sour-weighted slate, so the reference slate
was too cheap and the implied cracks 19% too low; differentials are now re-centred so the reference slate costs exactly the benchmark (`differential_anchor`). (2) Naphtha and jet densities used for the USD/bbl-to-USD/t conversion (700, 800) differ
from the repo's pooled convention (730, 850), about 5% in implied crack; kept as physical values and disclosed.
Remaining differences from the repo's calibration in the real deck are explicit choices: those densities, the naphtha/jet offsets, and the seasonal crack shape (it shifts the gasoline-diesel balance inside a quarter or half-year window).

Optimiser under each calibrated deck: production-basis GRM 2.2-2.6 USD/bbl above the reference in FY2025-26, 4.4-5.8 in Q2 FY27, 3.9-6.5 in H1 FY27. The slate is the same under all ten decks (60% Qua Iboe, 34% Dalia): the crack level
scales the margin but does not change the crude choice, which is set by availability caps and the sulfur economics at the illustrative differentials. The uplift mixes real optimisation with those illustrative differentials and with the
reference configuration having no sulfur limit or availability cap, so it is not an estimate of what the refiners leave on the table. Term-contract floors force small imports (131 kt over FY2025-26, about 1% of sales).

Plausibility, against an independent figure: Reliance reports Q2 FY27 diesel crack 65.8 and ATF crack 59.3 USD/bbl (grade C, different basis and region). The implied Jul-Sep cracks for BPCL / HPCL are 25% below that for diesel and 11-12% below for jet; CPCL 48% / 38% below.
That ordering is sensible (the lower-complexity refiner earns less), but it says the calibrated level is a realised-margin level for the reference configuration, not a market crack.

Limits: all targets are grade C; the FY2025-26 benchmark is the annual basket average held flat (monthly values not obtained); one scalar cannot fit both gasoline and distillate cracks, so their ratio (12:20) is still an assumption;
BPCL's Q2 headline excludes two levies and the others' basis was not confirmed; the real refiners do not run the reference slate or configuration.

## Price-path simulation under the calibrated decks (`planning/simulate.py`, `examples/refinery_planning_simulate.py`; 194 s for the full run)
Raw output of the run below: `docs/PLANNING_SIMULATION_OUTPUT.txt` (seeds fixed: 21 for the regimes, 31 for the sensitivity grid; 200 paths per regime, 66 per sensitivity case).

Process. For each calibrated deck the forecast is the deck as calibrated; realised prices are the forecast hit by mean-one lognormal shocks that are AR(1) in time (persistence 0.5): on the benchmark (volatility **from PPAC's Indian-basket history**:
0.073/month from 24 fiscal years for normal regimes, 0.209/month from the ten 2026 months for the stress regimes), on the gasoline and distillate cracks (volatility 0.25/month, correlation 0.5) and on the sour-crude discount (0.30/month). The crack, sour-discount,
persistence and correlation parameters are **illustrative and unsourced**: no crack series was obtained. Months are independent (storage off). Strategies, scored on the same paths: S0 the calibration's fixed reference slate (GRM only, no specs or costs); S1 the plan that is optimal on the forecast, held fixed;
S2 crude volumes as planned, everything else re-optimised on realised prices; S3 everything optimised on realised prices.

Checks (all passed, asserted in the run and in `tests/test_planning_simulate.py`): pathwise S3 >= S2 >= S1 on every month of every path; re-pricing a plan at its own forecast reproduces its objective; with zero shocks the three strategies equal the forecast plan (2e-14) and the reference GRM equals the
calibration target (4e-14); the shock generator reproduces mean 1, volatility, persistence and correlation; the mean reference GRM over the paths equals the calibration target within sampling error in every regime (exact in expectation, because prices are mean-one and the reference GRM is linear in them; e.g. HPCL FY2025-26 8.63 vs 8.79,
Q2 32.48 vs 32.15, H1 28.12 vs 27.89); every plan on the first three paths of each regime passes all plan checks; the same seed reproduces identical results; the basket history agrees across the three data files.

Results (USD/bbl crude, HPCL decks; production-basis GRM unless stated):

| Regime | S0 reference | S1 plan | S3 foresight | S1 over S0 | foresight on crude (S3-S2, net) | crude slate differs from plan |
|---|---|---|---|---|---|---|
| FY2025-26 (12 months) | 8.63 | 10.89 | 11.15 | +2.26 +/- 0.03 | +0.220 +/- 0.009 | 50% of path-months |
| Q2 FY27 (3 months) | 32.48 | 38.16 | 38.17 | +5.68 +/- 0.06 | +0.006 +/- 0.002 | 9% |
| H1 FY27 (6 months) | 28.12 | 33.62 | 33.63 | +5.50 +/- 0.05 | +0.007 +/- 0.002 | 11% |

* **The plan lifts the whole distribution rather than narrowing it.** Standard deviation is about the same (FY 1.69 vs 1.50 for the reference; Q2 7.28 vs 6.91) while the 5%-tail mean (CVaR) rises with the mean (FY 7.88 vs 5.95; Q2 25.14 vs 19.57; H1 24.40 vs 19.17). The plan does not reduce price exposure.
* **Recourse is worth about zero at the pilot's plant.** Re-optimising operations after prices are known adds 0.000 +/- 0.000 USD/bbl in every base regime: the diesel hydrotreater is full and the availability caps bind, so there is nothing to re-optimise with.
* **Foresight on crude is small and depends on the regime.** 0.1-0.2 USD/bbl (about 1-2% of margin) in normal-year decks (BPCL 0.115, HPCL 0.220, CPCL 0.201), and 0.005-0.03 in the stress decks, where the large light-product cracks dominate the sour-discount noise and the slate rarely changes.
* **Sensitivity** (HPCL, 66 paths; value in USD/bbl of foresight on crude / of recourse, as shock size scales and with 20% spare hydrotreating capacity):

| Regime | shock x | hydrotreating x | recourse S2-S1 | foresight S3-S2 | slate changed |
|---|---|---|---|---|---|
| FY2025-26 | 0.5 / 1 / 2 / 4 | 1.0 | 0.000 / 0.000 / 0.000 / +0.002 | +0.10 / +0.24 / +0.67 / +2.02 | 39 / 52 / 65 / 81% |
| FY2025-26 | 0.5 / 1 / 2 / 4 | 1.2 | +0.002 / +0.009 / +0.035 / +0.103 | 0.00 / +0.04 / +0.44 / +1.77 | 0 / 8 / 32 / 55% |
| H1 FY27 | 0.5 / 1 / 2 / 4 | 1.0 | 0.000 / 0.000 / 0.000 / +0.019 | 0.00 / +0.01 / +0.25 / +1.90 | 1 / 13 / 49 / 80% |
| H1 FY27 | 0.5 / 1 / 2 / 4 | 1.2 | +0.007 / +0.033 / +0.108 / +0.308 | 0.00 / 0.00 / +0.13 / +1.53 | 0 / 0 / 14 / 48% |

  The value of foresight grows faster than the shock size (about x20 for x8 in the FY regime), and spare hydrotreating capacity lets the plant adapt its operations, so it substitutes for foresight: recourse rises and the value of foresight on crude falls. **Flexibility is worth money only where there is spare capacity to use it**; at the pilot's design basis it is worth almost nothing, whatever the volatility assumed.

What these results do not show: the crack and sour-discount volatilities are assumptions, so the absolute dollars (not the shape of the response) should be treated as illustrative; storage is off, so seasonal stock building is not valued; demand is not shocked; the static-forecast runs above do not learn from the previous month's realised shock (the learning runs below do)
(phi = 0.5), which understates S1 and S2 and overstates the value of foresight; no hedging; no crude lead-time or cargo-lot risk; the reference S0 has no sulfur limit, caps or hydrotreating cost, so S1 over S0 mixes optimisation with those omissions.

## Learning forecast results (`docs/PLANNING_SIMULATION_OUTPUT_LEARNING.txt`; 200 paths per regime, 343 s)
Next month's expected prices are conditioned on the last realised shock (factor `exp(phi*eps_prev - phi^2*sigma^2/2)`, phi 0.5). Checks all pass: forecast unbiased, error variance cut by phi^2, pathwise S3 >= S2L >= S1L, zero-shock identities to 1e-14, same seed reproduces.
- Value of learning (net margin, USD/bbl crude): FY2025-26 BPCL +0.012, CPCL +0.060, HPCL +0.084 (+/- 0.006); about zero for the 2026 half-year regimes, where margins are high and the crude slate rarely changes (9-11% of path-months).
- Learning raises HPCL FY25-26 CVaR5% net margin 7.43 -> 7.65. Remaining value of foresight is +0.14 (HPCL), so learning closes about 40% of the static gap.
- Stress: the value rises steeply with volatility (HPCL FY25-26: +0.03 at 0.5x, +0.10 at 1x, +0.23 at 2x, +0.62 at 4x) and with tight hydrotreating (x1.0 vs x1.2) because the plan has less slack to absorb a wrong forecast.
- Recourse adds nothing when hydrotreating is x1.0 (slate already moves with learning); it matters only at HDT x1.2 under high volatility.
- Limit: price vols are assumptions, so dollar sizes are illustrative; the ordering and response shape are the result. A first learning run crashed on a HiGHS false "infeasible"; fixed by solver retry with a regression test.

## Next
shock demand; add storage and hedging; seasonal and real crude differentials and product prices (`docs/TRADING_AND_PRICING_SOURCES.md`);
refit the coker and naphtha cut before relying on heavy-crude results; re-run with Reliance's and IOC's GRMs when published.
