"""Clientes: sincroniza o cadastro com a API do painel do recebedor (serviço de terceiros).

Na demo o endereço é fictício (.invalid nunca resolve), então a chamada sempre falha:
é o cenário em que o ReproMend deve avisar em vez de tentar corrigir o código.
"""

import os

import httpx
from fastapi import APIRouter

RECEBEDOR_API_URL = os.getenv(
    "RECEBEDOR_API_URL", "https://api.recebedor.invalid/v1/clientes?api_key=demo-123"
)

router = APIRouter()


def fetch_customers() -> list[dict[str, object]]:
    response = httpx.get(RECEBEDOR_API_URL, timeout=3.0)
    response.raise_for_status()
    return response.json()


@router.post("/customers/sync")
def sync_customers() -> dict[str, int]:
    return {"synced": len(fetch_customers())}
