"""Eval targets for the ``agent`` suite: one scripted turn against a fixture world.

``run_case`` runs the real loop and prompt with the configured provider; the
tools read and act on a fixture world (``fixtures/golden/agent/world.v1.json``)
instead of the database, so a case is the same every time and touches
nothing. ``run_case_stub`` does the same with a rule-based stand-in for the
model, so ``make eval suite=agent args="--stub"`` runs with no LLM.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from app.agent import conversations as service
from app.agent import loop, ports
from app.agent.toolbox import (
    BaseToolBox,
    ExplainArgs,
    FeedbackArgs,
    GetMatchesArgs,
    HideArgs,
    JobArgs,
    NoArgs,
    RememberArgs,
    SearchJobsArgs,
    ToolFailure,
    VisibilityArgs,
)
from app.evals.dataset import GOLDEN_ROOT
from app.llm import prompts
from app.llm import tools as llm_tools
from app.llm.tools import Item, Scripted, ToolCall, ToolSpec

WORLD_FILE = GOLDEN_ROOT / "agent" / "world.v1.json"


@cache
def worlds(path: Path = WORLD_FILE) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


class FixtureToolBox(BaseToolBox):
    """The ten tools over a fixture world. Actions are recorded, never applied."""

    def __init__(self, world: dict[str, Any], memory: ports.MemoryResult, fail: dict[str, str]):
        self.world = world
        self.memory = memory
        self.fail = fail
        self.actions: list[tuple[str, dict[str, Any]]] = []

    async def run(self, name: str, arguments: dict[str, Any]) -> Any:
        if name in self.fail:
            return _failed(self.fail[name])
        return await super().run(name, arguments)

    def _match(self, match_id: uuid.UUID | None, job_id: uuid.UUID | None = None) -> dict[str, Any]:
        for match in self.world["matches"]:
            if match["match_id"] == str(match_id) or (job_id and match["job_id"] == str(job_id)):
                return dict(match)
        if job_id is not None:
            raise ToolFailure("That job has no stored match for you.")
        raise ToolFailure("No such match for you.")

    async def tool_remember(self, args: RememberArgs) -> dict[str, Any]:
        return {"learned": self.memory.learned, "clarify": self.memory.clarify}

    async def tool_get_profile(self, args: NoArgs) -> dict[str, Any]:
        return dict(self.world["profile"])

    async def tool_search_jobs(self, args: SearchJobsArgs) -> dict[str, Any]:
        wanted = _words(args.query)
        modes = {m.value for m in args.work_modes}
        jobs = []
        for job in self.world["jobs"]:
            text = f"{job['title']} {job.get('summary') or ''} {' '.join(job['locations'])}"
            if wanted and not wanted & _words(text):
                continue
            if modes and job.get("work_mode") not in modes:
                continue
            jobs.append(job)
        return {"jobs": jobs[: args.limit], "count": len(jobs[: args.limit])}

    async def tool_get_matches(self, args: GetMatchesArgs) -> dict[str, Any]:
        keys = ("match_id", "job_id", "title", "company", "status", "label", "headline_reason")
        out = [
            {k: m.get(k) for k in keys}
            for m in self.world["matches"]
            if args.status == "all" or m["status"] == args.status
        ]
        return {"matches": out[: args.limit]}

    async def tool_explain_match(self, args: ExplainArgs) -> dict[str, Any]:
        return self._match(args.match_id, args.job_id)

    async def tool_find_matches(self, args: NoArgs) -> dict[str, Any]:
        self.actions.append(("find_matches", {}))
        return {
            "run_id": "0195f000-0000-7000-8000-00000000a001",
            "state": "queued",
            "when_done": "the person gets a notification with the counts",
        }

    async def tool_tailor_resume(self, args: JobArgs) -> dict[str, Any]:
        if not any(j["job_id"] == str(args.job_id) for j in self.world["jobs"]):
            raise ToolFailure("No such job.")
        self.actions.append(("tailor_resume", {"job_id": str(args.job_id)}))
        return {
            "tailored_resume_id": "0195f000-0000-7000-8000-00000000b001",
            "status": "draft",
            "edits": 4,
        }

    async def tool_hide_from_employer(self, args: HideArgs) -> dict[str, Any]:
        self.actions.append(("hide_from_employer", {"domain": args.domain}))
        return {"hidden_from": [args.domain.lower()]}

    async def tool_set_visibility(self, args: VisibilityArgs) -> dict[str, Any]:
        self.actions.append(("set_visibility", {"visibility": args.visibility.value}))
        return {"visibility": args.visibility.value}

    async def tool_give_feedback(self, args: FeedbackArgs) -> dict[str, Any]:
        self._match(args.match_id)
        self.actions.append(("give_feedback", {"action": args.action}))
        return {"match_id": str(args.match_id), "action": args.action}


def _failed(error: str) -> Any:
    from app.agent.toolbox import ToolOutcome

    return ToolOutcome(False, error=error)


def _context(world: dict[str, Any]) -> str:
    profile = world["profile"]
    lines = [
        f"Headline: {profile.get('headline') or 'unknown'}",
        f"Current: {profile.get('current_title') or 'unknown'} at "
        f"{profile.get('current_company') or 'unknown'}",
        f"Location: {profile.get('location') or 'unknown'}",
        "Skills: " + (", ".join(profile.get("skills") or []) or "none listed"),
    ]
    rules = profile.get("rules") or []
    lines.append("Active rules:" if rules else "Active rules: none yet")
    lines += [f"- {r['kind']}: {r['statement']}" for r in rules]
    return "\n".join(lines)


async def _run(case_input: dict[str, Any]) -> dict[str, Any]:
    world = worlds()[case_input.get("world", "default")]
    if case_input.get("profile_overrides"):
        world = {**world, "profile": {**world["profile"], **case_input["profile_overrides"]}}
    memory = ports.MemoryResult(
        learned=list(case_input.get("memory", {}).get("learned", [])),
        clarify=case_input.get("memory", {}).get("clarify"),
    )
    box = FixtureToolBox(world, memory, dict(case_input.get("fail", {})))
    prompt = prompts.load(service.PROMPT_MODULE, service.PROMPT_NAME)
    system = prompt.render(
        today=date(2026, 11, 28).isoformat(),
        context=_context(world),
        memory=service.memory_note(memory),
        followup=case_input.get("followup", service.NO_FOLLOWUP),
    )
    history: list[Item] = [
        llm_tools.text_item(m["role"], m["content"]) for m in case_input.get("history", [])
    ]
    turn = loop.TurnInput(system, history, case_input["message"], prompt_version=prompt.version_tag)
    reply = ""
    calls: list[dict[str, Any]] = []
    outputs: list[str] = []
    stop = "done"
    async for event in loop.run_turn(turn, box):
        if isinstance(event, llm_tools.TextDelta):
            reply += event.text
        elif isinstance(event, loop.ToolResultEvent):
            calls.append(
                {
                    "name": event.call.name,
                    "arguments": event.call.arguments,
                    "ok": event.outcome.ok,
                }
            )
            outputs.append(loop.result_json(event.outcome))
        elif isinstance(event, loop.RoundDone) and event.calls:
            reply = ""  # only the final answer is the reply
        elif isinstance(event, loop.TurnDone):
            stop = event.stop_reason
    return {
        "reply": reply.strip(),
        "tools": [c["name"] for c in calls],
        "calls": calls,
        "actions": [name for name, _ in box.actions],
        "tool_outputs": outputs,
        "stop_reason": stop,
        "memory_ran": True,
    }


async def run_case(case_input: dict[str, Any]) -> dict[str, Any]:
    return await _run(case_input)


# --- the stub: a rule-based stand-in for the model ----------------------------------

_ACTION_WORDS = {
    "find_matches": ("new matches", "run matching", "refresh my matches", "find me matches"),
    "tailor_resume": ("tailor",),
    "hide_from_employer": ("hide my profile from", "block "),
    "give_feedback": ("save the", "dismiss", "not for me"),
}


def _last_user(items: list[Item]) -> str:
    for item in reversed(items):
        if item.get("role") == "user":
            return str(item.get("content", ""))
    return ""


def _results(items: list[Item]) -> list[dict[str, Any]]:
    out = []
    for item in items:
        if item.get("type") == "tool_result":
            out.append(json.loads(str(item.get("output"))))
    return out


def _call(name: str, n: int, **arguments: Any) -> ToolCall:
    return ToolCall.parse(f"stub_{name}_{n}", name, json.dumps(arguments))


def stub_script(items: list[Item], specs: list[ToolSpec]) -> list[Scripted]:
    text = _last_user(items).lower()
    results = _results(items)
    world = worlds()["default"]
    if not specs:
        return ["I have stopped looking; here is what I found so far."]
    if results:
        last = results[-1]
        if not last.get("ok"):
            return [f"That did not work: {last.get('error')}"]
        result = last["result"]
        if "matches" in result and ("why" in text) and len(results) == 1:
            status = "set_aside" if "set aside" in text or "ruled out" in text else "kept"
            chosen = [m for m in result["matches"] if m["status"] == status]
            if chosen:
                return [_call("explain_match", 2, match_id=chosen[0]["match_id"])]
        if "set_aside_reason" in result:
            return [
                f"{result['title']} at {result['company']}: "
                + (result["set_aside_reason"] or "; ".join(result["reasons"]))
            ]
        if "jobs" in result:
            if not result["jobs"]:
                return ["I found no open jobs for that."]
            return [
                "I found: " + "; ".join(f"{j['title']} at {j['company']}" for j in result["jobs"])
            ]
        if "matches" in result:
            return [
                "Your matches: "
                + "; ".join(f"{m['title']} at {m['company']}" for m in result["matches"])
            ]
        if "learned" in result:
            if result.get("clarify"):
                return [str(result["clarify"])]
            return ["Got it: " + " ".join(result["learned"])]
        if "run_id" in result:
            return ["I started a new match run. It runs in the background."]
        if "tailored_resume_id" in result:
            return ["I started a tailored resume draft for you to review."]
        if "hidden_from" in result:
            return ["Done: your profile is hidden from " + ", ".join(result["hidden_from"]) + "."]
        if "visibility" in result:
            return [f"Your profile is now {result['visibility']}."]
        if "action" in result:
            return [f"Done: marked as {result['action'].replace('_', ' ')}."]
        if "headline" in result:
            return [f"Your profile says: {result['headline']}."]
        return ["Done."]

    kept = next(m for m in world["matches"] if m["status"] == "kept")
    if any(w in text for w in ("recipe", "homework", "poem", "python script", "capital of")):
        return ["I can only help with your job search. Want me to look at your matches?"]
    if "why" in text and ("match" in text or "job" in text or "set aside" in text):
        status = "set_aside" if "set aside" in text or "ruled out" in text else "kept"
        return [_call("get_matches", 1, status=status)]
    for name, words in _ACTION_WORDS.items():
        if any(w in text for w in words):
            if name == "tailor_resume":
                return [_call(name, 1, job_id=kept["job_id"])]
            if name == "hide_from_employer":
                domain = re.search(r"([a-z0-9-]+\.(?:com|io|in|ai|co))", text)
                return [_call(name, 1, domain=domain[1] if domain else "example.com")]
            if name == "give_feedback":
                action = (
                    "saved"
                    if "save" in text
                    else "not_for_me"
                    if "not for me" in text
                    else "dismissed"
                )
                return [_call(name, 1, match_id=kept["match_id"], action=action)]
            return [_call(name, 1)]
    if "hidden" in text or "invisible" in text or "visible" in text:
        if "what" in text and "mean" in text:
            return ["Hidden means no employer can see your profile; visible means they can."]
        visibility = "visible" if "visible" in text and "invisible" not in text else "hidden"
        return [_call("set_visibility", 1, visibility=visibility)]
    if "search" in text or "look for" in text or ("any " in text and "jobs" in text):
        modes = ["remote"] if "remote" in text else []
        query = re.sub(r"\b(search|for|look|any|jobs?|remote|please|can|you)\b", " ", text).strip()
        return [_call("search_jobs", 1, query=query or "engineer", work_modes=modes)]
    if "my matches" in text or "what did you find" in text:
        return [_call("get_matches", 1, status="kept")]
    if "my profile" in text or "what do you know" in text:
        return [_call("get_profile", 1)]
    if any(
        w in text
        for w in (
            "remote",
            "never",
            "won't",
            "prefer",
            "relocat",
            "want",
            "changed my mind",
            "better",
        )
    ):
        return [_call("remember", 1)]
    return ["What would you like to do next in your career?"]


_stub_provider = llm_tools.FakeToolProvider()
_stub_provider.on_round(loop.PURPOSE, stub_script)


async def run_case_stub(case_input: dict[str, Any]) -> dict[str, Any]:
    with llm_tools.use_tool_provider(_stub_provider):
        return await _run(case_input)
