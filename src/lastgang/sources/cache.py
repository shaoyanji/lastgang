"""CSV caching and provenance persistence."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

from lastgang.models import BERLIN_TZ, UTC_TZ, ProvenanceRecord, TimeSeriesPoint


def series_paths(data_dir: Path, series_name: str) -> tuple[Path, Path]:
    return data_dir / f"{series_name}.csv", data_dir / f"{series_name}.provenance.json"


def has_cache(data_dir: Path, series_name: str) -> bool:
    csv_path, prov_path = series_paths(data_dir, series_name)
    return csv_path.is_file() and prov_path.is_file()


def save_series(
    data_dir: Path,
    series_name: str,
    points: list[TimeSeriesPoint],
    provenance: ProvenanceRecord,
) -> tuple[Path, Path]:
    data_dir.mkdir(parents=True, exist_ok=True)
    csv_path, prov_path = series_paths(data_dir, series_name)

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["timestamp_utc", "timestamp_berlin", "value", "duration_hours"])
        for pt in points:
            writer.writerow(
                [
                    pt.timestamp_utc.astimezone(UTC_TZ).isoformat(),
                    pt.timestamp_berlin.astimezone(BERLIN_TZ).isoformat(),
                    f"{pt.value:.6f}".rstrip("0").rstrip(".") if "." in f"{pt.value:.6f}" else str(pt.value),
                    f"{pt.duration_hours:g}",
                ]
            )

    prov_path.write_text(json.dumps(provenance.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return csv_path, prov_path


def load_series_csv(csv_path: Path, default_duration_hours: float = 1.0) -> list[TimeSeriesPoint]:
    points: list[TimeSeriesPoint] = []
    with csv_path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw_utc = row["timestamp_utc"].strip()
            if raw_utc.endswith("Z"):
                raw_utc = raw_utc[:-1] + "+00:00"
            ts_utc = datetime.fromisoformat(raw_utc).astimezone(UTC_TZ)
            ts_berlin = ts_utc.astimezone(BERLIN_TZ)
            val = float(row["value"])
            dur_raw = row.get("duration_hours")
            dur = float(dur_raw) if dur_raw not in (None, "") else default_duration_hours
            points.append(
                TimeSeriesPoint(
                    timestamp_utc=ts_utc,
                    timestamp_berlin=ts_berlin,
                    value=val,
                    duration_hours=dur,
                )
            )
    points.sort(key=lambda p: p.timestamp_utc)
    return points


def load_series(data_dir: Path, series_name: str) -> tuple[list[TimeSeriesPoint], ProvenanceRecord]:
    csv_path, prov_path = series_paths(data_dir, series_name)
    points = load_series_csv(csv_path)
    prov = ProvenanceRecord.from_dict(json.loads(prov_path.read_text(encoding="utf-8")))
    return points, prov


def list_provenance(data_dir: Path) -> list[ProvenanceRecord]:
    if not data_dir.exists():
        return []
    records: list[ProvenanceRecord] = []
    for path in sorted(data_dir.glob("*.provenance.json")):
        records.append(ProvenanceRecord.from_dict(json.loads(path.read_text(encoding="utf-8"))))
    return records
