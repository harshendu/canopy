"""The work queue's long polls (docs/AGENT_EXECUTION.md §9.4): a wait on a gate, and a claim
that is tried again. Both roll the session back inside their loop, which expires the caller's rows;
reading one afterwards is a 500 (MissingGreenlet)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError

from app.api.v1 import gates
from app.services import work_service
from tests.test_work_queue import API, World, _claim, _ready_world


async def _open_gate(client: Any, db: Any) -> tuple[World, int]:
    """A gate the session's question opened: it waits for the architect."""
    w, _ = await _ready_world(client, db)
    claim = (await _claim(client, w.agent)).json()["claim"]
    asked = await client.post(
        f"{API}/work/claims/{claim['id']}/gates",
        json={"kind": "question", "title": "Which retry budget?",
              "prompt": "The spec doesn't say how many retries."},
        headers=w.agent,
    )
    assert asked.status_code == 200, asked.text
    return w, int(asked.json()["id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["arch", "agent"])
async def test_a_wait_that_ends_on_an_open_gate_answers_it(
    client: Any, db_session: Any, who: str
) -> None:
    w, gate_id = await _open_gate(client, db_session)

    resp = await client.get(f"{API}/gates/{gate_id}/wait", params={"timeout_s": 1},
                            headers=getattr(w, who))

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "open"
    assert resp.json()["may_decide"] is (who == "arch")


class _HeldSleep:
    """In place of the wait's `asyncio`: its sleep says the wait is under way, then holds it
    until the decision is in. On SQLite every session shares one connection, so a wait that
    rolled back while the decision was still being written would undo it."""

    def __init__(self) -> None:
        self.waiting = asyncio.Event()
        self.decided = asyncio.Event()

    async def sleep(self, _seconds: float) -> None:
        self.waiting.set()
        await self.decided.wait()


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["arch", "agent"])
async def test_a_wait_sees_a_decision_made_meanwhile(
    client: Any, db_session: Any, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    w, gate_id = await _open_gate(client, db_session)
    held = _HeldSleep()
    monkeypatch.setattr(gates, "asyncio", held)
    waiting = asyncio.create_task(client.get(
        f"{API}/gates/{gate_id}/wait", params={"timeout_s": 10}, headers=getattr(w, who)))
    await asyncio.wait_for(held.waiting.wait(), timeout=8)

    decided = await client.post(f"{API}/gates/{gate_id}/decide", headers=w.arch,
                                json={"decision": "answer", "note": "five, with jitter"})
    assert decided.status_code == 200, decided.text
    held.decided.set()
    resp = await asyncio.wait_for(waiting, timeout=8)  # well before the wait's own end

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "answered"


@pytest.mark.asyncio
async def test_a_claim_tried_again_after_a_database_error_still_knows_the_caller(
    client: Any, db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, tid = await _ready_world(client, db_session)
    real = work_service.claim_work
    calls: list[int] = []

    async def deadlocked_once(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError("UPDATE task", {}, Exception("deadlock"))
        return await real(*args, **kwargs)

    monkeypatch.setattr(work_service, "claim_work", deadlocked_once)

    resp = await _claim(client, w.agent)

    assert resp.status_code == 200, resp.text
    assert resp.json()["claim"]["task_id"] == tid and len(calls) == 2
