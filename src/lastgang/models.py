"""Core data models for lastgang."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

BERLIN_TZ = ZoneInfo("Europe/Berlin")
UTC_TZ = ZoneInfo("UTC")


@dataclass(frozen=True, slots=True)
class TimeSeriesPoint:
    """A single interval observation with lossless UTC and Europe/Berlin timestamps."""

    timestamp_utc: datetime
    timestamp_berlin: datetime
    value: float
    duration_hours: float = 1.0


@dataclass(frozen=True, slots=True)
class ProvenanceRecord:
    """Provenance metadata recorded for every fetched series."""

    series: str
    source: str
    url: str
    params: dict[str, str]
    fetched_at_utc: str
    row_count: int
    unit: str
    resolution: str
    start_utc: str
    end_utc: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProvenanceRecord:
        return cls(
            series=str(data["series"]),
            source=str(data["source"]),
            url=str(data["url"]),
            params={str(k): str(v) for k, v in data.get("params", {}).items()},
            fetched_at_utc=str(data["fetched_at_utc"]),
            row_count=int(data["row_count"]),
            unit=str(data["unit"]),
            resolution=str(data["resolution"]),
            start_utc=str(data["start_utc"]),
            end_utc=str(data["end_utc"]),
            notes=str(data.get("notes", "")),
        )
