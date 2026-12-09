"""Contrato entre estoque e pedidos: a reposição depende de coverage_days ser um número."""

import math

from fastapi.testclient import TestClient

from app.inventory.service import CATALOG, Product, coverage_days
from app.main import app
from app.orders.service import restock_list


def test_coverage_is_always_a_number() -> None:
    for product in CATALOG.values():
        days = coverage_days(product)
        assert isinstance(days, float) and not math.isnan(days), product.sku


def test_restock_lists_only_low_coverage(monkeypatch) -> None:
    monkeypatch.setitem(CATALOG, "BAIXO", Product("BAIXO", "baixo", stock=5, daily_sales=[5]))
    assert "BAIXO" in restock_list()
    assert "LINHA-AZUL" not in restock_list()


def test_endpoints_answer() -> None:
    client = TestClient(app)
    assert client.get("/orders/restock").status_code == 200
    assert client.get("/products/LINHA-AZUL/coverage").json()["coverage_days"] == 24.0
