# `lastgang`

Small, reproducible CLI answering a concrete question for German energy traders and battery asset managers:
*what does a 4-hour battery earn in this bidding zone, year by year, and when do negative prices happen?*

- **Free public data, no API keys:** SMARD (Bundesnetzagentur) hourly/15-min day-ahead prices & renewable generation, plus `regelleistung.net` FCR capacity tender results across Germany's four TSO control areas (50Hertz, Amprion, TenneT, TransnetBW).
- **Local cache with provenance:** every fetched series writes `data/<series>.csv` and `data/<series>.provenance.json` (URL, params, retrieval UTC timestamp, row count, unit); a second `fetch` reuses the cache.
- **Explainable strategy vs. theoretical upper bound:** compares a simple daily quantile-threshold arbitrage rule against an exact HiGHS LP/MILP perfect-foresight optimum and reports the capture rate (%) and gap (%).
- **Pure-Python SVG charts:** `lastgang report` writes `out/report.md`, `out/price_duration_curve.svg`, and `out/monthly_negative_hours.svg` with no external plotting service.

## Quickstart

```bash
make fetch && make report
```

Run offline tests against fixtures (including 23h/25h `Europe/Berlin` DST transition days):

```bash
pytest
```

## Model & Formulas

Default asset: **1 MW / 4 MWh** (4-hour duration), round-trip efficiency \(\eta = 0.85\), degradation cost \(c_{\text{deg}} = 5\text{ EUR/MWh}\) discharged.

- **Symmetric split efficiency:** \(\eta_c = \eta_d = \sqrt{\eta} \approx 0.9220\).
- **State of charge** over interval \(t\) of duration \(\Delta t_t\) (hours), with grid charge \(c_t \in [0, P_{\max}]\) and grid discharge \(d_t \in [0, P_{\max}]\):
  \[s_t = s_{t-1} + \eta_c c_t \Delta t_t - \frac{d_t}{\eta_d} \Delta t_t, \quad 0 \le s_t \le E_{\max}\]
- **Net cashflow:**
  \[\text{Rev} = \sum_{t=0}^{T-1} \Big(p_t d_t - p_t c_t - c_{\text{deg}} d_t\Big) \Delta t_t\]
- **Breakeven arbitrage hurdle** (buying 1 MWh from the grid at \(p_{\text{buy}}\) yields \(\eta\) MWh discharged at \(p_{\text{sell}}\)):
  \[\eta \cdot (p_{\text{sell}} - c_{\text{deg}}) > p_{\text{buy}}\]

See [`docs/ADR-001-methodology.md`](docs/ADR-001-methodology.md) for the full design rationale (including the negative-price non-simultaneity MILP safeguard and DST handling) and [`findings.md`](findings.md) for the three main empirical takeaways.

## Results (2019–2026)

All numbers below were generated directly by running:

```bash
make readme-numbers
# equivalent to:
# .venv/bin/lastgang readme-numbers --zones DE-LU,AT --years 2019,2020,2021,2022,2023,2024,2025,2026
```

*(2026 covers YTD through 2026-12-16, 8,400 hours.)*

### DE-LU Annual Day-Ahead Prices

| Year | Hours | Neg. Hours | < 0 EUR/MWh | > 100 EUR/MWh | Min | Mean | Median | Max | Median Daily Spread |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2019 | 8760 | 211 | 2.4% | 0.1% | -90.0 | 37.7 | 38.1 | 121.5 | 26.3 |
| 2020 | 8784 | 298 | 3.4% | 0.3% | -83.9 | 30.5 | 31.0 | 200.0 | 28.0 |
| 2021 | 8760 | 139 | 1.6% | 30.4% | -69.0 | 96.8 | 75.5 | 620.0 | 54.2 |
| 2022 | 8760 | 69 | 0.8% | 84.1% | -19.0 | 235.4 | 208.3 | 871.0 | 170.1 |
| 2023 | 8760 | 301 | 3.4% | 46.9% | -500.0 | 95.2 | 98.0 | 524.3 | 89.1 |
| 2024 | 8784 | 457 | 5.2% | 26.1% | -135.4 | 78.5 | 79.6 | 936.3 | 96.9 |
| 2025 | 8760 | 573 | 6.5% | 39.9% | -250.3 | 89.3 | 92.4 | 583.4 | 112.5 |
| 2026 | 8400 | 462 | 5.5% | 68.4% | -499.0 | 130.9 | 125.3 | 936.9 | 147.2 |

### DE-LU 4-Hour Battery Backtest (1 MW / 4 MWh, 85% RTE, 5 EUR/MWh deg.)

| Year | Threshold Rev (EUR) | LP Optimum Rev (EUR) | Capture Rate | Gap | Thresh Cycles | LP Cycles | Thresh Avg Chg/Dis (EUR/MWh) | LP Avg Chg/Dis (EUR/MWh) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2019 | 16,354 | 21,489 | 76.1% | 23.9% | 244 | 349 | 24.9 / 51.1 | 24.8 / 49.5 |
| 2020 | 18,613 | 24,818 | 75.0% | 25.0% | 267 | 376 | 18.4 / 44.1 | 18.6 / 43.4 |
| 2021 | 52,388 | 72,447 | 72.3% | 27.7% | 275 | 443 | 65.9 / 130.2 | 69.3 / 127.4 |
| 2022 | 133,176 | 186,438 | 71.4% | 28.6% | 277 | 482 | 169.2 / 324.3 | 180.8 / 314.9 |
| 2023 | 70,304 | 94,111 | 74.7% | 25.3% | 280 | 461 | 60.3 / 138.6 | 65.0 / 132.5 |
| 2024 | 86,887 | 111,122 | 78.2% | 21.8% | 281 | 466 | 40.3 / 129.8 | 48.3 / 121.4 |
| 2025 | 102,260 | 127,030 | 80.5% | 19.5% | 282 | 460 | 41.4 / 144.3 | 54.0 / 137.5 |
| 2026 | 127,820 | 158,489 | 80.6% | 19.4% | 272 | 411 | 65.7 / 199.7 | 79.1 / 194.4 |

### Zone Comparison (DE-LU vs AT)

| Year | DE-LU Thresh (EUR) | AT Thresh (EUR) | DE-LU LP Opt (EUR) | AT LP Opt (EUR) | Higher LP Zone |
|---:|---:|---:|---:|---:|:---|
| 2019 | 16,354 | 13,799 | 21,489 | 17,116 | DE-LU (+4,373 EUR) |
| 2020 | 18,613 | 15,292 | 24,818 | 19,149 | DE-LU (+5,669 EUR) |
| 2021 | 52,388 | 47,001 | 72,447 | 58,780 | DE-LU (+13,667 EUR) |
| 2022 | 133,176 | 111,058 | 186,438 | 140,227 | DE-LU (+46,212 EUR) |
| 2023 | 70,304 | 62,717 | 94,111 | 80,532 | DE-LU (+13,579 EUR) |
| 2024 | 86,887 | 75,429 | 111,122 | 96,703 | DE-LU (+14,419 EUR) |
| 2025 | 102,260 | 97,572 | 127,030 | 117,948 | DE-LU (+9,082 EUR) |
| 2026 | 127,820 | 119,212 | 158,489 | 144,003 | DE-LU (+14,486 EUR) |

## CLI Reference

```bash
lastgang fetch --zones DE-LU,AT --years 2019-2026 --include-generation --include-balancing
lastgang analyze --zone DE-LU --years 2019-2026 [--format json]
lastgang backtest --zone DE-LU --capacity-mwh 4 --power-mw 1 --efficiency 0.85 --degradation-eur-mwh 5
lastgang report --zones DE-LU,AT --out-dir out
lastgang readme-numbers --zones DE-LU,AT --years 2019-2026
```

## Data Sources & Notes

- **SMARD (Bundesnetzagentur):** public JSON chart-data endpoints (`https://www.smard.de/app/chart_data/{filter_id}/{region}/...`), hourly and 15-minute resolution. Series `4169/DE` (DE-LU) and `4170/AT` (AT) start on 2018-10-01 following the DE-AT-LU bidding-zone split.
- **regelleistung.net:** public XLSX tender result overviews (`https://www.regelleistung.net/apps/cpp-publisher/api/v1/download/tenders/resultsoverview`). German balancing capacity (FCR/aFRR/mFRR) is jointly procured across the four TSO control areas (50Hertz, Amprion, TenneT, TransnetBW) under the Grid Control Cooperation (NRV). `make fetch` downloads a 12-day monthly FCR sample for provenance and inspection; the backtest itself models pure day-ahead energy arbitrage without FCR stacking.
