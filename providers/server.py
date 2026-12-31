"""Server metrics collection and clean English HTML formatting (with extra mounted disks)."""

from dataclasses import dataclass, field
from html import escape
import os
import time
import psutil


@dataclass
class DiskInfo:
    label: str
    pct: float
    used_gb: float
    total_gb: float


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
    uptime_str: str
    net_sent_gb: float
    net_recv_gb: float
    extra_disks: list[DiskInfo] = field(default_factory=list)


def _format_uptime(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


def _bar(pct: float, width: int = 10) -> str:
    filled = max(0, min(width, round((pct / 100.0) * width)))
    return "█" * filled + "░" * (width - filled)


def _resolve_extra_disk_path(root_disk_path: str, mount_path: str) -> str:
    clean = mount_path.strip()
    if root_disk_path in ("", "/"):
        return clean
    return os.path.join(root_disk_path.rstrip("/"), clean.lstrip("/"))


def _collect_extra_disks(root_disk_path: str, extra_disk_paths: tuple[str, ...]) -> list[DiskInfo]:
    disks: list[DiskInfo] = []
    try:
        root_dev = os.stat(root_disk_path).st_dev
    except OSError:
        root_dev = None

    seen_devs: set[int] = set()
    if root_dev is not None:
        seen_devs.add(root_dev)

    for raw_path in extra_disk_paths:
        label = raw_path.strip()
        if not label or label == "/":
            continue
        resolved = _resolve_extra_disk_path(root_disk_path, label)
        if not os.path.isdir(resolved):
            continue
        try:
            st = os.stat(resolved)
            # Only show if it is an actually mounted separate disk/volume
            if st.st_dev in seen_devs:
                continue
            seen_devs.add(st.st_dev)
            usage = psutil.disk_usage(resolved)
            disks.append(
                DiskInfo(
                    label=label,
                    pct=usage.percent,
                    used_gb=usage.used / (1024 ** 3),
                    total_gb=usage.total / (1024 ** 3),
                )
            )
        except OSError:
            continue
    return disks


def get_server_metrics(
    disk_path: str = "/",
    extra_disk_paths: tuple[str, ...] = ("/data",),
) -> ServerMetrics:
    cpu = psutil.cpu_percent(interval=1)
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = psutil.disk_usage(disk_path)
    load1, load5, load15 = os.getloadavg()
    uptime_sec = int(time.time() - psutil.boot_time())
    net = psutil.net_io_counters()
    extra_disks = _collect_extra_disks(disk_path, extra_disk_paths)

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
        uptime_str=_format_uptime(uptime_sec),
        net_sent_gb=net.bytes_sent / (1024 ** 3),
        net_recv_gb=net.bytes_recv / (1024 ** 3),
        extra_disks=extra_disks,
    )


def format_server_status(server_name: str, m: ServerMetrics) -> str:
    disk_lines = [
        f"• <b>Disk (/):</b> <code>[{_bar(m.disk_pct)}] {m.disk_pct:.1f}%</code> ({m.disk_used_gb:.1f}/{m.disk_total_gb:.1f} GB)"
    ]
    for d in m.extra_disks:
        disk_lines.append(
            f"• <b>Disk ({escape(d.label)}):</b> <code>[{_bar(d.pct)}] {d.pct:.1f}%</code> ({d.used_gb:.1f}/{d.total_gb:.1f} GB)"
        )

    return (
        f"<b>Server Status: {escape(server_name)}</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"• <b>CPU:</b> <code>[{_bar(m.cpu_pct)}] {m.cpu_pct:.1f}%</code>\n"
        f"• <b>RAM:</b> <code>[{_bar(m.ram_pct)}] {m.ram_pct:.1f}%</code> ({m.ram_used_mb:.0f}/{m.ram_total_mb:.0f} MB)\n"
        f"• <b>Swap:</b> <code>[{_bar(m.swap_pct)}] {m.swap_pct:.1f}%</code> ({m.swap_used_mb:.0f}/{m.swap_total_mb:.0f} MB)\n"
        + "\n".join(disk_lines)
        + "\n"
        f"• <b>Load Avg:</b> <code>{m.load_avg}</code>\n"
        f"• <b>Network:</b> <code>TX {m.net_sent_gb:.2f} GB | RX {m.net_recv_gb:.2f} GB</code>\n"
        f"• <b>Uptime:</b> <code>{m.uptime_str}</code>"
    )


def get_top_processes(limit: int = 5) -> str:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_percent", "cpu_percent"]):
        try:
            procs.append(p.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    top_ram = sorted(procs, key=lambda x: x.get("memory_percent") or 0.0, reverse=True)[:limit]
    lines = [f"<b>Top {limit} Processes (RAM)</b>"]
    for idx, p in enumerate(top_ram, start=1):
        name = escape(str(p.get("name") or "unknown"))
        pid = p.get("pid")
        mem = p.get("memory_percent") or 0.0
        lines.append(f"{idx}. <code>{name}</code> (PID {pid}) — <code>{mem:.1f}%</code>")
    return "\n".join(lines)
