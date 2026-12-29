# Refinery margin ideas: cost of modification vs expected return

Status: first pass. What is sourced is stated with its grade; what is not available is listed as such and left as an input. Reproduce the numbers with `PYTHONPATH=. python examples/margin_ideas_check.py` (data: `refinery_design/data/margin_ideas_honeywell_table5.json`, tests: `tests/test_margin_ideas.py`).

## 1. Crude-to-chemicals integration steps (Honeywell UOP, Digital Refining article 1002610, 8 April 2021; grade A, read in full from the PDF you supplied)
A vendor study (licensor-authored, its own price set, capex only as a percentage of an unstated base). Table 5:

| Case (step) | Installed cost, % of base | NCM, $MM/yr over base | NCM, $/bbl | NPV, $MM over base | Incremental IRR, % (vs previous case) |
|---|---|---|---|---|---|
| 1 | 110 | +583 | +3 | +3,845 | 24.1 |
| 2 (max conversion, VGO hydrocracking) | 151 | +1,650 | +10 | +8,444 | 13.5 |
| 3 | 222 | +4,105 | +25 | +21,436 | 16.6 |
| 4 | 242 | +4,727 | +29 | +24,547 | 15.6 |

Reading: each step costs more but still clears a typical 12% hurdle on the vendor's numbers; the first 10% of capex returns the most per dollar, case 2 the least.

**Consistency checks on the transcription (all run by the script):**
- $MM/yr divided by $/bbl implies one throughput of about 160-170 MMbbl/yr (about 450 kb/d) in every case; the intervals (allowing for $/bbl rounded to integers) differ by under 1%, test bound 1%.
- Increments: case 3 over 2 is +2,455 $MM/yr in the table but the text says 2,550; NPV +12,992 vs text 13,000 agrees. The table and text disagree by 4% on NCM; the table values are used.
- Implied base-case installed cost: the paper does not give it. If each step's margin increment is a flat 20-year stream earning the stated incremental IRR (no tax, no ramp-up, an assumption), cases 2-4 imply a base of 17.7-19.9 bn USD (spread 12%, test bound 15%). Case 1 implies 23.9 bn, 27% above case 4's reading, and I cannot explain the gap; it may be the +10% capex percentage being rounded or the IRR's ramp-up. Treat 18-20 bn as a cross-check on the paper's internal consistency, **not as a sourced capex**.

## 2. What Indian projects actually cost against plan (from `data/india_companies.json`; grade B/C press and company releases)
| Project | Original, Rs crore | Latest, Rs crore | Change |
|---|---|---|---|
| IOCL Panipat P-25 expansion | 32,946 | 38,231 | +16.0% |
| IOCL Gujarat J-18 expansion | 17,825 | 18,936 | +6.2% |
| IOCL Barauni 6->9 MMTPA | 14,800 | 18,113 | +22.4% |
| Numaligarh 3->9 MMTPA expansion | 22,594 | 33,901 | +50.0% (over about 5 years) |

Use +6% to +50% (median of the four, about 19%) as the capex-overrun range for any ROI below. Four projects is a sample, not a distribution.

## 3. Affordable capex: the repo's decision rule
`petrochemical.affordable_fcc_capex_usd` uses affordable capex = annual benefit / capital recovery factor (hurdle 12%, life 20 y: CRF 0.1339, factor 7.47). So a modification with an annual margin gain of G affords at most 7.47 G of installed cost, and 5.6 G if it must absorb a 33% overrun. Any lever below becomes a go/no-go once its quoted cost is entered against its G.

## 4. Planning-model levers, valued and costed (`planning/levers.py`, `examples/refinery_planning_levers.py`, full output `docs/PLANNING_LEVERS_OUTPUT.txt`, 7 s)
Each lever relaxes one constraint of the 200 kbbl/d model plant under a calibrated deck and re-optimises; gain = net-margin change, annualised. Affordable capex = gain x 7.47 (12%, 20 y), and the same divided by 1.19 for the median Indian overrun above. **No capex is assumed; compare "affordable" with a quote.** The sample (one deck) was run and checked first, then all nine decks; 72/72 checks pass (no lever lowers margin; factor 1.0 reproduces the base; hydrotreating value concave in size; every plan passes `check_plan`).

FY2025-26 (full year, the sizing basis), USD MM/yr:
| Lever (added size) | BPCL | HPCL | CPCL | Affordable capex, HPCL (MM) | per unit added, HPCL |
|---|---|---|---|---|---|
| Hydrotreating +20% (2,136 t/d) | 25.1 | 21.9 | 22.4 | 164 (138 with overrun) | 76,700 USD per t/d |
| Product tanks, 10 days (396 kt) | 15.4 | 11.3 | 12.0 | 85 (71) | 214 USD per t of tank |
| Crude distillation +5% (10 kbbl/d) | 13.5 | 4.4 | 5.9 | 33 (28) | 3,300 USD per bbl/d |
| Crude availability 60% -> 80% per grade | 1.5 | 1.2 | 1.2 | 9 (7) | no plant: value of access |
| FCC feed +10% | 0 | 0 | 0 | 0 | not binding |
| Coker feed +10% | 0 | 0 | 0 | 0 | not binding |

Reading it:
- **Hydrotreating is the best lever** in every deck (22-34 MM/yr): sour crude is discounted, but the diesel sulfur spec limits how much of it the plant can run. This matches the simulation, where tight hydrotreating made wrong forecasts costly.
- **FCC and coker debottlenecks are worth zero here**: in the deck these units are sized with 5% headroom over the slate's average flows and are not binding at the optimum. That says nothing about real refineries; it says a margin case for them needs a different constraint set.
- **Tank value is large only in the 3- and 6-month decks** (180-290 MM/yr) because a short window annualises one seasonal swing as if it recurred all year. Do not use those; the full-year 11-12 MM/yr is the sizing number.
- **CDU +5%** is worth most when margins are high (2026 decks, up to 100 MM/yr annualised from a window), and also uses the deck's illustrative crude availability.
- Compare "per unit added" with quotes: if a hydrotreater costs less than about 77,000 USD per t/d of feed (HPCL, with no overrun) in this model plant, it clears the 12% hurdle; the reverse means it does not. I did not supply a cost.

Limits: yield vector, differentials, demand and specs are the deck's illustrative values; only the crack level is calibrated to reported GRMs, so gains are order-of-magnitude. A single-year gain is assumed to persist 20 years (no price mean reversion, tax or ramp-up).

## 5. Still not done, and why
- **Digital Refining 1000557** (natural gas and refining-petchem integration): that site's robots.txt disallows Claude agents, so I did not fetch it. Paste the passages you want used and they will be added with grade B.
- **S&P Global "From fuels into more petrochemicals"**: read in this session but only my summary survives, so no S&P figure is quoted here until it is re-read against the page.
- **Absolute capex per modification** (hydrocracker, coker, FCC revamp, propylene recovery): no open, citable per-unit cost was found; supply a quote or a licensed cost curve and enter it as an input, or the six-tenths rule in `petrochemical.py` scales one known project.

Screening aid only: vendor-study economics are an upper bound on realised returns; none of this is a design or investment recommendation.
