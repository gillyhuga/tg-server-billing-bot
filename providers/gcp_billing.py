"""Google Cloud Billing provider via BigQuery Billing Export."""

import os
from google.cloud import bigquery
from providers.base import BillingItem, BillingProvider, BillingSummary


class GCPBillingProvider(BillingProvider):
    def __init__(self, key_path: str, table_id: str) -> None:
        self._key_path = key_path
        self._table_id = table_id

    @property
    def name(self) -> str:
        return "Google Cloud (GCP)"

    def get_monthly_summary(self) -> BillingSummary:
        if not self._table_id:
            return BillingSummary(
                provider_name=self.name,
                currency="USD",
                net_cost=0.0,
                note="GCP_BILLING_TABLE belum diisi di .env",
            )
        if not os.path.isfile(self._key_path):
            return BillingSummary(
                provider_name=self.name,
                currency="USD",
                net_cost=0.0,
                note=f"File key GCP tidak ditemukan di {self._key_path}",
            )

        client = bigquery.Client.from_service_account_json(self._key_path)
        query = f"""
        SELECT
          service.description AS service_name,
          SUM(cost) AS gross_cost,
          SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)) AS credits,
          SUM(cost) + SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)) AS net_cost,
          MAX(currency) AS currency
        FROM `{self._table_id}`
        WHERE invoice.month = FORMAT_DATE('%Y%m', CURRENT_DATE())
        GROUP BY service_name
        ORDER BY net_cost DESC
        LIMIT 10
        """

        rows = list(client.query(query).result())
        if not rows:
            return BillingSummary(
                provider_name=self.name,
                currency="USD",
                net_cost=0.0,
                note="Belum ada data billing bulan ini di BigQuery.",
            )

        currency = rows[0].currency or "USD"
        total_gross = sum(float(r.gross_cost or 0.0) for r in rows)
        total_credits = sum(float(r.credits or 0.0) for r in rows)
        total_net = sum(float(r.net_cost or 0.0) for r in rows)

        items = [
            BillingItem(service_name=r.service_name or "Other", amount=float(r.net_cost or 0.0))
            for r in rows
            if abs(float(r.gross_cost or 0.0)) >= 0.01 or abs(float(r.net_cost or 0.0)) >= 0.01
        ]

        return BillingSummary(
            provider_name=self.name,
            currency=currency,
            gross_cost=total_gross,
            credits=total_credits,
            net_cost=total_net,
            items=items,
        )
