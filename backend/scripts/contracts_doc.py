"""Regenerates the reference section of ``app/contracts/README.md`` from the code.

    uv run python -m scripts.contracts_doc          rewrite the section
    uv run python -m scripts.contracts_doc --check  exit 1 if it is out of date

Field tables, enum values and service signatures are read from the real
classes and functions, so the document cannot drift from the code. A test
runs the check.
"""

from __future__ import annotations

import enum
import inspect
import sys
import types
from pathlib import Path
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

import app.contracts as contracts
from app import llm
from app.agent import service as agent_service
from app.companies import service as companies_service
from app.contracts import enums as enums_module
from app.delivery import service as delivery_service
from app.jobs import service as jobs_service
from app.llm import gateway
from app.matching import service as matching_service
from app.people import service as people_service

README = Path(contracts.__file__).parent / "README.md"
START = "<!-- generated:start (python -m scripts.contracts_doc) -->"
END = "<!-- generated:end -->"

PATTERN_NAMES = {r"^[A-Z]{2}$": "CountryCode", r"^[A-Z]{3}$": "CurrencyCode"}

MODEL_GROUPS: list[tuple[str, list[type[BaseModel]]]] = [
    (
        "Profiles",
        [
            contracts.ProfileData, contracts.ContactData, contracts.ExperienceData,
            contracts.EducationData, contracts.SkillData, contracts.ProfileRecord,
            contracts.CompanyProfileView, contracts.ProfileSearchFilters, contracts.ProfileSearchHit,
        ],
    ),
    (
        "Preferences",
        [contracts.PreferenceData, contracts.LocationValue, contracts.SalaryValue, contracts.PreferenceRecord],
    ),
    (
        "Jobs",
        [contracts.JobData, contracts.CompanyData, contracts.JobRecord, contracts.JobSearchFilters,
         contracts.JobSearchHit],
    ),
    (
        "Matches",
        [contracts.JudgeVerdict, contracts.MatchData, contracts.MatchRecord, contracts.FunnelCounts,
         contracts.MatchRunResult],
    ),
]  # fmt: skip

SERVICES = [
    ("jobs", jobs_service),
    ("people", people_service),
    ("matching", matching_service),
    ("companies", companies_service),
    ("delivery", delivery_service),
    ("agent", agent_service),
]
GATEWAY = [gateway.chat, gateway.chat_stream, gateway.structured, gateway.embed,
           gateway.embedding_spec, gateway.embedding_stats, gateway.resolve_model]  # fmt: skip


def type_name(annotation: Any, metadata: tuple[Any, ...] = ()) -> str:
    for meta in metadata:
        pattern = getattr(meta, "pattern", None)
        if pattern in PATTERN_NAMES:
            return PATTERN_NAMES[pattern]
    origin = get_origin(annotation)
    if origin is Annotated:
        inner, *extra = get_args(annotation)
        return type_name(inner, tuple(extra))
    if origin in (Union, types.UnionType):
        return " | ".join(type_name(arg) for arg in get_args(annotation))
    if origin is Literal:
        return " | ".join(repr(arg) for arg in get_args(annotation))
    if origin is not None:
        args = ", ".join(type_name(arg) for arg in get_args(annotation))
        return f"{origin.__name__}[{args}]"
    if annotation is type(None):
        return "None"
    return getattr(annotation, "__name__", str(annotation))


def default_text(field: Any) -> str:
    if field.is_required():
        return "required"
    if field.default_factory is not None:
        value = field.default_factory()
        return f"`{value!r}`" if not isinstance(value, BaseModel) else f"`{type(value).__name__}()`"
    if field.default is PydanticUndefined:
        return "required"
    default = field.default
    if isinstance(default, enum.Enum):
        return f"`{default.value!r}`"
    return f"`{default!r}`"


def constraints(field: Any) -> str:
    parts = []
    for meta in field.metadata:
        for key in ("ge", "gt", "le", "lt", "min_length", "max_length"):
            value = getattr(meta, key, None)
            if value is not None:
                parts.append(f"{key}={value}")
    return ", ".join(parts)


def model_section(model: type[BaseModel]) -> str:
    bases = [b.__name__ for b in model.__bases__ if b.__name__ not in ("Contract", "BaseModel")]
    title = f"#### `{model.__name__}`" + (f" (extends `{bases[0]}`)" if bases else "")
    doc = inspect.cleandoc(model.__doc__ or "").split("\n\n")[0].replace("\n", " ")
    lines = [title, "", doc, "", "| Field | Type | Default | Rules |", "|---|---|---|---|"]
    for name, field in model.model_fields.items():
        kind = type_name(field.annotation, tuple(field.metadata)).replace("|", "\\|")
        lines.append(f"| `{name}` | `{kind}` | {default_text(field)} | {constraints(field)} |")
    return "\n".join(lines)


def enum_table() -> str:
    lines = ["| Enum | Values |", "|---|---|"]
    for name, obj in vars(enums_module).items():
        if isinstance(obj, type) and issubclass(obj, enum.StrEnum) and obj is not enum.StrEnum:
            values = ", ".join(f"`{member.value}`" for member in obj)
            lines.append(f"| `{name}` | {values} |")
    return "\n".join(lines)


def signature_block(function: Any) -> str:
    """The function's ``def`` line(s) and docstring, exactly as written."""
    source = inspect.getsource(function)
    doc = inspect.getdoc(function) or ""
    header = source.split('"""')[0].rstrip()
    return f"```python\n{header}\n```\n\n{doc}"


def service_sections() -> str:
    parts = []
    for name, module in SERVICES:
        parts.append(f"### `{name}.service` (`app/{name}/service.py`)")
        for func_name, func in vars(module).items():
            if (
                inspect.iscoroutinefunction(func)
                and func.__module__ == module.__name__
                and not func_name.startswith("_")
            ):
                parts.append(f"#### `{name}.service.{func_name}`\n\n{signature_block(func)}")
    return "\n\n".join(parts)


def gateway_sections() -> str:
    parts = []
    for func in GATEWAY:
        parts.append(f"#### `llm.{func.__name__}`\n\n{signature_block(func)}")
    return "\n\n".join(parts)


def generate() -> str:
    documented = {m.__name__ for _, models in MODEL_GROUPS for m in models}
    missing = [
        name for name in contracts.__all__
        if isinstance(getattr(contracts, name), type)
        and issubclass(getattr(contracts, name), BaseModel)
        and name not in documented and name != "Contract"
    ]  # fmt: skip
    if missing:
        raise SystemExit(f"add these contracts to MODEL_GROUPS: {missing}")

    parts = ["## Reference", "", "Everything below is generated from the code.", "", "### Enums", "",
             enum_table()]  # fmt: skip
    for title, models in MODEL_GROUPS:
        parts += ["", f"### {title}", ""]
        parts.append("\n\n".join(model_section(model) for model in models))
    parts += ["", "## Service signatures", "", service_sections()]
    parts += ["", "## Gateway signatures (`app/llm`)", "", gateway_sections()]
    exported = ", ".join(f"`{name}`" for name in llm.__all__)
    parts += ["", f"Everything `app.llm` exports: {exported}."]
    return "\n".join(parts)


def render(current: str) -> str:
    before, _, rest = current.partition(START)
    _, _, after = rest.partition(END)
    return f"{before}{START}\n\n{generate()}\n\n{END}{after}"


def main() -> int:
    current = README.read_text()
    updated = render(current)
    if "--check" in sys.argv:
        if current != updated:
            print(
                "app/contracts/README.md is out of date: run `uv run python -m scripts.contracts_doc`"
            )
            return 1
        print("app/contracts/README.md is up to date")
        return 0
    README.write_text(updated)
    print(f"wrote {README}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
