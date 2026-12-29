# Listed refiners on Yahoo Finance: what the dataset can and cannot tell us about GRM

Script: `scripts/yf_refiner_dataset.py` (needs yfinance and pandas, not repository dependencies). Run 53 s: 5-ticker sample first (31/31 checks), then 15 equities plus Brent, RBOB and heating-oil futures (134/134). Raw Yahoo series are not committed (licence); only the derived table below.

**No GRM field exists in Yahoo.** GRM is a company-reported or PPAC figure (`data/grm_comparison_2026.json`). Yahoo gives prices, six to seven quarters of income statements and earnings dates. The `h4ckf0r0day` account holds only the `obscura` scraper and no data, and it was not run (project rule on unvetted crawlers).

## Consistency checks and what they found
- Structure: dates increasing, prices positive, currency as expected (INR for .NS, USD otherwise), gross profit <= revenue.
- Yahoo bar errors: 0.1-1.5% of old rows have a high or low that misses the open or close (Brent 69 of 4,813, BPCL 40 of 7,752). I first required zero, it failed, so the rule became "at most 2% of rows, share reported". Set after seeing the data.
- One 17-day gap in Brent futures (May 2009); gap limit became 20 days for the same reason.
- Quarterly statements cover only 5-7 quarters, too few to relate profit to GRM by regression.

## Do refiner prices follow refining margins? Monthly log return on the change in the 3-2-1 crack (futures proxy, USD/bbl) and Brent, from 2008
| Ticker | Beta per +1 USD/bbl crack | t | Brent beta | R2 |
|---|---|---|---|---|
| CVI, DK, DINO, PBF (US independents) | +0.0041 to +0.0092 | 1.5 to 3.5 | 0.41 to 0.81 | 0.18-0.33 |
| MPC, PSX | +0.0038, +0.0023 | 2.1, 1.6 | 0.56, 0.44 | 0.34-0.36 |
| VLO | +0.0054 | 3.0 | 0.44 | 0.26 |
| MRPL, CPCL | +0.0039, +0.0038 | 1.6, 1.5 | 0.28, 0.35 | 0.08-0.09 |
| BPCL, HPCL, IOC, Reliance | -0.0010 to +0.0003 | |t| < 0.5 | -0.14 to 0.16 | 0.00-0.05 |
| XOM, CVX, SHEL, BP (majors) | about 0 | |t| < 1 | 0.36-0.43 | 0.33-0.39 |

Reading: US independents trade on the crack as expected (positive, mostly t > 2); the majors trade on crude, not the crack. The three large Indian state refiners and Reliance show **no relation** to a US-market crack proxy, so the listed Indian refiners cannot be used as a GRM signal without their own margin series (PPAC monthly GRM or Singapore cracks). MRPL and CPCL, the standalone refiners, lean positive but t < 2. Caveats: US proxy, monthly data, 227 observations, no control for market return.

Earnings days: mean absolute move in the event window is 1.2-1.8x a normal day for most names (HPCL 1.6x, CPCL 1.7x, DK 1.6x, MPC 1.8x), but about 1.0x for IOC and BPCL, so reported results move prices a little, with no response visible for IOC and BPCL.

## What would close the gap
Monthly PPAC GRM and Indian-basket series per refiner, quarterly company GRMs (BPCL, HPCL, CPCL are in the repository for three periods), and a Singapore complex-margin series. With those, regress returns on the matching local margin instead of the US proxy.
