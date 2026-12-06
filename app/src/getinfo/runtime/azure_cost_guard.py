from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json

HOURS_PER_MONTH = 730


@dataclass(frozen=True)
class AzurePrice:
    id: str
    unit: str
    unit_price_usd: float


PriceProvider = Callable[[str], dict[str, AzurePrice]]


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _retail_items(filter_expression: str) -> list[dict[str, Any]]:
    url = "https://prices.azure.com/api/retail/prices?" + urllib.parse.urlencode({"$filter": filter_expression})
    with urllib.request.urlopen(url, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    items = payload.get("Items", [])
    return items if isinstance(items, list) else []


def _first_linux_hour_price(items: list[dict[str, Any]]) -> float | None:
    for item in items:
        product = str(item.get("productName", "")).lower()
        sku = str(item.get("skuName", "")).lower()
        meter = str(item.get("meterName", "")).lower()
        if "windows" in product or "spot" in sku or "low priority" in meter:
            continue
        price = item.get("unitPrice")
        if isinstance(price, int | float):
            return float(price)
    return None


def azure_retail_price_provider(region: str) -> dict[str, AzurePrice]:
    prices: dict[str, AzurePrice] = {}
    vm_skus = ["Standard_B2ats_v2", "Standard_B2pts_v2", "Standard_B1ms", "Standard_B2s"]
    for sku in vm_skus:
        retail_sku = sku.removeprefix("Standard_").replace("_", " ")
        items = _retail_items(
            "serviceName eq 'Virtual Machines' "
            f"and armRegionName eq '{region}' "
            f"and contains(skuName, '{retail_sku}') "
            "and priceType eq 'Consumption'"
        )
        price = _first_linux_hour_price(items)
        if price is not None:
            prices[f"vm:{sku}"] = AzurePrice(f"vm:{sku}", "hour", price)
    postgres_items = _retail_items(
        "serviceName eq 'Azure Database for PostgreSQL' "
        f"and armRegionName eq '{region}' "
        "and contains(skuName, 'B1MS') "
        "and priceType eq 'Consumption'"
    )
    postgres_price = _first_linux_hour_price(postgres_items)
    if postgres_price is not None:
        prices["postgres:B1MS"] = AzurePrice("postgres:B1MS", "hour", postgres_price)
    public_ip_items = _retail_items(
        "serviceName eq 'Virtual Network' "
        f"and armRegionName eq '{region}' "
        "and contains(productName, 'IP Addresses') "
        "and priceType eq 'Consumption'"
    )
    for item in public_ip_items:
        meter = str(item.get("meterName", "")).lower()
        if "standard ipv4 static public ip" in meter and isinstance(item.get("unitPrice"), int | float):
            prices["public_ip:standard_static"] = AzurePrice("public_ip:standard_static", "hour", float(item["unitPrice"]))
            break
    prices.setdefault("disk:standard_ssd_64", AzurePrice("disk:standard_ssd_64", "month", 2.4))
    prices.setdefault("disk:standard_ssd_128", AzurePrice("disk:standard_ssd_128", "month", 4.8))
    prices.setdefault("blob:hot_lrs_gb", AzurePrice("blob:hot_lrs_gb", "gb_month", 0.0184))
    return prices


def _monthly(price: AzurePrice, *, quantity: float = 1.0) -> float:
    if price.unit == "hour":
        return price.unit_price_usd * HOURS_PER_MONTH * quantity
    if price.unit == "month":
        return price.unit_price_usd * quantity
    if price.unit == "gb_month":
        return price.unit_price_usd * quantity
    raise ValueError(f"Unsupported Azure price unit: {price.unit}")


def _line_item(item_id: str, label: str, price: AzurePrice | None, *, quantity: float = 1.0, included: bool = True) -> dict[str, Any]:
    if not included:
        return {"id": item_id, "label": label, "status": "not_included", "monthlyUsd": 0.0}
    if price is None:
        return {"id": item_id, "label": label, "status": "unknown_price", "monthlyUsd": None}
    monthly = round(_monthly(price, quantity=quantity), 4)
    return {
        "id": item_id,
        "label": label,
        "status": "estimated",
        "priceId": price.id,
        "unit": price.unit,
        "unitPriceUsd": price.unit_price_usd,
        "quantity": quantity,
        "monthlyUsd": monthly,
    }


def _status(line_items: list[dict[str, Any]], monthly_estimate: float, monthly_cap_usd: float) -> str:
    if any(item.get("status") == "unknown_price" for item in line_items):
        return "fail"
    return "fail" if monthly_estimate > monthly_cap_usd else "pass"


def run_azure_student_cost_guard(
    *,
    repo_root: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    profile_name: str | None = None,
    price_provider: PriceProvider | None = None,
    region: str = "eastus2",
    vm_sku: str = "Standard_B2ats_v2",
    include_managed_postgres: bool = False,
    include_public_ip: bool = True,
    disk_gib: int = 64,
    blob_gib: int = 20,
    monthly_cap_usd: float = 10.0,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    provider = price_provider or azure_retail_price_provider
    prices = provider(region)
    disk_price_key = "disk:standard_ssd_64" if disk_gib <= 64 else "disk:standard_ssd_128"
    line_items = [
        _line_item("vm", vm_sku, prices.get(f"vm:{vm_sku}")),
        _line_item("managed_postgres", "PostgreSQL Flexible Server B1MS", prices.get("postgres:B1MS"), included=include_managed_postgres),
        _line_item("public_ip", "Standard static public IPv4", prices.get("public_ip:standard_static"), included=include_public_ip),
        _line_item("disk", f"Standard SSD {disk_gib} GiB", prices.get(disk_price_key) or prices.get("disk:standard_ssd_64")),
        _line_item("blob", f"Blob Hot LRS {blob_gib} GiB", prices.get("blob:hot_lrs_gb"), quantity=blob_gib),
    ]
    known_total = round(sum(float(item["monthlyUsd"]) for item in line_items if isinstance(item.get("monthlyUsd"), int | float)), 4)
    status = _status(line_items, known_total, monthly_cap_usd)
    if any(item.get("status") == "unknown_price" for item in line_items):
        recommendation = "Stop and verify Azure Portal pricing because one or more prices could not be resolved."
    elif known_total > monthly_cap_usd:
        recommendation = f"Stop and ask: estimated monthly cost ${known_total:.2f} exceeds monthly cap ${monthly_cap_usd:.2f}."
    else:
        recommendation = (
            "Cost guard passed. Still confirm Azure for Students free-service coverage and Portal estimate before creation."
        )
    created_at = timestamp or utc_now()
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"azure-cost-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "region": region,
        "monthlyCapUsd": monthly_cap_usd,
        "monthlyEstimateUsd": known_total,
        "lineItems": line_items,
        "recommendation": recommendation,
        "artifactPath": str(artifact_path),
        "notes": [
            "Azure Retail Prices API estimates are planning inputs, not a contract.",
            "Azure Portal estimate and Azure for Students free-service meters are authoritative.",
            "Do not create resources if Portal estimate exceeds the cap.",
        ],
    }
    write_json(artifact_path, result)
    return result
