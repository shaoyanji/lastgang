"""Markdown report generation and reproducible README number formatting."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from lastgang.analyze import AnnualPriceAnalysis, analyze_by_year
from lastgang.backtest import AnnualBacktestComparison, BatteryConfig, backtest_by_year
from lastgang.charts import render_monthly_negative_hours_svg, render_price_duration_curve_svg
from lastgang.models import ProvenanceRecord, TimeSeriesPoint
from lastgang.sources.cache import list_provenance, load_series
from lastgang.sources.smard import PRICE_ZONES


def _fmt_price(val: float | None) -> str:
    return "n/a" if val is None else f"{val:.1f}"


def format_annual_price_table(analyses: list[AnnualPriceAnalysis]) -> str:
    lines = [
        "| Year | Hours | Neg. Hours | < 0 EUR/MWh | > 100 EUR/MWh | Min | Mean | Median | Max | Median Daily Spread |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for a in analyses:
        lines.append(
            f"| {a.year} | {a.total_hours:.0f} | {a.negative_hours:.0f} | "
            f"{a.share_below_0_pct:.1f}% | {a.share_above_100_pct:.1f}% | "
            f"{a.min_eur_mwh:.1f} | {a.mean_eur_mwh:.1f} | {a.median_eur_mwh:.1f} | "
            f"{a.max_eur_mwh:.1f} | {a.daily_spread.median_eur_mwh:.1f} |"
        )
    return "\n".join(lines)


def format_spread_distribution_table(analyses: list[AnnualPriceAnalysis]) -> str:
    lines = [
        "| Year | Days | Min | P10 | P25 | Median | Mean | P75 | P90 | Max |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for a in analyses:
        s = a.daily_spread
        lines.append(
            f"| {a.year} | {s.days} | {s.min_eur_mwh:.1f} | {s.p10_eur_mwh:.1f} | "
            f"{s.p25_eur_mwh:.1f} | {s.median_eur_mwh:.1f} | {s.mean_eur_mwh:.1f} | "
            f"{s.p75_eur_mwh:.1f} | {s.p90_eur_mwh:.1f} | {s.max_eur_mwh:.1f} |"
        )
    return "\n".join(lines)


def format_backtest_table(comparisons: list[AnnualBacktestComparison]) -> str:
    lines = [
        "| Year | Threshold Rev (EUR) | LP Optimum Rev (EUR) | Capture Rate | Gap | "
        "Thresh Cycles | LP Cycles | Thresh Avg Chg/Dis (EUR/MWh) | LP Avg Chg/Dis (EUR/MWh) |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in comparisons:
        t, o = c.threshold, c.optimal
        lines.append(
            f"| {c.year} | {t.revenue_eur:,.0f} | {o.revenue_eur:,.0f} | "
            f"{c.capture_rate_pct:.1f}% | {c.gap_pct:.1f}% | "
            f"{t.cycles:.0f} | {o.cycles:.0f} | "
            f"{_fmt_price(t.avg_charged_price_eur_mwh)} / {_fmt_price(t.avg_discharged_price_eur_mwh)} | "
            f"{_fmt_price(o.avg_charged_price_eur_mwh)} / {_fmt_price(o.avg_discharged_price_eur_mwh)} |"
        )
    return "\n".join(lines)


def format_zone_comparison_table(
    zone_results: dict[str, list[AnnualBacktestComparison]],
) -> str:
    zones = list(zone_results.keys())
    if len(zones) < 2:
        return ""
    z1, z2 = zones[0], zones[1]
    by_year_1 = {c.year: c for c in zone_results[z1]}
    by_year_2 = {c.year: c for c in zone_results[z2]}
    common_years = sorted(set(by_year_1) & set(by_year_2))

    lines = [
        f"| Year | {z1} Thresh (EUR) | {z2} Thresh (EUR) | {z1} LP Opt (EUR) | {z2} LP Opt (EUR) | Higher LP Zone |",
        "|---:|---:|---:|---:|---:|:---|",
    ]
    for y in common_years:
        c1, c2 = by_year_1[y], by_year_2[y]
        winner = z1 if c1.optimal.revenue_eur >= c2.optimal.revenue_eur else z2
        diff = abs(c1.optimal.revenue_eur - c2.optimal.revenue_eur)
        lines.append(
            f"| {y} | {c1.threshold.revenue_eur:,.0f} | {c2.threshold.revenue_eur:,.0f} | "
            f"{c1.optimal.revenue_eur:,.0f} | {c2.optimal.revenue_eur:,.0f} | {winner} (+{diff:,.0f} EUR) |"
        )
    return "\n".join(lines)


def format_provenance_table(records: list[ProvenanceRecord]) -> str:
    lines = [
        "| Series | Source | Unit | Rows | Range (UTC) | Fetched At (UTC) | URL |",
        "|:---|:---|:---|---:|:---|:---|:---|",
    ]
    for r in records:
        rng = f"{r.start_utc[:10]}..{r.end_utc[:10]}" if r.start_utc and r.end_utc else "n/a"
        lines.append(
            f"| `{r.series}` | {r.source} | {r.unit} | {r.row_count:,} | "
            f"{rng} | {r.fetched_at_utc[:19]}Z | {r.url} |"
        )
    return "\n".join(lines)


def format_monthly_table(analysis: AnnualPriceAnalysis) -> str:
    lines = [
        "| Month | Hours | Mean | Min | Max | Neg. Hours | > 100 EUR/MWh |",
        "|:---|---:|---:|---:|---:|---:|---:|",
    ]
    for m in analysis.monthly:
        lines.append(
            f"| {m.year}-{m.month:02d} | {m.hours:.0f} | {m.mean_eur_mwh:.1f} | "
            f"{m.min_eur_mwh:.1f} | {m.max_eur_mwh:.1f} | {m.negative_hours:.0f} | {m.hours_above_100:.0f} |"
        )
    return "\n".join(lines)


def generate_report(
    data_dir: Path,
    out_dir: Path,
    zones: list[str],
    years: list[int] | None,
    cfg: BatteryConfig,
    resolution: str = "hour",
) -> Path:
    """Write out/report.md and SVG charts from cached data."""
    out_dir.mkdir(parents=True, exist_ok=True)
    primary_zone = zones[0]

    zone_points: dict[str, list[TimeSeriesPoint]] = {}
    zone_analyses: dict[str, list[AnnualPriceAnalysis]] = {}
    zone_backtests: dict[str, list[AnnualBacktestComparison]] = {}

    for z in zones:
        if z not in PRICE_ZONES:
            raise ValueError(f"Unknown price zone '{z}'. Available: {sorted(PRICE_ZONES)}")
        series_name = f"{PRICE_ZONES[z].key}_{resolution}"
        pts, _ = load_series(data_dir, series_name)
        zone_points[z] = pts
        zone_analyses[z] = analyze_by_year(pts, years=years)
        zone_backtests[z] = backtest_by_year(pts, cfg=cfg, years=years)

    primary_analyses = zone_analyses[primary_zone]
    primary_backtests = zone_backtests[primary_zone]

    # Build Price Duration Curve SVG (recent 5 years of primary zone)
    by_year_vals: dict[int, list[float]] = defaultdict(list)
    year_set = {a.year for a in primary_analyses}
    for pt in zone_points[primary_zone]:
        if pt.timestamp_berlin.year in year_set:
            by_year_vals[pt.timestamp_berlin.year].append(pt.value)
    pdc_years = sorted(by_year_vals)[-5:]
    pdc_series = {f"{primary_zone} {y}": by_year_vals[y] for y in pdc_years}

    pdc_svg_path = out_dir / "price_duration_curve.svg"
    pdc_svg_path.write_text(
        render_price_duration_curve_svg(pdc_series, title=f"Day-Ahead Price Duration Curve ({primary_zone})"),
        encoding="utf-8",
    )

    neg_svg_path = out_dir / "monthly_negative_hours.svg"
    neg_svg_path.write_text(
        render_monthly_negative_hours_svg(
            primary_analyses,
            title=f"Monthly Negative-Price Hours ({primary_zone})",
        ),
        encoding="utf-8",
    )

    provenance_records = list_provenance(data_dir)
    full_years = [a for a in primary_analyses if a.total_hours >= 8760]
    latest_full = full_years[-1] if full_years else primary_analyses[-1]

    md_parts: list[str] = [
        f"# `lastgang` Report — {primary_zone} Power Prices & 4-Hour Battery Backtest",
        "",
        f"Generated at `{datetime.now(tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}`.",
        "",
        "## Battery Parameters",
        "",
        f"- Capacity: **{cfg.capacity_mwh:g} MWh** | Power: **{cfg.power_mw:g} MW** "
        f"(duration: {cfg.capacity_mwh / cfg.power_mw:g} h)",
        f"- Round-trip efficiency: **{cfg.efficiency:.0%}** "
        f"(`eta_c = eta_d = sqrt(eta) = {cfg.eta_c:.4f}`)",
        f"- Degradation cost: **{cfg.degradation_eur_per_mwh:g} EUR/MWh** discharged",
        f"- Threshold strategy quantiles: charge <= P{cfg.charge_quantile * 100:.0f}, "
        f"discharge >= P{cfg.discharge_quantile * 100:.0f} (daily day-ahead curve)",
        "",
        f"## 1. Annual Day-Ahead Price Summary ({primary_zone})",
        "",
        format_annual_price_table(primary_analyses),
        "",
        f"![Price Duration Curve]({pdc_svg_path.name})",
        "",
        f"![Monthly Negative-Price Hours]({neg_svg_path.name})",
        "",
        f"## 2. Daily Price Spread Distribution ({primary_zone}, EUR/MWh)",
        "",
        format_spread_distribution_table(primary_analyses),
        "",
        f"## 3. Monthly Breakdown ({primary_zone} — {latest_full.year})",
        "",
        format_monthly_table(latest_full),
        "",
        f"## 4. Battery Arbitrage Backtest ({primary_zone})",
        "",
        format_backtest_table(primary_backtests),
        "",
    ]

    if len(zones) >= 2:
        md_parts.extend(
            [
                f"## 5. Bidding-Zone Comparison ({zones[0]} vs {zones[1]})",
                "",
                format_zone_comparison_table(zone_backtests),
                "",
            ]
        )

    md_parts.extend(
        [
            "## Data Provenance",
            "",
            format_provenance_table(provenance_records),
            "",
        ]
    )

    report_path = out_dir / "report.md"
    report_path.write_text("\n".join(md_parts), encoding="utf-8")
    return report_path
