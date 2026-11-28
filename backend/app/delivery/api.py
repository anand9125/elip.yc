"""HTTP routes for the `delivery` module. Mounted at `/api/delivery` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

from app.delivery.digest.api import router as digest_router
from app.delivery.tailoring.api import router as tailoring_router

router = APIRouter(prefix="/delivery", tags=["delivery"])
router.include_router(digest_router)
router.include_router(tailoring_router)
