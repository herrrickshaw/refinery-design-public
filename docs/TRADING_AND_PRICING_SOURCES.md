# Sources for product and trading margin identification (register)

Compiled 2026-11-29. **Link-grade only**: every URL below came from a web-search result; none was opened or downloaded (the sandbox proxy blocks
trafigura.com, argusmedia.com, arxiv.org and eia.gov). Figures quoted are from search excerpts (grade C): read the document before using a number.

## Trading-house results (volumes and margins)

| Company | What to take | Link | Note |
|---|---|---|---|
| Trafigura | FY2025 (to 30 Sep 2025) annual report; oil and petroleum products division section; net profit USD 2,666 m, revenue ~USD 240.3 bn (press) | [Annual report PDF](https://www.trafigura.com/media/2yhj4e4c/2025_trafigura_annual_report.pdf), [financial review](https://www.trafigura.com/news-and-insights/insights/2025-trafigura-annual-results/financial-review/), [all financial reports](https://www.trafigura.com/financials/) | Oil volume is quoted on two bases (358 Mt incl. gas/LNG = 7.6 mb/d, vs 6.6 mb/d oil and products in press): check the report. No oil-division gross profit found in excerpts |
| Trafigura | H1 2026 half-year report (net profit above USD 4 bn; 8.7 mb/d, +21% y/y) | [Half-year PDF](https://www.trafigura.com/media/hbkhwzqe/2026_trafigura_half_year_report.pdf), [financial review](https://www.trafigura.com/news-and-insights/insights/2026-trafigura-half-year-report/financial-review/) | Covers the period with the Hormuz closure |
| Glencore (public) | Marketing segment; oil/gas trading ~4.2 mb/d (+11%), energy and steelmaking-coal trading EBIT USD 614 m (-32%) in 2025; marketing adjusted EBIT USD 2.9 bn | [S&P Global note](https://www.spglobal.com/energy/en/news-research/latest-news/crude-oil/021826-glencore-sees-oil-and-gas-trading-volumes-jump-to-six-year-high-in-2025), [MarketScreener/Reuters](https://uk.marketscreener.com/news/glencore-sold-more-oil-earned-less-from-energy-sales-for-a-third-straight-year-ce7e5dded180f424) | Read Glencore's FY2025 results release for segment tables |
| Vitol (private) | Revenue USD 343 bn (+3.6%), volumes +11%; net profit about USD 4.5 bn per sources | [Reuters via Euronext](https://live.euronext.com/en/financial-news/vitol-profit-drops-45-billion-2025-sources-say) | Profit is from unnamed sources, not filings |
| Gunvor (private) | 2025 net profit USD 104 m (-85%); volumes 253 Mt (from 232 Mt) | [MarketScreener](https://in.marketscreener.com/news/gunvor-s-net-profits-fell-sharply-in-management-buyout-year-ce7e50dfdf8cf02d) | Management buyout year |
| Mercuria (private) | Income USD 1.43 bn (period not confirmed) | via the Reuters coverage above | No volume figure found |

## Argus Media (public methodology only; the price data itself is licensed)

Public methodology documents describe how prices are assessed, which fixes definitions (differentials, basis, timing). They contain no price series.

* [Methodology index](https://www.argusmedia.com/en/methodology) and [data and specifications](https://argusmedia.com/en/methodology/methodology-data-and-specifications)
* [Argus Crude](https://argusmedia.com/-/media/Files/methodology/argus-crude.ashx) (July 2024 edition per excerpt)
* [Argus Americas Crude](https://argusmedia.com/-/media/Files/methodology/argus-americas-crude.ashx), [Russian crude exports](https://www.argusmedia.com/-/media/Files/methodology/argus-russian-crude-exports.ashx), [Heavy oil products and marine fuels](https://www.argusmedia.com/-/media/Files/methodology/argus-heavy-oil-products-and-marine-fuels.ashx), [European crude forward curves](https://www.argusmedia.com/-/media/Files/methodology/argus-european-crude-oil-forward-curves.ashx), [West Africa oil](https://www.argusmedia.com/-/media/project/argusmedia/mainsite/english/documents-and-files/methodology/argus-west-africa-oil.pdf?rev=-1)
* Public sample: [Argus Refined Products Outlook, Jan 2026](https://view.argusmedia.com/rs/584-BUW-606/images/Argus%20Refined%20Products%20Outlook%20%28January%202026%29.pdf?version=0) and [Argus Asia Pacific Products sample](https://www.argusmedia.com:443/-/media/project/argusmedia/mainsite/english/documents-and-files/sample-reports/argus-asia-pacific-products.pdf?rev=-1) (sample reports, not full price history)
* [Asia Pacific refined products forward curves](https://argusmedia.com/en/solutions/products/argus-asia-pacific-refined-products-forward-curves): product page, licensed. No free refined-product price series was found.
* Other price-definition references: [OPIS Asia refined products methodology](https://www.opis.com/wp-content/uploads/2026/08/OPIS-Asia-Refined-Products-Market-Methodology.pdf) (FOB Singapore gasoil crack vs Dubai swap), [Platts Market Data Refined on AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-h6epgcm7gbw7s) (free sample, about 100 dated records per its listing).

Do not scrape or redistribute licensed price data; ask the owner to share files they are licensed to hold.

## Open tools and data for margin identification

| Item | Use | Link |
|---|---|---|
| Open refinery-petrochemical planning benchmark (arXiv 2503.22057) | Reference model and formulations to test the LP against | [arXiv](https://arxiv.org/html/2503.22057v1) |
| Pyomo gasoline-blending notebook (Kantor, CBE30338, MIT) | Blending-to-spec LP pattern | [notebook](https://jckantor.github.io/cbe30338-book/notebooks/05/05.04-Gasoline-Blending.html) |
| AMPL refinery notebook (HiGHS) and GAMS "Fawley" | Small reference refinery LPs for a cross-check | [AMPL](https://ampl.com/colab/notebooks/oil-refinery-production-optimization.html), [GAMS](https://gams.com/46/gamslib_ml/libhtml/gamslib_fawley.html) |
| Crude-selection piecewise-linear MILP paper | Method for non-linear crude blending | [McMaster record](https://experts.mcmaster.ca/scholarly-works/1912902) |
| EIA open data API and EIA "Today in Energy" crack spread explainer | US spot prices for 3-2-1 and product cracks | [crack spreads](https://www.eia.gov/TodayinEnergy/detail.php?id=1630), [open data](https://www.eia.gov/opendata/) |
| CME crack calculator | Spread arithmetic check | [CME](https://www.cmegroup.com/tools-information/calc_crack.html) |
| FIPI monthly Policy & Economic Report | Monthly Singapore gasoil crack vs Dubai, from Argus/OPEC (PDF/HTML, not machine readable) | [example page](https://fipi.org.in/Policy_Economic_Report/April26/files/basic-html/page36.html) |
| Pyth Pro feeds | Brent futures to Oct 2027, WTI, LS gasoil monthly chain to Dec 2027 | needs the user's Pyth Pro token; history from April 2025 |

No free Brent forward curve, refined-product price series or per-grade crude differential series was found.
