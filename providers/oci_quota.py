"""Oracle Cloud Infrastructure (OCI) Always Free quota tracker."""

from datetime import datetime, timedelta, timezone
from html import escape
import logging
import os

logger = logging.getLogger(__name__)

# Official OCI Always Free limits (per tenancy)
FREE_ARM_OCPU = 4.0
FREE_ARM_RAM_GB = 24.0
FREE_AMD_MICRO_COUNT = 2
FREE_STORAGE_GB = 200.0
FREE_ARM_OCPU_HOURS = 3000.0
FREE_ARM_GB_HOURS = 18000.0
FREE_EGRESS_GB = 10240.0  # 10 TB / month


def _bar(used: float, limit: float, width: int = 10) -> str:
    pct = (used / limit * 100.0) if limit > 0 else 0.0
    filled = max(0, min(width, round((pct / 100.0) * width)))
    return "█" * filled + "░" * (width - filled)


def _pct(used: float, limit: float) -> float:
    return (used / limit * 100.0) if limit > 0 else 0.0


def _list_compartments(identity_client, tenancy_id: str) -> list[str]:
    comp_ids = [tenancy_id]
    try:
        resp = identity_client.list_compartments(
            tenancy_id,
            compartment_id_in_subtree=True,
            lifecycle_state="ACTIVE",
        )
        for c in resp.data or []:
            if c.id and c.id not in comp_ids:
                comp_ids.append(c.id)
    except Exception as exc:
        logger.debug("OCI list_compartments fallback to root tenancy: %s", exc)
    return comp_ids


def _fetch_compute_and_storage(oci, oci_config: dict, tenancy_id: str) -> tuple[dict | None, str | None]:
    try:
        identity = oci.identity.IdentityClient(oci_config)
        compute = oci.core.ComputeClient(oci_config)
        bs = oci.core.BlockstorageClient(oci_config)

        compartments = _list_compartments(identity, tenancy_id)
        ads = [ad.name for ad in (identity.list_availability_domains(tenancy_id).data or []) if ad.name]

        arm_ocpu = 0.0
        arm_ram_gb = 0.0
        amd_micro = 0
        other_vms = 0

        for comp_id in compartments:
            try:
                instances = compute.list_instances(comp_id).data or []
            except Exception:
                continue
            for inst in instances:
                if inst.lifecycle_state in {"TERMINATED", "TERMINATING"}:
                    continue
                shape = inst.shape or ""
                if shape == "VM.Standard.A1.Flex":
                    sc = inst.shape_config
                    if sc:
                        arm_ocpu += float(sc.ocpus or 0.0)
                        arm_ram_gb += float(sc.memory_in_gbs or 0.0)
                elif shape == "VM.Standard.E2.1.Micro":
                    amd_micro += 1
                else:
                    other_vms += 1

        boot_gb = 0.0
        block_gb = 0.0
        seen_vol_ids: set[str] = set()

        for comp_id in compartments:
            # Block volumes (e.g. /data)
            try:
                vols = bs.list_volumes(comp_id).data or []
                for v in vols:
                    if v.id in seen_vol_ids or v.lifecycle_state in {"TERMINATED", "TERMINATING"}:
                        continue
                    seen_vol_ids.add(v.id)
                    block_gb += float(v.size_in_gbs or 0.0)
            except Exception:
                pass

            # Boot volumes per Availability Domain
            for ad_name in ads:
                try:
                    bvols = bs.list_boot_volumes(availability_domain=ad_name, compartment_id=comp_id).data or []
                    for bv in bvols:
                        if bv.id in seen_vol_ids or bv.lifecycle_state in {"TERMINATED", "TERMINATING"}:
                            continue
                        seen_vol_ids.add(bv.id)
                        boot_gb += float(bv.size_in_gbs or 0.0)
                except Exception:
                    pass

        return {
            "arm_ocpu": arm_ocpu,
            "arm_ram_gb": arm_ram_gb,
            "amd_micro": amd_micro,
            "other_vms": other_vms,
            "boot_gb": boot_gb,
            "block_gb": block_gb,
            "total_storage_gb": boot_gb + block_gb,
        }, None
    except Exception as exc:
        return None, str(exc)


def _fetch_monthly_usage(oci, oci_config: dict, tenancy_id: str) -> tuple[dict | None, str | None]:
    try:
        client = oci.usage_api.UsageapiClient(oci_config)
        now = datetime.now(timezone.utc)
        start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

        details = oci.usage_api.models.RequestSummarizedUsagesDetails(
            tenant_id=tenancy_id,
            time_usage_started=start_of_month,
            time_usage_ended=tomorrow,
            granularity="MONTHLY",
            query_type="USAGE",
            group_by=["skuName"],
        )
        resp = client.request_summarized_usages(details)
        items = resp.data.items or []

        arm_ocpu_hrs = 0.0
        arm_gb_hrs = 0.0
        egress_gb = 0.0

        for it in items:
            sku = (it.sku_name or "").lower()
            qty = float(it.computed_quantity or 0.0)
            if qty <= 0:
                continue
            if "a1" in sku and "ocpu" in sku:
                arm_ocpu_hrs += qty
            elif "a1" in sku and ("memory" in sku or "ram" in sku):
                arm_gb_hrs += qty
            elif "outbound data transfer" in sku or ("data transfer" in sku and "outbound" in sku):
                egress_gb += qty

        return {
            "arm_ocpu_hrs": arm_ocpu_hrs,
            "arm_gb_hrs": arm_gb_hrs,
            "egress_gb": egress_gb,
        }, None
    except Exception as exc:
        return None, str(exc)


def get_oci_free_quota_html(config_path: str, tenancy_ocid: str = "") -> str:
    header = "<b>OCI Always Free Quota</b>\n━━━━━━━━━━━━━━━"
    try:
        import oci
    except ImportError:
        return f"{header}\nPython package 'oci' is not installed."

    if not os.path.isfile(config_path):
        return f"{header}\nOCI config file not found at <code>{escape(config_path)}</code>."

    oci_config = oci.config.from_file(config_path)
    tenancy_id = tenancy_ocid or oci_config.get("tenancy", "")

    cs_data, cs_err = _fetch_compute_and_storage(oci, oci_config, tenancy_id)
    usage_data, usage_err = _fetch_monthly_usage(oci, oci_config, tenancy_id)

    lines = [header]

    if cs_data:
        ocpu = cs_data["arm_ocpu"]
        ram = cs_data["arm_ram_gb"]
        micro = cs_data["amd_micro"]
        storage = cs_data["total_storage_gb"]

        lines.append("<b>Provisioned Resources (Live):</b>")
        lines.append(
            f"• <b>ARM OCPU:</b> <code>[{_bar(ocpu, FREE_ARM_OCPU)}] {_pct(ocpu, FREE_ARM_OCPU):.0f}%</code> "
            f"({ocpu:g}/{FREE_ARM_OCPU:g} OCPU)"
        )
        lines.append(
            f"• <b>ARM RAM:</b> <code>[{_bar(ram, FREE_ARM_RAM_GB)}] {_pct(ram, FREE_ARM_RAM_GB):.0f}%</code> "
            f"({ram:g}/{FREE_ARM_RAM_GB:g} GB)"
        )
        lines.append(
            f"• <b>AMD Micro:</b> <code>[{_bar(micro, FREE_AMD_MICRO_COUNT)}] {_pct(micro, FREE_AMD_MICRO_COUNT):.0f}%</code> "
            f"({micro}/{FREE_AMD_MICRO_COUNT} VMs)"
        )
        lines.append(
            f"• <b>Storage:</b> <code>[{_bar(storage, FREE_STORAGE_GB)}] {_pct(storage, FREE_STORAGE_GB):.0f}%</code> "
            f"({storage:.0f}/{FREE_STORAGE_GB:.0f} GB — Boot {cs_data['boot_gb']:.0f} + Block {cs_data['block_gb']:.0f})"
        )
        if cs_data["other_vms"] > 0:
            lines.append(f"• <b>Non-Free VMs:</b> <code>{cs_data['other_vms']}</code> (billed shape)")
    elif cs_err:
        lines.append(f"• <b>Compute/Storage Quota:</b> Unavailable (<code>{escape(cs_err[:120])}</code>)")

    if usage_data:
        ocpu_h = usage_data["arm_ocpu_hrs"]
        gb_h = usage_data["arm_gb_hrs"]
        egress = usage_data["egress_gb"]
        lines.append("")
        lines.append("<b>Monthly Usage (MTD):</b>")
        lines.append(
            f"• <b>ARM OCPU-Hrs:</b> <code>[{_bar(ocpu_h, FREE_ARM_OCPU_HOURS)}] {_pct(ocpu_h, FREE_ARM_OCPU_HOURS):.1f}%</code> "
            f"({ocpu_h:,.0f}/{FREE_ARM_OCPU_HOURS:,.0f})"
        )
        lines.append(
            f"• <b>ARM GB-Hrs:</b> <code>[{_bar(gb_h, FREE_ARM_GB_HOURS)}] {_pct(gb_h, FREE_ARM_GB_HOURS):.1f}%</code> "
            f"({gb_h:,.0f}/{FREE_ARM_GB_HOURS:,.0f})"
        )
        lines.append(
            f"• <b>Outbound Egress:</b> <code>[{_bar(egress, FREE_EGRESS_GB)}] {_pct(egress, FREE_EGRESS_GB):.2f}%</code> "
            f"({egress:,.2f}/{FREE_EGRESS_GB:,.0f} GB)"
        )
    elif usage_err:
        lines.append(f"• <b>Monthly Usage API:</b> Unavailable (<code>{escape(usage_err[:120])}</code>)")

    return "\n".join(lines)
