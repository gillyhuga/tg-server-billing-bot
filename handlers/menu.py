"""Interactive Telegram InlineKeyboard menus and guided configuration flows (Indonesian UI)."""

import asyncio
from html import escape
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import Config
from handlers.auth import admin_only
from providers.gcp_billing import GCPBillingProvider
from providers.oci_billing import OCIBillingProvider
from providers.remote_agent import (
    RemoteAgentError,
    fetch_remote_security,
    fetch_remote_status,
    fetch_remote_top,
    ping_agent,
)
from providers.security import FirewallManager
from providers.server import format_server_status, get_server_metrics, get_top_processes
from storage.state import RuntimeSettings, ServerRegistry

SEP = "\n\n───────────────\n\n"


def build_main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📊 Status Server", callback_data="menu:status"),
                InlineKeyboardButton("🔝 Proses Teratas", callback_data="menu:top"),
            ],
            [
                InlineKeyboardButton("💰 Laporan Biaya", callback_data="menu:billing"),
                InlineKeyboardButton("🛡️ Keamanan & IP", callback_data="menu:security"),
            ],
            [
                InlineKeyboardButton("🖥️ Kelola Server", callback_data="menu:servers"),
                InlineKeyboardButton("⚙️ Pengaturan", callback_data="menu:settings"),
            ],
        ]
    )


def build_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="menu:main")]]
    )


def build_servers_keyboard(registry: ServerRegistry) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("➕ Tambah Server Baru", callback_data="menu:add_server")],
        [InlineKeyboardButton("🔄 Tes Koneksi Semua Server", callback_data="menu:test_servers")],
    ]
    for srv in registry.list_servers():
        rows.append(
            [InlineKeyboardButton(f"🗑️ Hapus: {srv.name}", callback_data=f"menu:del_server:{srv.name}")]
        )
    rows.append([InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def build_settings_keyboard(settings: RuntimeSettings) -> InlineKeyboardMarkup:
    cpu = int(settings.get("cpu_threshold", 85))
    ram = int(settings.get("ram_threshold", 85))
    disk = int(settings.get("disk_threshold", 90))
    gcp = "Aktif" if settings.get("gcp_enabled", False) else "Nonaktif"
    oci = "Aktif" if settings.get("oci_enabled", False) else "Nonaktif"
    ssh_login = "Aktif" if settings.get("security_alert_ssh_login", True) else "Nonaktif"
    auto_sd = "Aktif" if settings.get("billing_autoshutdown_enabled", True) else "Nonaktif"
    gcp_lim = float(settings.get("gcp_billing_limit", 1.0))
    oci_lim = float(settings.get("oci_billing_limit", 1.0))

    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"🎯 Batas CPU: {cpu}%", callback_data="menu:set_thr:cpu_threshold"),
                InlineKeyboardButton(f"🎯 Batas RAM: {ram}%", callback_data="menu:set_thr:ram_threshold"),
            ],
            [
                InlineKeyboardButton(f"🎯 Batas Penyimpanan: {disk}%", callback_data="menu:set_thr:disk_threshold"),
            ],
            [
                InlineKeyboardButton(f"☁️ Biaya GCP: {gcp}", callback_data="menu:toggle:gcp_enabled"),
                InlineKeyboardButton(f"🔴 Biaya OCI: {oci}", callback_data="menu:toggle:oci_enabled"),
            ],
            [
                InlineKeyboardButton(f"💵 Batas GCP: ${gcp_lim:g}", callback_data="menu:set_blimit:gcp_billing_limit"),
                InlineKeyboardButton(f"💵 Batas OCI: ${oci_lim:g}", callback_data="menu:set_blimit:oci_billing_limit"),
            ],
            [
                InlineKeyboardButton(
                    f"🛑 Mati Otomatis Biaya: {auto_sd}",
                    callback_data="menu:toggle:billing_autoshutdown_enabled",
                ),
            ],
            [
                InlineKeyboardButton(
                    f"🔑 Notif Login SSH: {ssh_login}",
                    callback_data="menu:toggle:security_alert_ssh_login",
                ),
            ],
            [InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="menu:main")],
        ]
    )


def format_main_menu_text(cfg: Config, registry: ServerRegistry) -> str:
    remote_count = len(registry.list_servers())
    return (
        f"<b>🎛️ Menu Pemantauan &amp; Keamanan Server</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"• <b>Server Utama:</b> <code>{escape(cfg.server_name)}</code> ({escape(cfg.cloud_provider)})\n"
        f"• <b>Server Tambahan Terdaftar:</b> <code>{remote_count}</code>\n\n"
        "Silakan pilih menu di bawah ini:"
    )


async def collect_all_status(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    local_metrics = await asyncio.to_thread(get_server_metrics, cfg.disk_path)
    sections = [format_server_status(f"{cfg.server_name} (Utama)", local_metrics)]

    for srv in registry.list_servers():
        try:
            remote_html = await asyncio.to_thread(fetch_remote_status, srv)
            sections.append(remote_html)
        except RemoteAgentError as exc:
            sections.append(
                f"<b>📊 Status Server: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <b>Kondisi:</b> 🔴 <b>TIDAK TERJANGKAU</b>\n"
                f"• <b>Keterangan:</b> <code>{escape(str(exc))}</code>"
            )

    return SEP.join(sections)


async def collect_all_top(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    local_top = await asyncio.to_thread(get_top_processes, 5)
    sections = [f"<b>🖥️ {escape(cfg.server_name)} (Utama)</b>\n━━━━━━━━━━━━━━━\n{local_top}"]

    for srv in registry.list_servers():
        try:
            remote_html = await asyncio.to_thread(fetch_remote_top, srv)
            sections.append(remote_html)
        except RemoteAgentError as exc:
            sections.append(
                f"<b>🖥️ {escape(srv.name)}</b>\n━━━━━━━━━━━━━━━\n• Gagal mengambil daftar proses: <code>{escape(str(exc))}</code>"
            )

    return SEP.join(sections)


async def collect_all_billing(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]

    providers = []
    if settings.get("gcp_enabled", cfg.gcp_enabled):
        providers.append(GCPBillingProvider(cfg.gcp_key_path, cfg.gcp_billing_table))
    if settings.get("oci_enabled", cfg.oci_enabled):
        providers.append(OCIBillingProvider(cfg.oci_config_path, cfg.oci_tenancy_ocid))

    if not providers:
        return (
            "<b>💰 Laporan Biaya</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Belum ada penyedia cloud yang diaktifkan.\n"
            "Aktifkan lewat menu <b>⚙️ Pengaturan</b> → <b>Biaya GCP</b> / <b>Biaya OCI</b>."
        )

    sections = []
    for provider in providers:
        try:
            summary = await asyncio.to_thread(provider.get_monthly_summary)
            limit_key = f"{provider.key}_billing_limit"
            limit_val = float(settings.get(limit_key, 1.0)) if settings.get("billing_autoshutdown_enabled", True) else None
            sections.append(summary.format_html(limit_amount=limit_val))
        except Exception as exc:
            sections.append(
                f"<b>💰 Gagal Memuat Biaya {escape(provider.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<code>{escape(str(exc))}</code>"
            )
    return SEP.join(sections)


async def collect_all_security(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    sections = []
    if cfg.security_enabled and fw:
        blocked = fw.list_blocked()
        whitelist = fw.list_whitelist()
        ssh_alert = "Aktif" if settings.get("security_alert_ssh_login", True) else "Nonaktif"
        lines = [
            f"<b>🛡️ Status Keamanan: {escape(cfg.server_name)} (Utama)</b>",
            "━━━━━━━━━━━━━━━",
            f"• <b>Cloud:</b> <code>{escape(cfg.cloud_provider)}</code>",
            f"• <b>Blokir Otomatis:</b> <code>{cfg.security_max_attempts}x gagal / {cfg.security_window_sec} detik</code>",
            f"• <b>Notif Login SSH:</b> <code>{ssh_alert}</code>",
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
        sections.append("\n".join(lines))
    else:
        sections.append(f"<b>🛡️ Keamanan ({escape(cfg.server_name)}):</b> Nonaktif.")

    for srv in registry.list_servers():
        try:
            remote_html = await asyncio.to_thread(fetch_remote_security, srv)
            sections.append(remote_html)
        except RemoteAgentError as exc:
            sections.append(
                f"<b>🛡️ Status Keamanan: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• 🔴 Tidak terjangkau: <code>{escape(str(exc))}</code>"
            )

    footer = (
        "<b>Perintah Cepat Keamanan:</b>\n"
        "• <code>/block &lt;IP&gt; [alasan]</code> — Blokir IP\n"
        "• <code>/unblock &lt;IP&gt;</code> — Buka blokir IP\n"
        "• <code>/whitelist &lt;IP&gt;</code> — Tambah ke daftar putih"
    )
    return SEP.join(sections) + "\n\n" + footer


def format_servers_text(cfg: Config, registry: ServerRegistry) -> str:
    servers = registry.list_servers()
    lines = [
        "<b>🖥️ Kelola Daftar Server</b>",
        "━━━━━━━━━━━━━━━",
        f"• <b>{escape(cfg.server_name)}</b> — Server Utama (Lokal)",
    ]
    if servers:
        for srv in servers:
            lines.append(f"• <b>{escape(srv.name)}</b> — <code>{escape(srv.url)}</code>")
    else:
        lines.append("\nBelum ada server tambahan terdaftar. Tekan <b>➕ Tambah Server Baru</b> di bawah.")
    return "\n".join(lines)


@admin_only
async def handle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()

    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    data = query.data

    if data == "menu:main":
        context.user_data.pop("pending_action", None)
        await query.edit_message_text(
            format_main_menu_text(cfg, registry),
            reply_markup=build_main_menu_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "menu:status":
        await query.edit_message_text("⏳ Sedang mengambil status semua server...")
        text = await collect_all_status(context)
        await query.edit_message_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:top":
        await query.edit_message_text("⏳ Sedang mengambil daftar proses teratas...")
        text = await collect_all_top(context)
        await query.edit_message_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:billing":
        await query.edit_message_text("⏳ Sedang mengambil laporan biaya cloud...")
        text = await collect_all_billing(context)
        await query.edit_message_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:security":
        await query.edit_message_text("⏳ Sedang mengambil status keamanan semua server...")
        text = await collect_all_security(context)
        await query.edit_message_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:servers":
        context.user_data.pop("pending_action", None)
        await query.edit_message_text(
            format_servers_text(cfg, registry),
            reply_markup=build_servers_keyboard(registry),
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "menu:add_server":
        context.user_data["pending_action"] = {"type": "add_server"}
        await query.edit_message_text(
            "<b>➕ Tambah Server Baru</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Kirim 1 pesan dengan format:\n"
            "<code>NamaServer | http://IP_SERVER:9100 | KODE_RAHASIA</code>\n\n"
            "Contoh:\n"
            "<code>Oracle-Cloud | http://100.64.0.2:9100 | rahasia123</code>\n\n"
            "<i>Pesan berisi kode rahasia akan otomatis dihapus dari chat setelah tersimpan.</i>\n"
            "Kirim /cancel untuk membatalkan.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("❌ Batal", callback_data="menu:servers")]]
            ),
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("menu:del_server:"):
        target_name = data.split("menu:del_server:", 1)[1]
        registry.remove(target_name)
        await query.edit_message_text(
            f"✅ Server <b>{escape(target_name)}</b> berhasil dihapus.\n\n" + format_servers_text(cfg, registry),
            reply_markup=build_servers_keyboard(registry),
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "menu:test_servers":
        servers = registry.list_servers()
        if not servers:
            await query.edit_message_text(
                "Belum ada server tambahan untuk dites.",
                reply_markup=build_servers_keyboard(registry),
                parse_mode=ParseMode.HTML,
            )
            return

        await query.edit_message_text("⏳ Mengetes koneksi ke semua server...")
        lines = ["<b>🔄 Hasil Tes Koneksi Server</b>", "━━━━━━━━━━━━━━━"]
        for srv in servers:
            ok, info = await asyncio.to_thread(ping_agent, srv)
            if ok:
                lines.append(f"• 🟢 <b>{escape(srv.name)}</b> — Aktif ({escape(info)})")
            else:
                lines.append(f"• 🔴 <b>{escape(srv.name)}</b> — Tidak Terjangkau (<code>{escape(info)}</code>)")
        await query.edit_message_text(
            "\n".join(lines),
            reply_markup=build_servers_keyboard(registry),
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "menu:settings":
        context.user_data.pop("pending_action", None)
        await query.edit_message_text(
            "<b>⚙️ Pengaturan Bot</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Tekan tombol di bawah untuk mengubah batas peringatan atau mengaktifkan/menonaktifkan fitur:",
            reply_markup=build_settings_keyboard(settings),
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("menu:toggle:"):
        key = data.split("menu:toggle:", 1)[1]
        if key in {"gcp_enabled", "oci_enabled", "security_alert_ssh_login", "billing_autoshutdown_enabled"}:
            new_val = settings.toggle(key)
            if key == "security_alert_ssh_login":
                monitor = context.application.bot_data.get("auth_monitor")
                if monitor:
                    monitor.set_alert_ssh_login(new_val)
        await query.edit_message_text(
            "<b>⚙️ Pengaturan Bot</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "✅ Pengaturan berhasil diperbarui!",
            reply_markup=build_settings_keyboard(settings),
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("menu:set_thr:"):
        metric_key = data.split("menu:set_thr:", 1)[1]
        labels = {
            "cpu_threshold": "CPU",
            "ram_threshold": "RAM",
            "disk_threshold": "Penyimpanan",
        }
        label = labels.get(metric_key, metric_key)
        context.user_data["pending_action"] = {"type": "set_threshold", "key": metric_key, "label": label}
        await query.edit_message_text(
            f"<b>🎯 Ubah Batas Peringatan {label}</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Kirim angka persentase baru (10 sampai 99), contoh: <code>80</code>\n"
            "Kirim /cancel untuk membatalkan.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("❌ Batal", callback_data="menu:settings")]]
            ),
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("menu:set_blimit:"):
        limit_key = data.split("menu:set_blimit:", 1)[1]
        label = "GCP" if "gcp" in limit_key else "OCI"
        context.user_data["pending_action"] = {"type": "set_billing_limit", "key": limit_key, "label": label}
        await query.edit_message_text(
            f"<b>💵 Ubah Batas Mati Otomatis Biaya ({label})</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Kirim angka batas tagihan bersih (dalam USD, misal <code>1</code>, <code>2.5</code>, atau <code>5</code>).\n"
            "Kirim <code>0</code> untuk menonaktifkan batas cloud ini.\n"
            "Kirim /cancel untuk membatalkan.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("❌ Batal", callback_data="menu:settings")]]
            ),
            parse_mode=ParseMode.HTML,
        )


@admin_only
async def handle_pending_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.user_data.get("pending_action")
    if not pending or not update.message or not update.message.text:
        return

    text = update.message.text.strip()
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]

    action_type = pending.get("type")

    if action_type == "add_server":
        parts = [p.strip() for p in text.split("|")]
        if len(parts) != 3 or not all(parts):
            await update.message.reply_text(
                "Format tidak sesuai. Gunakan:\n"
                "<code>NamaServer | http://IP:9100 | KODE_RAHASIA</code>\n"
                "Atau kirim /cancel untuk membatalkan.",
                parse_mode=ParseMode.HTML,
            )
            return

        name, url, secret = parts
        try:
            await update.message.delete()
        except Exception:
            pass

        srv = registry.add(name, url, secret)
        context.user_data.pop("pending_action", None)

        ok, info = await asyncio.to_thread(ping_agent, srv)
        conn_line = (
            f"🟢 Terhubung (<code>{escape(info)}</code>)"
            if ok
            else f"⚠️ Tersimpan, namun tes koneksi gagal: <code>{escape(info)}</code>"
        )
        await context.bot.send_message(
            chat_id=cfg.admin_id,
            text=(
                f"<b>✅ Server Ditambahkan: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <b>Alamat:</b> <code>{escape(srv.url)}</code>\n"
                f"• <b>Status:</b> {conn_line}\n"
                "<i>(Pesan berisi kode rahasia sudah otomatis dihapus dari chat)</i>"
            ),
            reply_markup=build_servers_keyboard(registry),
            parse_mode=ParseMode.HTML,
        )
        return

    if action_type == "set_threshold":
        key = pending["key"]
        label = pending["label"]
        try:
            val = float(text)
            if not (10 <= val <= 99):
                raise ValueError
        except ValueError:
            await update.message.reply_text(
                "Masukkan angka antara <code>10</code> sampai <code>99</code> (contoh: <code>80</code>).",
                parse_mode=ParseMode.HTML,
            )
            return

        settings.set(key, val)
        context.user_data.pop("pending_action", None)
        await update.message.reply_text(
            f"✅ Batas peringatan <b>{escape(label)}</b> diubah menjadi <code>{val:.0f}%</code>.",
            reply_markup=build_settings_keyboard(settings),
            parse_mode=ParseMode.HTML,
        )
        return

    if action_type == "set_billing_limit":
        key = pending["key"]
        label = pending["label"]
        try:
            val = float(text.replace(",", "."))
            if val < 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text(
                "Masukkan angka valid ≥ 0 (contoh: <code>1</code>, <code>2.5</code>, atau <code>5</code>).",
                parse_mode=ParseMode.HTML,
            )
            return

        settings.set(key, val)
        context.user_data.pop("pending_action", None)
        desc = "Dinonaktifkan (0)" if val == 0 else f"${val:,.2f}"
        await update.message.reply_text(
            f"✅ Batas mati otomatis biaya <b>{escape(label)}</b> diubah menjadi <code>{desc}</code>.",
            reply_markup=build_settings_keyboard(settings),
            parse_mode=ParseMode.HTML,
        )
