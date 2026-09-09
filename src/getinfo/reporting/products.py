from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.utils import load_data


@dataclass(frozen=True)
class OutputProduct:
    id: str
    name: str
    product_type: str
    audience: str
    cadence: str
    default_formats: tuple[str, ...]
    target_channels: tuple[str, ...]
    publish_policy: str
    sections: tuple[str, ...]


def load_output_products(path: str | Path = "config/output-products.yaml") -> dict[str, OutputProduct]:
    data = load_data(path)
    products: dict[str, OutputProduct] = {}
    for item in data.get("products", []):
        product = OutputProduct(
            id=item["id"],
            name=item["name"],
            product_type=item["product_type"],
            audience=item["audience"],
            cadence=item["cadence"],
            default_formats=tuple(item.get("default_formats", [])),
            target_channels=tuple(item.get("target_channels", [])),
            publish_policy=item["publish_policy"],
            sections=tuple(item.get("sections", [])),
        )
        products[product.id] = product
    return products


def require_human_approval(product: OutputProduct) -> bool:
    return "requires_human_approval" in product.publish_policy
