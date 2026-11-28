"""The loop on its own: the token cap, and an injected instruction does not reach a tool."""

from __future__ import annotations

from typing import Any

from app.agent import loop
from app.agent.toolbox import BaseToolBox, ToolOutcome
from app.llm.tools import ToolSpec
from tests.agent.helpers import Plan, call


class RecordingBox(BaseToolBox):
    def __init__(self) -> None:
        self.ran: list[str] = []

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        self.ran.append(name)
        return ToolOutcome(True, {"filler": "x" * 4000})

    def specs(self) -> list[ToolSpec]:
        return super().specs()


async def run(turn: loop.TurnInput, box: RecordingBox) -> list[Any]:
    return [e async for e in loop.run_turn(turn, box)]


async def test_token_cap_stops_the_turn() -> None:
    Plan(*[[call("get_profile", call_id=f"c{n}")] for n in range(5)]).install()
    box = RecordingBox()
    turn = loop.TurnInput("rules", [], "go", limits=loop.LoopLimits(max_turn_tokens=2_000))
    events = await run(turn, box)
    done = events[-1]
    assert isinstance(done, loop.TurnDone)
    assert done.stop_reason == "token_cap"
    assert done.text == loop.TOKEN_CAP_TEXT
    assert len(box.ran) < 5


async def test_too_many_calls_in_one_round_are_not_run() -> None:
    Plan([call("get_profile", call_id=f"c{n}") for n in range(8)], ["ok"]).install()
    box = RecordingBox()
    events = await run(loop.TurnInput("rules", [], "go"), box)
    results = [e for e in events if isinstance(e, loop.ToolResultEvent)]
    assert len(results) == 8
    assert len(box.ran) == loop.MAX_CALLS_PER_ROUND
    assert not results[-1].outcome.ok


def test_history_drops_a_call_with_no_result() -> None:
    class M:
        def __init__(self, role: str, content: str = "", calls: Any = None, results: Any = None):
            self.role, self.content, self.tool_calls, self.tool_results = (
                role,
                content,
                calls,
                results,
            )

    history = [
        M("user", "hi"),
        M("assistant", "", [{"call_id": "a", "name": "get_profile", "arguments": {}}]),
        M("tool", "", None, [{"call_id": "a", "name": "get_profile", "ok": True, "result": 1}]),
        M("assistant", "", [{"call_id": "b", "name": "get_matches", "arguments": {}}]),
        M("assistant", "answer"),
    ]
    items = loop.history_items(history)
    assert [i.get("call_id") for i in items if "type" in i] == ["a", "a"]
    assert items[-1] == {"role": "assistant", "content": "answer"}
