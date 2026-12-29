# H2S absorption beyond plain MDEA: papers and solvent cost

Scope: promoted MDEA (piperazine), Sulfinol (sulfolane + amine), hindered amines. **Read grade:** every item below was read as an abstract or search excerpt (grade C) except Shi et al., whose abstract and introduction were fetched from the publisher (grade B for the abstract). No full text was read, so no figure here should be quoted in a design before the paper itself is opened. Most papers treat natural gas, not refinery gas; where that matters it is said.

## Papers
| Paper | Solvents | Finding (as stated in the abstract/excerpt) | Refinery relevance |
|---|---|---|---|
| Shi Yunhai et al., *Int. J. Ind. Chem.* 7, 297-307 (2016), doi 10.1007/s40090-016-0072-1 (open access) | MDEA, MEA-MDEA, MEA-MDEA-PZ | Equilibrium H2S absorption ability: MEA > MEA-MDEA-PZ > MEA-MDEA > MDEA, 298-333 K; eNRTL fit within 3% | Capacity data, not selectivity |
| Jalili & Mehdizadeh, *J. Chem. Eng. Data* 66, 3979-3999 (2021), doi 10.1021/acs.jced.1c00138 | 19.5-35.5% MDEA, 0-11.6% PZ, 0-10% sulfolane | H2S solubility to 2 MPa, 313-353 K; PZ raises capacity at low loading | Source of data for a model of the three-component blend |
| Activator comparison, simulation on a real plant, *S2352186419305449* (2020; authors not seen) | MDEA + 5% PZ or 5% sulfolane | 5% PZ raises CO2 absorption 92.1%, H2S only 28.2%; 5% sulfolane raises CO2 80.5%, H2S 48.2%, with lower reboiler duty | PZ favours CO2, so it **lowers** H2S selectivity |
| Rate-based Aspen Plus study, *Process Saf. Environ. Prot.* (2023), pii S0957582023006353 | MDEA, DEA, Sulfinol-M, PZ+MDEA, DGA+MDEA | 1.5% sulfolane + 44% MDEA best: higher H2S/CO2 selectivity, lower temperature bulge, reboiler power 21% lower | Simulation of one gas plant |
| Ilam gas refinery study, *J. Nat. Gas Sci. Eng.* (2015), pii S1875510014004028 | MDEA, DGA, AMP+MDEA, Sulfinol-M | 35-50% lower solvent circulation, 10-25% lower energy; better removal of mercaptans and COS | Simulation; sour gas with mercaptans |
| Zong & Chen, *Fluid Phase Equilib.* 306, 190-203 (2011) | DIPA, sulfolane-DIPA, sulfolane-MDEA | eNRTL model of CO2 and H2S solubility | Needed to model Sulfinol |
| TBEE vs MDEA, LAPSE 2023.1812 | 40% MDEA vs 40% TBEE (hindered secondary amine) | H2S selectivity factor 3.88 (MDEA) vs 15.81 (TBEE) at 40 C; treated-gas H2S 375 vs 30 mg/m3 on a hydrogenated-tail-gas-like feed | Directly the tail-gas duty |
| Yang et al. 2018 (SciTePress), DTBP | MDEA, AMP, DTBP | Selectivity DTBP > AMP > MDEA (MDEA about 4.0) | Laboratory, atmospheric |
| Shoukat, Pinto, Knuutila, *Processes* 7(3), 160 (2019) | 12 amines, aqueous and glycol | Several novel amines load more H2S than aqueous MDEA | Subsea gas, atmospheric |
| BASF, *Hydrocarbon Engineering* May 2024 (vendor) | generic MDEA vs OASE yellow | A German refinery's tail-gas unit with MDEA hit its SO2 permit when lean amine neared 37.8 C; capacity of the sulfur plant was limited | Vendor claim, refinery tail gas |
| Shell Sulfinol-X fact sheet (vendor) | MDEA + PZ + sulfolane + water | One-step H2S, CO2, COS and mercaptan removal; over 200 Sulfinol units since 1964 | Vendor claim |

**Reading for a refinery.** Where the job is H2S rejection of CO2 (tail-gas treating, acid-gas enrichment), piperazine moves the wrong way: it speeds CO2 more than H2S. Hindered secondary amines such as TBEE are the selectivity improvers in the open literature, with vendor tail-gas cases agreeing. Sulfolane helps capacity and energy, and handles COS and mercaptans, but it co-absorbs hydrocarbons (a search excerpt, not checked at source). Piperazine promotion is right where CO2 must be removed too.

## Solvent cost (`examples/solvent_cost_check.py`)
Price points, all supplier-listing or trade-statistic grade C, ranges not quotes:
- **MDEA** 1,800-2,100 USD/t FOB (supplier listing). Cross-checks: China spot 14,250 CNY/t on 22 Nov 2026 (SunSirs) and listings of 12-14 CNY/kg agree; Saudi import statistics (HS 292217, MDEA and EDEA) give 1,806 (from India), 2,969 (USA), 3,679 (Belgium) USD/t. Listings of 33 USD/t were ignored as errors.
- **Sulfolane** 2,100-2,500 USD/t FOB (listings); listings at 0.1-1.2 USD/kg were ignored (pharma grade or placeholders).
- **Piperazine**: the only industrial price I found is implied by Engel et al. (*Gas Processing & LNG*, Feb 2021): each 1% less piperazine saves 0.10-0.15 USD per lb of solvent, so piperazine costs about 10-15 USD/lb = 22-33 USD/kg. Their own numbers check (per-gal and per-lb agree through density; the 3% to 2.35% saving of 0.57-0.86 USD/gal and the 5,000-gal total of 2,860-4,290 USD reproduce within 4%, a tolerance set after the first 2% test failed on the paper's one-decimal rounding). A laboratory catalogue price (about 70 GBP/kg for 2.5 kg) is not a bulk price.

Solvent charge per m3 (density 1,040 kg/m3, water free):
| Solvent | USD per m3 | Relative |
|---|---|---|
| 45% MDEA | 840-980 | 1.0 |
| 40% MDEA + 5% piperazine | 1,900-2,600 | 2.2-2.6 |
| 40% MDEA + 5% sulfolane | 860-1,000 | 1.0 |
Piperazine alone costs more than the whole MDEA charge; sulfolane is cheap. Hindered amines (TBEE and similar) are proprietary or small-volume: **no price found**. That, and any licence fee, would have to come from a vendor quote.

## What is missing
- A price for hindered or proprietary selective amines, and Sulfinol licence costs (IHS PEP report RP216A covers MDEA-piperazine vs Sulfinol-X economics but is paid).
- Full texts. Paywalled ones cannot be fetched by this project's rules; share the PDFs to upgrade the grade.
- Effect on refinery margin: now modelled, see the section below.

## Solvent upgrades valued in the planning model (`planning/sulfur.py`, `examples/refinery_planning_h2s.py`, output `docs/PLANNING_H2S_OUTPUT.txt`, 9 s)
The model now has an optional H2S limit (`Capacity.h2s_t_per_day`): sulfur removed in the modelled hydrotreaters per day, plus an optional share of crude sulfur (`Specs.h2s_other_frac`, 0 here). `check_plan` verifies the limit from the plan's own flows. Sizing the limit from the reference slate gives a limit the optimum never reaches (it runs sweeter than the reference), so value is reported against **tightness**: the limit as a fraction of the unconstrained optimum's own peak load (31.9 t S/day in all nine decks, the same value each time, consistent with the hydrotreater capacity setting it). Sample (one deck) first, then all nine; 189/189 checks pass (gains nonnegative and no larger than the margin lost to the limit, gains rise with the relief, tighter limits never raise margin, a limit at 100% costs nothing).

HPCL FY2025-26, USD MM/yr (BPCL and CPCL within 3%):
| Tightness | Margin lost to the limit | +10% sulfur train | Piperazine-MDEA (x1.282) | Sulfolane-MDEA (x1.482) |
|---|---|---|---|---|
| 1.0 | 0 | 0 | 0 | 0 |
| 0.9 | 18.0 | 16.8 | 18.0 | 18.0 |
| 0.8 | 37.9 | 16.0 | 37.9 | 37.9 |
| 0.7 | 58.6 | 14.5 | 40.1 | 58.6 |

Solvent first fill (stoichiometry, 45% base amine): PZ blend 1.0-4.0 MM USD, sulfolane blend 0.5-1.8 MM USD, so even at the worst-case fill the solvent pays back in under 3 months once the limit binds. **The solvent charge is not the decision driver.** The value is the tightness: an upgrade is worth nothing if the sulfur train has slack and tens of MM/yr if it is 20-30% short. Plant data (nameplate sulfur capacity and current H2S load) would settle which.

What is assumed and not known:
- Scaling the limit by the absorption gains in a natural-gas simulation (+28.2% piperazine, +48.18% sulfolane) is an assumption; those gains are not refinery capacity measurements. Piperazine also speeds CO2 more than H2S, so a selectivity loss at the tail-gas unit (SO2 slip) could offset it; not modelled.
- Working loading (0.2-0.4 mol/mol) and 20 h hold-up are inputs, not sourced values; they scale the first fill, not the margin gain.
- Equipment changes, licence fees, reclaiming, degradation make-up and the reboiler-energy saving reported for Sulfinol-M (21%) are not costed or credited. Hindered amines are not valued (no price or capacity figure).
- The limit counts only hydrotreater sulfur unless `h2s_other_frac` is set; other H2S sources (FCC, resid units) are not in the model.
