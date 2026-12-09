"""Arredondamentos compartilhados pelos módulos (contexto só leitura do agente de estoque)."""

from decimal import ROUND_HALF_UP, Decimal


def round_days(value: float) -> float:
    """Arredonda uma quantidade de dias para uma casa decimal."""
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
