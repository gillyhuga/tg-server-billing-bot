"""Base interfaces and data models for cloud billing providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from html import escape


@dataclass
class BillingItem:
    service_name: str
    amount: float


@dataclass
class BillingSummary:
    provider_name: str
    currency: str
    net_cost: float
    gross_cost: float | None = None
    credits: float | None = None
    items: list[BillingItem] = field(default_factory=list)
    note: str | None = None

    def format_html(self) -> str:
        header = f"<b>{escape(self.provider_name)} Billing (Bulan Ini)</b>"
        if self.note:
            return f"{header}\n{escape(self.note)}"

        lines = [header]
        if self.gross_cost is not None:
            lines.append(f"• Gross: <code>{self.gross_cost:,.2f} {escape(self.currency)}</code>")
        if self.credits is not None:
            lines.append(f"• Credits/Free Tier: <code>{self.credits:,.2f} {escape(self.currency)}</code>")
        lines.append(f"• <b>Net Tagihan: <code>{self.net_cost:,.2f} {escape(self.currency)}</code></b>")

        if self.items:
            lines.append("")
            lines.append("<b>Rincian per Layanan:</b>")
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

    @abstractmethod
    def get_monthly_summary(self) -> BillingSummary:
        """Fetch current month billing summary."""
