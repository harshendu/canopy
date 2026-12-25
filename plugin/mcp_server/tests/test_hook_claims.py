"""The hook tools and the session's claims (docs/LEARNING_SUITE.md §16.1).

Every session a person runs shares their token, so the token's active claims are not all this
session's: a claim is this session's when it carries one of the session refs this server has
used. The hooks tell a session to continue only those, and give the others one line.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

import tools.work as work


class FakeMCP:
    def __init__(self) -> None:
        self.tools: dict = {}

    def tool(self, fn):
        self.tools[fn.__name__] = fn
        return fn


class FakeClient:
    """canopy, answering the token's active claims and each heartbeat."""

    def __init__(self, claims: list[dict], *, per_caller: bool = False,
                 stop: frozenset[int] = frozenset()) -> None:
        self.claims = claims
        self.per_caller = per_caller
        self.token = "the-person's-token"
        self.stop = stop
        self.beats: list[int] = []
        self.available: dict | None = {"total": 0, "items": []}
        self.bodies: dict[int, dict] = {}

    async def get(self, path: str, params: dict | None = None) -> list[dict] | dict:
        if path == "/gates":
            return []
        if path == "/work/available":
            assert params == {"limit": 5}
            if self.available is None:  # an older canopy
                request = httpx.Request("GET", "http://canopy.test/work/available")
                raise httpx.HTTPStatusError(
                    "404", request=request, response=httpx.Response(404, request=request))
            return self.available
        assert path == "/work/claims" and params == {"mine": "true", "state": "active"}
        return list(self.claims)

    async def post(self, path: str, body: dict) -> dict:
        claim_id = int(path.split("/")[3])
        self.beats.append(claim_id)
        self.bodies[claim_id] = dict(body)
        if claim_id in self.stop:
            return {"directive": "stop", "reason": "a person took it over"}
        return {"directive": "continue"}


@pytest.fixture(autouse=True)
def fresh_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server just started for the session `session-one`."""
    monkeypatch.setattr(work, "_hook_session_id", None)
    monkeypatch.setattr(work, "_hook_session_ids", set(), raising=False)
    monkeypatch.setattr(work, "_reminded", set())
    monkeypatch.setattr(work, "_claims_seen", {})
    monkeypatch.setattr(work, "_last_beat", {})
    monkeypatch.delenv("CANOPY_SESSION_REF", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-one")


def _claim(claim_id: int, task_id: int, session_ref: str | None) -> dict:
    return {"id": claim_id, "task_id": task_id, "role": "implementer", "stage": "In Progress",
            "session_ref": session_ref}


def _tools(client: FakeClient) -> dict:
    mcp = FakeMCP()
    work.register(mcp, client)
    return mcp.tools


def _context(result: dict) -> str:
    return result.get("hookSpecificOutput", {}).get("additionalContext", "")


def test_the_first_heartbeat_tells_a_session_only_of_its_own_claims() -> None:
    client = FakeClient([_claim(1, 10, "session-one"), _claim(2, 20, "session-two"),
                         _claim(3, 30, None)])
    text = _context(asyncio.run(_tools(client)["heartbeat"]()))
    assert "this session holds claim 1" in text and "get_work_brief(10)" in text
    assert "claim 2" not in text and "claim 3" not in text
    assert "get_work_brief(20)" not in text and "get_work_brief(30)" not in text
    assert "2 other claims under your token belong to other sessions" in text
    assert len(text.splitlines()) == 2


def test_a_second_session_on_the_same_token_is_not_told_to_continue(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-two")
    client = FakeClient([_claim(1, 10, "session-one")])
    text = _context(asyncio.run(_tools(client)["heartbeat"]()))
    assert "holds" not in text and "get_work_brief(10)" not in text
    assert text == ("canopy: 1 other claim under your token belongs to another session "
                    "(claim 1 on task 10); leave it to that session.")


def test_after_a_clear_the_session_keeps_the_claims_it_made_before() -> None:
    client = FakeClient([_claim(1, 10, "session-one"), _claim(4, 40, "session-one-b"),
                         _claim(2, 20, "session-two")])
    tools = _tools(client)
    text = _context(asyncio.run(tools["session_context"](session_id="session-one-b")))
    assert "this session holds claim 1" in text and "this session holds claim 4" in text
    assert "get_work_brief(20)" not in text
    assert "1 other claim under your token belongs to another session" in text
    # The reminder stands for the first heartbeat's: the heartbeat does not repeat it.
    assert _context(asyncio.run(tools["heartbeat"]())) == ""


def test_the_stop_hook_holds_a_session_back_only_for_its_own_claims() -> None:
    others = FakeClient([_claim(2, 20, "session-two")])
    assert asyncio.run(_tools(others)["handoff_check"]()) == {}
    mine = FakeClient([_claim(1, 10, "session-one"), _claim(2, 20, "session-two")])
    held = asyncio.run(_tools(mine)["handoff_check"]())
    assert held["decision"] == "block"
    assert "claim 1 on task 10" in held["reason"] and "claim 2" not in held["reason"]


def test_a_stop_reaches_only_the_session_whose_claim_it_is() -> None:
    client = FakeClient([_claim(1, 10, "session-one"), _claim(2, 20, "session-two")],
                        stop=frozenset({1, 2}))
    text = _context(asyncio.run(_tools(client)["heartbeat"]()))
    assert "STOP on claim 1" in text and "STOP on claim 2" not in text


def test_a_heartbeat_keeps_a_siblings_lease_without_joining_its_claim() -> None:
    """The hook renews every active claim of the token, but only this session's own carry its
    ref: canopy keeps a ref a heartbeat brings as a session that worked under the claim, so a
    sibling's lease kept alive would make the two sessions one for `distinct_actor` by session
    (the one-person preset's separate sessions — a review refused `same_actor`, or a review
    labelled "the same session")."""
    client = FakeClient([_claim(1, 10, "session-one"), _claim(2, 20, "session-two"),
                         _claim(3, 30, None)])
    asyncio.run(_tools(client)["heartbeat"]())
    assert sorted(client.beats) == [1, 2, 3]
    assert client.bodies[1] == {"session_ref": "session-one"}
    assert client.bodies[2] == {} and client.bodies[3] == {}


def test_a_per_caller_heartbeat_names_no_session() -> None:
    client = FakeClient([_claim(1, 10, None)], per_caller=True)
    asyncio.run(_tools(client)["heartbeat"]())
    assert client.beats == [1] and client.bodies[1] == {}


def test_the_first_heartbeat_beats_on_a_machine_just_booted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`time.monotonic()` counts from boot on Linux: five seconds after boot, a claim that
    never beat is still due, so the first heartbeat posts and its STOP is seen."""
    monkeypatch.setattr(work.time, "monotonic", lambda: 5.0)
    client = FakeClient([_claim(1, 10, "session-one")], stop=frozenset({1}))
    tools = _tools(client)
    text = _context(asyncio.run(tools["heartbeat"]()))
    assert client.beats == [1]
    assert "STOP on claim 1" in text
    asyncio.run(tools["heartbeat"]())  # within the minute: no second beat
    assert client.beats == [1]


def test_a_per_caller_server_cannot_tell_sessions_apart() -> None:
    client = FakeClient([_claim(1, 10, None), _claim(2, 20, None)], per_caller=True)
    text = _context(asyncio.run(_tools(client)["heartbeat"]()))
    assert "this session holds" not in text
    assert len(text.splitlines()) == 1
    assert "claim 1 on task 10, claim 2 on task 20" in text and "cannot tell" in text


def test_the_session_ref_is_cut_to_what_canopy_keeps(monkeypatch: pytest.MonkeyPatch) -> None:
    long_id = "s" * 2000
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", long_id)
    client = FakeClient([_claim(1, 10, long_id[:200])])
    assert work.session_ref(client) == long_id[:200]
    tools = _tools(client)
    asyncio.run(tools["session_context"](session_id="c" * 500))
    # The hook's id marks this session's claims, cut the same way; it never becomes the stamp.
    assert work.session_ref(client) == long_id[:200]
    assert "c" * 200 in work.own_session_refs(client)
    # A claim stamped before the clear, with the cut startup id, is still this session's.
    text = _context(asyncio.run(tools["session_context"](session_id="c" * 500)))
    assert "this session holds claim 1" in text


def test_the_workspace_context_marks_which_claims_are_this_sessions() -> None:
    from tools.proposals import _agent_context

    client = FakeClient([_claim(1, 10, "session-one"), _claim(2, 20, "session-two")])
    agent = asyncio.run(_agent_context(client, {}, {}))
    assert [(c["claim_id"], c["this_session"]) for c in agent["active_claims"]] == [
        (1, True), (2, False)]
    shared = FakeClient([_claim(1, 10, None)], per_caller=True)
    agent = asyncio.run(_agent_context(shared, {}, {}))
    assert agent["active_claims"][0]["this_session"] is None


def test_the_workspace_context_lists_the_reviews_and_checks_the_person_can_take() -> None:
    from tools.proposals import _agent_context

    client = FakeClient([])
    client.available = {"total": 9, "items": [{
        "task_id": 12, "key": "INV-12", "name": "Reserve stock", "project_id": 3,
        "project_key": "INV", "project_name": "Inventory", "status": "Review",
        "stage": "Review", "role": "reviewer", "hands_off": "review", "built_by": "Jakub Nowak",
        "waiting_since": "2026-12-23T11:00:00", "named": True}]}
    agent = asyncio.run(_agent_context(client, {}, {}))
    assert agent["can_take"] == {"total": 9, "items": [{
        "task_id": 12, "key": "INV-12", "name": "Reserve stock", "project_key": "INV",
        "stage": "Review", "role": "reviewer", "built_by": "Jakub Nowak",
        "waiting_since": "2026-12-23T11:00:00", "named": True}]}
    client.available = None
    agent = asyncio.run(_agent_context(client, {}, {}))
    assert agent["can_take"] == {"total": 0, "items": []}
