"""Job-board connectors. ``CONNECTORS`` maps a source kind to its class."""

from __future__ import annotations

import httpx

from app.contracts import JobSourceKind
from app.jobs.connectors.ashby import AshbyConnector
from app.jobs.connectors.base import (
    USER_AGENT,
    BoardNotFoundError,
    Connector,
    HttpConnector,
    Pay,
    RawPosting,
    make_client,
)
from app.jobs.connectors.greenhouse import GreenhouseConnector
from app.jobs.connectors.lever import LeverConnector

CONNECTORS: dict[JobSourceKind, type[HttpConnector]] = {
    JobSourceKind.GREENHOUSE: GreenhouseConnector,
    JobSourceKind.LEVER: LeverConnector,
    JobSourceKind.ASHBY: AshbyConnector,
}


def connector_for(
    kind: JobSourceKind | str, client: httpx.AsyncClient | None = None
) -> HttpConnector:
    return CONNECTORS[JobSourceKind(kind)](client)


__all__ = [
    "CONNECTORS",
    "USER_AGENT",
    "AshbyConnector",
    "BoardNotFoundError",
    "Connector",
    "GreenhouseConnector",
    "HttpConnector",
    "LeverConnector",
    "Pay",
    "RawPosting",
    "connector_for",
    "make_client",
]
