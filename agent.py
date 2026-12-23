"""Lightweight HTTP Agent mode for remote servers (e.g. Server 1 Oracle Cloud).

Runs without Telegram polling (no getUpdates conflict), serves authenticated HTTP endpoints
for the Master bot, and sends direct Telegram alerts (sendMessage) for local security/resource events.
"""

import hmac
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import threading
import time
import urllib.request

from config import Config
from providers.security import AuthLogMonitor, FirewallManager, lookup_ip_source
from providers.server import format_server_status, get_server_metrics, get_top_processes

logger = logging.getLogger(__name__)


def send_telegram_html(bot_token: str, admin_id: int, html_text: str) -> None:
    """Send a one-way notification directly via Telegram Bot API (safe alongside Master polling)."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": admin_id,
            "text": html_text,
            "parse_mode": "HTML",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8):
            pass
    except Exception as exc:
        logger.warning("Failed to send direct Telegram alert from agent: %s", exc)


def format_security_html(cfg: Config, fw: FirewallManager | None) -> str:
    if not cfg.security_enabled or not fw:
        return f"<b>🛡️ Keamanan ({escape(cfg.server_name)}):</b> Nonaktif."

    blocked = fw.list_blocked()
    whitelist = fw.list_whitelist()
    lines = [
        f"<b>🛡️ Status Keamanan: {escape(cfg.server_name)}</b>",
        "━━━━━━━━━━━━━━━",
        f"• <b>Cloud:</b> <code>{escape(cfg.cloud_provider)}</code>",
        f"• <b>Blokir Otomatis:</b> <code>{cfg.security_max_attempts}x gagal / {cfg.security_window_sec} detik</code>",
        f"• <b>Total IP Diblokir:</b> <code>{len(blocked)}</code>",
        f"• <b>Daftar Putih:</b> <code>{escape(', '.join(whitelist))}</code>",
    ]
    if blocked:
        lines.append("")
        lines.append("<b>Daftar IP Diblokir (maks. 10 terbaru):</b>")
        for ip, info in reversed(list(blocked.items())[-10:]):
            origin = escape(str(info.get("origin", "-")))
            reason = escape(str(info.get("reason", "-")))
            when = escape(str(info.get("blocked_at", "-")))
            lines.append(f"• <code>{escape(ip)}</code>\n  └ Asal: {origin}\n  └ Alasan: {reason} ({when})")
    else:
        lines.append("• Belum ada IP yang diblokir.")
    return "\n".join(lines)


def _security_loop(cfg: Config, monitor: AuthLogMonitor) -> None:
    while True:
        try:
            events = monitor.poll_events()
            for ev in events:
                if ev.kind == "blocked":
                    status_line = (
                        "Diblokir Otomatis (<code>iptables DROP</code>)"
                        if ev.blocked_ok
                        else f"Gagal Blokir (<code>{escape(ev.block_error)}</code>)"
                    )
                    text = (
                        f"<b>🛡️🚫 KEAMANAN — BLOKIR OTOMATIS</b>\n"
                        f"━━━━━━━━━━━━━━━\n"
                        f"• <b>Server Target:</b> {escape(cfg.server_name)} (<code>{escape(cfg.cloud_provider)}</code>)\n"
                        f"• <b>IP Penyerang:</b> <code>{escape(ev.ip)}</code>\n"
                        f"• <b>Sumber Penyerang:</b> {escape(ev.ip_origin)}\n"
                        f"• <b>Layanan:</b> <code>{escape(ev.source_service)}</code>\n"
                        f"• <b>Jenis Serangan:</b> {escape(ev.details)} (<code>{ev.attempts}x</code> percobaan)\n"
                        f"• <b>Pengguna Target:</b> <code>{escape(ev.target_user)}</code>\n"
                        f"• <b>Tindakan:</b> {status_line}\n\n"
                        f"Jika salah blokir, kirim: <code>/unblock {escape(ev.ip)}</code>"
                    )
                    send_telegram_html(cfg.bot_token, cfg.admin_id, text)
                elif ev.kind == "ssh_login":
                    text = (
                        f"<b>🔑👤 LOGIN SSH TERDETEKSI</b>\n"
                        f"━━━━━━━━━━━━━━━\n"
                        f"• <b>Server Target:</b> {escape(cfg.server_name)} (<code>{escape(cfg.cloud_provider)}</code>)\n"
                        f"• <b>Pengguna:</b> <code>{escape(ev.target_user)}</code>\n"
                        f"• <b>IP Masuk:</b> <code>{escape(ev.ip)}</code>\n"
                        f"• <b>Sumber IP:</b> {escape(ev.ip_origin)}\n"
                        f"• <b>Layanan:</b> <code>{escape(ev.source_service)}</code> ({escape(ev.details)})\n\n"
                        f"Jika bukan kamu, segera blokir: <code>/block {escape(ev.ip)} Akses Tidak Sah</code>"
                    )
                    send_telegram_html(cfg.bot_token, cfg.admin_id, text)
        except Exception as exc:
            logger.warning("Agent security loop error: %s", exc)
        time.sleep(cfg.security_check_interval_sec)


def _resource_loop(cfg: Config) -> None:
    last_alert = 0.0
    time.sleep(20)
    while True:
        try:
            m = get_server_metrics(cfg.disk_path)
            warnings = []
            if m.cpu_pct >= cfg.cpu_threshold:
                warnings.append(f"CPU tinggi: {m.cpu_pct:.1f}% (batas {cfg.cpu_threshold:.0f}%)")
            if m.ram_pct >= cfg.ram_threshold:
                warnings.append(f"RAM tinggi: {m.ram_pct:.1f}% (batas {cfg.ram_threshold:.0f}%)")
            if m.disk_pct >= cfg.disk_threshold:
                warnings.append(f"Penyimpanan hampir penuh: {m.disk_pct:.1f}% (batas {cfg.disk_threshold:.0f}%)")

            now = time.time()
            if warnings and (now - last_alert >= cfg.alert_cooldown_sec):
                last_alert = now
                text = (
                    f"<b>🔥📊 PERINGATAN SUMBER DAYA — {escape(cfg.server_name)}</b>\n"
                    f"━━━━━━━━━━━━━━━\n"
                    f"• <b>Cloud:</b> <code>{escape(cfg.cloud_provider)}</code>\n"
                    + "\n".join(f"• {escape(w)}" for w in warnings)
                    + "\n\n"
                    + format_server_status(cfg.server_name, m)
                )
                send_telegram_html(cfg.bot_token, cfg.admin_id, text)
        except Exception as exc:
            logger.warning("Agent resource loop error: %s", exc)
        time.sleep(cfg.alert_interval_sec)


def run_agent(cfg: Config) -> None:
    firewall: FirewallManager | None = None
    if cfg.security_enabled:
        firewall = FirewallManager(cfg.security_state_path, cfg.security_whitelist_ips)
        monitor = AuthLogMonitor(
            log_path=cfg.auth_log_path,
            firewall=firewall,
            max_attempts=cfg.security_max_attempts,
            window_sec=cfg.security_window_sec,
            alert_ssh_login=cfg.security_alert_ssh_login,
        )
        threading.Thread(target=_security_loop, args=(cfg, monitor), daemon=True).start()

    threading.Thread(target=_resource_loop, args=(cfg,), daemon=True).start()

    class AgentHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            # Keep container logs quiet; only warnings/errors are logged
            return

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _check_auth(self) -> bool:
            provided = self.headers.get("X-Agent-Secret", "")
            if not hmac.compare_digest(provided, cfg.agent_secret):
                self._send_json(401, {"ok": False, "error": "Unauthorized"})
                return False
            return True

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="ignore")
            return json.loads(raw) if raw else {}

        def do_GET(self) -> None:
            if not self._check_auth():
                return
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "server_name": cfg.server_name,
                        "cloud_provider": cfg.cloud_provider,
                    },
                )
            elif self.path == "/status":
                m = get_server_metrics(cfg.disk_path)
                self._send_json(200, {"ok": True, "html": format_server_status(cfg.server_name, m)})
            elif self.path == "/top":
                self._send_json(200, {"ok": True, "html": f"<b>{escape(cfg.server_name)}</b>\n{get_top_processes(5)}"})
            elif self.path == "/security":
                self._send_json(200, {"ok": True, "html": format_security_html(cfg, firewall)})
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            if not self._check_auth():
                return
            data = self._read_json()
            if self.path == "/shutdown":
                from providers.power import schedule_graceful_shutdown
                reason = str(data.get("reason", "Billing Guard")).strip()
                schedule_graceful_shutdown(delay_sec=3, reason=reason)
                self._send_json(
                    200,
                    {"ok": True, "message": f"Graceful shutdown dimulai di {cfg.server_name} (3 detik)."},
                )
                return
            if not firewall:
                self._send_json(400, {"ok": False, "message": "Security module nonaktif di agent ini."})
                return
            ip = str(data.get("ip", "")).strip()
            if self.path == "/block":
                reason = str(data.get("reason", "")).strip() or "Blokir via Master Bot"
                origin = lookup_ip_source(ip)
                ok, msg = firewall.block_ip(ip, reason, "Master Telegram", origin)
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/unblock":
                ok, msg = firewall.unblock_ip(ip)
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/whitelist":
                ok, msg = firewall.add_whitelist(ip)
                self._send_json(200, {"ok": ok, "message": msg})
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

    server = ThreadingHTTPServer((cfg.agent_host, cfg.agent_port), AgentHandler)
    logger.info("Agent '%s' listening on %s:%d (security=%s)", cfg.server_name, cfg.agent_host, cfg.agent_port, cfg.security_enabled)
    server.serve_forever()
