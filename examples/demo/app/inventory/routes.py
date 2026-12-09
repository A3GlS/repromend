from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.inventory.service import (
    ProductNotFoundError,
    coverage_days,
    get_product,
    register_product,
)

router = APIRouter(prefix="/products", tags=["estoque"])


class NewProduct(BaseModel):
    sku: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    stock: int = Field(ge=0)


@router.post("", status_code=201)
def create_product(body: NewProduct) -> dict[str, object]:
    product = register_product(body.sku, body.name, body.stock)
    return {"sku": product.sku, "stock": product.stock}


@router.get("/{sku}/coverage")
def product_coverage(sku: str) -> dict[str, object]:
    try:
        product = get_product(sku)
    except ProductNotFoundError:
        raise HTTPException(status_code=404, detail="Produto não encontrado") from None
    return {"sku": product.sku, "stock": product.stock, "coverage_days": coverage_days(product)}
