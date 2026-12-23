"""Server metrics collection and neat Indonesian HTML formatting."""

from dataclasses import dataclass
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
    uptime_id: str
    net_sent_gb: float
    net_recv_gb: float


def _format_uptime_id(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} hari")
    if hours:
        parts.append(f"{hours} jam")
    parts.append(f"{minutes} menit")
    return " ".join(parts)


def _bar(pct: float, width: int = 10) -> str:
    filled = max(0, min(width, round((pct / 100.0) * width)))
    return "█" * filled + "░" * (width - filled)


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
        uptime_id=_format_uptime_id(uptime_sec),
        net_sent_gb=net.bytes_sent / (1024 ** 3),
        net_recv_gb=net.bytes_recv / (1024 ** 3),
    )


def format_server_status(server_name: str, m: ServerMetrics) -> str:
    return (
        f"<b>📊 Status Server: {escape(server_name)}</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"• <b>CPU:</b> <code>[{_bar(m.cpu_pct)}] {m.cpu_pct:.1f}%</code>\n"
        f"• <b>RAM:</b> <code>[{_bar(m.ram_pct)}] {m.ram_pct:.1f}%</code>\n"
        f"  └ <code>{m.ram_used_mb:.0f} / {m.ram_total_mb:.0f} MB</code>\n"
        f"• <b>Swap:</b> <code>[{_bar(m.swap_pct)}] {m.swap_pct:.1f}%</code>\n"
        f"  └ <code>{m.swap_used_mb:.0f} / {m.swap_total_mb:.0f} MB</code>\n"
        f"• <b>Penyimpanan:</b> <code>[{_bar(m.disk_pct)}] {m.disk_pct:.1f}%</code>\n"
        f"  └ <code>{m.disk_used_gb:.1f} / {m.disk_total_gb:.1f} GB</code>\n"
        f"• <b>Beban Sistem:</b> <code>{m.load_avg}</code>\n"
        f"• <b>Jaringan:</b> <code>↑ {m.net_sent_gb:.2f} GB | ↓ {m.net_recv_gb:.2f} GB</code>\n"
        f"• <b>Aktif Selama:</b> <code>{m.uptime_id}</code>"
    )


def get_top_processes(limit: int = 5) -> str:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_percent", "cpu_percent"]):
        try:
            procs.append(p.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    top_ram = sorted(procs, key=lambda x: x.get("memory_percent") or 0.0, reverse=True)[:limit]
    lines = [f"<b>🔝 {limit} Proses Penggunaan RAM Terbesar</b>"]
    for idx, p in enumerate(top_ram, start=1):
        name = escape(str(p.get("name") or "tidak diketahui"))
        pid = p.get("pid")
        mem = p.get("memory_percent") or 0.0
        lines.append(f"{idx}. <code>{name}</code> (PID {pid}) — <code>{mem:.1f}% RAM</code>")
    return "\n".join(lines)
