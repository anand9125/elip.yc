"""Service stubs: the signatures are fixed, the bodies come later, and the README lists them all."""

from __future__ import annotations

import inspect
import re
import uuid
from pathlib import Path
from typing import Any

import pytest

import app.contracts as contracts
from app import llm
from app.agent import service as agent_service
from app.companies import service as companies_service
from app.contracts import MatchTrigger
from app.delivery import service as delivery_service
from app.evals import service as evals_service
from app.jobs import service as jobs_service
from app.matching import service as matching_service
from app.people import service as people_service

README = (Path(contracts.__file__).parent / "README.md").read_text()
SERVICES = {"jobs": jobs_service, "people": people_service, "matching": matching_service}
ID = uuid.uuid4()

CALLS: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = [
    (jobs_service.search, (), {"query": "python"}),
    (jobs_service.count, (), {}),
    (jobs_service.get, (ID,), {}),
    (jobs_service.get_many, ([ID],), {}),
    (people_service.get_profile, (ID,), {}),
    (people_service.get_profile_for_user, (ID,), {}),
    (people_service.get_profile_for_company, (ID, ID), {}),
    (people_service.list_active_preferences, (ID,), {}),
    (people_service.list_blocked_domains, (ID,), {}),
    (people_service.search_profiles, (), {"organization_id": ID}),
    (matching_service.run_for_profile, (ID, MatchTrigger.ON_DEMAND), {}),
    (matching_service.run_for_job, (ID, MatchTrigger.ON_DEMAND), {}),
]


def _public_functions(module: Any) -> list[str]:
    return [
        name
        for name, obj in vars(module).items()
        if inspect.iscoroutinefunction(obj) and obj.__module__ == module.__name__ and name[0] != "_"
    ]


@pytest.mark.parametrize(
    ("function", "args", "kwargs"), CALLS, ids=lambda v: getattr(v, "__qualname__", "")
)
async def test_stub_raises_not_implemented(
    function: Any, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> None:
    with pytest.raises(NotImplementedError, match=r"built in P1-S\d"):
        await function(None, *args, **kwargs)


def test_every_service_function_is_exercised_above() -> None:
    covered = {function for function, _, _ in CALLS}
    # Built for real (P1-S6); it reads only its own module's tables, so it cannot
    # fail through another module's stub. Its tests are in tests/matching.
    covered.add(matching_service.list_matches)
    for module in SERVICES.values():
        for name in _public_functions(module):
            assert getattr(module, name) in covered, f"{module.__name__}.{name} has no stub test"


def test_service_functions_take_the_session_first_and_are_fully_typed() -> None:
    for module in SERVICES.values():
        for name in _public_functions(module):
            signature = inspect.signature(getattr(module, name))
            params = list(signature.parameters.values())
            assert params[0].name == "session", f"{module.__name__}.{name}"
            assert signature.return_annotation is not inspect.Signature.empty
            assert all(p.annotation is not inspect.Parameter.empty for p in params)


def test_modules_not_called_yet_have_an_empty_service() -> None:
    for module in (agent_service, delivery_service, companies_service, evals_service):
        assert _public_functions(module) == []
        assert module.__doc__


def test_readme_documents_every_contract() -> None:
    missing = [name for name in contracts.__all__ if f"`{name}`" not in README]
    assert missing == [], f"contracts missing from contracts/README.md: {missing}"


def test_readme_documents_every_service_signature() -> None:
    for module_name, module in SERVICES.items():
        for name in _public_functions(module):
            assert f"{module_name}.service.{name}" in README, f"{module_name}.service.{name}"
            # The parameter names in the README must be the real ones.
            block = re.search(rf"async def {name}\((.*?)\) ->", README, re.S)
            assert block, f"no signature block for {name}"
            for param in inspect.signature(getattr(module, name)).parameters:
                assert re.search(rf"\b{param}\b", block.group(1)), f"{name}: {param}"


def test_readme_documents_the_gateway() -> None:
    for name in ("chat", "chat_stream", "structured", "embed", "embedding_spec", "fake_llm"):
        assert f"llm.{name}" in README, name
        assert hasattr(llm, name)


def test_readme_reference_is_generated_from_the_current_code() -> None:
    from scripts.contracts_doc import render

    assert render(README) == README, "run `uv run python -m scripts.contracts_doc`"
