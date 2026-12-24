"""Oracle Cloud Infrastructure (OCI) Billing provider via OCI Usage API (with Always Free status)."""

from datetime import datetime, timedelta, timezone
import os
from providers.base import BillingItem, BillingProvider, BillingSummary


class OCIBillingProvider(BillingProvider):
    def __init__(self, config_path: str, tenancy_ocid: str = "") -> None:
        self._config_path = config_path
        self._tenancy_ocid = tenancy_ocid

    @property
    def name(self) -> str:
        return "Oracle Cloud (OCI)"

    @property
    def key(self) -> str:
        return "oci"

    def get_monthly_summary(self) -> BillingSummary:
        try:
            import oci  # Lazy import so bot works even before OCI SDK is installed
        except ImportError:
            return BillingSummary(
                provider_name=self.name,
                provider_key=self.key,
                currency="USD",
                net_cost=0.0,
                note="Python package 'oci' is not installed. Run: pip install oci",
            )

        if not os.path.isfile(self._config_path):
            return BillingSummary(
                provider_name=self.name,
                provider_key=self.key,
                currency="USD",
                net_cost=0.0,
                note=f"OCI config file not found at {self._config_path}.",
            )

        oci_config = oci.config.from_file(self._config_path)
        client = oci.usage_api.UsageapiClient(oci_config)

        now = datetime.now(timezone.utc)
        start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

        details = oci.usage_api.models.RequestSummarizedUsagesDetails(
            tenant_id=self._tenancy_ocid or oci_config["tenancy"],
            time_usage_started=start_of_month,
            time_usage_ended=tomorrow,
            granularity="MONTHLY",
            query_type="COST",
            group_by=["service"],
        )

        resp = client.request_summarized_usages(details)
        raw_items = resp.data.items or []
        if not raw_items:
            return BillingSummary(
                provider_name=self.name,
                provider_key=self.key,
                currency="USD",
                net_cost=0.0,
                gross_cost=0.0,
                credits=0.0,
                items=[],
            )

        currency = raw_items[0].currency or "USD"
        total_net = sum(float(i.computed_amount or 0.0) for i in raw_items)
        # Include billed services and active Always Free services (computed_quantity > 0)
        items = [
            BillingItem(service_name=i.service or "Other", amount=float(i.computed_amount or 0.0))
            for i in sorted(raw_items, key=lambda x: float(x.computed_amount or 0.0), reverse=True)
            if float(i.computed_amount or 0.0) >= 0.01 or float(i.computed_quantity or 0.0) > 0
        ][:10]

        return BillingSummary(
            provider_name=self.name,
            provider_key=self.key,
            currency=currency,
            net_cost=total_net,
            items=items,
        )
