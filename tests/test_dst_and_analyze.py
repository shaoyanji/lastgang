"""Offline tests for price analysis and Europe/Berlin DST 23h/25h transitions."""

from pathlib import Path

import pytest

from lastgang.analyze import analyze_by_year, compute_daily_spreads
from lastgang.backtest import BatteryConfig, backtest_by_year
from lastgang.sources.cache import load_series_csv

FIXTURES = Path(__file__).parent / "fixtures"


def test_negative_price_day_analysis() -> None:
    pts = load_series_csv(FIXTURES / "negative_price_day.csv")
    analyses = analyze_by_year(pts)
    assert len(analyses) == 1
    a = analyses[0]

    assert a.year == 2024
    assert a.total_hours == pytest.approx(24.0)
    assert a.negative_intervals == 4
    assert a.negative_hours == pytest.approx(4.0)
    assert a.share_below_0_pct == pytest.approx(4.0 / 24.0 * 100.0)
    assert a.hours_above_100 == pytest.approx(4.0)
    assert a.min_eur_mwh == pytest.approx(-80.0)
    assert a.max_eur_mwh == pytest.approx(150.0)
    assert a.daily_spread.days == 1
    assert a.daily_spread.median_eur_mwh == pytest.approx(230.0)


def test_dst_spring_forward_23_hour_day() -> None:
    """2024-03-31 in Europe/Berlin jumps 02:00 CET -> 03:00 CEST (23 hours total)."""
    pts = load_series_csv(FIXTURES / "dst_spring_23h.csv")
    assert len(pts) == 23
    local_dates = {p.timestamp_berlin.date() for p in pts}
    assert len(local_dates) == 1

    # Verify UTC offsets transition from +01:00 to +02:00 without skipping UTC hours.
    offsets = {p.timestamp_berlin.utcoffset().total_seconds() for p in pts}
    assert offsets == {3600.0, 7200.0}
    local_hours = [p.timestamp_berlin.hour for p in pts]
    assert 2 not in local_hours  # 02:00 does not exist on spring-forward day

    analyses = analyze_by_year(pts)
    assert analyses[0].total_hours == pytest.approx(23.0)
    assert analyses[0].daily_spread.days == 1
    assert analyses[0].daily_spread.median_eur_mwh == pytest.approx(80.0)

    cfg = BatteryConfig()
    comps = backtest_by_year(pts, cfg)
    assert comps[0].total_hours == pytest.approx(23.0)
    assert comps[0].threshold.revenue_eur <= comps[0].optimal.revenue_eur + 1e-6


def test_dst_fall_back_25_hour_day() -> None:
    """2024-10-27 in Europe/Berlin repeats 02:00 (+02:00 and +01:00) -> 25 hours total."""
    pts = load_series_csv(FIXTURES / "dst_fall_25h.csv")
    assert len(pts) == 25
    local_dates = {p.timestamp_berlin.date() for p in pts}
    assert len(local_dates) == 1

    # Both 02:00 CEST (+02:00) and 02:00 CET (+01:00) must be preserved distinctly.
    two_am = [p for p in pts if p.timestamp_berlin.hour == 2]
    assert len(two_am) == 2
    assert two_am[0].timestamp_berlin.utcoffset().total_seconds() == 7200.0
    assert two_am[1].timestamp_berlin.utcoffset().total_seconds() == 3600.0
    assert len({p.timestamp_utc for p in pts}) == 25

    spreads = compute_daily_spreads(pts)
    assert len(spreads) == 1
    assert next(iter(spreads.values())) == pytest.approx(105.0)

    analyses = analyze_by_year(pts)
    assert analyses[0].total_hours == pytest.approx(25.0)

    cfg = BatteryConfig()
    comps = backtest_by_year(pts, cfg)
    assert comps[0].total_hours == pytest.approx(25.0)
    assert comps[0].threshold.revenue_eur <= comps[0].optimal.revenue_eur + 1e-6
