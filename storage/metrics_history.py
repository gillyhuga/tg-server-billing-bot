"""Lightweight rolling 7-day metrics history store for 24h avg/peak and 7d idle tracking."""

from dataclasses import asdict, dataclass
import json
import logging
import os
import time

logger = logging.getLogger(__name__)

SEVEN_DAYS_SEC = 7 * 86400
ONE_DAY_SEC = 86400


@dataclass
class MetricSample:
    ts: int
    cpu_pct: float
    ram_pct: float
    disk_used_gb: float
    disk_total_gb: float
    disk_pct: float
    net_total_gb: float


@dataclass
class ServerWindowSummary:
    server_name: str
    cpu_avg_24h: float
    cpu_peak_24h: float
    ram_avg_24h: float
    ram_peak_24h: float
    traffic_24h_gb: float
    disk_used_gb: float
    disk_total_gb: float
    disk_pct: float
    cpu_avg_7d: float
    ram_avg_7d: float
    is_idle_risk: bool  # True if 7d avg CPU < 20% AND RAM < 20% (OCI reclaim threshold)
    sample_count: int


class MetricsHistoryStore:
    """Stores periodic metric samples per server (auto-pruned to 7 days)."""

    def __init__(self, file_path: str) -> None:
        self._file_path = file_path
        self._data: dict[str, list[dict]] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self._file_path):
            return
        try:
            with open(self._file_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                self._data = raw
        except Exception as exc:
            logger.warning("Failed to load metrics history %s: %s", self._file_path, exc)

    def _save(self) -> None:
        parent = os.path.dirname(self._file_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        try:
            with open(self._file_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f)
        except Exception as exc:
            logger.warning("Failed to save metrics history %s: %s", self._file_path, exc)

    def record(
        self,
        server_name: str,
        cpu_pct: float,
        ram_pct: float,
        disk_used_gb: float,
        disk_total_gb: float,
        disk_pct: float,
        net_total_gb: float,
    ) -> None:
        now = int(time.time())
        cutoff = now - SEVEN_DAYS_SEC
        samples = self._data.setdefault(server_name, [])
        samples.append(
            asdict(
                MetricSample(
                    ts=now,
                    cpu_pct=round(cpu_pct, 1),
                    ram_pct=round(ram_pct, 1),
                    disk_used_gb=round(disk_used_gb, 2),
                    disk_total_gb=round(disk_total_gb, 2),
                    disk_pct=round(disk_pct, 1),
                    net_total_gb=round(net_total_gb, 3),
                )
            )
        )
        # Keep only last 7 days
        self._data[server_name] = [s for s in samples if int(s.get("ts", 0)) >= cutoff]
        self._save()

    def summarize(self, server_name: str) -> ServerWindowSummary | None:
        samples = self._data.get(server_name, [])
        if not samples:
            return None

        now = int(time.time())
        cutoff_24h = now - ONE_DAY_SEC
        cutoff_7d = now - SEVEN_DAYS_SEC

        s7 = [s for s in samples if int(s.get("ts", 0)) >= cutoff_7d]
        if not s7:
            return None
        s24 = [s for s in s7 if int(s.get("ts", 0)) >= cutoff_24h] or s7

        cpu_24 = [float(s["cpu_pct"]) for s in s24]
        ram_24 = [float(s["ram_pct"]) for s in s24]
        cpu_7 = [float(s["cpu_pct"]) for s in s7]
        ram_7 = [float(s["ram_pct"]) for s in s7]

        # Estimate 24h traffic delta (handles counter resets on reboot cleanly)
        traffic_24h = 0.0
        for prev, curr in zip(s24, s24[1:]):
            diff = float(curr["net_total_gb"]) - float(prev["net_total_gb"])
            if diff > 0:
                traffic_24h += diff

        latest = s7[-1]
        cpu_avg_7d = sum(cpu_7) / len(cpu_7)
        ram_avg_7d = sum(ram_7) / len(ram_7)

        return ServerWindowSummary(
            server_name=server_name,
            cpu_avg_24h=sum(cpu_24) / len(cpu_24),
            cpu_peak_24h=max(cpu_24),
            ram_avg_24h=sum(ram_24) / len(ram_24),
            ram_peak_24h=max(ram_24),
            traffic_24h_gb=traffic_24h,
            disk_used_gb=float(latest["disk_used_gb"]),
            disk_total_gb=float(latest["disk_total_gb"]),
            disk_pct=float(latest["disk_pct"]),
            cpu_avg_7d=cpu_avg_7d,
            ram_avg_7d=ram_avg_7d,
            is_idle_risk=(cpu_avg_7d < 20.0 and ram_avg_7d < 20.0),
            sample_count=len(s7),
        )
