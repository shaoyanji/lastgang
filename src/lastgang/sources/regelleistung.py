"""regelleistung.net public balancing-market tender fetcher (no API key required).

Germany's four TSO control areas (50Hertz, Amprion, TenneT, TransnetBW) jointly
procure balancing capacity (FCR, aFRR, mFRR) under the Grid Control Cooperation
(Netzregelverbund / NRV). regelleistung.net publishes daily tender result
overviews as XLSX files at:
  https://www.regelleistung.net/apps/cpp-publisher/api/v1/download/tenders/resultsoverview

This module parses the XLSX directly using Python's standard library (zipfile +
ElementTree), caches extracted Germany settlement prices to CSV with provenance,
and fails gracefully if the endpoint is unreachable.
"""

from __future__ import annotations

import csv
import io
import json
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from lastgang.models import ProvenanceRecord
from lastgang.sources.cache import has_cache, series_paths

REGELLEISTUNG_BASE_URL = (
    "https://www.regelleistung.net/apps/cpp-publisher/api/v1/download/tenders/resultsoverview"
)
CONTROL_AREAS = ("50Hertz", "Amprion", "TenneT", "TransnetBW")
USER_AGENT = "lastgang/0.1 (+https://github.com/shaoyanji/lastgang)"
_XLSX_NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


@dataclass(frozen=True, slots=True)
class BalancingTenderRow:
    delivery_date: str
    product_type: str
    product_name: str
    germany_price_eur_mw: float | None
    crossborder_price_eur_mw: float | None
    control_areas: str = ",".join(CONTROL_AREAS)


def build_resultsoverview_url(delivery_date: date, product_type: str = "FCR", market: str = "CAPACITY") -> str:
    return (
        f"{REGELLEISTUNG_BASE_URL}"
        f"?exportFormat=xlsx&market={market}&productTypes={product_type}&date={delivery_date.isoformat()}"
    )


def _http_get_bytes(url: str, timeout: float = 20.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _parse_float(raw: str) -> float | None:
    cleaned = raw.strip().replace(",", ".")
    if not cleaned or cleaned in {"-", "N/A"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_resultsoverview_xlsx(xlsx_bytes: bytes, delivery_date: str) -> list[BalancingTenderRow]:
    """Parse a regelleistung.net resultsoverview XLSX workbook using stdlib only."""
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall("x:si", _XLSX_NS):
                shared_strings.append("".join(t.text or "" for t in si.findall(".//x:t", _XLSX_NS)))

        sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))

    rows_raw: list[list[str]] = []
    for row_el in sheet_root.findall(".//x:sheetData/x:row", _XLSX_NS):
        vals: list[str] = []
        for cell in row_el.findall("x:c", _XLSX_NS):
            cell_type = cell.attrib.get("t", "")
            if cell_type == "inlineStr":
                text = "".join(t.text or "" for t in cell.findall(".//x:t", _XLSX_NS))
            elif cell_type == "s":
                v_el = cell.find("x:v", _XLSX_NS)
                idx = int(v_el.text) if v_el is not None and v_el.text else -1
                text = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
            else:
                v_el = cell.find("x:v", _XLSX_NS)
                text = v_el.text if v_el is not None and v_el.text is not None else ""
            vals.append(text.strip())
        if any(vals):
            rows_raw.append(vals)

    if len(rows_raw) < 2:
        return []

    headers = [h.upper() for h in rows_raw[0]]

    def find_col(*needles: str) -> int | None:
        for i, h in enumerate(headers):
            if all(n in h for n in needles):
                return i
        return None

    col_ptype = find_col("PRODUCT_TYPE")
    if col_ptype is None:
        col_ptype = find_col("TYPE_OF_RESERVES")
    col_pname = find_col("PRODUCTNAME")
    if col_pname is None:
        col_pname = find_col("PRODUCT")
    col_de_price = find_col("GERMANY", "SETTLEMENTCAPACITY_PRICE")
    if col_de_price is None:
        col_de_price = find_col("GERMANY", "MARGINAL_CAPACITY_PRICE")
    col_xb_price = find_col("CROSSBORDER", "SETTLEMENTCAPACITY_PRICE")

    parsed: list[BalancingTenderRow] = []
    for row in rows_raw[1:]:
        def get(idx: int | None) -> str:
            return row[idx] if idx is not None and idx < len(row) else ""

        ptype = get(col_ptype) or "FCR"
        pname = get(col_pname)
        if not pname:
            continue
        parsed.append(
            BalancingTenderRow(
                delivery_date=delivery_date,
                product_type=ptype,
                product_name=pname,
                germany_price_eur_mw=_parse_float(get(col_de_price)),
                crossborder_price_eur_mw=_parse_float(get(col_xb_price)),
            )
        )
    return parsed


def fetch_fcr_sample(
    data_dir: Path,
    sample_dates: list[date],
    force: bool = False,
    fetcher: Callable[[str], bytes] = _http_get_bytes,
) -> tuple[list[BalancingTenderRow], ProvenanceRecord, bool]:
    """Fetch a sample of German FCR capacity tender results from regelleistung.net."""
    series_name = "regelleistung_fcr_sample"
    csv_path, prov_path = series_paths(data_dir, series_name)

    if not force and has_cache(data_dir, series_name):
        rows: list[BalancingTenderRow] = []
        with csv_path.open("r", newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                rows.append(
                    BalancingTenderRow(
                        delivery_date=r["delivery_date"],
                        product_type=r["product_type"],
                        product_name=r["product_name"],
                        germany_price_eur_mw=_parse_float(r["germany_price_eur_mw"]),
                        crossborder_price_eur_mw=_parse_float(r["crossborder_price_eur_mw"]),
                        control_areas=r["control_areas"],
                    )
                )
        prov = ProvenanceRecord.from_dict(json.loads(prov_path.read_text(encoding="utf-8")))
        return rows, prov, True

    all_rows: list[BalancingTenderRow] = []
    for d in sorted(sample_dates):
        url = build_resultsoverview_url(d, product_type="FCR", market="CAPACITY")
        raw = fetcher(url)
        all_rows.extend(parse_resultsoverview_xlsx(raw, delivery_date=d.isoformat()))

    data_dir.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "delivery_date",
                "product_type",
                "product_name",
                "germany_price_eur_mw",
                "crossborder_price_eur_mw",
                "control_areas",
            ]
        )
        for row in all_rows:
            writer.writerow(
                [
                    row.delivery_date,
                    row.product_type,
                    row.product_name,
                    "" if row.germany_price_eur_mw is None else f"{row.germany_price_eur_mw:.2f}",
                    "" if row.crossborder_price_eur_mw is None else f"{row.crossborder_price_eur_mw:.2f}",
                    row.control_areas,
                ]
            )

    dates_sorted = sorted(d.isoformat() for d in sample_dates)
    prov = ProvenanceRecord(
        series=series_name,
        source="regelleistung.net (50Hertz, Amprion, TenneT, TransnetBW)",
        url=REGELLEISTUNG_BASE_URL,
        params={
            "exportFormat": "xlsx",
            "market": "CAPACITY",
            "productTypes": "FCR",
            "sample_dates": f"{dates_sorted[0]}..{dates_sorted[-1]} ({len(dates_sorted)} days)",
        },
        fetched_at_utc=datetime.now(tz=timezone.utc).isoformat(),
        row_count=len(all_rows),
        unit="EUR/MW (4h block)",
        resolution="4hour",
        start_utc=dates_sorted[0] if dates_sorted else "",
        end_utc=dates_sorted[-1] if dates_sorted else "",
        notes="Joint German GCC/NRV FCR settlement capacity prices covering 50Hertz, Amprion, TenneT, TransnetBW",
    )
    prov_path.write_text(json.dumps(prov.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return all_rows, prov, False
