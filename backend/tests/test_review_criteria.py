"""A review's verdicts per acceptance criterion, the advisories beside them, and the names a
read gives its author, holder and decider (the high-gaps design, 3.1 D10 to D16, and 7)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.project import Project
from app.models.spec import CriterionEvent, SpecCriterion
from app.models.team import Engineer
from app.models.user import User

API = "/api/v1"

COLUMNS = [
    ("To Do", "todo"), ("In Progress", "in_progress"), ("In Review", "in_progress"),
    ("QA", "in_progress"), ("Sign-off", "in_progress"), ("Done", "done"),
    ("Cancelled", "cancelled"),
]
POLICIES: dict[str, Any] = {
    "In Progress": {"worked_by": "implementer", "artifact": "handoff", "pulls_from": ["To Do"]},
    "In Review": {"worked_by": "reviewer", "artifact": "review", "on_changes": "In Progress"},
    "QA": {"worked_by": "qa", "artifact": "qa_report", "on_changes": "In Progress"},
    "Sign-off": {"worked_by": "human"},
}
LONG_TEXT = "Refunds are idempotent by order. " + "x" * 400

VERDICT_INSTRUCTION = (
    "One verdict per acceptance criterion the brief lists (met | partly | not_met | "
    "cannot_tell) in submit_review's criteria; send head_sha, the commit you reviewed.")
HEAVY_SENTENCE = (
    "This story is reviewed at heavy: the learning suite counts only a review it ran itself. "
    "Yours is recorded and moves the card.")
COUNTED_SENTENCE = (
    "A feature in the learning suite will not count this review until every must criterion has "
    "one.")


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _mint(client: Any, headers: dict[str, str], label: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/agent-token", json={"label": label}, headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class World:
    """An architect who reviews (and plans) and an engineer who builds, over a board with a
    review and a QA column, and a spec with two stories and a feature-wide criterion."""

    hdr: dict[str, dict[str, str]]
    agent: dict[str, dict[str, str]]
    user: dict[str, int]
    engineer: dict[str, int]
    project_id: int
    spec_id: int
    task_id: int
    criteria: dict[str, int]


PEOPLE: dict[str, tuple[str | None, UserRole, str]] = {
    # key: (account name, role, engineer record's name)
    "arch": ("Ari Arch", UserRole.architect, "Ari Arch"),
    "eli": ("Eli Eng", UserRole.engineer, "Eli Eng"),
}


async def _world(
    client: Any, db: Any, *, people: dict[str, tuple[str | None, UserRole, str]] | None = None,
    spec: bool = True,
) -> World:
    who = people or PEOPLE
    users = {key: User(email=f"{key}@e.com", full_name=name, role=role,
                       hashed_password=hash_password("secret123"))
             for key, (name, role, _) in who.items()}
    db.add_all(list(users.values()))
    await db.flush()
    engineers = {key: Engineer(name=record, user_id=users[key].id)
                 for key, (_, _, record) in who.items()}
    project = Project(key="PAY", name="Payments")
    db.add_all([*engineers.values(), project])
    await db.commit()
    w = World()
    assert project.id is not None
    w.project_id = project.id
    w.user = {key: int(u.id or 0) for key, u in users.items()}
    w.engineer = {key: int(e.id or 0) for key, e in engineers.items()}
    w.hdr = {key: await _login(client, f"{key}@e.com") for key in who}
    w.agent = {key: await _mint(client, w.hdr[key], f"{key}-session") for key in who}
    base = f"{API}/projects/{w.project_id}"
    put = await client.put(f"{base}/workflow", headers=w.hdr["arch"],
                           json={"columns": [{"name": n, "category": c} for n, c in COLUMNS]})
    assert put.status_code == 200, put.text
    saved = await client.put(f"{base}/workflow/policy", headers=w.hdr["arch"],
                             json={"policies": POLICIES})
    assert saved.status_code == 200, saved.text
    intake = await client.post(f"{base}/agent-intake", headers=w.hdr["arch"],
                               json={"state": "on"})
    assert intake.status_code == 200, intake.text
    w.task_id = await _task(client, w, "Refunds")
    w.criteria = {}
    w.spec_id = 0
    if spec:
        await _spec(client, w)
    return w


async def _task(client: Any, w: World, name: str) -> int:
    resp = await client.post(f"{API}/tasks", headers=w.hdr["arch"], json={
        "project_id": w.project_id, "name": name, "status": "To Do",
        "assignee_engineer_id": w.engineer["eli"]})
    assert resp.status_code == 201, resp.text
    tid = int(resp.json()["id"])
    delegated = await client.post(f"{API}/tasks/{tid}/delegation", json={"delegation": "agent"},
                                  headers=w.hdr["arch"])
    assert delegated.status_code == 200, delegated.text
    return tid


async def _spec(client: Any, w: World, feature_id: int | None = None) -> None:
    """S-1 is the task's story (AC-1.1 must, AC-1.2 should), S-2 another story (AC-2.1), and
    AC-0.1 is feature-wide."""
    h = w.hdr["arch"]
    made = await client.post(f"{API}/specs", headers=h, json={
        "project_id": w.project_id, "title": "Refunds", "problem": "Slow",
        "feature_id": feature_id})
    assert made.status_code == 201, made.text
    w.spec_id = int(made.json()["id"])
    base = f"{API}/specs/{w.spec_id}"
    story = await client.post(f"{base}/stories", headers=h,
                              json={"title": "Refund an order", "task_id": w.task_id})
    other = await client.post(f"{base}/stories", headers=h, json={"title": "Export refunds"})
    assert story.status_code == 201 and other.status_code == 201, story.text + other.text
    one, two = story.json()["id"], other.json()["id"]
    for body in (
        {"text": LONG_TEXT, "story_id": one},
        {"text": "A refund is logged", "story_id": one, "priority": "should"},
        {"text": "The export has a header", "story_id": two},
        {"text": "No card data is logged"},
    ):
        added = await client.post(f"{base}/criteria", headers=h, json=body)
        assert added.status_code == 201, added.text
        w.criteria[added.json()["ref"]] = added.json()["id"]
    assert sorted(w.criteria) == ["AC-0.1", "AC-1.1", "AC-1.2", "AC-2.1"]


async def _claim(client: Any, w: World, who: str, role: str, task_id: int | None = None
                 ) -> dict[str, Any]:
    resp = await client.post(f"{API}/work/claims", headers=w.agent[who],
                             json={"role": role, "task_id": task_id or w.task_id,
                                   "agent": {"session_ref": f"{who}-{role}"}})
    assert resp.status_code == 200, resp.text
    assert resp.json()["claim"] is not None, resp.text
    return dict(resp.json())


async def _submit(client: Any, w: World, who: str, claim_id: int, body: dict[str, Any]) -> Any:
    return await client.post(f"{API}/work/claims/{claim_id}/submit", headers=w.agent[who],
                             json=body)


async def _build(client: Any, w: World, task_id: int | None = None, **handoff: Any) -> None:
    claim = (await _claim(client, w, "eli", "implementer", task_id))["claim"]
    done = await _submit(client, w, "eli", claim["id"],
                         {"handoff": {"summary": "Built it", **handoff}})
    assert done.status_code == 200, done.text


async def _review(client: Any, w: World, criteria: list[dict[str, Any]] | None = None,
                  verdict: str = "pass", claim_id: int | None = None, **extra: Any) -> Any:
    cid = claim_id or (await _claim(client, w, "arch", "reviewer"))["claim"]["id"]
    body: dict[str, Any] = {"kind": "review", "verdict": verdict, **extra}
    if criteria is not None:
        body["criteria"] = criteria
    return await _submit(client, w, "arch", cid, {"review": body})


async def _execution(client: Any, w: World, task_id: int | None = None) -> dict[str, Any]:
    resp = await client.get(f"{API}/tasks/{task_id or w.task_id}/execution",
                            headers=w.hdr["arch"])
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _reviews(client: Any, w: World) -> list[dict[str, Any]]:
    return [a for a in (await _execution(client, w))["artifacts"] if a["kind"] == "review"]


def _verdict(ref: str, verdict: str = "met", **extra: Any) -> dict[str, Any]:
    return {"criterion_ref": ref, "verdict": verdict, **extra}


async def _connect(client: Any, db: Any) -> None:
    db.add(User(email="admin@e.com", role=UserRole.admin,
                hashed_password=hash_password("secret123")))
    await db.commit()
    admin = await _login(client, "admin@e.com")
    resp = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                            headers=admin)
    assert resp.status_code == 200, resp.text


async def _heavy(client: Any, w: World) -> None:
    resp = await client.put(f"{API}/projects/{w.project_id}/dev-profile", headers=w.hdr["arch"],
                            json={"effort": "heavy"})
    assert resp.status_code == 200, resp.text


# --------------------------------------------------------------------------- #
# Stored verdicts (C3.1)
# --------------------------------------------------------------------------- #


async def test_criteria_are_stored_and_change_no_status(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [
        _verdict("  ac-1.1 ", "partly", note="One path retries", deferred_reason="Next sprint"),
        _verdict("AC-0.1"),
        _verdict("AC-1.2", "cannot_tell", note="", deferred_reason=None),
    ])
    assert done.status_code == 200, done.text
    assert done.json()["criteria_dropped"] == []
    [review] = await _reviews(client, w)
    assert review["data"]["criteria"] == [
        {"criterion_ref": "AC-1.1", "criterion_id": w.criteria["AC-1.1"], "verdict": "partly",
         "note": "One path retries", "deferred_reason": "Next sprint",
         "text": LONG_TEXT[:300]},
        {"criterion_ref": "AC-0.1", "criterion_id": w.criteria["AC-0.1"], "verdict": "met",
         "text": "No card data is logged"},
        {"criterion_ref": "AC-1.2", "criterion_id": w.criteria["AC-1.2"],
         "verdict": "cannot_tell", "text": "A refund is logged"},
    ]
    assert "head_sha" not in review["data"]
    # A review writes no criterion's status, and leaves no event.
    await db_session.commit()
    rows = (await db_session.execute(select(SpecCriterion))).scalars().all()
    assert {str(c.status.value) for c in rows} == {"open"}
    assert (await db_session.execute(select(CriterionEvent))).scalars().all() == []


async def test_a_review_keeps_the_head_it_names(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.1")], head_sha="1a2b3c4")
    assert done.status_code == 200, done.text
    [review] = await _reviews(client, w)
    assert review["data"]["head_sha"] == "1a2b3c4" and review["head_sha"] == "1a2b3c4"


async def test_an_unknown_ref_is_dropped_and_named(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    # AC-2.1 is another story's; AC-9.9 is nobody's.
    done = await _review(client, w, [_verdict("AC-2.1"), _verdict(" ac-9.9 "),
                                     _verdict("AC-1.1")])
    assert done.status_code == 200, done.text
    assert done.json()["criteria_dropped"] == ["AC-2.1", "ac-9.9"]
    [review] = await _reviews(client, w)
    assert [c["criterion_ref"] for c in review["data"]["criteria"]] == ["AC-1.1"]


async def test_every_ref_unknown_on_a_task_with_no_spec_is_accepted(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, spec=False)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.1"), _verdict("AC-1.2", "not_met")])
    assert done.status_code == 200, done.text
    assert done.json()["criteria_dropped"] == ["AC-1.1", "AC-1.2"]
    assert done.json()["evaluation"]["advisories"] == []
    [review] = await _reviews(client, w)
    assert "criteria" not in review["data"]


@pytest.mark.parametrize(("criteria", "message"), [
    ([_verdict("AC-1.1"), _verdict(" ac-1.1 ", "not_met")], "AC-1.1 is judged twice."),
    ([_verdict("AC-9.9"), _verdict("ac-9.9")], "ac-9.9 is judged twice."),
])
async def test_a_repeated_ref_is_refused(
    client: Any, db_session: Any, criteria: list[dict[str, Any]], message: str
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    claim = (await _claim(client, w, "arch", "reviewer"))["claim"]
    refused = await _review(client, w, criteria, claim_id=claim["id"])
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == {"code": "invalid_criterion", "message": message}
    assert await _reviews(client, w) == []
    live = (await _execution(client, w))["active_claim"]
    assert live["id"] == claim["id"] and live["state"] == "active"


async def test_criteria_on_a_qa_report_are_refused(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    assert (await _review(client, w)).status_code == 200
    claim = (await _claim(client, w, "arch", "qa"))["claim"]
    refused = await _submit(client, w, "arch", claim["id"], {"review": {
        "kind": "qa_report", "verdict": "pass", "criteria": [_verdict("AC-1.1")]}})
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == {
        "code": "invalid_criterion",
        "message": "Criteria verdicts belong on a review; a QA report judges criteria through "
                   "its cases."}
    kinds = [a["kind"] for a in (await _execution(client, w))["artifacts"]]
    assert "qa_report" not in kinds
    # An empty list is no verdict: the report is taken, without one.
    passed = await _submit(client, w, "arch", claim["id"], {"review": {
        "kind": "qa_report", "verdict": "pass", "criteria": []}})
    assert passed.status_code == 200, passed.text
    assert passed.json()["evaluation"]["advisories"] == []
    [report] = [a for a in (await _execution(client, w))["artifacts"] if a["kind"] == "qa_report"]
    assert "criteria" not in report["data"]


@pytest.mark.parametrize("bad", [
    [_verdict("AC-1.1", "fine")],
    [{"criterion_ref": "", "verdict": "met"}],
    [{"criterion_ref": "A" * 33, "verdict": "met"}],
    [_verdict("AC-1.1", note="n" * 2001)],
    [_verdict("AC-1.1", deferred_reason="d" * 1001)],
    [_verdict(f"AC-9.{n}") for n in range(101)],
])
async def test_a_malformed_verdict_is_refused(
    client: Any, db_session: Any, bad: list[dict[str, Any]]
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    refused = await _review(client, w, bad)
    assert refused.status_code == 422, refused.text
    assert await _reviews(client, w) == []
