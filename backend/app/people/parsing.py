"""Resume text in, a grounded ``ProfileData`` out.

``parse_resume_text`` is the eval target for the ``resume_parsing`` suite
(decision B22). It makes one structured call through the gateway, then runs
the grounding check, which drops anything the resume text does not contain.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from app import llm
from app.contracts import ProfileData
from app.llm import Message, ModelTier
from app.people.extract import ResumeUnreadableError
from app.people.grounding import GroundingDrop, RawResume, ground_profile

logger = logging.getLogger(__name__)

PURPOSE = "people.parse_resume"
PROMPT_NAME = "resume_parse"
PROMPT_VERSION_NUMBER = 2
PROMPT_VERSION = f"{PROMPT_NAME}.v{PROMPT_VERSION_NUMBER}"
# Fast tier: on the 12 fixtures it matched or beat smart on every field at 1/16 the cost.
DEFAULT_TIER = ModelTier.FAST
# Long resumes are cut; 30,000 characters is about ten pages of text.
MAX_INPUT_CHARS = 30_000
# Below this many letters there is nothing to parse. A scanned page through a
# text extractor gives 0 to a handful (page numbers, stray glyphs). The stricter
# 200-letter check for scans runs at upload (``extract.MIN_TEXT_LETTERS``); a
# short but real resume ("name, email, three skills") must still parse here.
MIN_PARSE_LETTERS = 20

_PROMPTS = Path(__file__).parent / "prompts"


@cache
def load_prompt(name: str = PROMPT_NAME, version: int = PROMPT_VERSION_NUMBER) -> str:
    return (_PROMPTS / f"{name}.v{version}.md").read_text(encoding="utf-8")


@dataclass
class ParseResult:
    profile: ProfileData
    drops: list[GroundingDrop] = field(default_factory=list)
    prompt_version: str = PROMPT_VERSION


async def parse_resume(text: str, *, model: ModelTier | str = DEFAULT_TIER) -> ParseResult:
    """Parse and ground. Raises ``ResumeUnreadableError`` for text with no content."""
    text = (text or "").strip()
    if sum(ch.isalpha() for ch in text) < MIN_PARSE_LETTERS:
        raise ResumeUnreadableError()
    messages: list[Message] = [
        {"role": "system", "content": load_prompt()},
        {"role": "user", "content": f"Resume text:\n\n{text[:MAX_INPUT_CHARS]}"},
    ]
    raw = await llm.structured(
        messages,
        RawResume,
        purpose=PURPOSE,
        model=model,
        prompt_version=PROMPT_VERSION,
        temperature=None,
    )
    profile, drops = ground_profile(raw, text)
    for drop in drops:
        logger.info(
            "resume fact dropped",
            extra={"field": drop.field, "value": drop.value[:200], "reason": drop.reason},
        )
    return ParseResult(profile=profile, drops=drops)


async def parse_resume_text(text: str) -> ProfileData:
    """The eval target: resume text in, a grounded ``ProfileData`` out.

    One structured call on the ``fast`` tier, then the grounding check.
    Raises ``ResumeUnreadableError`` when the text has no usable content.
    """
    return (await parse_resume(text)).profile
