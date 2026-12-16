# Empirical Findings — German Power Prices & 4-Hour Battery Arbitrage (2019–2026)

All figures below are computed by `lastgang` from cached SMARD (Bundesnetzagentur) hourly day-ahead series (`4169/DE` for DE-LU, `4170/AT` for AT) for a 1 MW / 4 MWh battery at 85% round-trip efficiency and 5 EUR/MWh degradation (`make readme-numbers`).

## 1. Negative-price hours nearly tripled between 2019 and 2025 — and daily spreads stayed structurally high after the gas crisis

Negative day-ahead hours in DE-LU rose from **211 h (2.4%) in 2019** to **457 h (5.2%) in 2024** and **573 h (6.5%) in 2025**, with **462 h (5.5%) in 2026 YTD** (concentrated in spring/summer solar peaks — April 2026 alone saw 123 negative hours).

Crucially for storage economics, wholesale *averages* normalized after the 2022 gas crisis (mean price fell from 235.4 EUR/MWh in 2022 to 78.5 in 2024 and 89.3 in 2025), yet **median daily spreads did not revert to pre-crisis levels**: they climbed from **26.3 EUR/MWh (2019)** to **96.9 EUR/MWh (2024)**, **112.5 EUR/MWh (2025)**, and **147.2 EUR/MWh (2026 YTD)**. Solar-noon cannibalization paired with gas-set evening ramps now sustains 4-hour LP arbitrage revenues above **111k–158k EUR/MW-year** even without 2022-level gas prices.

## 2. A simple daily quantile-threshold rule captures 71%–81% of the perfect-foresight LP — and its capture rate *improved* as the solar duck curve strengthened

The naive `P15`/`P85` daily threshold rule left a **28.6% gap** to the perfect-foresight LP during the volatile, multi-day wind/gas swings of **2022** (133,176 EUR vs. 186,438 EUR; 277 vs. 482 cycles). By **2025–2026**, however, its capture rate rose to **80.5%–80.6%** (102,260 EUR vs. 127,030 EUR in 2025; 127,820 EUR vs. 158,489 EUR in 2026 YTD).

Why? When price volatility is dominated by a repeatable diurnal solar trough and evening peak, a single daily charge/discharge cycle already captures most of the available spread. The remaining ~19%–20% gap comes almost entirely from the LP's extra cycling (~460 vs. ~282 cycles/year) exploiting secondary overnight dips and multi-day weather fronts.

## 3. The exact same 4-hour battery earned more in DE-LU than in Austria (AT) in every single year from 2019 to 2026

Comparing identical 1 MW / 4 MWh assets across the two post-split bidding zones:
- **DE-LU outperformed AT in 8 out of 8 years** on both threshold and LP optimum revenue.
- The LP advantage ranged from **+4,373 EUR/MW-yr (+25.5%) in 2019** and **+46,212 EUR/MW-yr (+33.0%) in 2022** to **+14,419 EUR/MW-yr (+14.9%) in 2024**, **+9,082 EUR/MW-yr (+7.7%) in 2025**, and **+14,486 EUR/MW-yr (+10.1%) in 2026 YTD**.
- Austria's large Alpine pumped-hydro fleet dampens intraday price extremes relative to Germany's higher wind/solar share and tighter domestic storage capacity, leaving systematically wider arbitrage spreads in DE-LU.
