"""Oracle Cloud Infrastructure (OCI) quota & Always Free usage tracker (via OCI Limits, Core & Usage APIs)."""

from datetime import datetime, timedelta, timezone
from html import escape
import logging
import os

logger = logging.getLogger(__name__)

# Official OCI Always Free fallback limits (updated for 2026/2027: 2 ARM OCPU / 12 GB RAM)
DEFAULT_ARM_OCPU = 2.0
DEFAULT_ARM_RAM_GB = 12.0
DEFAULT_AMD_MICRO_COUNT = 2
DEFAULT_STORAGE_GB = 200.0
DEFAULT_ARM_OCPU_HOURS = 1500.0
DEFAULT_ARM_GB_HOURS = 9000.0
DEFAULT_EGRESS_GB = 10240.0  # 10 TB / month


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


def _pick_limit_value(limit_values: list, exact_names: tuple[str, ...], contains_all: tuple[str, ...] = ()) -> float | None:
    """Extract the most relevant numeric limit value from OCI LimitsClient.list_limit_values."""
    matches = []
    for lv in limit_values:
        name = (getattr(lv, "name", "") or "").lower()
        val = getattr(lv, "value", None)
        if val is None or val <= 0:
            continue
        if name in exact_names or (contains_all and all(tok in name for tok in contains_all)):
            scope = (getattr(lv, "scope_type", "") or "").upper()
            matches.append((scope, name, float(val)))

    if not matches:
        return None

    # Prefer REGION/GLOBAL scope over AD scope when both exist
    regional = [m[2] for m in matches if m[0] in {"REGION", "GLOBAL"}]
    if regional:
        return max(regional)
    return max(m[2] for m in matches)


def _fetch_service_limits(oci, oci_config: dict, tenancy_id: str) -> dict:
    """Fetch live tenancy limits from OCI Limits API (compute & block-storage)."""
    result = {
        "arm_ocpu": None,
        "arm_ram_gb": None,
        "amd_micro": None,
        "storage_gb": None,
        "from_api": False,
    }
    try:
        limits_client = oci.limits.LimitsClient(oci_config)

        compute_vals = limits_client.list_limit_values(
            compartment_id=tenancy_id,
            service_name="compute",
        ).data or []

        arm_ocpu = _pick_limit_value(
            compute_vals,
            exact_names=("standard-a1-core-regional-count", "standard-a1-core-count"),
            contains_all=("standard-a1", "core"),
        )
        arm_ram = _pick_limit_value(
            compute_vals,
            exact_names=("standard-a1-memory-regional-count", "standard-a1-memory-count"),
            contains_all=("standard-a1", "memory"),
        )
        amd_micro = _pick_limit_value(
            compute_vals,
            exact_names=("standard-e2-micro-core-count", "vm-standard-e2-1-micro-count"),
            contains_all=("e2-micro",),
        )

        storage_vals = limits_client.list_limit_values(
            compartment_id=tenancy_id,
            service_name="block-storage",
        ).data or []

        storage_gb = _pick_limit_value(
            storage_vals,
            exact_names=("total-storage-gb", "total-free-storage-gb"),
            contains_all=("storage", "gb"),
        )

        if any(v is not None for v in (arm_ocpu, arm_ram, amd_micro, storage_gb)):
            result["arm_ocpu"] = arm_ocpu
            result["arm_ram_gb"] = arm_ram
            result["amd_micro"] = int(amd_micro) if amd_micro is not None else None
            result["storage_gb"] = storage_gb
            result["from_api"] = True
    except Exception as exc:
        logger.warning("OCI LimitsClient query failed (using Always Free defaults): %s", exc)

    return result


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
            try:
                vols = bs.list_volumes(comp_id).data or []
                for v in vols:
                    if v.id in seen_vol_ids or v.lifecycle_state in {"TERMINATED", "TERMINATING"}:
                        continue
                    seen_vol_ids.add(v.id)
                    block_gb += float(v.size_in_gbs or 0.0)
            except Exception:
                pass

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
    header = "<b>OCI Quota &amp; Always Free Usage</b>\n━━━━━━━━━━━━━━━"
    try:
        import oci
    except ImportError:
        return f"{header}\nPython package 'oci' is not installed."

    if not os.path.isfile(config_path):
        return f"{header}\nOCI config file not found at <code>{escape(config_path)}</code>."

    oci_config = oci.config.from_file(config_path)
    tenancy_id = tenancy_ocid or oci_config.get("tenancy", "")

    api_limits = _fetch_service_limits(oci, oci_config, tenancy_id)
    cs_data, cs_err = _fetch_compute_and_storage(oci, oci_config, tenancy_id)
    usage_data, usage_err = _fetch_monthly_usage(oci, oci_config, tenancy_id)

    lim_arm_ocpu = api_limits["arm_ocpu"] or DEFAULT_ARM_OCPU
    lim_arm_ram = api_limits["arm_ram_gb"] or DEFAULT_ARM_RAM_GB
    lim_amd_micro = api_limits["amd_micro"] or DEFAULT_AMD_MICRO_COUNT
    lim_storage = api_limits["storage_gb"] or DEFAULT_STORAGE_GB

    limit_source = "OCI Limits API" if api_limits["from_api"] else "Always Free Defaults"
    lines = [header, f"• <b>Limits Source:</b> <code>{limit_source}</code>"]

    if cs_data:
        ocpu = cs_data["arm_ocpu"]
        ram = cs_data["arm_ram_gb"]
        micro = cs_data["amd_micro"]
        storage = cs_data["total_storage_gb"]

        lines.append("")
        lines.append("<b>Provisioned Resources (Live):</b>")
        lines.append(
            f"• <b>ARM OCPU:</b> <code>[{_bar(ocpu, lim_arm_ocpu)}] {_pct(ocpu, lim_arm_ocpu):.0f}%</code> "
            f"({ocpu:g}/{lim_arm_ocpu:g} OCPU)"
        )
        lines.append(
            f"• <b>ARM RAM:</b> <code>[{_bar(ram, lim_arm_ram)}] {_pct(ram, lim_arm_ram):.0f}%</code> "
            f"({ram:g}/{lim_arm_ram:g} GB)"
        )
        lines.append(
            f"• <b>AMD Micro:</b> <code>[{_bar(micro, lim_amd_micro)}] {_pct(micro, lim_amd_micro):.0f}%</code> "
            f"({micro}/{lim_amd_micro} VMs)"
        )
        lines.append(
            f"• <b>Storage:</b> <code>[{_bar(storage, lim_storage)}] {_pct(storage, lim_storage):.0f}%</code> "
            f"({storage:.0f}/{lim_storage:.0f} GB — Boot {cs_data['boot_gb']:.0f} + Block {cs_data['block_gb']:.0f})"
        )
        if cs_data["other_vms"] > 0:
            lines.append(f"• <b>Other Shapes:</b> <code>{cs_data['other_vms']}</code> VM(s)")
    elif cs_err:
        lines.append(f"• <b>Compute/Storage:</b> Unavailable (<code>{escape(cs_err[:120])}</code>)")

    if usage_data:
        ocpu_h = usage_data["arm_ocpu_hrs"]
        gb_h = usage_data["arm_gb_hrs"]
        egress = usage_data["egress_gb"]
        lines.append("")
        lines.append("<b>Monthly Always Free Allowance (MTD):</b>")
        lines.append(
            f"• <b>ARM OCPU-Hrs:</b> <code>[{_bar(ocpu_h, DEFAULT_ARM_OCPU_HOURS)}] {_pct(ocpu_h, DEFAULT_ARM_OCPU_HOURS):.1f}%</code> "
            f"({ocpu_h:,.0f}/{DEFAULT_ARM_OCPU_HOURS:,.0f})"
        )
        lines.append(
            f"• <b>ARM GB-Hrs:</b> <code>[{_bar(gb_h, DEFAULT_ARM_GB_HOURS)}] {_pct(gb_h, DEFAULT_ARM_GB_HOURS):.1f}%</code> "
            f"({gb_h:,.0f}/{DEFAULT_ARM_GB_HOURS:,.0f})"
        )
        lines.append(
            f"• <b>Outbound Egress:</b> <code>[{_bar(egress, DEFAULT_EGRESS_GB)}] {_pct(egress, DEFAULT_EGRESS_GB):.2f}%</code> "
            f"({egress:,.2f}/{DEFAULT_EGRESS_GB:,.0f} GB)"
        )
    elif usage_err:
        lines.append(f"• <b>Monthly Usage API:</b> Unavailable (<code>{escape(usage_err[:120])}</code>)")

    return "\n".join(lines)


def get_oci_quota_table_rows(config_path: str, tenancy_ocid: str = "") -> list[tuple[str, str, str, str]]:
    """Return compact table rows [(Resource, Used, Limit, Pct)] for the PNG Daily Report card."""
    try:
        import oci
    except ImportError:
        return []
    if not os.path.isfile(config_path):
        return []

    oci_config = oci.config.from_file(config_path)
    tenancy_id = tenancy_ocid or oci_config.get("tenancy", "")

    api_limits = _fetch_service_limits(oci, oci_config, tenancy_id)
    cs_data, _ = _fetch_compute_and_storage(oci, oci_config, tenancy_id)
    usage_data, _ = _fetch_monthly_usage(oci, oci_config, tenancy_id)

    lim_arm_ocpu = api_limits["arm_ocpu"] or DEFAULT_ARM_OCPU
    lim_arm_ram = api_limits["arm_ram_gb"] or DEFAULT_ARM_RAM_GB
    lim_storage = api_limits["storage_gb"] or DEFAULT_STORAGE_GB

    rows: list[tuple[str, str, str, str]] = []
    if cs_data:
        ocpu = cs_data["arm_ocpu"]
        ram = cs_data["arm_ram_gb"]
        storage = cs_data["total_storage_gb"]
        rows.append(("ARM OCPU", f"{ocpu:g}", f"{lim_arm_ocpu:g}", f"{_pct(ocpu, lim_arm_ocpu):.0f}%"))
        rows.append(("ARM RAM", f"{ram:g} GB", f"{lim_arm_ram:g} GB", f"{_pct(ram, lim_arm_ram):.0f}%"))
        rows.append(("Block+Boot Disk", f"{storage:.0f} GB", f"{lim_storage:.0f} GB", f"{_pct(storage, lim_storage):.0f}%"))
    if usage_data:
        ocpu_h = usage_data["arm_ocpu_hrs"]
        gb_h = usage_data["arm_gb_hrs"]
        egress = usage_data["egress_gb"]
        rows.append(("OCPU-Hours (MTD)", f"{ocpu_h:,.0f}", f"{DEFAULT_ARM_OCPU_HOURS:,.0f}", f"{_pct(ocpu_h, DEFAULT_ARM_OCPU_HOURS):.1f}%"))
        rows.append(("GB-Hours (MTD)", f"{gb_h:,.0f}", f"{DEFAULT_ARM_GB_HOURS:,.0f}", f"{_pct(gb_h, DEFAULT_ARM_GB_HOURS):.1f}%"))
        rows.append(("Outbound Egress", f"{egress:,.1f} GB", f"{DEFAULT_EGRESS_GB:,.0f} GB", f"{_pct(egress, DEFAULT_EGRESS_GB):.2f}%"))
    return rows
