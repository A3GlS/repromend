"""API da demo: um estoque com um bug proposital para o ReproMend encontrar e corrigir."""

import os

from fastapi import FastAPI

from app.customers.routes import router as customers_router
from app.inventory.routes import router as inventory_router
from app.orders.routes import router as orders_router

app = FastAPI(title="ReproMend demo")
app.include_router(inventory_router)
app.include_router(orders_router)
app.include_router(customers_router)

if os.getenv("REPROMEND_ENABLED", "").lower() == "true":
    from repromend.sdk.middleware import ReproMendMiddleware

    app.add_middleware(ReproMendMiddleware, environment="demo")
