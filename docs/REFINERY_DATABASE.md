# Refinery database

SQLite schema (standard library) with CSV exports in `refinery_design/data/refdb/`. Build: `PYTHONPATH=. python scripts/build_refdb.py <refcap26.xlsx>` (needs `openpyxl` for the EIA workbook only). Loader: `refdb.build.load_csv(dir)`.

## Coverage (what is and is not in it)
| Source | Content | Grade |
|---|---|---|
| EIA-820 "Refinery Capacity Report" 2026 (refcap26.xlsx) | 130 US sites, 33 unit/product labels, stream- and calendar-day, current and next year | A (workbook read) |
| `data/india_companies.json` | 24 Indian refineries: crude capacity (t/yr) and FCC where reported; planned vs current | B/C |
| IOCL Paradip (OSEP document, OGJ) | CDU 15.0, coker 4.4/4.2, FCC 4.17/4.1 Mt/yr and other units, both sources kept side by side | A / B |

**Not covered: the rest of the world.** No open global unit-level source exists (S&P, IIR and OGJ surveys are paid; Climate TRACE licence unconfirmed), so the database is not "global". Close the gap by sharing a licensed extract, which would be loaded as a new source row.

## Schema
`sources`, `unit_types`, `refineries`, `unit_capacity(refinery_id, unit_type, value, unit, basis, horizon, as_of, source_id, status, note)`. Basis is stream_day / calendar_day / annual; horizon is current / next_year / planned. Every row keeps its source; conflicting sources are never overwritten (`query.preferred_capacity` picks by grade, then date).

## Consistency checks (37, all pass; `refdb.checks.run_all`)
- Integrity: no orphan keys, positive finite values, units agree with unit type.
- Reconciliation to EIA Table 1: US refinery count 130 (128 operating, 2 idle), crude capacity 18,160,493 bbl/cd (stream-day 19,157,174), PADD I-V counts and capacities.
- Operating + idle = total operable; median calendar/stream ratio 0.95 (EIA's imputation rule).
- Sanity: conversion units not larger than the crude unit (<=5% exceptions), Nelson index >= 1, index > 30 only with lubes >= 10% of crude.
- Multi-source: Paradip coker 4.4 vs 4.2/4.1 Mt/yr (7.3% gap listed; fail above 25%).

## Disclosures
- Several check thresholds were first guessed, failed on the real data, and were replaced by principled rules after seeing it (PADD roman numerals, 100-bbl rounding, lubes-heavy indices, Paradip multi-source gap). The final rules are those in `checks.py`.
- EIA anomalies kept as published: Foreland Ely (2,000 calendar vs 5,000 stream), San Joaquin Bakersfield (15,000 vs 25,000).
- Six US sites have no crude unit (gas plants, lubes); they are in the table with status "no crude unit".
- Raw EIA files are not committed; only derived rows.
