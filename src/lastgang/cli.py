"""Command-line interface for lastgang."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from lastgang.analyze import analyze_by_year
from lastgang.backtest import BatteryConfig, backtest_by_year
from lastgang.report import (
    format_annual_price_table,
    format_backtest_table,
    format_zone_comparison_table,
    generate_report,
)
from lastgang.sources.cache import load_series
from lastgang.sources.regelleistung import fetch_fcr_sample
from lastgang.sources.smard import GENERATION_SERIES, PRICE_ZONES, fetch_smard_series


def _parse_csv_list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_years(raw: str | None) -> list[int] | None:
    if not raw:
        return None
    years: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            years.extend(range(int(lo), int(hi) + 1))
        else:
            years.append(int(part))
    return sorted(set(years))


def _default_fcr_sample_dates(years: list[int] | None) -> list[date]:
    target_year = max(years) if years else 2025
    # Use the latest complete or near-complete year (mid-month snapshots).
    if target_year >= date.today().year:
        target_year = date.today().year - 1
    return [date(target_year, m, 15) for m in range(1, 13)]


def _battery_cfg_from_args(args: argparse.Namespace) -> BatteryConfig:
    return BatteryConfig(
        capacity_mwh=args.capacity_mwh,
        power_mw=args.power_mw,
        efficiency=args.efficiency,
        degradation_eur_per_mwh=args.degradation_eur_mwh,
        charge_quantile=args.charge_quantile,
        discharge_quantile=args.discharge_quantile,
    )


def cmd_fetch(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    zones = _parse_csv_list(args.zones)
    years = _parse_years(args.years)

    for z in zones:
        if z not in PRICE_ZONES:
            print(f"Error: unknown zone '{z}'. Available: {', '.join(PRICE_ZONES)}", file=sys.stderr)
            return 2
        pts, prov, cached = fetch_smard_series(
            PRICE_ZONES[z],
            data_dir=data_dir,
            resolution=args.resolution,
            years=years,
            force=args.force,
        )
        tag = "cached" if cached else "fetched"
        print(
            f"[{tag}] {prov.series}: {len(pts):,} rows ({prov.unit}) -> {prov.start_utc[:10]}..{prov.end_utc[:10]}",
            flush=True,
        )

    if args.include_generation:
        for spec in GENERATION_SERIES.values():
            pts, prov, cached = fetch_smard_series(
                spec,
                data_dir=data_dir,
                resolution=args.resolution,
                years=years,
                force=args.force,
            )
            tag = "cached" if cached else "fetched"
            print(f"[{tag}] {prov.series}: {len(pts):,} rows ({prov.unit})", flush=True)

    if args.include_balancing:
        sample_dates = _default_fcr_sample_dates(years)
        try:
            rows, prov, cached = fetch_fcr_sample(data_dir=data_dir, sample_dates=sample_dates, force=args.force)
            tag = "cached" if cached else "fetched"
            print(f"[{tag}] {prov.series}: {len(rows):,} rows ({prov.unit})", flush=True)
        except Exception as exc:
            print(f"[warn] regelleistung.net fetch skipped ({exc})", file=sys.stderr)

    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    years = _parse_years(args.years)
    series_name = f"{PRICE_ZONES[args.zone].key}_{args.resolution}"
    pts, _ = load_series(data_dir, series_name)
    analyses = analyze_by_year(pts, years=years)
    if args.format == "json":
        print(json.dumps([a.to_dict() for a in analyses], indent=2))
    else:
        print(f"### Annual Day-Ahead Price Summary ({args.zone})\n")
        print(format_annual_price_table(analyses))
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    years = _parse_years(args.years)
    cfg = _battery_cfg_from_args(args)
    series_name = f"{PRICE_ZONES[args.zone].key}_{args.resolution}"
    pts, _ = load_series(data_dir, series_name)
    comparisons = backtest_by_year(pts, cfg=cfg, years=years)
    if args.format == "json":
        print(json.dumps([c.to_dict() for c in comparisons], indent=2))
    else:
        print(f"### 4-Hour Battery Backtest ({args.zone})\n")
        print(format_backtest_table(comparisons))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    zones = _parse_csv_list(args.zones)
    years = _parse_years(args.years)
    cfg = _battery_cfg_from_args(args)
    report_path = generate_report(
        data_dir=Path(args.data_dir),
        out_dir=Path(args.out_dir),
        zones=zones,
        years=years,
        cfg=cfg,
        resolution=args.resolution,
    )
    print(f"Wrote {report_path}")
    return 0


def cmd_readme_numbers(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    zones = _parse_csv_list(args.zones)
    years = _parse_years(args.years)
    cfg = _battery_cfg_from_args(args)

    primary = zones[0]
    pts_primary, _ = load_series(data_dir, f"{PRICE_ZONES[primary].key}_{args.resolution}")
    analyses = analyze_by_year(pts_primary, years=years)
    zone_bt: dict[str, list] = {}
    for z in zones:
        pts, _ = load_series(data_dir, f"{PRICE_ZONES[z].key}_{args.resolution}")
        zone_bt[z] = backtest_by_year(pts, cfg=cfg, years=years)

    print(f"### {primary} Annual Day-Ahead Prices\n")
    print(format_annual_price_table(analyses))
    print(f"\n### {primary} 4-Hour Battery Backtest (1 MW / 4 MWh, 85% RTE, 5 EUR/MWh deg.)\n")
    print(format_backtest_table(zone_bt[primary]))
    if len(zones) >= 2:
        print(f"\n### Zone Comparison ({zones[0]} vs {zones[1]})\n")
        print(format_zone_comparison_table(zone_bt))
    return 0


def _add_battery_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--capacity-mwh", type=float, default=4.0, help="Battery energy capacity in MWh (default: 4.0)")
    parser.add_argument("--power-mw", type=float, default=1.0, help="Battery power rating in MW (default: 1.0)")
    parser.add_argument("--efficiency", type=float, default=0.85, help="Round-trip efficiency in (0, 1] (default: 0.85)")
    parser.add_argument(
        "--degradation-eur-mwh",
        type=float,
        default=5.0,
        help="Degradation cost in EUR per discharged MWh (default: 5.0)",
    )
    parser.add_argument("--charge-quantile", type=float, default=0.15, help="Daily charge price quantile (default: 0.15)")
    parser.add_argument(
        "--discharge-quantile",
        type=float,
        default=0.85,
        help="Daily discharge price quantile (default: 0.85)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lastgang",
        description="German power-price analysis and 4-hour battery arbitrage backtest CLI.",
    )
    parser.add_argument("--data-dir", default="data", help="Local cache directory (default: data)")
    parser.add_argument(
        "--resolution",
        choices=["hour", "quarterhour"],
        default="hour",
        help="SMARD time-series resolution (default: hour)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Download and cache SMARD + regelleistung.net series")
    p_fetch.add_argument("--zones", default="DE-LU,AT", help="Comma-separated bidding zones (DE-LU, AT, FR)")
    p_fetch.add_argument("--years", default="2019-2026", help="Years or ranges, e.g. 2019-2026")
    p_fetch.add_argument("--include-generation", action="store_true", help="Also fetch DE solar and wind generation")
    p_fetch.add_argument("--include-balancing", action="store_true", help="Also fetch regelleistung.net FCR sample")
    p_fetch.add_argument("--force", action="store_true", help="Ignore local cache and re-download")
    p_fetch.set_defaults(func=cmd_fetch)

    p_analyze = sub.add_parser("analyze", help="Analyze cached day-ahead prices by calendar year")
    p_analyze.add_argument("--zone", default="DE-LU", choices=sorted(PRICE_ZONES))
    p_analyze.add_argument("--years", default=None)
    p_analyze.add_argument("--format", choices=["text", "json"], default="text")
    p_analyze.set_defaults(func=cmd_analyze)

    p_bt = sub.add_parser("backtest", help="Run threshold and perfect-foresight battery backtest")
    p_bt.add_argument("--zone", default="DE-LU", choices=sorted(PRICE_ZONES))
    p_bt.add_argument("--years", default=None)
    p_bt.add_argument("--format", choices=["text", "json"], default="text")
    _add_battery_args(p_bt)
    p_bt.set_defaults(func=cmd_backtest)

    p_rep = sub.add_parser("report", help="Generate out/report.md and SVG charts")
    p_rep.add_argument("--zones", default="DE-LU,AT")
    p_rep.add_argument("--years", default=None)
    p_rep.add_argument("--out-dir", default="out")
    _add_battery_args(p_rep)
    p_rep.set_defaults(func=cmd_report)

    p_readme = sub.add_parser("readme-numbers", help="Print reproducible Markdown tables for README.md")
    p_readme.add_argument("--zones", default="DE-LU,AT")
    p_readme.add_argument("--years", default=None)
    _add_battery_args(p_readme)
    p_readme.set_defaults(func=cmd_readme_numbers)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
