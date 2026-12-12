"""The review of C4 (docs/LEARNING_SUITE.md §16.9): each finding's test, from the reviewers'
repros, adapted where a decision of the review's differs from what a repro expected."""

from __future__ import annotations

from typing import Any

import pytest

from app.services import stage_policy
from app.services.stage_policy import ActorFact, EvalContext
from tests.test_work_queue_connected import (
    API,
    _artifacts,
    _built,
    _claim_review,
    _delegated,
    _mint,
    _review_by,
    _stage,
    _world,
)

CLAIMS = f"{API}/work/claims"

# --------------------------------------------------------------------------- #
# §1 Sessions told apart honestly (A1, A2, B1)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_a_held_review_claim_is_not_handed_to_the_session_that_built_the_work(
    client: Any, db_session: Any
) -> None:
    """A1: at its claim limit, a token's held claim went back to any session asking in the role,
    before the column's claim-time checks ran — so the build's own session was handed the
    review another session held, and canopy recorded "a separate session"."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _built(client, w)  # built and handed off in "sess-build"
    review = await _claim_review(client, w, tid, "sess-review")
    assert review.status_code == 200, review.text
    again = await _claim_review(client, w, tid, "sess-build")
    assert again.status_code == 409, again.text
    detail = again.json()["detail"]
    assert detail["code"] == "not_ready" and detail["reasons"] == ["same_actor"]
    assert "same session" in detail["detail_text"]
    # The session that holds it gets it back, as before.
    mine = await _claim_review(client, w, tid, "sess-review")
    assert mine.status_code == 200 and mine.json()["claim"]["id"] == review.json()["claim"]["id"]


@pytest.mark.asyncio
async def test_a_session_handed_anothers_build_claim_cannot_review_its_own_build(
    client: Any, db_session: Any
) -> None:
    """B1: a held build claim handed back to another session kept only the first session's
    reference, so the session that finished the build could review it."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _delegated(client, w)
    first = await client.post(CLAIMS, headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-A"}})
    assert first.status_code == 200, first.text
    second = await client.post(CLAIMS, headers=w.agent, json={
        "role": "implementer", "agent": {"session_ref": "sess-B"}})
    assert second.status_code == 200, second.text
    claim = second.json()["claim"]
    assert claim["id"] == first.json()["claim"]["id"] and claim["session_ref"] == "sess-A"
    done = await client.post(f"{CLAIMS}/{claim['id']}/submit", headers=w.agent,
                             json={"handoff": {"summary": "Built in session B"}})
    assert done.status_code == 200, done.text
    for ref in ("sess-B", "sess-A"):
        review = await _claim_review(client, w, tid, ref)
        assert review.status_code == 409, (ref, review.text)
    assert done.json()["claim"]["session_refs"] == ["sess-B"]
    assert (await _claim_review(client, w, tid, "sess-C")).status_code == 200


@pytest.mark.asyncio
async def test_a_session_acting_under_a_claim_joins_its_sessions(
    client: Any, db_session: Any
) -> None:
    """D3: every claim-bound call names its session, and canopy keeps it with the claim's — a
    session that only submitted under another's claim still counts as the claim's role."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _delegated(client, w)
    made = await client.post(CLAIMS, headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-A"}})
    cid = made.json()["claim"]["id"]
    beat = await client.post(f"{CLAIMS}/{cid}/heartbeat", headers=w.agent,
                             json={"note": "half way", "session_ref": "sess-B"})
    assert beat.status_code == 200, beat.text
    done = await client.post(f"{CLAIMS}/{cid}/submit", headers=w.agent, json={
        "handoff": {"summary": "Finished it"}, "session_ref": "sess-C"})
    assert done.status_code == 200, done.text
    for ref in ("sess-A", "sess-B", "sess-C"):
        assert (await _claim_review(client, w, tid, ref)).status_code == 409, ref
    assert done.json()["claim"]["session_refs"] == ["sess-B", "sess-C"]
    assert (await _claim_review(client, w, tid, "sess-D")).status_code == 200


@pytest.mark.asyncio
async def test_a_named_task_held_in_the_role_comes_back_whatever_the_limit(
    client: Any, db_session: Any
) -> None:
    """D4: `claim_work` naming a task the token holds a claim on, in the same role, returns that
    claim — how a session resumes after a clear — not `already_claimed`."""
    w = await _world(client, db_session)
    roomy = await _mint(client, w.arch, label="ari-two", max_active_claims=2)  # under its limit
    tid = await _delegated(client, w)
    first = await client.post(CLAIMS, headers=roomy, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-A"}})
    assert first.status_code == 200, first.text
    again = await client.post(CLAIMS, headers=roomy, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-A"}})
    assert again.status_code == 200, again.text
    assert again.json()["claim"]["id"] == first.json()["claim"]["id"]
    assert again.json()["claim"]["session_refs"] in (None, [])
    # Another role on the same task is not this claim's: refused as a fresh claim would be.
    other = await client.post(CLAIMS, headers=roomy, json={"role": "reviewer", "task_id": tid})
    assert other.status_code == 409 and other.json()["detail"]["code"] != "claim_limit"


@pytest.mark.asyncio
async def test_by_session_is_the_sessions_word_and_reads_as_attested(
    client: Any, db_session: Any
) -> None:
    """A2 (adapted: D1/D2): a session can still send a new reference over REST — canopy sees
    tokens, not sessions — so the by-session result is labelled attested and its words say so;
    by token it stays observed."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _built(client, w)  # built in "sess-build"
    claim = await _claim_review(client, w, tid, "sess-build-but-renamed")
    assert claim.status_code == 200, claim.text
    cid = claim.json()["claim"]["id"]
    done = await client.post(f"{CLAIMS}/{cid}/submit", headers=w.agent, json={
        "review": {"kind": "review", "verdict": "pass", "body": "Looks right"}})
    assert done.status_code == 200, done.text
    review = (await _artifacts(client, w, tid))["review"]
    assert review["distinct"]["label"] == (
        "the same person, a separate session (as the sessions say)")
    by_session = stage_policy.evaluate(
        _stage(by="session"),
        EvalContext(current=ActorFact(7, 1, "sess-build-but-renamed"),
                    stage_actors={"implementer": ActorFact(7, 1, "sess-build")}),
        phase="claim")
    assert by_session.results[0].passed is True
    assert by_session.results[0].fact == stage_policy.ATTESTED
    assert "as the sessions say" in by_session.results[0].message
    by_token = stage_policy.evaluate(
        _stage(), EvalContext(current=ActorFact(8, 1, None),
                              stage_actors={"implementer": ActorFact(7, 1, None)}),
        phase="claim")
    assert by_token.results[0].fact == stage_policy.OBSERVED


def test_every_session_of_a_role_is_compared_not_only_the_one_that_made_its_claim() -> None:
    """D3, pure: `distinctness` compares the sessions of both sides; any shared one is the same
    session."""
    before = ActorFact(7, 1, "sess-A", frozenset({"sess-B"}))
    assert stage_policy.distinctness(before, ActorFact(7, 1, "sess-B"))[0] == "same"
    assert stage_policy.distinctness(before, ActorFact(7, 1, "sess-C"))[0] == "session"
    judged = ActorFact(7, 1, "sess-C", frozenset({"sess-A"}))
    assert stage_policy.distinctness(before, judged)[0] == "same"
