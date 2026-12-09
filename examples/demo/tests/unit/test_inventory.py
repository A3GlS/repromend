import pytest

from app.inventory.service import Product, ProductNotFoundError, coverage_days, get_product


def test_coverage_uses_recent_sales_average() -> None:
    product = Product("X", "x", stock=100, daily_sales=[10, 10, 10])
    assert coverage_days(product) == 10.0


def test_coverage_is_rounded_to_one_decimal() -> None:
    product = Product("X", "x", stock=10, daily_sales=[3])
    assert coverage_days(product) == 3.3


def test_unknown_product() -> None:
    with pytest.raises(ProductNotFoundError):
        get_product("NAO-EXISTE")
