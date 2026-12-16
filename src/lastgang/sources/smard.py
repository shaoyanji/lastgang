"""SMARD (Bundesnetzagentur) public market-data client.

Uses the documented public JSON chart-data endpoints (no API key required):
  Index: https://www.smard.de/app/chart_data/{filter_id}/{region}/index_{resolution}.json
  Chunk: https://www.smard.de/app/chart_data/{filter_id}/{region}/{filter_id}_{region}_{resolution}_{ts}.json
"""

from __future__ import annotations

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from lastgang.models import BERLIN_TZ, UTC_TZ, ProvenanceRecord, TimeSeriesPoint
from lastgang.sources.cache import has_cache, load_series, save_series

SMARD_BASE_URL = "https://www.smard.de/app/chart_data"
USER_AGENT = "lastgang/0.1 (+https://github.com/shaoyanji/lastgang)"


@dataclass(frozen=True, slots=True)
class SmardSeriesSpec:
    key: str
    filter_id: int
    region: str
    unit: str
    description: str


PRICE_ZONES: dict[str, SmardSeriesSpec] = {
    "DE-LU": SmardSeriesSpec("price_DE-LU", 4169, "DE", "EUR/MWh", "Day-ahead wholesale price (DE-LU)"),
    "AT": SmardSeriesSpec("price_AT", 4170, "AT", "EUR/MWh", "Day-ahead wholesale price (AT)"),
    "FR": SmardSeriesSpec("price_FR", 254, "DE", "EUR/MWh", "Day-ahead wholesale price (FR)"),
}

GENERATION_SERIES: dict[str, SmardSeriesSpec] = {
    "solar": SmardSeriesSpec("gen_DE_solar", 4068, "DE", "MWh", "Actual generation Photovoltaics (DE)"),
    "wind_onshore": SmardSeriesSpec("gen_DE_wind_onshore", 4067, "DE", "MWh", "Actual generation Wind Onshore (DE)"),
    "wind_offshore": SmardSeriesSpec("gen_DE_wind_offshore", 1225, "DE", "MWh", "Actual generation Wind Offshore (DE)"),
}

RESOLUTION_HOURS: dict[str, float] = {
    "hour": 1.0,
    "quarterhour": 0.25,
}


def _http_get_json(url: str, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def index_url(spec: SmardSeriesSpec, resolution: str) -> str:
    return f"{SMARD_BASE_URL}/{spec.filter_id}/{spec.region}/index_{resolution}.json"


def chunk_url(spec: SmardSeriesSpec, resolution: str, chunk_ts_ms: int) -> str:
    return (
        f"{SMARD_BASE_URL}/{spec.filter_id}/{spec.region}/"
        f"{spec.filter_id}_{spec.region}_{resolution}_{chunk_ts_ms}.json"
    )


def select_chunk_timestamps(all_timestamps_ms: list[int], years: list[int] | None) -> list[int]:
    """Return weekly chunk timestamps overlapping the requested Berlin calendar years."""
    if not years:
        return list(all_timestamps_ms)

    min_year, max_year = min(years), max(years)
    # 10-day buffer around local year bounds guarantees no edge chunk is missed across CET/CEST.
    start_dt = datetime(min_year, 1, 1, 0, 0, tzinfo=BERLIN_TZ).astimezone(UTC_TZ)
    end_dt = datetime(max_year + 1, 1, 1, 0, 0, tzinfo=BERLIN_TZ).astimezone(UTC_TZ)
    buffer_ms = 10 * 24 * 3600 * 1000
    low_ms = int(start_dt.timestamp() * 1000) - buffer_ms
    high_ms = int(end_dt.timestamp() * 1000) + buffer_ms

    return [ts for ts in all_timestamps_ms if low_ms <= ts <= high_ms]


def parse_smard_series(
    raw_pairs: list[list[float | int | None]],
    duration_hours: float,
    years: list[int] | None = None,
) -> list[TimeSeriesPoint]:
    """Convert raw SMARD [epoch_ms, value] pairs into sorted, deduplicated TimeSeriesPoints."""
    year_set = set(years) if years else None
    by_ms: dict[int, float] = {}
    for pair in raw_pairs:
        if len(pair) < 2 or pair[0] is None or pair[1] is None:
            continue
        by_ms[int(pair[0])] = float(pair[1])

    points: list[TimeSeriesPoint] = []
    for ts_ms in sorted(by_ms):
        ts_utc = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        ts_berlin = ts_utc.astimezone(BERLIN_TZ)
        if year_set is not None and ts_berlin.year not in year_set:
            continue
        points.append(
            TimeSeriesPoint(
                timestamp_utc=ts_utc,
                timestamp_berlin=ts_berlin,
                value=by_ms[ts_ms],
                duration_hours=duration_hours,
            )
        )
    return points


def fetch_smard_series(
    spec: SmardSeriesSpec,
    data_dir: Path,
    resolution: str = "hour",
    years: list[int] | None = None,
    force: bool = False,
    max_workers: int = 8,
    fetcher: Callable[[str], dict] = _http_get_json,
) -> tuple[list[TimeSeriesPoint], ProvenanceRecord, bool]:
    """Fetch a SMARD series with local CSV + provenance caching.

    Returns (points, provenance, from_cache).
    """
    if resolution not in RESOLUTION_HOURS:
        raise ValueError(f"Unsupported resolution '{resolution}'. Choose from: {sorted(RESOLUTION_HOURS)}")

    series_name = f"{spec.key}_{resolution}"
    if not force and has_cache(data_dir, series_name):
        points, prov = load_series(data_dir, series_name)
        return points, prov, True

    idx_url = index_url(spec, resolution)
    idx_data = fetcher(idx_url)
    all_ts = [int(t) for t in idx_data.get("timestamps", [])]
    selected_ts = select_chunk_timestamps(all_ts, years)

    raw_pairs: list[list[float | int | None]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(fetcher, chunk_url(spec, resolution, ts)): ts
            for ts in selected_ts
        }
        for fut in as_completed(futures):
            payload = fut.result()
            raw_pairs.extend(payload.get("series", []))

    duration_hours = RESOLUTION_HOURS[resolution]
    points = parse_smard_series(raw_pairs, duration_hours=duration_hours, years=years)
    fetched_at = datetime.now(tz=timezone.utc).isoformat()
    start_utc = points[0].timestamp_utc.isoformat() if points else ""
    end_utc = points[-1].timestamp_utc.isoformat() if points else ""

    prov = ProvenanceRecord(
        series=series_name,
        source="SMARD (Bundesnetzagentur)",
        url=idx_url,
        params={
            "filter_id": str(spec.filter_id),
            "region": spec.region,
            "resolution": resolution,
            "years": ",".join(str(y) for y in sorted(years)) if years else "all",
            "chunks_fetched": str(len(selected_ts)),
        },
        fetched_at_utc=fetched_at,
        row_count=len(points),
        unit=spec.unit,
        resolution=resolution,
        start_utc=start_utc,
        end_utc=end_utc,
        notes=spec.description,
    )
    save_series(data_dir, series_name, points, prov)
    return points, prov, False
