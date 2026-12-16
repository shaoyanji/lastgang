"""Battery arbitrage backtest: explainable threshold strategy vs exact LP/MILP optimum.

Explicit physical and economic model:
  - Battery capacity: E_max (MWh), default 4.0 MWh (4-hour duration at 1 MW).
  - Power rating: P_max (MW), default 1.0 MW (symmetric charge/discharge).
  - Round-trip efficiency: eta in (0, 1], default 0.85, split symmetrically:
        eta_c = eta_d = sqrt(eta)
    State-of-charge transition over interval t of duration dt_t (hours):
        s_t = s_{t-1} + eta_c * c_t * dt_t - (d_t / eta_d) * dt_t
    where c_t in [0, P_max] is grid charge power (MW) and d_t in [0, P_max] is
    grid discharge power (MW).
  - Degradation cost: c_deg (EUR/MWh discharged to grid), default 5.0 EUR/MWh.
    Net cashflow over interval t at day-ahead price p_t (EUR/MWh):
        cashflow_t = (p_t * d_t - p_t * c_t - c_deg * d_t) * dt_t
  - Breakeven spread condition for buying 1 MWh from the grid and discharging
    eta MWh later:
        eta * (p_sell - c_deg) > p_buy
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from scipy.sparse import csc_matrix

from lastgang.analyze import percentile
from lastgang.models import TimeSeriesPoint


@dataclass(frozen=True, slots=True)
class BatteryConfig:
    capacity_mwh: float = 4.0
    power_mw: float = 1.0
    efficiency: float = 0.85
    degradation_eur_per_mwh: float = 5.0
    initial_soc_mwh: float = 0.0
    charge_quantile: float = 0.15
    discharge_quantile: float = 0.85

    def __post_init__(self) -> None:
        if self.capacity_mwh <= 0:
            raise ValueError("capacity_mwh must be positive")
        if self.power_mw <= 0:
            raise ValueError("power_mw must be positive")
        if not (0 < self.efficiency <= 1.0):
            raise ValueError("efficiency must be in (0, 1]")
        if self.degradation_eur_per_mwh < 0:
            raise ValueError("degradation_eur_per_mwh must be >= 0")
        if not (0 <= self.initial_soc_mwh <= self.capacity_mwh):
            raise ValueError("initial_soc_mwh must be in [0, capacity_mwh]")

    @property
    def eta_c(self) -> float:
        return math.sqrt(self.efficiency)

    @property
    def eta_d(self) -> float:
        return math.sqrt(self.efficiency)


@dataclass(frozen=True, slots=True)
class StrategyResult:
    strategy: str
    revenue_eur: float
    revenue_per_kw_year_eur: float
    charged_mwh: float
    discharged_mwh: float
    cycles: float
    avg_charged_price_eur_mwh: float | None
    avg_discharged_price_eur_mwh: float | None
    end_soc_mwh: float
    simultaneous_intervals: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AnnualBacktestComparison:
    year: int
    total_hours: float
    threshold: StrategyResult
    optimal: StrategyResult
    capture_rate_pct: float
    gap_pct: float

    def to_dict(self) -> dict:
        return asdict(self)


def _summarize_dispatch(
    strategy: str,
    points: list[TimeSeriesPoint],
    charge_mw: list[float],
    discharge_mw: list[float],
    end_soc_mwh: float,
    cfg: BatteryConfig,
) -> StrategyResult:
    revenue = 0.0
    charged_mwh = 0.0
    discharged_mwh = 0.0
    charge_cost_eur = 0.0
    discharge_rev_eur = 0.0
    simultaneous = 0

    for pt, c_mw, d_mw in zip(points, charge_mw, discharge_mw):
        dt = pt.duration_hours
        c_e = c_mw * dt
        d_e = d_mw * dt
        if c_mw > 1e-6 and d_mw > 1e-6:
            simultaneous += 1
        charged_mwh += c_e
        discharged_mwh += d_e
        charge_cost_eur += pt.value * c_e
        discharge_rev_eur += pt.value * d_e
        revenue += (pt.value * d_e) - (pt.value * c_e) - (cfg.degradation_eur_per_mwh * d_e)

    avg_c = (charge_cost_eur / charged_mwh) if charged_mwh > 1e-9 else None
    avg_d = (discharge_rev_eur / discharged_mwh) if discharged_mwh > 1e-9 else None
    cycles = discharged_mwh / cfg.capacity_mwh
    power_kw = cfg.power_mw * 1000.0
    rev_per_kw = revenue / power_kw if power_kw > 0 else 0.0

    return StrategyResult(
        strategy=strategy,
        revenue_eur=revenue,
        revenue_per_kw_year_eur=rev_per_kw,
        charged_mwh=charged_mwh,
        discharged_mwh=discharged_mwh,
        cycles=cycles,
        avg_charged_price_eur_mwh=avg_c,
        avg_discharged_price_eur_mwh=avg_d,
        end_soc_mwh=end_soc_mwh,
        simultaneous_intervals=simultaneous,
    )


def run_threshold_arbitrage(
    points: list[TimeSeriesPoint],
    cfg: BatteryConfig,
) -> StrategyResult:
    """Simple daily quantile-threshold arbitrage on published day-ahead curves.

    For each Europe/Berlin calendar day (23, 24, or 25 hours on hourly data):
      - Compute p_low = quantile(day_prices, cfg.charge_quantile)
      - Compute p_high = quantile(day_prices, cfg.discharge_quantile)
      - Day is arbitrage-profitable if eta * (p_high - c_deg) > p_low.
      - Charge when p_t <= p_low (if day is profitable) OR when p_t < -eta * c_deg
        (paid to charge even at 0 EUR/MWh discharge).
      - Discharge when p_t >= p_high (if day is profitable).
    """
    if not points:
        raise ValueError("Cannot run backtest on empty price series")

    day_prices: dict = defaultdict(list)
    for pt in points:
        day_prices[pt.timestamp_berlin.date()].append(pt.value)

    day_thresholds: dict = {}
    for d, vals in day_prices.items():
        ordered = sorted(vals)
        p_low = percentile(ordered, cfg.charge_quantile)
        p_high = percentile(ordered, cfg.discharge_quantile)
        profitable = cfg.efficiency * (p_high - cfg.degradation_eur_per_mwh) > p_low
        day_thresholds[d] = (p_low, p_high, profitable)

    soc = cfg.initial_soc_mwh
    eta_c = cfg.eta_c
    eta_d = cfg.eta_d
    neg_charge_hurdle = -cfg.efficiency * cfg.degradation_eur_per_mwh

    charge_mw: list[float] = []
    discharge_mw: list[float] = []

    for pt in points:
        dt = pt.duration_hours
        p_low, p_high, profitable = day_thresholds[pt.timestamp_berlin.date()]
        c_mw = 0.0
        d_mw = 0.0

        should_charge = (profitable and pt.value <= p_low) or (pt.value < neg_charge_hurdle)
        should_discharge = profitable and pt.value >= p_high and not (pt.value < neg_charge_hurdle)

        if should_charge and soc < cfg.capacity_mwh - 1e-12:
            max_grid_energy = (cfg.capacity_mwh - soc) / eta_c
            c_energy = min(cfg.power_mw * dt, max_grid_energy)
            c_mw = c_energy / dt
            soc = min(cfg.capacity_mwh, soc + eta_c * c_energy)
        elif should_discharge and soc > 1e-12:
            max_grid_energy = soc * eta_d
            d_energy = min(cfg.power_mw * dt, max_grid_energy)
            d_mw = d_energy / dt
            soc = max(0.0, soc - d_energy / eta_d)

        charge_mw.append(c_mw)
        discharge_mw.append(d_mw)

    return _summarize_dispatch("threshold", points, charge_mw, discharge_mw, soc, cfg)


def run_perfect_foresight_lp(
    points: list[TimeSeriesPoint],
    cfg: BatteryConfig,
) -> StrategyResult:
    """Exact perfect-foresight battery optimum via HiGHS LP (with MILP safeguard).

    Solves the continuous LP first. In rare extreme negative-price intervals where
    p_t < -eta * c_deg / (1 - eta), a pure LP without mutual-exclusion binaries
    could charge and discharge simultaneously to burn energy through efficiency
    losses. If any interval exhibits simultaneous charge + discharge, the solver
    adds binary mode variables exclusively on those extreme-negative intervals and
    re-solves with HiGHS MILP for a guaranteed physically valid global optimum.
    """
    n = len(points)
    if n == 0:
        raise ValueError("Cannot run backtest on empty price series")

    eta_c = cfg.eta_c
    eta_d = cfg.eta_d
    prices = np.array([pt.value for pt in points], dtype=np.float64)
    dts = np.array([pt.duration_hours for pt in points], dtype=np.float64)

    # Variables: [c_0..c_{n-1}, d_0..d_{n-1}, s_0..s_{n-1}]
    c_obj = np.zeros(3 * n, dtype=np.float64)
    c_obj[0:n] = prices * dts
    c_obj[n : 2 * n] = (cfg.degradation_eur_per_mwh - prices) * dts

    # Sparse equality matrix: s_t - s_{t-1} - eta_c*dt_t*c_t + (dt_t/eta_d)*d_t = 0
    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    for t in range(n):
        rows.extend([t, t, t])
        cols.extend([t, n + t, 2 * n + t])
        vals.extend([-eta_c * dts[t], dts[t] / eta_d, 1.0])
        if t > 0:
            rows.append(t)
            cols.append(2 * n + t - 1)
            vals.append(-1.0)

    a_eq = csc_matrix((vals, (rows, cols)), shape=(n, 3 * n))
    b_eq = np.zeros(n, dtype=np.float64)
    b_eq[0] = cfg.initial_soc_mwh

    lb = np.zeros(3 * n, dtype=np.float64)
    ub = np.empty(3 * n, dtype=np.float64)
    ub[0:n] = cfg.power_mw
    ub[n : 2 * n] = cfg.power_mw
    ub[2 * n : 3 * n] = cfg.capacity_mwh

    res = linprog(c=c_obj, A_eq=a_eq, b_eq=b_eq, bounds=list(zip(lb, ub)), method="highs")
    if not res.success:
        raise RuntimeError(f"HiGHS LP failed: {res.message}")

    x = res.x
    charge_arr = x[0:n]
    discharge_arr = x[n : 2 * n]

    # Check for non-physical simultaneous charge+discharge during deep negative prices.
    if cfg.efficiency < 1.0:
        burn_threshold = -(cfg.efficiency * cfg.degradation_eur_per_mwh) / (1.0 - cfg.efficiency)
        has_simul = bool(np.any((charge_arr > 1e-6) & (discharge_arr > 1e-6)))
        if has_simul:
            cand = np.where(prices < burn_threshold + 1e-6)[0]
            x = _solve_non_simultaneous_milp(n, c_obj, rows, cols, vals, b_eq, lb, ub, cfg.power_mw, cand)
            charge_arr = x[0:n]
            discharge_arr = x[n : 2 * n]

    end_soc = float(x[3 * n - 1])
    return _summarize_dispatch(
        "perfect_foresight_lp",
        points,
        charge_arr.tolist(),
        discharge_arr.tolist(),
        end_soc,
        cfg,
    )


def _solve_non_simultaneous_milp(
    n: int,
    base_obj: np.ndarray,
    eq_rows: list[int],
    eq_cols: list[int],
    eq_vals: list[float],
    b_eq: np.ndarray,
    base_lb: np.ndarray,
    base_ub: np.ndarray,
    power_mw: float,
    candidate_indices: np.ndarray,
) -> np.ndarray:
    m = len(candidate_indices)
    total_vars = 3 * n + m

    c_obj = np.zeros(total_vars, dtype=np.float64)
    c_obj[: 3 * n] = base_obj

    lb = np.zeros(total_vars, dtype=np.float64)
    lb[: 3 * n] = base_lb
    ub = np.ones(total_vars, dtype=np.float64)
    ub[: 3 * n] = base_ub

    integrality = np.zeros(total_vars, dtype=np.int8)
    integrality[3 * n :] = 1

    # Equality rows: 0..n-1
    # Inequality rows: for each candidate k at interval t:
    #   c_t - P_max * z_k <= 0
    #   d_t + P_max * z_k <= P_max
    r = list(eq_rows)
    c = list(eq_cols)
    v = list(eq_vals)
    con_lb = np.concatenate([b_eq, np.full(2 * m, -np.inf)])
    con_ub = np.concatenate([b_eq, np.zeros(m), np.full(m, power_mw)])

    for k, t_idx in enumerate(candidate_indices):
        t = int(t_idx)
        z_col = 3 * n + k
        row_c = n + k
        r.extend([row_c, row_c])
        c.extend([t, z_col])
        v.extend([1.0, -power_mw])

        row_d = n + m + k
        r.extend([row_d, row_d])
        c.extend([n + t, z_col])
        v.extend([1.0, power_mw])

    mat = csc_matrix((v, (r, c)), shape=(n + 2 * m, total_vars))
    res = milp(
        c=c_obj,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(mat, con_lb, con_ub),
    )
    if not res.success:
        raise RuntimeError(f"HiGHS MILP failed: {res.message}")
    return res.x[: 3 * n]


def backtest_by_year(
    points: list[TimeSeriesPoint],
    cfg: BatteryConfig,
    years: list[int] | None = None,
) -> list[AnnualBacktestComparison]:
    """Run threshold arbitrage and perfect-foresight LP per Europe/Berlin calendar year."""
    by_year: dict[int, list[TimeSeriesPoint]] = defaultdict(list)
    year_filter = set(years) if years else None
    for pt in points:
        y = pt.timestamp_berlin.year
        if year_filter is not None and y not in year_filter:
            continue
        by_year[y].append(pt)

    results: list[AnnualBacktestComparison] = []
    for year in sorted(by_year):
        y_pts = by_year[year]
        thresh = run_threshold_arbitrage(y_pts, cfg)
        opt = run_perfect_foresight_lp(y_pts, cfg)
        if opt.revenue_eur > 1e-9:
            capture = (thresh.revenue_eur / opt.revenue_eur) * 100.0
            gap = 100.0 - capture
        else:
            capture = 100.0 if abs(thresh.revenue_eur) <= 1e-9 else 0.0
            gap = 100.0 - capture
        results.append(
            AnnualBacktestComparison(
                year=year,
                total_hours=sum(p.duration_hours for p in y_pts),
                threshold=thresh,
                optimal=opt,
                capture_rate_pct=capture,
                gap_pct=gap,
            )
        )
    return results
