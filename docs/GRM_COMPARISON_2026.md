# Global margins and Indian refiner GRM ranking (Jul-Nov 2026)

Data: `refinery_design/data/grm_comparison_2026.json` (compiled 2026-11-29). **Every row is source grade C**: taken from search
excerpts and PPAC Ready Reckoner excerpts, not from full primary documents. Read the cited document before using a number in a model.
Screening reference only; not investment advice.

## Ranking of Indian refiners (reported GRM, USD/bbl)

Ranked on PPAC H1 FY27 (Apr-Sep 2026); IOCL (since Q4 FY26) and MRPL (since Q2 FY26) have stopped publishing GRM.

| Rank | Refiner | Q2 FY27 (Jul-Sep) | H1 FY27 | FY2025-26 | Note |
|---|---|---|---|---|---|
| 1 | BPCL | 32.53 | 36.90 | 11.74 | about 14 net of the March-2026 SAED and cess |
| 2 | NRL | ~27.5 (derived) | 35.25 | 29.20 | includes excise-duty benefit |
| 3 | HPCL | 32.15 | 27.89 | 8.79 | Q2 was 4x the year-ago 8.80 |
| 4 | CPCL | 20.41 | 14.34 | 9.28 | year-ago Q2 9.04 |
| - | Reliance O2C | no GRM published | - | - | O2C EBITDA INR 25,203 cr (+68%); diesel crack 65.8, jet crack 59.3 |
| - | IOC, MRPL, Nayara | not published / not found | - | - | |

## Global benchmarks (different definitions: not directly comparable)

| Region | Measure | USD/bbl |
|---|---|---|
| Singapore | PPAC GRM FY2025-26 | 6.53 |
| Singapore | GRM FY27 to date (analyst snippet) | ~15.2 |
| US Gulf Coast | Worley/EIA coking / cracking, Oct 2026 | 32.6 / 26.7 (Sep: 44.3 / 33.9; Oct 2025: 18.7 / 13.9) |
| New York Harbor | 3-2-1 crack, week to 13 Nov | 36.9 (Sep monthly average 68.2, highest since 2006) |
| US | 3-2-1 crack, 25 Nov (RBN) | 38.5 |
| Europe | ECB: average crack since Feb 2022, petrol / diesel | ~14 / ~28 (2004-2021 average ~10) |

IEA (Nov 2026): margins weakened almost everywhere in October as record freight hit Asian refiners; US refiners gained from cheaper crude.
ECB: European diesel cracks about 3x pre-conflict (conflict dated 28 Feb 2026).

## Consistency checks (tests/test_grm_comparison_data.py)

* H1 equals the average of Q1 and Q2 within 1.0 USD/bbl for BPCL, HPCL and CPCL (throughput weights are not known). This is how the last
  PPAC column was identified as the current-year period.
* Ranking by H1 follows the table above; the derived NRL Q2 is flagged as derived and excluded from reported rankings.

## Why the figures are not like-for-like

* A company GRM (product revenue minus crude cost, company-specific treatment of levies and fuel) is not a crack spread (one product minus crude) or an
  agency complex margin (hypothetical refinery).
* BPCL's headline excludes two levies introduced in March 2026; whether HPCL and CPCL use the same basis was not confirmed.
* The Indian figures are far above Singapore's; the Gulf conflict and Hormuz disruption probably explain part, definitions may explain part. Not verified.
* Worley rows for PADD 2/3/5 and Rotterdam were not used: units unclear in the extracted text.

## What would close the gaps

Reliance's investor presentation (O2C margin per barrel); full PPAC Ready Reckoner PDFs read in full; IEA OMR refining-margin tables for Singapore and NW Europe;
company Q2 FY27 presentations for BPCL, HPCL, CPCL to confirm the levy basis.
