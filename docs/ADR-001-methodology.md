# ADR-001: Market Scope, Battery Model, and Perfect-Foresight Bound

## Status
Accepted (2026-12-16)

## Context
A battery arbitrage backtest is only credible if its price basis, physical constraints, degradation assumptions, and benchmark upper bound are explicit and auditable. Many informal backtests silently leak future prices, ignore round-trip losses or cycling wear, mishandle daylight-saving transitions, or allow linear programs to "burn" energy during negative-price hours.

## Decisions

### 1. Day-Ahead Wholesale Prices as the Baseline (SMARD)
We use hourly (with optional 15-minute) day-ahead auction prices from SMARD (Bundesnetzagentur, series `4169/DE` for DE-LU and `4170/AT` for AT).
- **Why day-ahead:** EPEX SPOT day-ahead prices are the liquid, transparent reference curve for German power. Every delivery day's 24 (or 23/25) hourly prices clear simultaneously at 12:00 CET on day \(D-1\), which makes a daily threshold strategy strictly causal once the auction clears — no intraday forecasting assumptions are smuggled in.
- **What is excluded:** Continuous intraday arbitrage (ID1/ID3) and ancillary-service stacking (FCR/aFRR on `regelleistung.net`). Real German utility-scale BESS assets stack FCR/aFRR and intraday trading on top of day-ahead, so day-ahead-only numbers represent a clean, reproducible **energy-arbitrage baseline**, not total multi-market revenue.

### 2. Perfect-Foresight LP/MILP as the Theoretical Upper Bound
Every annual backtest pairs the explainable daily quantile-threshold strategy (`P15` charge / `P85` discharge) with an exact **perfect-foresight optimum** solved over the full calendar year using HiGHS (`scipy.optimize.linprog`).
- **Why this bound matters:** A standalone strategy revenue number is hard to judge in isolation. Reporting the **capture rate** (`threshold / LP optimum`) and **gap** (`100% - capture rate`) immediately quantifies how much value is left on the table by a simple single-cycle daily heuristic versus optimal multi-day / two-cycle-per-day scheduling.
- **Negative-price non-simultaneity safeguard:** In a pure LP with separate charge \(c_t\) and discharge \(d_t\) variables and round-trip efficiency \(\eta < 1\), extreme negative prices satisfying
  \[p_t < -\frac{\eta \cdot c_{\text{deg}}}{1 - \eta} \quad (\approx -28.33\text{ EUR/MWh at }\eta=0.85,\, c_{\text{deg}}=5)\]
  incentivize the LP to charge and discharge simultaneously in the same interval to dissipate energy as thermal losses while collecting negative-price payments. `lastgang` detects any simultaneous-dispatch interval and re-solves with binary mode variables (`scipy.optimize.milp`) restricted exclusively to those extreme negative-price intervals. This preserves sub-second solve times while guaranteeing a physically valid, non-simultaneous global optimum.

### 3. Explicit Efficiency and Degradation Formulas
- Capacity \(E_{\max} = 4.0\text{ MWh}\), symmetric power rating \(P_{\max} = 1.0\text{ MW}\), round-trip efficiency \(\eta = 0.85\) split symmetrically as \(\eta_c = \eta_d = \sqrt{\eta}\).
- State-of-charge transition:
  \[s_t = s_{t-1} + \eta_c c_t \Delta t_t - \frac{d_t}{\eta_d} \Delta t_t, \quad s_t \in [0, E_{\max}].\]
- Degradation cost \(c_{\text{deg}} = 5.0\text{ EUR/MWh}\) applied per MWh discharged to the grid (`1 full cycle = E_max MWh discharged`).
- Net interval cashflow:
  \[\text{cashflow}_t = (p_t d_t - p_t c_t - c_{\text{deg}} d_t)\Delta t_t.\]
- Breakeven spread hurdle for buying 1 MWh from the grid and discharging \(\eta\) MWh later:
  \[\eta (p_{\text{sell}} - c_{\text{deg}}) > p_{\text{buy}}.\]

### 4. Lossless UTC + `Europe/Berlin` DST Handling
SMARD publishes epoch-millisecond UTC timestamps. `lastgang` stores both `timestamp_utc` and `timestamp_berlin` (ISO-8601 with explicit `+01:00` / `+02:00` offset) in every cached CSV.
- Calendar years, months, and daily spreads group by `Europe/Berlin` local date, matching German energy-market settlement conventions.
- Spring-forward days have **23 hours** (`02:00` absent); fall-back days have **25 hours** (distinct `02:00+02:00` and `02:00+01:00` rows). Both are explicitly tested in `tests/test_dst_and_analyze.py`.

### 5. Balancing-Market Data (`regelleistung.net`)
`sources/regelleistung.py` downloads public FCR capacity tender result overviews (XLSX) without an API key and parses them using Python's stdlib (`zipfile` + `xml.etree.ElementTree`). Because Germany's four TSOs (50Hertz, Amprion, TenneT, TransnetBW) jointly procure balancing capacity under the Grid Control Cooperation (NRV), published settlement prices are Germany-wide rather than per-TSO.

## Consequences
- Zero external plotting or spreadsheet dependencies (`scipy` is the sole runtime dependency).
- All README tables are regenerated from cached SMARD data via `make readme-numbers`, preventing stale hand-typed figures.
- Offline unit tests run in < 1 second against deterministic fixtures without network access.
