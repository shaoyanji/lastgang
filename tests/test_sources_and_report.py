"""Offline tests for SMARD caching, regelleistung.net XLSX parsing, SVG charts, and reports."""

import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from pathlib import Path

import pytest

from lastgang.analyze import analyze_by_year
from lastgang.backtest import BatteryConfig
from lastgang.charts import render_monthly_negative_hours_svg, render_price_duration_curve_svg
from lastgang.models import ProvenanceRecord
from lastgang.report import generate_report
from lastgang.sources.cache import load_series_csv, save_series
from lastgang.sources.regelleistung import parse_resultsoverview_xlsx
from lastgang.sources.smard import PRICE_ZONES, fetch_smard_series

FIXTURES = Path(__file__).parent / "fixtures"


def test_smard_fetch_and_cache_reuse(tmp_path: Path) -> None:
    calls: list[str] = []

    def fake_fetcher(url: str) -> dict:
        calls.append(url)
        if url.endswith("index_hour.json"):
            return {"timestamps": [1718316000000]}  # 2024-06-14
        return {
            "meta_data": {"version": 1},
            "series": [
                [1718402400000, 20.0],
                [1718406000000, None],  # skipped cleanly
                [1718409600000, 80.5],
            ],
        }

    pts1, prov1, cached1 = fetch_smard_series(
        PRICE_ZONES["DE-LU"], data_dir=tmp_path, resolution="hour", years=[2024], fetcher=fake_fetcher
    )
    assert not cached1
    assert len(pts1) == 2
    assert prov1.row_count == 2
    assert prov1.unit == "EUR/MWh"
    assert len(calls) == 2

    # Second fetch must reuse local cache with zero network calls.
    pts2, prov2, cached2 = fetch_smard_series(
        PRICE_ZONES["DE-LU"], data_dir=tmp_path, resolution="hour", years=[2024], fetcher=fake_fetcher
    )
    assert cached2
    assert len(pts2) == 2
    assert prov2.fetched_at_utc == prov1.fetched_at_utc
    assert len(calls) == 2


def test_regelleistung_xlsx_parser() -> None:
    sheet_xml = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1">
      <c r="A1" t="inlineStr"><is><t>PRODUCT_TYPE</t></is></c>
      <c r="B1" t="inlineStr"><is><t>PRODUCTNAME</t></is></c>
      <c r="C1" t="inlineStr"><is><t>CROSSBORDER_SETTLEMENTCAPACITY_PRICE_[EUR/MW]</t></is></c>
      <c r="D1" t="inlineStr"><is><t>GERMANY_SETTLEMENTCAPACITY_PRICE_[EUR/MW]</t></is></c>
    </row>
    <row r="2">
      <c r="A2" t="inlineStr"><is><t>FCR</t></is></c>
      <c r="B2" t="inlineStr"><is><t>NEGPOS_00_04</t></is></c>
      <c r="C2"><v>42.50</v></c>
      <c r="D2"><v>45.00</v></c>
    </row>
  </sheetData>
</worksheet>
"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    rows = parse_resultsoverview_xlsx(buf.getvalue(), delivery_date=date(2025, 1, 15).isoformat())
    assert len(rows) == 1
    assert rows[0].product_type == "FCR"
    assert rows[0].product_name == "NEGPOS_00_04"
    assert rows[0].crossborder_price_eur_mw == pytest.approx(42.5)
    assert rows[0].germany_price_eur_mw == pytest.approx(45.0)
    assert "50Hertz" in rows[0].control_areas


def test_svg_charts_and_offline_report(tmp_path: Path) -> None:
    pts = load_series_csv(FIXTURES / "negative_price_day.csv")
    analyses = analyze_by_year(pts)

    pdc_svg = render_price_duration_curve_svg({"DE-LU 2024": [p.value for p in pts]})
    root1 = ET.fromstring(pdc_svg)
    assert root1.tag.endswith("svg")

    neg_svg = render_monthly_negative_hours_svg(analyses)
    root2 = ET.fromstring(neg_svg)
    assert root2.tag.endswith("svg")

    # Seed local cache and generate full Markdown + SVG report offline.
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    prov = ProvenanceRecord(
        series="price_DE-LU_hour",
        source="fixture",
        url="https://www.smard.de/app/chart_data/4169/DE/index_hour.json",
        params={"filter_id": "4169", "region": "DE"},
        fetched_at_utc="2026-01-01T00:00:00+00:00",
        row_count=len(pts),
        unit="EUR/MWh",
        resolution="hour",
        start_utc=pts[0].timestamp_utc.isoformat(),
        end_utc=pts[-1].timestamp_utc.isoformat(),
    )
    save_series(data_dir, "price_DE-LU_hour", pts, prov)

    report_path = generate_report(
        data_dir=data_dir,
        out_dir=out_dir,
        zones=["DE-LU"],
        years=[2024],
        cfg=BatteryConfig(),
    )
    assert report_path.is_file()
    assert (out_dir / "price_duration_curve.svg").is_file()
    assert (out_dir / "monthly_negative_hours.svg").is_file()
    text = report_path.read_text(encoding="utf-8")
    assert "Data Provenance" in text
    assert "841" in text  # exact optimal revenue on negative_price_day.csv
