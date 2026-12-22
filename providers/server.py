"""Server metrics collection and formatting."""

from dataclasses import dataclass
from datetime import timedelta
from html import escape
import os
import time
import psutil


@dataclass
class ServerMetrics:
    cpu_pct: float
    ram_pct: float
    ram_used_mb: float
    ram_total_mb: float
    swap_pct: float
    swap_used_mb: float
    swap_total_mb: float
    disk_pct: float
    disk_used_gb: float
    disk_total_gb: float
    load_avg: str
    uptime: str
    net_sent_gb: float
    net_recv_gb: float


def get_server_metrics(disk_path: str = "/") -> ServerMetrics:
    cpu = psutil.cpu_percent(interval=1)
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = psutil.disk_usage(disk_path)
    load1, load5, load15 = os.getloadavg()
    uptime_sec = int(time.time() - psutil.boot_time())
    net = psutil.net_io_counters()

    return ServerMetrics(
        cpu_pct=cpu,
        ram_pct=mem.percent,
        ram_used_mb=mem.used / (1024 ** 2),
        ram_total_mb=mem.total / (1024 ** 2),
        swap_pct=swap.percent,
        swap_used_mb=swap.used / (1024 ** 2),
        swap_total_mb=swap.total / (1024 ** 2),
        disk_pct=disk.percent,
        disk_used_gb=disk.used / (1024 ** 3),
        disk_total_gb=disk.total / (1024 ** 3),
        load_avg=f"{load1:.2f}, {load5:.2f}, {load15:.2f}",
        uptime=str(timedelta(seconds=uptime_sec)),
        net_sent_gb=net.bytes_sent / (1024 ** 3),
        net_recv_gb=net.bytes_recv / (1024 ** 3),
    )


def format_server_status(server_name: str, m: ServerMetrics) -> str:
    return (
        f"<b>Status Server: {escape(server_name)}</b>\n"
        f"• CPU: <code>{m.cpu_pct:.1f}%</code>\n"
        f"• RAM: <code>{m.ram_used_mb:.0f} / {m.ram_total_mb:.0f} MB ({m.ram_pct:.1f}%)</code>\n"
        f"• Swap: <code>{m.swap_used_mb:.0f} / {m.swap_total_mb:.0f} MB ({m.swap_pct:.1f}%)</code>\n"
        f"• Disk (/): <code>{m.disk_used_gb:.1f} / {m.disk_total_gb:.1f} GB ({m.disk_pct:.1f}%)</code>\n"
        f"• Load Avg: <code>{m.load_avg}</code>\n"
        f"• Network: <code>↑ {m.net_sent_gb:.2f} GB | ↓ {m.net_recv_gb:.2f} GB</code>\n"
        f"• Uptime: <code>{m.uptime}</code>"
    )


def get_top_processes(limit: int = 5) -> str:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_percent", "cpu_percent"]):
        try:
            info = p.info
            procs.append(info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    top_ram = sorted(procs, key=lambda x: x.get("memory_percent") or 0.0, reverse=True)[:limit]
    lines = [f"<b>Top {limit} Proses (RAM)</b>"]
    for p in top_ram:
        name = escape(str(p.get("name") or "unknown"))
        pid = p.get("pid")
        mem = p.get("memory_percent") or 0.0
        lines.append(f"• <code>{name}</code> (PID {pid}): <code>{mem:.1f}% RAM</code>")
    return "\n".join(lines)
