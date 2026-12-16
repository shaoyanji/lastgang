"""Offline tests for battery backtest arithmetic, negative prices, and optimality bounds."""

import math
from pathlib import Path

import pytest

from lastgang.backtest import (
    BatteryConfig,
    backtest_by_year,
    run_perfect_foresight_lp,
    run_threshold_arbitrage,
)
from lastgang.sources.cache import load_series_csv

FIXTURES = Path(__file__).parent / "fixtures"


def test_known_24h_exact_lossless_arithmetic() -> None:
    """4h at 20 EUR/MWh, 16h at 50, 4h at 120 -> exact 400.00 EUR lossless optimum."""
    pts = load_series_csv(FIXTURES / "known_24h.csv")
    cfg = BatteryConfig(capacity_mwh=4.0, power_mw=1.0, efficiency=1.0, degradation_eur_per_mwh=0.0)

    opt = run_perfect_foresight_lp(pts, cfg)
    assert opt.revenue_eur == pytest.approx(400.0, abs=1e-6)
    assert opt.simultaneous_intervals == 0

    # With any positive degradation cost (1 EUR/MWh), zero-profit cycling at 50 EUR/MWh is eliminated.
    cfg_deg = BatteryConfig(capacity_mwh=4.0, power_mw=1.0, efficiency=1.0, degradation_eur_per_mwh=1.0)
    opt_deg = run_perfect_foresight_lp(pts, cfg_deg)
    assert opt_deg.revenue_eur == pytest.approx(396.0, abs=1e-6)
    assert opt_deg.charged_mwh == pytest.approx(4.0, abs=1e-6)
    assert opt_deg.discharged_mwh == pytest.approx(4.0, abs=1e-6)
    assert opt_deg.cycles == pytest.approx(1.0, abs=1e-6)
    assert opt_deg.avg_charged_price_eur_mwh == pytest.approx(20.0, abs=1e-6)
    assert opt_deg.avg_discharged_price_eur_mwh == pytest.approx(120.0, abs=1e-6)


def test_known_24h_exact_default_efficiency_and_degradation() -> None:
    """With 85% RTE and 5 EUR/MWh degradation:
      - Charge 4.0 MWh from grid at 20 EUR/MWh -> stored = 4 * sqrt(0.85) MWh
      - Remaining empty capacity = 4 - 4*sqrt(0.85) MWh is topped up from grid at 50 EUR/MWh
        because 0.85 * (120 - 5) = 97.75 > 50 EUR/MWh
      - Full 4.0 MWh stored is discharged at 120 EUR/MWh (delivering 4 * sqrt(0.85) MWh to grid).
    """
    pts = load_series_csv(FIXTURES / "known_24h.csv")
    cfg = BatteryConfig(capacity_mwh=4.0, power_mw=1.0, efficiency=0.85, degradation_eur_per_mwh=5.0)

    eta_c = math.sqrt(0.85)
    topup_grid_mwh = 4.0 / eta_c - 4.0
    expected_rev = 4.0 * (0.85 * (120.0 - 5.0) - 20.0) + topup_grid_mwh * (0.85 * (120.0 - 5.0) - 50.0)

    opt = run_perfect_foresight_lp(pts, cfg)
    assert opt.revenue_eur == pytest.approx(expected_rev, abs=1e-5)
    assert opt.charged_mwh == pytest.approx(4.0 / eta_c, abs=1e-5)
    assert opt.discharged_mwh == pytest.approx(4.0 * eta_c, abs=1e-5)
    assert opt.simultaneous_intervals == 0

    # Threshold strategy must never beat the perfect-foresight optimum.
    thresh = run_threshold_arbitrage(pts, cfg)
    assert thresh.revenue_eur <= opt.revenue_eur + 1e-6
    assert thresh.revenue_eur > 0.0


def test_negative_price_day_no_energy_burning() -> None:
    """4h at -80 EUR/MWh and 4h at 150 EUR/MWh:
      - LP must NOT charge and discharge simultaneously to burn energy at -80 EUR/MWh.
      - Exact physical optimum charges 4.0 MWh at -80, tops up remaining SoC at 40 EUR/MWh,
        and discharges full 4.0 MWh stored at 150 EUR/MWh.
    """
    pts = load_series_csv(FIXTURES / "negative_price_day.csv")
    cfg = BatteryConfig(capacity_mwh=4.0, power_mw=1.0, efficiency=0.85, degradation_eur_per_mwh=5.0)

    eta_c = math.sqrt(0.85)
    topup_grid_mwh = 4.0 / eta_c - 4.0
    expected_rev = 4.0 * (0.85 * (150.0 - 5.0) - (-80.0)) + topup_grid_mwh * (0.85 * (150.0 - 5.0) - 40.0)

    opt = run_perfect_foresight_lp(pts, cfg)
    assert opt.simultaneous_intervals == 0
    assert opt.revenue_eur == pytest.approx(expected_rev, abs=1e-5)
    assert opt.avg_discharged_price_eur_mwh == pytest.approx(150.0, abs=1e-5)

    comps = backtest_by_year(pts, cfg)
    assert len(comps) == 1
    assert 0.0 < comps[0].capture_rate_pct <= 100.0 + 1e-6
    assert comps[0].gap_pct == pytest.approx(100.0 - comps[0].capture_rate_pct, abs=1e-6)
