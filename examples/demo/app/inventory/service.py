"""Estoque: saldo, vendas recentes e cobertura (quantos dias o saldo aguenta)."""

from dataclasses import dataclass, field

from app.money import round_days

SALES_WINDOW_DAYS = 30


@dataclass
class Product:
    sku: str
    name: str
    stock: int
    # Unidades vendidas por dia nos últimos SALES_WINDOW_DAYS dias (pode ter menos dias).
    daily_sales: list[int] = field(default_factory=list)


CATALOG: dict[str, Product] = {
    "LINHA-AZUL": Product("LINHA-AZUL", "Linha azul 4 fios", stock=120, daily_sales=[4, 6, 5, 5]),
    "LINHA-VERDE": Product("LINHA-VERDE", "Linha verde 4 fios", stock=30, daily_sales=[10, 8, 12]),
}


class ProductNotFoundError(LookupError):
    pass


def get_product(sku: str) -> Product:
    try:
        return CATALOG[sku]
    except KeyError:
        raise ProductNotFoundError(sku) from None


def register_product(sku: str, name: str, stock: int) -> Product:
    """Cadastra um produto novo, ainda sem histórico de vendas."""
    product = Product(sku=sku, name=name, stock=stock)
    CATALOG[sku] = product
    return product


def average_daily_sales(product: Product) -> float:
    window = product.daily_sales[-SALES_WINDOW_DAYS:]
    return sum(window) / len(window)


def coverage_days(product: Product) -> float:
    """Quantos dias o saldo atual aguenta no ritmo de vendas recente.

    Contrato com o módulo de pedidos: sempre devolve um número (float), nunca None.
    """
    return round_days(product.stock / average_daily_sales(product))
