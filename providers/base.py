"""Base interfaces and data models for cloud billing providers (minimalist English UI)."""

from abc import ABC, abstractmethod
import calendar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape


@dataclass
class BillingItem:
    service_name: str
    amount: float  # net cost MTD
    gross_amount: float | None = None  # gross cost MTD (before credits/free tier)


@dataclass
class BillingSummary:
    provider_name: str
    provider_key: str  # "gcp" or "oci"
    currency: str
    net_cost: float
    gross_cost: float | None = None
    credits: float | None = None
    items: list[BillingItem] = field(default_factory=list)
    credit_items: list[BillingItem] = field(default_factory=list)
    note: str | None = None

    @property
    def exceeds_free_tier(self) -> bool:
        return self.net_cost > 0.01

    def estimate_month_end(self, now: datetime | None = None) -> tuple[float, float, int, int]:
        """Return (daily_avg_net, estimated_month_end_net, current_day, days_in_month)."""
        dt = now or datetime.now(timezone.utc)
        days_in_month = calendar.monthrange(dt.year, dt.month)[1]
        current_day = max(1, dt.day)
        daily_avg = self.net_cost / current_day
        est_total = daily_avg * days_in_month
        return daily_avg, est_total, current_day, days_in_month

    def format_html(self, limit_amount: float | None = None) -> str:
        header = f"<b>Billing Report — {escape(self.provider_name)} (MTD)</b>"
        if self.note:
            return f"{header}\n━━━━━━━━━━━━━━━\n{escape(self.note)}"

        cur = escape(self.currency)
        if self.exceeds_free_tier:
            status_line = f"<b>OVER Free Tier / Credits</b> (<code>{self.net_cost:,.2f} {cur}</code>)"
        else:
            status_line = "<b>Within Free Tier / Credits</b> (<code>0.00</code>)"

        daily_avg, est_net, cur_day, total_days = self.estimate_month_end()
        ratio = total_days / cur_day

        lines = [header, "━━━━━━━━━━━━━━━", f"• <b>Status:</b> {status_line}"]
        if self.gross_cost is not None:
            est_gross = self.gross_cost * ratio
            lines.append(
                f"• <b>Gross Usage:</b> <code>{self.gross_cost:,.2f} {cur}</code> "
                f"(Est: <code>{est_gross:,.2f}</code>)"
            )
        if self.credits is not None:
            lines.append(f"• <b>Credits / Free Tier:</b> <code>{self.credits:,.2f} {cur}</code>")
        lines.append(f"• <b>Net Cost (MTD):</b> <code>{self.net_cost:,.2f} {cur}</code>")
        lines.append(f"• <b>Daily Avg (Net):</b> <code>{daily_avg:,.2f} {cur}/day</code>")
        lines.append(
            f"• <b>Est. Month-End (Net):</b> <code>{est_net:,.2f} {cur}</code> (day {cur_day}/{total_days})"
        )

        if limit_amount is not None and limit_amount > 0:
            lines.append(f"• <b>Auto-Shutdown Limit:</b> <code>{limit_amount:,.2f} {cur}</code>")

        if self.credit_items:
            lines.append("")
            lines.append("<b>Credits Breakdown:</b>")
            for c in self.credit_items:
                lines.append(f"• {escape(c.service_name)}: <code>{c.amount:,.2f} {cur}</code>")

        if self.items:
            lines.append("")
            lines.append("<b>Service Pricing &amp; Estimate (MTD → Est/mo):</b>")
            for item in self.items:
                est_item_net = item.amount * ratio
                if item.gross_amount is not None and abs(item.gross_amount - item.amount) >= 0.01:
                    est_item_gross = item.gross_amount * ratio
                    lines.append(
                        f"• {escape(item.service_name)}: "
                        f"Gross <code>{item.gross_amount:,.2f}</code> → <code>{est_item_gross:,.2f}</code> | "
                        f"Net <code>{item.amount:,.2f}</code> {cur}"
                    )
                else:
                    lines.append(
                        f"• {escape(item.service_name)}: "
                        f"<code>{item.amount:,.2f}</code> → <code>{est_item_net:,.2f} {cur}</code>"
                    )

        return "\n".join(lines)


class BillingProvider(ABC):
    """Abstract base class so GCP, OCI, or future cloud providers share one interface."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable provider name."""

    @property
    @abstractmethod
    def key(self) -> str:
        """Short identifier ('gcp' or 'oci')."""

    @abstractmethod
    def get_monthly_summary(self) -> BillingSummary:
        """Fetch current month billing summary."""
