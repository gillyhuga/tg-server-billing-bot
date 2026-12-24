"""Google Cloud Billing provider via BigQuery Billing Export (with Free Tier & Credit report)."""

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

    @property
    def key(self) -> str:
        return "gcp"

    def get_monthly_summary(self) -> BillingSummary:
        if not self._table_id:
            return BillingSummary(
                provider_name=self.name,
                provider_key=self.key,
                currency="USD",
                net_cost=0.0,
                note="GCP_BILLING_TABLE is not configured in .env.",
            )
        if not os.path.isfile(self._key_path):
            return BillingSummary(
                provider_name=self.name,
                provider_key=self.key,
                currency="USD",
                net_cost=0.0,
                note=f"GCP key file not found at {self._key_path}.",
            )

        client = bigquery.Client.from_service_account_json(self._key_path)

        service_query = f"""
        SELECT
          service.description AS service_name,
          SUM(cost) AS gross_cost,
          SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)) AS credits,
          SUM(cost) + SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)) AS net_cost,
          MAX(currency) AS currency
        FROM `{self._table_id}`
        WHERE invoice.month = FORMAT_DATE('%Y%m', CURRENT_DATE())
        GROUP BY service_name
        ORDER BY net_cost DESC, gross_cost DESC
        LIMIT 10
        """

        credit_query = f"""
        SELECT
          IFNULL(c.name, c.type) AS credit_name,
          SUM(c.amount) AS credit_amount
        FROM `{self._table_id}`, UNNEST(credits) AS c
        WHERE invoice.month = FORMAT_DATE('%Y%m', CURRENT_DATE())
        GROUP BY credit_name
        ORDER BY credit_amount ASC
        LIMIT 8
        """

        rows = list(client.query(service_query).result())
        if not rows:
            return BillingSummary(
                provider_name=self.name,
                provider_key=self.key,
                currency="USD",
                net_cost=0.0,
                note="No billing records found in BigQuery for the current month.",
            )

        currency = rows[0].currency or "USD"
        total_gross = sum(float(r.gross_cost or 0.0) for r in rows)
        total_credits = sum(float(r.credits or 0.0) for r in rows)
        total_net = sum(float(r.net_cost or 0.0) for r in rows)

        items = [
            BillingItem(
                service_name=r.service_name or "Other",
                amount=float(r.net_cost or 0.0),
                gross_amount=float(r.gross_cost or 0.0),
            )
            for r in rows
            if abs(float(r.gross_cost or 0.0)) >= 0.01 or abs(float(r.net_cost or 0.0)) >= 0.01
        ]

        credit_items: list[BillingItem] = []
        try:
            c_rows = list(client.query(credit_query).result())
            for cr in c_rows:
                amt = float(cr.credit_amount or 0.0)
                if abs(amt) >= 0.01:
                    credit_items.append(BillingItem(service_name=cr.credit_name or "Credit", amount=amt))
        except Exception:
            pass

        return BillingSummary(
            provider_name=self.name,
            provider_key=self.key,
            currency=currency,
            gross_cost=total_gross,
            credits=total_credits,
            net_cost=total_net,
            items=items,
            credit_items=credit_items,
        )
