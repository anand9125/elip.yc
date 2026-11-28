"""HTTP routes for the `delivery` module. Mounted at `/api/delivery` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

from app.delivery.digest.api import router as digest_router

router = APIRouter(prefix="/delivery", tags=["delivery"])
router.include_router(digest_router)
