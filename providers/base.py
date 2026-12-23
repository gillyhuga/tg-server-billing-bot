"""Base interfaces and data models for cloud billing providers (Indonesian UI)."""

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

    def format_html(self, limit_amount: float | None = None) -> str:
        header = f"<b>💰 Laporan Biaya — {escape(self.provider_name)} (Bulan Ini)</b>"
        if self.note:
            return f"{header}\n━━━━━━━━━━━━━━━\n{escape(self.note)}"

        if self.exceeds_free_tier:
            status_line = (
                f"⚠️ <b>Melebihi Batas Gratis / Kredit</b> "
                f"(<code>{self.net_cost:,.2f} {escape(self.currency)}</code>)"
            )
        else:
            status_line = "✅ <b>Masih Dalam Batas Gratis / Kredit</b> (<code>0.00</code>)"

        lines = [header, "━━━━━━━━━━━━━━━", f"• <b>Status:</b> {status_line}"]
        if self.gross_cost is not None:
            lines.append(f"• <b>Total Kotor:</b> <code>{self.gross_cost:,.2f} {escape(self.currency)}</code>")
        if self.credits is not None:
            lines.append(f"• <b>Potongan Kredit / Gratis:</b> <code>{self.credits:,.2f} {escape(self.currency)}</code>")
        lines.append(f"• <b>Tagihan Bersih:</b> <code>{self.net_cost:,.2f} {escape(self.currency)}</code>")

        if limit_amount is not None and limit_amount > 0:
            lines.append(f"• <b>Batas Mati Otomatis:</b> <code>{limit_amount:,.2f} {escape(self.currency)}</code>")

        if self.credit_items:
            lines.append("")
            lines.append("<b>Rincian Kredit / Kuota Gratis:</b>")
            for c in self.credit_items:
                lines.append(f"• {escape(c.service_name)}: <code>{c.amount:,.2f} {escape(self.currency)}</code>")

        if self.items:
            lines.append("")
            lines.append("<b>Rincian Biaya per Layanan:</b>")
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
