
## Refinery database
- Added `refinery_design/refdb` (SQLite + CSV): EIA-820 2026 unit capacities for 130 US refineries, Indian CDU/FCC, Paradip nameplates; 37 checks incl. reconciliation to EIA Table 1. Rejected: scraping global lists (paid/licensed, no open source); Obscura not run (project rule on unvetted crawlers). Thresholds revised after first build, disclosed in docs/REFINERY_DATABASE.md.

## Margin ideas: cost vs ROI (first pass)
- Added `docs/MARGIN_IDEAS_COST_VS_ROI.md`, Honeywell Table 5 transcription, consistency script and tests. Rejected: fetching Digital Refining 1000557 (robots.txt disallows Claude agents); quoting S&P figures from memory; inventing per-unit capex. Implied base capex is a derived cross-check, labelled as such; case 1 gap unexplained.

## Planning-model levers
- Added `planning/levers.py`, `examples/refinery_planning_levers.py`, `tests/test_planning_levers.py`: value of hydrotreating, FCC, coker, CDU, crude availability and tank levers per calibrated deck, and the capex each could afford (gain / CRF). Rejected: assuming capex per unit (no citable source); using 3- and 6-month windows for sizing (annualising one seasonal swing overstates storage). FCC/coker zero-value disclosed as a property of the deck sizing.

## Yahoo Finance refiner dataset
- Added `scripts/yf_refiner_dataset.py` and `docs/YFINANCE_REFINER_DATASET.md`. Rejected: running Obscura (no data in that account, project rule); committing raw Yahoo series (licence). OHLC and gap thresholds relaxed after the first run, disclosed in the doc.

## H2S solvent literature and cost
- Added `docs/H2S_SOLVENTS_LITERATURE.md` and `examples/solvent_cost_check.py`: papers on piperazine-promoted MDEA, Sulfinol and hindered amines; solvent cost per m3 from listed prices. Rejected: quoting full-text figures (none read); using lab-catalogue piperazine price; Digital Refining (robots.txt). Tolerance on the Engel cross-check relaxed 2% to 4% after the first run, disclosed.

## H2S limit and solvent upgrades
- Added optional `Capacity.h2s_t_per_day` / `Specs.h2s_other_frac` (default off, results unchanged), `planning/sulfur.py`, solvent levers, `examples/refinery_planning_h2s.py`, tests, `docs/PLANNING_H2S_OUTPUT.txt`. Rejected: sizing the limit from the reference slate (never binds, kept as a documented finding) in favour of a tightness sweep; sourcing loading/hold-up (not available, kept as labelled inputs). Gains scaled from a natural-gas simulation are an assumption.
