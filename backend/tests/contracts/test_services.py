"""Service signatures are fixed and typed, and the README lists them all."""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from typing import Any

import app.contracts as contracts
from app import llm
from app.agent import service as agent_service
from app.companies import service as companies_service
from app.delivery import service as delivery_service
from app.evals import service as evals_service
from app.jobs import service as jobs_service
from app.matching import service as matching_service
from app.people import service as people_service

README = (Path(contracts.__file__).parent / "README.md").read_text()
SERVICES = {
    "jobs": jobs_service,
    "people": people_service,
    "matching": matching_service,
    "companies": companies_service,
    "delivery": delivery_service,
    "agent": agent_service,
}
# Every service is built (P1-S2, P1-S3, P1-S6); behaviour is tested in tests/<module>/.


def _public_functions(module: Any) -> list[str]:
    return [
        name
        for name, obj in vars(module).items()
        if inspect.iscoroutinefunction(obj) and obj.__module__ == module.__name__ and name[0] != "_"
    ]


def test_service_functions_take_the_session_first_and_are_fully_typed() -> None:
    for module in SERVICES.values():
        for name in _public_functions(module):
            if name.endswith("_expr"):
                continue  # SQL expression builders (companies.service): no session, by design
            signature = inspect.signature(getattr(module, name))
            params = list(signature.parameters.values())
            assert params[0].name == "session", f"{module.__name__}.{name}"
            assert signature.return_annotation is not inspect.Signature.empty
            assert all(p.annotation is not inspect.Parameter.empty for p in params)


def test_modules_not_called_yet_have_an_empty_service() -> None:
    assert _public_functions(evals_service) == []
    assert evals_service.__doc__


def test_every_module_with_a_persons_data_can_export_and_delete_it() -> None:
    """B37: core.account calls only these."""
    for module in (
        agent_service,
        delivery_service,
        SERVICES["companies"],
        SERVICES["matching"],
        SERVICES["people"],
    ):
        names = _public_functions(module)
        assert "export_for_user" in names and "delete_for_user" in names, module.__name__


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
