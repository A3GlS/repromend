"""Pedidos de reposição: usa a cobertura do estoque para decidir o que comprar."""

from app.inventory.service import CATALOG, coverage_days

RESTOCK_BELOW_DAYS = 7.0


def restock_list() -> list[str]:
    """SKUs com cobertura abaixo do limite, do mais urgente para o menos urgente."""
    urgent = [(coverage_days(p), sku) for sku, p in CATALOG.items()]
    return [sku for days, sku in sorted(urgent) if days < RESTOCK_BELOW_DAYS]
