"""The candidate agent end to end on the fake provider: API, loop, tools, stream, storage."""

from __future__ import annotations

import asyncio
import uuid

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import conversations as service
from app.agent.loop import ROUND_CAP_NOTE
from app.agent.models import Message
from app.core.auth import CurrentUser
from app.matching.models import MatchFeedback
from app.people.models import EmployerBlock, Profile
from tests.agent.conftest import FakeMemory, FakeTailoring, World
from tests.agent.helpers import (
    ALICE,
    API,
    BOB,
    Plan,
    call,
    new_conversation,
    post,
    results_by_name,
    text_of,
)


async def test_unsigned_requests_get_401(client: httpx.AsyncClient) -> None:
    assert (await client.post(f"{API}/conversations")).status_code == 401
    assert (await client.get(f"{API}/conversations")).status_code == 401
    cid = uuid.uuid4()
    response = await client.post(f"{API}/conversations/{cid}/messages", json={"content": "hi"})
    assert response.status_code == 401


async def test_plain_reply_streams_events_in_order_and_is_stored(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    Plan(["Hello! What would you like to do next?"]).install()
    cid = await new_conversation(client, ALICE)
    response, evs = await post(client, ALICE, cid, "Hi there")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    types = [e["type"] for e in evs]
    assert types[0] == "message_start"
    assert types[1] == "memory_update"
    assert types[-1] == "message_end"
    assert set(types[2:-1]) == {"text_delta"}
    assert text_of(evs) == "Hello! What would you like to do next?"
    end = evs[-1]
    assert end["stop_reason"] == "done"
    assert end["message_id"] == evs[0]["message_id"]
    assert end["input_tokens"] > 0 and end["output_tokens"] > 0

    # Memory ran on the message, with its id.
    assert len(memory.calls) == 1
    assert str(memory.calls[0]["message_id"]) == evs[0]["user_message_id"]

    stored = (await client.get(f"{API}/conversations/{cid}/messages", headers=ALICE)).json()
    assert [(m["role"], m["content"]) for m in stored["items"]] == [
        ("user", "Hi there"),
        ("assistant", "Hello! What would you like to do next?"),
    ]
    assert stored["items"][1]["id"] == evs[0]["message_id"]
    conversations = (await client.get(f"{API}/conversations", headers=ALICE)).json()["items"]
    assert conversations[0]["title"] == "Hi there"
    assert conversations[0]["profile_id"] == str(world.profile.id)


async def test_memory_update_is_streamed_and_reaches_the_prompt(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    plan = Plan([call("remember")], ["Got it: remote roles only."]).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "I only want remote work")
    update = next(e for e in evs if e["type"] == "memory_update")
    assert update["ok"] is True
    assert update["learned"] == ["You only want remote roles."]
    assert "You only want remote roles." in plan.seen[0][0]["content"]  # system prompt
    remember = results_by_name(evs)["remember"]
    assert remember["ok"] is True
    assert remember["result"]["learned"] == ["You only want remote roles."]


async def test_every_tool_acts_on_the_signed_in_persons_data(
    client: httpx.AsyncClient,
    db: AsyncSession,
    world: World,
    memory: FakeMemory,
    tailoring: FakeTailoring,
) -> None:
    kept, aside = str(world.kept.id), str(world.aside.id)
    Plan(
        [
            call("get_profile"),
            call("search_jobs", query="payments engineer", work_modes=["remote"]),
            call("get_matches", status="all"),
            call("explain_match", match_id=aside),
        ],
        [
            call("find_matches"),
            call("tailor_resume", job_id=str(world.kept_job.id)),
            call("hide_from_employer", domain="https://www.Acme.com/careers"),
            call("give_feedback", match_id=kept, action="saved"),
            call("set_visibility", visibility="hidden"),
            call("remember"),
        ],
        ["All done."],
    ).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "Do everything please")
    results = results_by_name(evs)
    assert set(results) == {
        "get_profile",
        "search_jobs",
        "get_matches",
        "explain_match",
        "find_matches",
        "tailor_resume",
        "hide_from_employer",
        "give_feedback",
        "set_visibility",
        "remember",
    }
    assert all(r["ok"] for r in results.values()), results

    assert results["get_profile"]["result"]["current_company"] == "Paywise"
    titles = {j["title"] for j in results["search_jobs"]["result"]["jobs"]}
    assert "Staff Payments Engineer" in titles
    assert "Onsite Backend Lead" not in titles  # the remote filter applied
    statuses = {m["match_id"]: m["status"] for m in results["get_matches"]["result"]["matches"]}
    assert statuses == {kept: "kept", aside: "set_aside"}
    explained = results["explain_match"]["result"]
    assert explained["set_aside_reason"] == world.aside.ruled_out_reason
    assert explained["title"] == "Onsite Backend Lead"
    assert results["find_matches"]["result"]["state"] == "queued"
    assert tailoring.calls == [(world.profile.id, world.kept_job.id)]
    assert results["hide_from_employer"]["result"]["hidden_from"] == ["acme.com"]

    # The changes really happened, for Alice's profile.
    runs = await db.scalar(
        text(
            "SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'matching.run_for_profile'"
            " AND args->>'profile_id' = :pid"
        ),
        {"pid": str(world.profile.id)},
    )
    assert runs == 1
    profile_id, kept_id, alice_id = world.profile.id, world.kept.id, world.alice.id
    db.expire_all()
    profile = await db.get(Profile, profile_id)
    assert profile is not None and profile.visibility == "hidden"
    blocks = (await db.scalars(select(EmployerBlock.company_domain))).all()
    assert blocks == ["acme.com"]
    feedback = (await db.scalars(select(MatchFeedback))).all()
    assert [(f.match_id, f.action, f.actor_id) for f in feedback] == [(kept_id, "saved", alice_id)]

    # Stored: user, assistant+calls, tool results, assistant+calls, tool results, final.
    rows = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(cid))
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    assert [r.role for r in rows] == ["user", "assistant", "tool", "assistant", "tool", "assistant"]
    assert [c["name"] for c in rows[1].tool_calls or []] == [
        "get_profile",
        "search_jobs",
        "get_matches",
        "explain_match",
    ]
    assert len(rows[2].tool_results or []) == 4
    assert rows[-1].content == "All done."

    # Event order: every tool_call comes before its tool_result.
    order = [(e["type"], e.get("call_id")) for e in evs]
    for e in evs:
        if e["type"] == "tool_result":
            assert order.index(("tool_call", e["call_id"])) < order.index(
                ("tool_result", e["call_id"])
            )


async def test_ids_from_another_person_are_refused(
    client: httpx.AsyncClient, db: AsyncSession, world: World, memory: FakeMemory
) -> None:
    """Bob's agent cannot explain, save or dismiss Alice's match."""
    bob_profile = Profile(user_id=world.bob.id, headline="Designer")
    db.add(bob_profile)
    await db.commit()
    Plan(
        [
            call("explain_match", match_id=str(world.kept.id)),
            call("give_feedback", match_id=str(world.kept.id), action="dismissed"),
        ],
        ["I could not find that match."],
    ).install()
    cid = await new_conversation(client, BOB)
    _, evs = await post(client, BOB, cid, "Explain that match")
    results = results_by_name(evs)
    assert results["explain_match"] == {
        "type": "tool_result",
        "call_id": "call_explain_match",
        "name": "explain_match",
        "ok": False,
        "error": "No such match for you.",
    }
    assert results["give_feedback"]["ok"] is False
    assert await db.scalar(select(func.count()).select_from(MatchFeedback)) == 0


async def test_a_tool_error_is_surfaced_honestly(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    """Tailoring fails: the stream says so, the model sees the error, nothing is stored."""
    from app.agent import ports
    from app.core.errors import ServiceUnavailableError

    class BrokenTailoring:
        async def create_draft(self, session, *, profile_id, job_id):  # type: ignore[no-untyped-def]
            raise ServiceUnavailableError("The tailoring service is down.")

    ports.set_tailoring(BrokenTailoring())
    plan = Plan(
        [call("tailor_resume", job_id=str(world.kept_job.id))],
        ["Sorry, I could not start the tailored resume: the service is down."],
    ).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "Tailor my resume for the payments job")
    result = results_by_name(evs)["tailor_resume"]
    assert result["ok"] is False
    assert result["error"] == "The tailoring service is down."
    second_round = plan.seen[1]
    outputs = [i for i in second_round if i.get("type") == "tool_result"]
    assert '"ok": false' in outputs[0]["output"]
    assert "down" in outputs[0]["output"]


async def test_tailor_resume_starts_a_real_draft(
    client: httpx.AsyncClient, db: AsyncSession, world: World, memory: FakeMemory
) -> None:
    """No fake: the real tailoring service writes a pending draft and queues its task."""
    from app.delivery.models import TailoredResume

    Plan([call("tailor_resume", job_id=str(world.kept_job.id))], ["Started a draft."]).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "Tailor my resume for the payments job")
    result = results_by_name(evs)["tailor_resume"]
    assert result["ok"] is True, result
    assert result["result"]["status"] == "draft"
    assert result["result"]["draft_status"] == "pending"
    profile_id, job_id = world.profile.id, world.kept_job.id
    row = await db.get(TailoredResume, uuid.UUID(result["result"]["tailored_resume_id"]))
    assert row is not None
    assert (row.profile_id, row.job_id) == (profile_id, job_id)
    queued = await db.scalar(
        text(
            "SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'delivery.tailor_resume'"
            " AND args->>'tailored_resume_id' = :rid"
        ),
        {"rid": str(row.id)},
    )
    assert queued == 1


async def test_bad_arguments_and_unknown_tools_are_errors_not_crashes(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    Plan(
        [
            call("explain_match", match_id="not-a-uuid"),
            call("launch_rocket"),
            call("set_visibility", visibility="public"),
        ],
        ["Something went wrong with those."],
    ).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "go")
    results = results_by_name(evs)
    assert all(r["ok"] is False for r in results.values())
    assert results["launch_rocket"]["error"] == "There is no tool called 'launch_rocket'."
    assert results["explain_match"]["error"].startswith("Bad arguments: match_id")
    assert evs[-1]["stop_reason"] == "done"


async def test_round_cap_stops_tool_calls_and_forces_an_answer(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    loops = [[call("get_profile", call_id=f"c{n}")] for n in range(5)]
    plan = Plan(*loops, ["Here is what I have so far."]).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "keep looking")
    assert len(plan.seen) == 6
    assert all(offered for offered in plan.offered[:5])
    assert plan.offered[5] == []  # the last round offers no tools
    assert plan.seen[5][-1]["content"] == ROUND_CAP_NOTE
    assert evs[-1]["stop_reason"] == "round_cap"
    assert sum(e["type"] == "tool_result" for e in evs) == 5


async def test_model_failure_gives_an_error_event_and_keeps_what_was_said(
    client: httpx.AsyncClient, db: AsyncSession, world: World, memory: FakeMemory
) -> None:
    from app.llm import tools as llm_tools
    from app.llm.errors import LlmError

    Plan([call("get_profile")]).install()
    cid = await new_conversation(client, ALICE)
    # Round one works; round two fails with a non-retryable error.
    original = llm_tools.fake_tools.stream_tools
    count = {"n": 0}

    async def flaky(request):  # type: ignore[no-untyped-def]
        count["n"] += 1
        if count["n"] == 2:
            raise LlmError("provider down", retryable=False)
        async for event in original(request):
            yield event

    llm_tools.fake_tools.stream_tools = flaky  # type: ignore[method-assign]
    try:
        _, evs = await post(client, ALICE, cid, "what is on my profile")
    finally:
        llm_tools.fake_tools.stream_tools = original  # type: ignore[method-assign]
    types = [e["type"] for e in evs]
    assert types[-2:] == ["error", "message_end"]
    assert evs[-1]["stop_reason"] == "error"
    assert evs[-2]["code"] == "llm_error"
    roles = (
        await db.scalars(
            select(Message.role)
            .where(Message.conversation_id == uuid.UUID(cid))
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    assert roles == ["user", "assistant", "tool", "assistant"]


async def test_one_user_cannot_read_or_post_to_anothers_conversation(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    Plan(["hi"]).install()
    cid = await new_conversation(client, ALICE)
    await post(client, ALICE, cid, "hello")
    assert (await client.get(f"{API}/conversations/{cid}", headers=BOB)).status_code == 404
    assert (await client.get(f"{API}/conversations/{cid}/messages", headers=BOB)).status_code == 404
    response, _ = await post(client, BOB, cid, "let me in")
    assert response.status_code == 404
    assert (await client.get(f"{API}/conversations", headers=BOB)).json()["items"] == []
    stored = (await client.get(f"{API}/conversations/{cid}/messages", headers=ALICE)).json()
    assert len(stored["items"]) == 2  # Bob's message was never stored


async def test_cookie_writes_need_the_csrf_header(
    client: httpx.AsyncClient, db: AsyncSession, world: World
) -> None:
    from app.core.auth_config import get_auth_settings
    from app.core.auth_sessions import create_session

    issued = await create_session(db, world.alice, user_agent=None, ip_address=None)
    await db.commit()
    token = issued.token
    settings = get_auth_settings()
    client.cookies.set(settings.session_cookie_name, token)
    try:
        response = await client.post(f"{API}/conversations")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "csrf_failed"
    finally:
        client.cookies.clear()


async def test_a_dropped_connection_does_not_lose_the_reply(
    db: AsyncSession, world: World, memory: FakeMemory
) -> None:
    Plan([call("get_matches")], ["You have one kept match: Staff Payments Engineer."]).install()
    user = CurrentUser(id=world.alice.id, email="alice@example.com", role="candidate")
    view = await service.create_conversation(db, user)
    await db.commit()

    turn = service.start_turn(user, view.id, "show my matches")
    stream = turn.events()
    first = await anext(stream)
    assert first["type"] == "message_start"
    await stream.aclose()  # the client went away after the first event
    await asyncio.wait_for(turn.wait(), 10)

    stored = await service.list_messages(db, user, view.id)
    assert [m.role for m in stored] == ["user", "assistant", "tool", "assistant"]
    assert stored[-1].content == "You have one kept match: Staff Payments Engineer."
    assert stored[-1].id == uuid.UUID(first["message_id"])


async def test_a_second_message_while_answering_is_a_409(
    client: httpx.AsyncClient, db: AsyncSession, world: World, memory: FakeMemory
) -> None:
    gate = asyncio.Event()

    class SlowMemory(FakeMemory):
        async def extract_and_apply(self, session, **kwargs):  # type: ignore[no-untyped-def]
            await gate.wait()
            return await super().extract_and_apply(session, **kwargs)

    from app.agent import ports

    ports.set_memory(SlowMemory())
    Plan(["ok"]).install()
    user = CurrentUser(id=world.alice.id, email="alice@example.com", role="candidate")
    view = await service.create_conversation(db, user)
    await db.commit()
    turn = service.start_turn(user, view.id, "first")
    response, _ = await post(client, ALICE, str(view.id), "second")
    assert response.status_code == 409
    gate.set()
    await asyncio.wait_for(turn.wait(), 10)


async def test_history_is_replayed_with_tool_calls_and_results(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    plan_ref = Plan([call("get_profile")], ["You are a backend engineer."], ["Yes, still."])
    plan_ref.install()
    cid = await new_conversation(client, ALICE)
    await post(client, ALICE, cid, "who am I")
    await post(client, ALICE, cid, "still?")
    third = plan_ref.seen[2]
    kinds = [i.get("role") or i.get("type") for i in third]
    assert kinds == ["system", "user", "tool_call", "tool_result", "assistant", "user"]


async def test_no_profile_still_interviews_and_tools_say_why(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    Plan(
        [call("get_matches")], ["Upload a resume first. What would you like to do next?"]
    ).install()
    cid = await new_conversation(client, BOB)
    _, evs = await post(client, BOB, cid, "show my matches")
    update = next(e for e in evs if e["type"] == "memory_update")
    assert update["ok"] is False
    assert memory.calls == []  # nothing to store preferences on
    result = results_by_name(evs)["get_matches"]
    assert result == {
        "type": "tool_result",
        "call_id": "call_get_matches",
        "name": "get_matches",
        "ok": False,
        "error": "You have no profile yet. Upload a resume first.",
    }


async def test_explain_match_finds_a_match_by_its_job(
    client: httpx.AsyncClient, world: World, memory: FakeMemory
) -> None:
    Plan(
        [
            call("explain_match", call_id="a", job_id=str(world.aside_job.id)),
            call("explain_match", call_id="b", job_id=str(world.injected_job.id)),
            call("explain_match", call_id="c"),
        ],
        ["ok"],
    ).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "why was the onsite one set aside")
    results = {e["call_id"]: e for e in evs if e["type"] == "tool_result"}
    assert results["a"]["result"]["set_aside_reason"] == world.aside.ruled_out_reason
    assert results["b"]["error"] == "That job has no stored match for you."
    assert results["c"]["ok"] is False and "exactly one" in results["c"]["error"]


async def test_real_memory_stores_and_closes_what_the_person_said(
    client: httpx.AsyncClient, db: AsyncSession, world: World
) -> None:
    """No fake memory: the real P2-S1 service runs on every message, in the turn's
    transaction, and its rows survive the turn."""
    from app.agent.memory import extract as ex
    from app.agent.models import MemoryEvent
    from app.llm import gateway
    from app.people.models import Preference
    from tests.agent.memory.helpers import raw_op, reply

    profile_id = world.profile.id
    Plan(["Got it: no onsite roles."], ["Okay, onsite is fine again."], ["Hello."]).install()
    cid = await new_conversation(client, ALICE)

    gateway.fake_llm.on_structured(
        ex.PURPOSE, reply(raw_op(statement="I will never work onsite", values=["onsite"]))
    )
    _, evs = await post(client, ALICE, cid, "I will never work onsite")
    update = next(e for e in evs if e["type"] == "memory_update")
    assert update["ok"] is True and len(update["created"]) == 1 and update["closed"] == []
    created_id = update["created"][0]

    gateway.fake_llm.on_structured(
        ex.PURPOSE, reply(raw_op("close", target="p1", statement="onsite is fine now"))
    )
    _, evs = await post(client, ALICE, cid, "Actually onsite is fine now")
    update = next(e for e in evs if e["type"] == "memory_update")
    assert update["ok"] is True and update["closed"] == [created_id]

    gateway.fake_llm.on_structured(ex.PURPOSE, reply())
    _, evs = await post(client, ALICE, cid, "hi")
    assert next(e for e in evs if e["type"] == "memory_update")["learned"] == []

    db.expire_all()
    row = await db.get(Preference, uuid.UUID(created_id))
    assert row is not None and row.active is False and row.closed_at is not None
    assert row.profile_id == profile_id
    events = (
        await db.scalars(select(MemoryEvent).where(MemoryEvent.conversation_id == uuid.UUID(cid)))
    ).all()
    assert len(events) == 3  # one per user message, "nothing learned" included

    # After a reload the messages API carries each user message's memory note.
    listed = (await client.get(f"/api/agent/conversations/{cid}/messages", headers=ALICE)).json()
    notes = [m["memory_update"] for m in listed["items"] if m["role"] == "user"]
    assert notes[0]["learned"] and notes[0]["created"] == [created_id]
    assert notes[1]["closed"] == [created_id]
    assert notes[2] == {"learned": [], "created": [], "closed": []}
    assert all(m["memory_update"] is None for m in listed["items"] if m["role"] == "assistant")
