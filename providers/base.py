"""Base interfaces and data models for cloud billing providers (minimalist English UI)."""

from abc import ABC, abstractmethod
import calendar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape


@dataclass
class BillingItem:
    service_name: str
    amount: float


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

        if self.exceeds_free_tier:
            status_line = f"<b>OVER Free Tier / Credits</b> (<code>{self.net_cost:,.2f} {escape(self.currency)}</code>)"
        else:
            status_line = "<b>Within Free Tier / Credits</b> (<code>0.00</code>)"

        daily_avg, est_month_end, cur_day, total_days = self.estimate_month_end()

        lines = [header, "━━━━━━━━━━━━━━━", f"• <b>Status:</b> {status_line}"]
        if self.gross_cost is not None:
            lines.append(f"• <b>Gross Usage:</b> <code>{self.gross_cost:,.2f} {escape(self.currency)}</code>")
        if self.credits is not None:
            lines.append(f"• <b>Credits / Free Tier:</b> <code>{self.credits:,.2f} {escape(self.currency)}</code>")
        lines.append(f"• <b>Net Cost (MTD):</b> <code>{self.net_cost:,.2f} {escape(self.currency)}</code>")
        lines.append(f"• <b>Daily Avg:</b> <code>{daily_avg:,.2f} {escape(self.currency)}/day</code>")
        lines.append(
            f"• <b>Est. Month-End:</b> <code>{est_month_end:,.2f} {escape(self.currency)}</code> (day {cur_day}/{total_days})"
        )

        if limit_amount is not None and limit_amount > 0:
            lines.append(f"• <b>Auto-Shutdown Limit:</b> <code>{limit_amount:,.2f} {escape(self.currency)}</code>")

        if self.credit_items:
            lines.append("")
            lines.append("<b>Credits Breakdown:</b>")
            for c in self.credit_items:
                lines.append(f"• {escape(c.service_name)}: <code>{c.amount:,.2f} {escape(self.currency)}</code>")

        if self.items:
            lines.append("")
            lines.append("<b>Cost by Service (Net):</b>")
            for item in self.items:
                lines.append(
                    f"• {escape(item.service_name)}: <code>{item.amount:,.2f} {escape(self.currency)}</code>"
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
