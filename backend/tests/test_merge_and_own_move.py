"""What a merge and a person's own move leave behind (the gaps' second round): a merge that moves
a card on names the checks the done column asked for and did not get (G-07), a card whose gate was
approved says it waits for the pull request (G-09), and a person who handed off work and moves the
card past an undecided decision column is followed, recorded and alerted (H4)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.models.base import ProposalAction, ProposalEntity, ProposalScope, WorkEventKind
from app.models.project import Task, TaskStatusHistory
from app.models.proposal import Proposal, ProposalItem
from app.models.work import WorkEvent
from app.services import alerts
from tests.test_gate_separation import (
    API,
    World,
    _build,
    _decide,
    _gate,
    _pr,
    _review,
    _world,
)

MERGED = {"check": "pr_linked", "params": {"state": "merged"}, "enforcement": "block"}
APPROVED = {"check": "pr_approved", "enforcement": "block"}
NO_APPROVAL = "No approval from someone other than the requester"
CANOPY_ONLY = {"satisfied_by": ["canopy"]}


async def _done_asks(client: Any, w: World, *checks: dict[str, Any]) -> None:
    """Add a policy on Done to the ones the world saved."""
    path = f"{API}/projects/{w.project_id}/workflow/policy"
    boss = next(iter(w.person.values()))
    now = (await client.get(path, headers=boss)).json()
    policies = {c["status"]: c["policy"] for c in now["columns"] if c["policy"]}
    policies["Done"] = {"worked_by": None, "enter": {"checks": list(checks)}}
    saved = await client.put(path, json={"policies": policies}, headers=boss)
    assert saved.status_code == 200, saved.text


async def _events(db: Any, w: World, kind: WorkEventKind) -> list[WorkEvent]:
    await db.commit()
    return list((await db.execute(
        select(WorkEvent).where(WorkEvent.task_id == w.task_id, WorkEvent.kind == kind.value)
        .order_by(col(WorkEvent.id))
    )).scalars().all())


async def _alerts(client: Any, w: World, kind: str) -> list[str]:
    boss = next(iter(w.person.values()))
    body = (await client.get(f"{API}/projects/{w.project_id}/alerts", headers=boss)).json()
    return [a["message"] for a in body["alerts"] if a["kind"] == kind]


async def _card(client: Any, w: World) -> dict[str, Any]:
    boss = next(iter(w.person.values()))
    board = (await client.get(f"{API}/projects/{w.project_id}/board", headers=boss)).json()
    return next(t for lane in board["lanes"] for t in lane["tasks"] if t["id"] == w.task_id)


async def _signoff(client: Any, db: Any, *checks: dict[str, Any], **signoff: Any
                   ) -> tuple[World, int]:
    """bea built it, rob reviewed it, and it waits at Sign-off for tess."""
    w = await _world(client, db, "bea", "rob", "tess", signoff={**CANOPY_ONLY, **signoff})
    if checks:
        await _done_asks(client, w, *checks)
    await _build(client, w, "bea")
    return w, int((await _review(client, w, "rob"))["gate"]["id"])


async def _move(client: Any, w: World, who: str, to_status: str) -> dict[str, Any]:
    resp = await client.post(f"{API}/tasks/{w.task_id}/move", json={"to_status": to_status},
                             headers=w.person[who])
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


# --------------------------------------------------------------------------- #
# G-07: a merge past Done's own checks
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_a_merge_past_dones_checks_names_them_not_the_approved_stage(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff(client, db_session, MERGED, APPROVED)
    assert (await _decide(client, w, "tess", gate_id)).status_code == 200
    await _pr(client, w, merged=True, state="closed", merged_by="bea-gh")
    assert (await _card(client, w))["status"] == "Done"  # the board follows the merge
    (event,) = await _events(db_session, w, WorkEventKind.merged_ahead_of_stage)
    assert event.data["skipped"] == []
    assert event.data["column"] == "Done"
    assert event.data["unmet"] == [
        {"check": "pr_approved", "label": "pr_approved", "message": NO_APPROVAL}]
    assert await _alerts(client, w, "merged_ahead_of_stage") == [
        f"'Card vault' was merged and moved to Done, which asks for more: {NO_APPROVAL}"]
    # The merge settled the gate: a later approval never moves the card again.
    assert (await _gate(db_session, gate_id)).routed_at is not None


@pytest.mark.asyncio
async def test_a_merge_before_an_undecided_signoff_names_the_stage_and_the_checks(
    client: Any, db_session: Any
) -> None:
    w, _ = await _signoff(client, db_session, MERGED, APPROVED)
    await _pr(client, w, merged=True, state="closed", merged_by="bea-gh")
    (event,) = await _events(db_session, w, WorkEventKind.merged_ahead_of_stage)
    assert event.data["skipped"] == ["Sign-off"]
    assert [u["check"] for u in event.data["unmet"]] == ["pr_approved"]


@pytest.mark.asyncio
async def test_an_approval_of_earlier_work_does_not_count_for_the_rework(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff(client, db_session, MERGED, APPROVED)
    await _decide(client, w, "tess", gate_id)
    await _move(client, w, "tess", "In Review")
    assert (await _review(client, w, "rob", "fail"))["claim"] is not None  # back for rework
    await _pr(client, w, merged=True, state="closed", merged_by="bea-gh")
    (event,) = await _events(db_session, w, WorkEventKind.merged_ahead_of_stage)
    assert event.data["skipped"] == ["In Progress", "In Review", "Sign-off"]


def test_the_merge_alert_says_what_was_missed_and_only_that() -> None:
    def said(**kw: Any) -> list[str]:
        facts = alerts.AgentWorkFacts(
            merged_ahead=[alerts.AlertMerge(task_id=5, task_name="PAY-5", **kw)])
        return [a.message for a in alerts.agent_flow_alerts(facts)]

    assert said(skipped=["QA"]) == ["'PAY-5' was merged before its QA stage ran"]
    assert said(skipped=["QA"], unmet=["PR checks: failing"]) == [
        "'PAY-5' was merged before its QA stage ran, and moved to Done, which asks for more: "
        "PR checks: failing"]
    assert said(column="Shipped", unmet=["a", "b"]) == [
        "'PAY-5' was merged and moved to Shipped, which asks for more: a; b"]
    assert said() == []  # nothing was skipped and nothing was missed


# --------------------------------------------------------------------------- #
# G-09: approved, waiting for the pull request
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_an_approved_card_says_it_waits_for_the_pull_request(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff(client, db_session, MERGED)
    before = await _card(client, w)
    assert before["gate"]["id"] == gate_id and before["waiting_for"] is None
    await _decide(client, w, "tess", gate_id)
    card = await _card(client, w)
    assert card["gate"] is None and card["status"] == "Sign-off"
    assert card["waiting_for"] == {
        "gate_id": gate_id, "title": "Sign-off: PAY-1", "pull_request": True,
        "checks": ["No pull request is linked"]}
    await _pr(client, w)
    assert (await _card(client, w))["waiting_for"]["checks"] == ["The PR isn't merged"]
    await _pr(client, w, merged=True, state="closed", merged_by="tess-gh")
    card = await _card(client, w)
    assert card["status"] == "Done" and card["waiting_for"] is None


@pytest.mark.asyncio
async def test_a_card_waits_only_while_its_approved_gate_holds_it(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff(client, db_session, MERGED)
    await _decide(client, w, "tess", gate_id)

    async def shown() -> tuple[bool, bool]:
        gate = (await client.get(f"{API}/gates/{gate_id}", headers=w.person["tess"])).json()
        return ((await _card(client, w))["waiting_for"] is not None,
                gate["gate"]["waiting_for_evidence"])

    assert await shown() == (True, True)
    await _move(client, w, "tess", "In Review")  # a person took it elsewhere
    assert await shown() == (False, False)


@pytest.mark.asyncio
async def test_a_later_gate_replaces_the_approval_on_the_card(
    client: Any, db_session: Any
) -> None:
    """Approved, sent back by hand, reviewed again: the new sign-off is what the card shows."""
    w, gate_id = await _signoff(client, db_session, MERGED)
    await _decide(client, w, "tess", gate_id)
    await _move(client, w, "tess", "In Review")
    second = int((await _review(client, w, "rob"))["gate"]["id"])
    card = await _card(client, w)
    assert card["gate"]["id"] == second and card["waiting_for"] is None


@pytest.mark.asyncio
async def test_a_mirrored_card_waits_too(client: Any, db_session: Any) -> None:
    w, gate_id = await _signoff(client, db_session, MERGED)
    task = await db_session.get(Task, w.task_id)
    await db_session.refresh(task)
    task.status_owner = "jira"
    await db_session.commit()
    await _decide(client, w, "tess", gate_id)
    assert (await _card(client, w))["waiting_for"]["gate_id"] == gate_id
    await _pr(client, w, merged=True, state="closed", merged_by="tess-gh")
    card = await _card(client, w)  # cleared: now it is the tracker's to move
    assert card["waiting_for"] is None and card["awaiting_move"] == "Done"


# --------------------------------------------------------------------------- #
# H4: a person's own move past a decision column
# --------------------------------------------------------------------------- #

OWN_MOVE = "moved_past_decision"


@pytest.mark.asyncio
async def test_an_authors_move_past_an_undecided_signoff_is_recorded_and_alerted(
    client: Any, db_session: Any
) -> None:
    w, _ = await _signoff(client, db_session)
    moved = await _move(client, w, "bea", "Done")
    assert moved["changed"] is True and moved["task"]["status"] == "Done"  # never blocked
    assert any("Sign-off" in x and "alerted" in x for x in moved["warnings"])
    (event,) = await _events(db_session, w, WorkEventKind.moved_past_decision)
    assert (event.user_id, event.actor_kind) == (w.user_id["bea"], "human")
    assert event.data == {"from": "Sign-off", "to": "Done", "stages": ["Sign-off"]}
    assert await _alerts(client, w, OWN_MOVE) == [
        "'Card vault' was moved past Sign-off with no decision, by someone who handed off work "
        "on it"]
    # Moved back, it is no longer past the column; and moved on by someone else, it is past it by
    # their move, not by this one.
    await _move(client, w, "tess", "In Review")
    assert await _alerts(client, w, OWN_MOVE) == []
    await _move(client, w, "tess", "Done")
    assert await _alerts(client, w, OWN_MOVE) == []
    # The author's next one is another matter.
    await _move(client, w, "tess", "Sign-off")
    await _move(client, w, "bea", "Done")
    assert len(await _alerts(client, w, OWN_MOVE)) == 1


@pytest.mark.asyncio
async def test_skipping_the_column_from_before_it_counts_too(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess", signoff=CANOPY_ONLY)
    await _build(client, w, "bea")  # In Review: no sign-off gate has opened
    await _move(client, w, "bea", "Done")
    (event,) = await _events(db_session, w, WorkEventKind.moved_past_decision)
    assert event.data["stages"] == ["Sign-off"]


@pytest.mark.asyncio
async def test_taking_the_card_over_first_changes_nothing(client: Any, db_session: Any) -> None:
    w, _ = await _signoff(client, db_session)
    taken = await client.post(f"{API}/tasks/{w.task_id}/delegation", json={"delegation": None},
                              headers=w.person["bea"])
    assert taken.status_code == 200, taken.text
    await _move(client, w, "bea", "Done")
    assert len(await _events(db_session, w, WorkEventKind.moved_past_decision)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("who", "to_status"), [
    ("tess", "Done"),  # handed off nothing
    ("rob", "Done"),  # reviewed it, and handed off nothing
    ("bea", "Cancelled"), ("bea", "In Progress"),  # not past the column
])
async def test_other_moves_are_not_recorded(
    client: Any, db_session: Any, who: str, to_status: str
) -> None:
    w, _ = await _signoff(client, db_session)
    moved = await _move(client, w, who, to_status)
    assert not any("alerted" in x for x in moved["warnings"])
    assert await _events(db_session, w, WorkEventKind.moved_past_decision) == []


@pytest.mark.asyncio
async def test_a_decided_column_is_not_moved_past(client: Any, db_session: Any) -> None:
    w, gate_id = await _signoff(client, db_session, MERGED)
    await _decide(client, w, "tess", gate_id)
    await _move(client, w, "bea", "Done")
    assert await _events(db_session, w, WorkEventKind.moved_past_decision) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("signoff", [
    {"exclude_requester": False},  # the column lets its authors decide
    {"when": ["never"]},  # no person decides here
])
async def test_the_columns_own_settings_are_respected(
    client: Any, db_session: Any, signoff: dict[str, Any]
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess",
                     signoff={**CANOPY_ONLY, **signoff})
    await _build(client, w, "bea")
    await _move(client, w, "bea", "Done")
    assert await _events(db_session, w, WorkEventKind.moved_past_decision) == []


@pytest.mark.asyncio
async def test_an_author_nobody_else_could_stand_in_for_is_not_recorded(
    client: Any, db_session: Any
) -> None:
    """The gate itself would have let them decide (`self_approval_allowed`)."""
    w = await _world(client, db_session, "bea", signoff=CANOPY_ONLY)
    await _build(client, w, "bea")
    await _move(client, w, "bea", "Done")
    assert await _events(db_session, w, WorkEventKind.moved_past_decision) == []


async def _apply_move(client: Any, db: Any, w: World, who: str, to_status: str) -> Any:
    """The move staged as a proposal, and applied by `who`."""
    proposal = Proposal(title="Tidy up", scope_level=ProposalScope.project,
                        scope_id=w.project_id)
    db.add(proposal)
    await db.flush()
    path = f"{API}/proposals/{proposal.id}/apply"
    db.add(ProposalItem(proposal_id=proposal.id, entity_type=ProposalEntity.task,
                        action=ProposalAction.update, entity_id=w.task_id,
                        payload={"status": to_status}))
    await db.commit()
    return await client.post(path, headers=w.person[who])


@pytest.mark.asyncio
async def test_a_move_applied_from_a_proposal_is_its_reviewers_own(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff(client, db_session)
    applied = await _apply_move(client, db_session, w, "bea", "Done")
    assert applied.status_code == 200, applied.text
    (event,) = await _events(db_session, w, WorkEventKind.moved_past_decision)
    assert (event.user_id, event.actor_kind) == (w.user_id["bea"], "human")
    assert event.data == {"from": "Sign-off", "to": "Done", "stages": ["Sign-off"]}
    assert len(await _alerts(client, w, OWN_MOVE)) == 1
    assert (await _gate(db_session, gate_id)).status != "open"  # it held a card that has left
    row = (await db_session.execute(select(TaskStatusHistory).where(
        TaskStatusHistory.task_id == w.task_id).order_by(col(TaskStatusHistory.id).desc())
    )).scalars().first()
    assert (row.to_status, row.actor_kind) == ("Done", "human")


@pytest.mark.asyncio
async def test_a_proposal_applied_by_someone_who_built_none_of_it_is_not_recorded(
    client: Any, db_session: Any
) -> None:
    w, _ = await _signoff(client, db_session)
    assert (await _apply_move(client, db_session, w, "tess", "Done")).status_code == 200
    assert await _events(db_session, w, WorkEventKind.moved_past_decision) == []


@pytest.mark.asyncio
async def test_a_check_that_holds_for_everyone_holds_for_a_proposal(
    client: Any, db_session: Any
) -> None:
    w, _ = await _signoff(client, db_session, {**MERGED, "applies_to": "everyone"})
    board = await client.post(f"{API}/tasks/{w.task_id}/move", json={"to_status": "Done"},
                              headers=w.person["tess"])
    assert board.status_code == 409, board.text
    applied = await _apply_move(client, db_session, w, "tess", "Done")
    assert applied.status_code == 409, applied.text
    assert applied.json()["detail"]["code"] == "apply_failed"
    assert "Done requires checks" in applied.json()["detail"]["message"]
    assert (await _card(client, w))["status"] == "Sign-off"
