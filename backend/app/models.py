"""Imports every model so ``Base.metadata`` is complete (Alembic and tests use this)."""

from app.agent import models as agent_models
from app.agent.company import models as company_agent_models  # P3-S6
from app.companies import models as companies_models
from app.core import audit_models, auth_models
from app.core.db import Base
from app.delivery import models as delivery_models
from app.delivery.digest import models as digest_models
from app.evals import models as evals_models
from app.jobs import models as jobs_models
from app.llm import models as llm_models
from app.matching import models as matching_models
from app.people import models as people_models

__all__ = [
    "Base",
    "agent_models",
    "audit_models",
    "auth_models",
    "companies_models",
    "company_agent_models",
    "delivery_models",
    "digest_models",
    "evals_models",
    "jobs_models",
    "llm_models",
    "matching_models",
    "people_models",
]
