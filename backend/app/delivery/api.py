"""HTTP routes for the `delivery` module. Mounted at `/api/delivery` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/delivery", tags=["delivery"])
