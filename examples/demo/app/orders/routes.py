from fastapi import APIRouter

from app.orders.service import restock_list

router = APIRouter(prefix="/orders", tags=["pedidos"])


@router.get("/restock")
def restock() -> dict[str, list[str]]:
    return {"skus": restock_list()}
