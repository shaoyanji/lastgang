"""Per-year and monthly power-price analysis."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from statistics import mean

from lastgang.models import TimeSeriesPoint


@dataclass(frozen=True, slots=True)
class SpreadDistribution:
    days: int
    min_eur_mwh: float
    p10_eur_mwh: float
    p25_eur_mwh: float
    median_eur_mwh: float
    mean_eur_mwh: float
    p75_eur_mwh: float
    p90_eur_mwh: float
    max_eur_mwh: float


@dataclass(frozen=True, slots=True)
class MonthlySummary:
    year: int
    month: int
    hours: float
    mean_eur_mwh: float
    min_eur_mwh: float
    max_eur_mwh: float
    negative_intervals: int
    negative_hours: float
    hours_above_100: float


@dataclass(frozen=True, slots=True)
class AnnualPriceAnalysis:
    year: int
    intervals: int
    total_hours: float
    negative_intervals: int
    negative_hours: float
    share_below_0_pct: float
    hours_above_100: float
    share_above_100_pct: float
    min_eur_mwh: float
    max_eur_mwh: float
    mean_eur_mwh: float
    median_eur_mwh: float
    daily_spread: SpreadDistribution
    monthly: list[MonthlySummary]

    def to_dict(self) -> dict:
        return asdict(self)


def percentile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolated percentile for q in [0, 1] on a non-empty sorted list."""
    if not sorted_values:
        raise ValueError("Cannot compute percentile of empty sequence")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac


def compute_daily_spreads(points: list[TimeSeriesPoint]) -> dict[date, float]:
    """Compute max - min price per Europe/Berlin local calendar day (handles 23h/25h DST days)."""
    by_day: dict[date, list[float]] = defaultdict(list)
    for pt in points:
        by_day[pt.timestamp_berlin.date()].append(pt.value)
    return {day: max(vals) - min(vals) for day, vals in sorted(by_day.items())}


def summarize_spread_distribution(spreads: list[float]) -> SpreadDistribution:
    ordered = sorted(spreads)
    return SpreadDistribution(
        days=len(ordered),
        min_eur_mwh=ordered[0],
        p10_eur_mwh=percentile(ordered, 0.10),
        p25_eur_mwh=percentile(ordered, 0.25),
        median_eur_mwh=percentile(ordered, 0.50),
        mean_eur_mwh=mean(ordered),
        p75_eur_mwh=percentile(ordered, 0.75),
        p90_eur_mwh=percentile(ordered, 0.90),
        max_eur_mwh=ordered[-1],
    )


def analyze_year(year: int, points: list[TimeSeriesPoint]) -> AnnualPriceAnalysis:
    if not points:
        raise ValueError(f"No points provided for year {year}")

    values = [pt.value for pt in points]
    sorted_vals = sorted(values)
    total_hours = sum(pt.duration_hours for pt in points)

    neg_points = [pt for pt in points if pt.value < 0.0]
    neg_intervals = len(neg_points)
    neg_hours = sum(pt.duration_hours for pt in neg_points)

    above_100_hours = sum(pt.duration_hours for pt in points if pt.value > 100.0)

    by_month: dict[int, list[TimeSeriesPoint]] = defaultdict(list)
    for pt in points:
        by_month[pt.timestamp_berlin.month].append(pt)

    monthly: list[MonthlySummary] = []
    for month in sorted(by_month):
        m_pts = by_month[month]
        m_vals = [p.value for p in m_pts]
        m_neg = [p for p in m_pts if p.value < 0.0]
        monthly.append(
            MonthlySummary(
                year=year,
                month=month,
                hours=sum(p.duration_hours for p in m_pts),
                mean_eur_mwh=mean(m_vals),
                min_eur_mwh=min(m_vals),
                max_eur_mwh=max(m_vals),
                negative_intervals=len(m_neg),
                negative_hours=sum(p.duration_hours for p in m_neg),
                hours_above_100=sum(p.duration_hours for p in m_pts if p.value > 100.0),
            )
        )

    daily_spreads = list(compute_daily_spreads(points).values())

    return AnnualPriceAnalysis(
        year=year,
        intervals=len(points),
        total_hours=total_hours,
        negative_intervals=neg_intervals,
        negative_hours=neg_hours,
        share_below_0_pct=(neg_hours / total_hours * 100.0) if total_hours else 0.0,
        hours_above_100=above_100_hours,
        share_above_100_pct=(above_100_hours / total_hours * 100.0) if total_hours else 0.0,
        min_eur_mwh=sorted_vals[0],
        max_eur_mwh=sorted_vals[-1],
        mean_eur_mwh=mean(values),
        median_eur_mwh=percentile(sorted_vals, 0.50),
        daily_spread=summarize_spread_distribution(daily_spreads),
        monthly=monthly,
    )


def analyze_by_year(
    points: list[TimeSeriesPoint],
    years: list[int] | None = None,
) -> list[AnnualPriceAnalysis]:
    """Group points by Europe/Berlin calendar year and compute annual analyses."""
    by_year: dict[int, list[TimeSeriesPoint]] = defaultdict(list)
    year_filter = set(years) if years else None
    for pt in points:
        y = pt.timestamp_berlin.year
        if year_filter is not None and y not in year_filter:
            continue
        by_year[y].append(pt)

    return [analyze_year(y, by_year[y]) for y in sorted(by_year)]
