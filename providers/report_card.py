"""Telegram Dark-Mode PNG Daily Report Card renderer using Pillow."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import os
from PIL import Image, ImageDraw, ImageFont

# Telegram Dark Mode palette
BG_COLOR = (23, 33, 43)           # #17212b
CARD_BG = (30, 43, 56)            # #1e2b38
HEADER_BG = (38, 53, 69)          # #263545
BORDER_COLOR = (50, 68, 88)       # #324458
TEXT_PRIMARY = (241, 245, 249)    # #f1f5f9
TEXT_MUTED = (148, 163, 184)      # #94a3b8
ACCENT_BLUE = (96, 165, 250)      # #60a5fa
GREEN_BG = (20, 53, 39)           # #143527
GREEN_TXT = (74, 222, 128)        # #4ade80
AMBER_BG = (59, 42, 20)           # #3b2a14
AMBER_TXT = (251, 191, 36)        # #fbbf24
RED_BG = (63, 29, 36)             # #3f1d24
RED_TXT = (248, 113, 113)         # #f87171

W = 920
PAD = 36
ROW_H = 44
TABLE_HDR_H = 42


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0]


def _draw_table(
    draw: ImageDraw.ImageDraw,
    y: int,
    title: str,
    headers: list[str],
    rows: list[list[tuple[str, tuple[int, int, int] | None]]],
    col_ratios: list[float],
    align_right: list[bool],
    f_section,
    f_hdr,
    f_cell,
    f_cell_b,
) -> int:
    # Section title
    draw.text((PAD, y), title, fill=TEXT_MUTED, font=f_section)
    y += 30

    table_w = W - (PAD * 2)
    table_h = TABLE_HDR_H + max(1, len(rows)) * ROW_H

    # Rounded table container
    draw.rounded_rectangle(
        (PAD, y, PAD + table_w, y + table_h),
        radius=12,
        fill=CARD_BG,
        outline=BORDER_COLOR,
        width=1,
    )
    # Header bar
    draw.rounded_rectangle(
        (PAD, y, PAD + table_w, y + TABLE_HDR_H),
        radius=12,
        fill=HEADER_BG,
    )
    # Square off bottom corners of header bar
    draw.rectangle(
        (PAD + 1, y + TABLE_HDR_H - 12, PAD + table_w - 1, y + TABLE_HDR_H),
        fill=HEADER_BG,
    )
    draw.line((PAD, y + TABLE_HDR_H, PAD + table_w, y + TABLE_HDR_H), fill=BORDER_COLOR, width=1)

    # Column x positions
    col_xs = [PAD]
    for r in col_ratios[:-1]:
        col_xs.append(col_xs[-1] + int(table_w * r))
    col_widths = [int(table_w * r) for r in col_ratios]

    # Draw headers
    for idx, h_text in enumerate(headers):
        cx = col_xs[idx]
        cw = col_widths[idx]
        tw = _text_width(draw, h_text, f_hdr)
        tx = (cx + cw - tw - 16) if align_right[idx] else (cx + 16)
        draw.text((tx, y + 12), h_text, fill=TEXT_MUTED, font=f_hdr)

    cur_y = y + TABLE_HDR_H
    if not rows:
        draw.text((PAD + 16, cur_y + 12), "No data available", fill=TEXT_MUTED, font=f_cell)
        return y + table_h + 26

    for r_idx, row in enumerate(rows):
        if r_idx > 0:
            draw.line((PAD + 12, cur_y, PAD + table_w - 12, cur_y), fill=BORDER_COLOR, width=1)
        for c_idx, (val, color) in enumerate(row):
            cx = col_xs[c_idx]
            cw = col_widths[c_idx]
            font = f_cell_b if c_idx == 0 else f_cell
            fill = color or TEXT_PRIMARY
            text_val = val
            # Truncate gently if too long for column
            while len(text_val) > 4 and _text_width(draw, text_val, font) > (cw - 24):
                text_val = text_val[:-2] + "…"
            tw = _text_width(draw, text_val, font)
            tx = (cx + cw - tw - 16) if align_right[c_idx] else (cx + 16)
            draw.text((tx, cur_y + 12), text_val, fill=fill, font=font)
        cur_y += ROW_H

    return y + table_h + 26


def render_daily_report_png(
    billing_rows: list[tuple[str, str, str, str, bool]],  # (Provider, MTD, Est, Status, is_ok)
    server_rows: list[tuple[str, str, str, str, str, bool]],  # (Server, CPU, RAM, Disk, Idle7d, is_idle_risk)
    oci_quota_rows: list[tuple[str, str, str, str]] | None = None,
    all_free_safe: bool = True,
    badge_text: str = "ALWAYS FREE SAFE · $0/MO",
) -> BytesIO:
    """Render a crisp Telegram Dark-Mode PNG report card and return a BytesIO PNG stream."""
    f_title = _load_font(28, bold=True)
    f_sub = _load_font(16, bold=False)
    f_badge = _load_font(15, bold=True)
    f_section = _load_font(16, bold=True)
    f_hdr = _load_font(15, bold=True)
    f_cell = _load_font(16, bold=False)
    f_cell_b = _load_font(16, bold=True)
    f_footer = _load_font(13, bold=False)

    # Calculate total image height dynamically
    header_h = 132
    t1_h = 30 + TABLE_HDR_H + max(1, len(billing_rows)) * ROW_H + 26
    t2_h = 30 + TABLE_HDR_H + max(1, len(server_rows)) * ROW_H + 26
    t3_h = (30 + TABLE_HDR_H + len(oci_quota_rows) * ROW_H + 26) if oci_quota_rows else 0
    footer_h = 36
    total_h = PAD + header_h + t1_h + t2_h + t3_h + footer_h + PAD

    img = Image.new("RGB", (W, total_h), BG_COLOR)
    draw = ImageDraw.Draw(img)

    y = PAD
    # Title & WIB timestamp
    wib_now = datetime.now(timezone.utc) + timedelta(hours=7)
    date_str = wib_now.strftime("%d %b %Y · %H:%M WIB")
    draw.text((PAD, y), "Daily Report · Cloud & Servers", fill=TEXT_PRIMARY, font=f_title)
    draw.text((PAD, y + 38), date_str, fill=TEXT_MUTED, font=f_sub)

    # Status pill badge
    pill_y = y + 72
    pill_bg = GREEN_BG if all_free_safe else AMBER_BG
    pill_fg = GREEN_TXT if all_free_safe else AMBER_TXT
    bw = _text_width(draw, badge_text, f_badge) + 28
    draw.rounded_rectangle((PAD, pill_y, PAD + bw, pill_y + 34), radius=10, fill=pill_bg)
    draw.text((PAD + 14, pill_y + 8), badge_text, fill=pill_fg, font=f_badge)

    y = PAD + header_h

    # Table 1: Billing & Always Free Status
    t1_data = [
        [
            (prov, TEXT_PRIMARY),
            (mtd, TEXT_PRIMARY),
            (est, TEXT_MUTED),
            (status, GREEN_TXT if is_ok else AMBER_TXT),
        ]
        for prov, mtd, est, status, is_ok in billing_rows
    ]
    y = _draw_table(
        draw,
        y,
        "Billing & Always Free Status",
        ["Provider", "Net (MTD)", "Est. Month-End", "Status"],
        t1_data,
        col_ratios=[0.30, 0.24, 0.24, 0.22],
        align_right=[False, True, True, True],
        f_section=f_section,
        f_hdr=f_hdr,
        f_cell=f_cell,
        f_cell_b=f_cell_b,
    )

    # Table 2: 24h Usage (Avg / Peak) & 7d Idle
    t2_data = [
        [
            (srv, TEXT_PRIMARY),
            (cpu, TEXT_PRIMARY),
            (ram, TEXT_PRIMARY),
            (disk, TEXT_PRIMARY),
            (idle_str, AMBER_TXT if idle_risk else GREEN_TXT),
        ]
        for srv, cpu, ram, disk, idle_str, idle_risk in server_rows
    ]
    y = _draw_table(
        draw,
        y,
        "24h Usage (Avg / Peak) & 7d Idle",
        ["Server", "CPU", "RAM", "Disk", "Idle 7d"],
        t2_data,
        col_ratios=[0.24, 0.18, 0.18, 0.22, 0.18],
        align_right=[False, True, True, True, True],
        f_section=f_section,
        f_hdr=f_hdr,
        f_cell=f_cell,
        f_cell_b=f_cell_b,
    )

    # Table 3: OCI Always Free Quota (if OCI enabled)
    if oci_quota_rows:
        t3_data = [
            [
                (res, TEXT_PRIMARY),
                (used, TEXT_PRIMARY),
                (lim, TEXT_MUTED),
                (pct, ACCENT_BLUE),
            ]
            for res, used, lim, pct in oci_quota_rows
        ]
        y = _draw_table(
            draw,
            y,
            "OCI Always Free Quota (Live & MTD)",
            ["Resource", "Used", "Limit", "Usage"],
            t3_data,
            col_ratios=[0.36, 0.24, 0.24, 0.16],
            align_right=[False, True, True, True],
            f_section=f_section,
            f_hdr=f_hdr,
            f_cell=f_cell,
            f_cell_b=f_cell_b,
        )

    # Footer
    draw.text((PAD, y + 4), "tg-server-billing-bot · Automated Cloud & Server Monitor", fill=TEXT_MUTED, font=f_footer)

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf
