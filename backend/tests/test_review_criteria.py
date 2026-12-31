"""A review's verdicts per acceptance criterion, the advisories beside them, and the names a
read gives its author, holder and decider (the high-gaps design, 3.1 D10 to D16, and 7)."""

from __future__ import annotations

import json
from functools import partial
from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.base import UserRole, WriteStrategy
from app.models.gate import Gate
from app.models.integration import IntegrationSetting, Provider
from app.models.learning import ProjectRepository
from app.models.project import Project
from app.models.spec import CriterionEvent, SpecCriterion
from app.models.team import Engineer
from app.models.user import User
from app.schemas.lifecycle import (
    FeatureDecisionRead,
    FeatureDocRead,
    FeatureOutcomeRead,
    FeaturePlanRead,
    WaitRead,
)
from app.services import review_criteria, work_brief
from tests.test_outbound import _mirrored_plan_gate, _rows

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

# This task's criteria only: canopy keeps no verdict on another story's.
VERDICT_INSTRUCTION = (
    "One verdict per acceptance criterion of this task (met | partly | not_met | cannot_tell) in "
    "submit_review's criteria: where the spec has stories, those of intent.story, of any story "
    "intent.note names and the feature-wide ones, never the other stories'; send head_sha, the "
    "commit you reviewed.")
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
    stories: dict[str, int]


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
    w.stories = {"S-1": int(one), "S-2": int(two)}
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


async def test_the_brief_names_every_story_the_task_delivers(client: Any, db_session: Any
                                                           ) -> None:
    """Two stories may name one task, and both stories' criteria are then the task's: the brief
    says so, or a reviewer judging only `intent.story` leaves them without a verdict."""
    w = await _world(client, db_session)
    stories = (await client.get(f"{API}/specs/{w.spec_id}", headers=w.hdr["arch"])).json()
    other = next(s for s in stories["stories"] if s["ref"] == "S-2")
    moved = await client.patch(f"{API}/spec-stories/{other['id']}", headers=w.hdr["arch"],
                               json={"task_id": w.task_id})
    assert moved.status_code == 200, moved.text
    await _build(client, w)
    brief = (await _claim(client, w, "arch", "reviewer"))["brief"]
    intent = brief["intent"]
    assert intent["story"]["ref"] == "S-1"
    assert intent["note"] == ("This task also delivers S-2: its criteria are this task's too.")
    assert [c["ref"] for c in intent["criteria"]] == ["AC-1.1", "AC-1.2", "AC-2.1", "AC-0.1"]


async def _connect(client: Any, db: Any) -> dict[str, str]:
    """An admin turns the learning-suite link on."""
    db.add(User(email="admin@e.com", role=UserRole.admin,
                hashed_password=hash_password("secret123")))
    await db.commit()
    admin = await _login(client, "admin@e.com")
    await _mode(client, admin, "connected")
    return admin


async def _mode(client: Any, admin: dict[str, str], mode: str) -> None:
    resp = await client.put(f"{API}/admin/learning-suite", json={"mode": mode}, headers=admin)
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


async def test_a_blank_ref_is_refused(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    claim = (await _claim(client, w, "arch", "reviewer"))["claim"]
    refused = await _review(client, w, [_verdict("   ")], claim_id=claim["id"])
    assert refused.status_code == 422, refused.text
    assert await _reviews(client, w) == []
    assert (await _execution(client, w))["active_claim"]["id"] == claim["id"]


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


# --------------------------------------------------------------------------- #
# Advisories (C3.2)
# --------------------------------------------------------------------------- #


def _judged(**verdicts: str) -> list[dict[str, Any]]:
    return [{"criterion_ref": ref.replace("_", "-", 1).replace("_", "."), "verdict": verdict}
            for ref, verdict in verdicts.items()]


def _codes(out: list[dict[str, Any]]) -> list[str]:
    return [a["code"] for a in out]


def test_advisories_say_what_is_unmet_missing_and_heavy() -> None:
    must = ["AC-1.1", "AC-1.2", "AC-0.1"]
    judged = _judged(AC_1_1="met", AC_1_2="partly")
    advise = partial(review_criteria.advisories, delivers_story=True, in_feature=True)
    out = advise("pass", judged, must, connected=False, effort=None)
    assert out == [
        {"code": "review_criteria_unmet", "criteria": ["AC-1.2"], "omitted": 0,
         "message": "The review says pass, but 1 must criterion is not marked met: AC-1.2."},
        {"code": "review_criteria_missing", "criteria": ["AC-0.1"], "omitted": 0,
         "message": "No verdict for AC-0.1."},
    ]
    # Concerns are warned as a pass is; a fail says so itself, and only what is missing.
    assert _codes(advise(
        "concerns", judged, must, connected=False, effort=None))[0] == "review_criteria_unmet"
    assert _codes(advise(
        "fail", judged, must, connected=False, effort=None)) == ["review_criteria_missing"]
    # not_met and cannot_tell are not marked met either; "not met" would be wrong of the latter.
    every = _judged(AC_1_1="not_met", AC_1_2="cannot_tell", AC_0_1="met")
    [unmet] = advise("pass", every, must, connected=False, effort=None)
    assert unmet["message"] == ("The review says pass, but 2 must criteria are not marked met: "
                                "AC-1.1, AC-1.2.")
    # Connected, the missing one says what the suite will do; at heavy, that it will not count.
    out = advise("pass", judged, must, connected=True, effort="heavy")
    assert _codes(out) == ["review_criteria_unmet", "review_criteria_missing",
                           "review_heavy_suite_only"]
    assert out[1]["message"] == f"No verdict for AC-0.1. {COUNTED_SENTENCE}"
    assert out[2] == {"code": "review_heavy_suite_only", "criteria": [], "omitted": 0,
                      "message": HEAVY_SENTENCE}
    # Heavy alone, with every must judged; not heavy, nothing.
    done = _judged(AC_1_1="met", AC_1_2="met", AC_0_1="met")
    assert _codes(advise(
        "pass", done, must, connected=True, effort="heavy")) == ["review_heavy_suite_only"]
    assert advise(
        "pass", done, must, connected=False, effort="heavy") == []
    assert advise(
        "pass", done, must, connected=True, effort="medium") == []
    # A task with no must criterion gets none, whatever else.
    assert advise("pass", [], [], connected=True, effort="heavy") == []
    # Ten references are named, the rest counted.
    many = [f"AC-{n}" for n in range(1, 13)]
    [missing] = advise("fail", [], many, connected=False, effort=None)
    assert missing["criteria"] == many[:10] and missing["omitted"] == 2
    assert missing["message"] == f"No verdict for {', '.join(many[:10])} and 2 more."
    # A criterion a person waived is not one that is not met, though it still needs its verdict.
    unwaived = advise(
        "pass", judged, must, connected=False, effort=None, waived={"AC-1.2"})
    assert _codes(unwaived) == ["review_criteria_missing"]
    assert advise(
        "pass", _judged(AC_1_1="met", AC_1_2="met"), must, connected=False, effort=None,
        waived={"AC-0.1"})[0]["criteria"] == ["AC-0.1"]
    # Without a story the heavy sentence says nothing; without a feature, nothing about a
    # feature not counting the review.
    out = advise("pass", judged, must, connected=True, effort="heavy", delivers_story=False)
    assert _codes(out) == ["review_criteria_unmet", "review_criteria_missing"]
    out = advise("pass", judged, must, connected=True, effort="heavy", in_feature=False)
    assert out[1]["message"] == "No verdict for AC-0.1."
    assert _codes(out)[-1] == "review_heavy_suite_only"


async def test_a_pass_with_an_unmet_must_is_accepted_and_warned(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.1", "not_met"),
                                     _verdict("AC-1.2", "not_met")])
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "QA"
    # AC-1.2 is a should; AC-0.1 is a feature-wide must with no verdict.
    assert done.json()["evaluation"]["advisories"] == [
        {"code": "review_criteria_unmet", "criteria": ["AC-1.1"], "omitted": 0,
         "message": "The review says pass, but 1 must criterion is not marked met: AC-1.1."},
        {"code": "review_criteria_missing", "criteria": ["AC-0.1"], "omitted": 0,
         "message": "No verdict for AC-0.1."},
    ]
    assert done.json()["warnings"] == []


async def test_a_failed_review_is_advised_of_what_is_missing(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.1", "not_met")], verdict="fail")
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "In Progress"
    assert _codes(done.json()["evaluation"]["advisories"]) == ["review_criteria_missing"]


async def test_connected_and_heavy_the_answer_says_so(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _connect(client, db_session)
    await _heavy(client, w)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.1"), _verdict("AC-0.1")])
    assert done.status_code == 200, done.text
    assert done.json()["evaluation"]["advisories"] == [
        {"code": "review_heavy_suite_only", "criteria": [], "omitted": 0,
         "message": HEAVY_SENTENCE}]


@pytest.mark.parametrize(("feature", "gate"), [(True, True), (False, True), (True, False)])
async def test_connected_a_missing_verdict_names_the_suite_only_for_a_features_task(
    client: Any, db_session: Any, feature: bool, gate: bool
) -> None:
    w = await _world(client, db_session, spec=False)
    admin = await _connect(client, db_session)
    made = None
    if feature:
        made = await client.post(f"{API}/projects/{w.project_id}/features",
                                 headers=w.hdr["arch"],
                                 json={"title": "Faster refunds", "no_outcome": True})
        assert made.status_code == 201, made.text
    await _spec(client, w, feature_id=made.json()["id"] if made is not None else None)
    await _build(client, w)
    if not gate:
        off = await client.patch(f"{API}/admin/features/planning.lifecycle",
                                 json={"enabled": False}, headers=admin)
        assert off.status_code == 200, off.text
    done = await _review(client, w)
    [advisory] = done.json()["evaluation"]["advisories"]
    said = f" {COUNTED_SENTENCE}" if feature and gate else ""
    assert advisory["message"] == f"No verdict for AC-1.1, AC-0.1.{said}"


async def test_connected_and_heavy_a_task_with_no_story_is_not_told_so(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _connect(client, db_session)
    await _heavy(client, w)
    chore = await _task(client, w, "Chore")
    linked = await client.patch(f"{API}/tasks/{chore}", headers=w.hdr["arch"],
                                json={"spec_id": w.spec_id})
    assert linked.status_code == 200, linked.text
    await _build(client, w, chore)
    review = await _claim(client, w, "arch", "reviewer", chore)
    contract = review["brief"]["stage"]["exit_contract"]
    assert "review_criteria" in contract and "review_heavy" not in contract
    done = await _review(client, w, [_verdict("AC-0.1")], claim_id=review["claim"]["id"])
    assert done.status_code == 200, done.text
    assert done.json()["evaluation"]["advisories"] == []


async def test_a_review_call_as_suite_038_sends_it_is_unchanged(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, None, checked=["services/refunds.py", "AC-1.1"])
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "QA" and done.json()["criteria_dropped"] == []
    [review] = await _reviews(client, w)
    assert "criteria" not in review["data"] and "head_sha" not in review["data"]
    assert review["data"]["checked"] == ["services/refunds.py", "AC-1.1"]


async def test_a_replayed_review_answers_with_nothing_dropped(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    claim = (await _claim(client, w, "arch", "reviewer"))["claim"]
    assert (await _review(client, w, [_verdict("AC-9.9")], claim_id=claim["id"])
            ).json()["criteria_dropped"] == ["AC-9.9"]
    again = await _review(client, w, [_verdict("AC-9.9")], claim_id=claim["id"])
    assert again.status_code == 200, again.text
    assert again.json()["criteria_dropped"] == []
    assert again.json()["evaluation"] == {"replayed": True}


async def test_a_gated_review_answers_dropped_refs_and_advisories(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    gated = {**POLICIES, "In Review": {**POLICIES["In Review"], "checkpoints": {
        "handoff": {"required": True, "approval_when": ["always"]}}}}
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow/policy",
                             headers=w.hdr["arch"], json={"policies": gated})
    assert saved.status_code == 200, saved.text
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-9.9")])
    assert done.status_code == 200, done.text
    assert done.json()["gate"] is not None and done.json()["moved_to"] is None
    assert done.json()["criteria_dropped"] == ["AC-9.9"]
    assert _codes(done.json()["evaluation"]["advisories"]) == ["review_criteria_missing"]


# --------------------------------------------------------------------------- #
# The brief (C3.2)
# --------------------------------------------------------------------------- #


async def _brief(client: Any, w: World, role: str, task_id: int | None = None) -> dict[str, Any]:
    resp = await client.get(f"{API}/tasks/{task_id or w.task_id}/brief",
                            params={"role": role}, headers=w.hdr["arch"])
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


@pytest.mark.parametrize(("head", "shown"), [
    ("1a2b3c4", "1a2b3c4"),
    ("ABCDEF0123456789abcdef0123456789abcdef01", "ABCDEF0123456789abcdef0123456789abcdef01"),
    ("abc123", None),
    ("main", None),
    ("1a2b3c4; rm -rf /", None),
    ("a" * 64, "a" * 64),
])
async def test_the_brief_names_the_handoff_head_and_asks_per_criterion(
    client: Any, db_session: Any, head: str, shown: str | None
) -> None:
    w = await _world(client, db_session)
    build = await _claim(client, w, "eli", "implementer")
    assert "review_criteria" not in build["brief"]["stage"]["exit_contract"]
    done = await _submit(client, w, "eli", build["claim"]["id"],
                         {"handoff": {"summary": "Built it", "head_sha": head}})
    assert done.status_code == 200, done.text
    review = await _claim(client, w, "arch", "reviewer")
    brief = review["brief"]
    assert brief["history"]["handoff"].get("head_sha") == shown
    assert brief["stage"]["exit_contract"]["review_criteria"] == VERDICT_INSTRUCTION
    assert "review_heavy" not in brief["stage"]["exit_contract"]


async def test_the_brief_says_heavy_only_connected_and_heavy(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    admin = await _connect(client, db_session)
    await _heavy(client, w)
    await _mode(client, admin, "standalone")  # a stored profile says nothing while it is off
    await _build(client, w)
    first = await _claim(client, w, "arch", "reviewer")
    alone = first["brief"]["stage"]["exit_contract"]
    assert "review_heavy" not in alone and "review_criteria" in alone
    assert (await _review(client, w, claim_id=first["claim"]["id"])).status_code == 200
    second = await _task(client, w, "Exports")
    given = await client.patch(f"{API}/spec-stories/{w.stories['S-2']}", headers=w.hdr["arch"],
                               json={"task_id": second})
    assert given.status_code == 200, given.text
    await _mode(client, admin, "connected")
    await _build(client, w, second)
    review = await _claim(client, w, "arch", "reviewer", second)
    contract = review["brief"]["stage"]["exit_contract"]
    assert contract["review_heavy"] == HEAVY_SENTENCE
    assert contract["review_criteria"] == VERDICT_INSTRUCTION
    # Asked again without a claim, the same; the build column says neither.
    again = (await _brief(client, w, "reviewer", second))["stage"]["exit_contract"]
    assert again["review_heavy"] == HEAVY_SENTENCE
    built = (await _brief(client, w, "implementer", second))["stage"]["exit_contract"]
    assert "review_heavy" not in built and "review_criteria" not in built
    qa = (await _brief(client, w, "qa", second))["stage"]["exit_contract"]
    assert "review_heavy" not in qa and "review_criteria" not in qa


async def test_rework_brief_carries_the_criteria_not_met(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [
        _verdict("AC-1.1", "not_met", note="<!-- hidden --> " + "n" * 400),
        _verdict("AC-0.1", "met", note="fine"),
        _verdict("AC-1.2", "partly"),
    ], verdict="fail")
    assert done.status_code == 200, done.text
    brief = (await _claim(client, w, "eli", "implementer"))["brief"]
    [finding] = [f for f in brief["history"]["findings"] if f["kind"] == "review"]
    assert finding["criteria_not_met"] == [
        {"criterion_ref": "AC-1.1", "verdict": "not_met", "note": " " + "n" * 298 + "…"},
        {"criterion_ref": "AC-1.2", "verdict": "partly"},
    ]


def test_rework_lines_are_at_most_twenty_and_only_those_not_met() -> None:
    data = {"criteria": [
        {"criterion_ref": f"AC-{n}", "verdict": "met" if n % 2 else "cannot_tell"}
        for n in range(1, 61)]}
    lines = review_criteria.rework_lines(data)
    assert len(lines) == 20 and lines[0] == {"criterion_ref": "AC-2", "verdict": "cannot_tell"}
    assert {x["verdict"] for x in lines} == {"cannot_tell"}
    assert review_criteria.rework_lines({}) == []


async def _many_criteria(client: Any, w: World, count: int = 18) -> list[str]:
    """`count` more long must criteria on the task's story, so the intent alone nearly fills
    the brief's budget."""
    base = f"{API}/specs/{w.spec_id}"
    stories = (await client.get(base, headers=w.hdr["arch"])).json()["stories"]
    mine = next(s["id"] for s in stories if s["task_id"] == w.task_id)
    refs = []
    for n in range(count):
        added = await client.post(f"{base}/criteria", headers=w.hdr["arch"], json={
            "text": f"Criterion {n} " + "t" * 400, "story_id": mine,
            "verification": "v" * 200})
        assert added.status_code == 201, added.text
        refs.append(added.json()["ref"])
    return refs


async def test_a_large_rework_brief_keeps_the_failed_review(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    refs = await _many_criteria(client, w)
    await _build(client, w)
    done = await _review(
        client, w, [_verdict(r, "not_met", note="n" * 300) for r in refs], verdict="fail",
        body="b" * 1500, findings=[{"severity": "major", "note": "f" * 2000}])
    assert done.status_code == 200, done.text
    brief = (await _claim(client, w, "eli", "implementer"))["brief"]
    [finding] = brief["history"]["findings"]
    assert (finding["kind"], finding["verdict"]) == ("review", "fail")
    assert [x["criterion_ref"] for x in finding["criteria_not_met"]] == refs
    assert finding["findings"] and finding["findings"][0]["severity"] == "major"
    assert "history.findings" in brief["truncated"]
    assert len(json.dumps(brief).encode()) <= work_brief.BUDGET_BYTES


def _row(revision: int, verdict: str = "fail", *, kind: str = "review",
         size: int = 100) -> dict[str, Any]:
    row: dict[str, Any] = {
        "kind": kind, "revision": revision, "verdict": verdict, "body": "b" * size,
        "findings": [{"severity": "minor", "note": "m" * size},
                     {"severity": "blocker", "note": "B" * size}]}
    if kind == "review" and verdict == "fail":
        row["criteria_not_met"] = [
            {"criterion_ref": f"AC-{revision}.{n}", "verdict": "not_met", "note": "n" * 300}
            for n in range(20)]
    return row


def test_only_the_newest_failed_review_keeps_its_criteria_when_trimming() -> None:
    rows = [_row(1), _row(2, "pass"), _row(3)]
    brief = {"history": {"findings": rows}}
    whole = len(json.dumps(brief))
    fitted = work_brief.fit_to_budget(brief, budget=whole - 1000)
    kept = fitted["history"]["findings"]
    assert [r["revision"] for r in kept] == [1, 2, 3]  # the older lines were enough
    assert "criteria_not_met" not in kept[0]
    assert [x["note"] for x in kept[2]["criteria_not_met"]] == ["n" * 300] * 20
    assert fitted["truncated"] == ["history.findings"]


@pytest.mark.parametrize("budget", [12 * 1024, 6 * 1024, 3 * 1024, 100])
def test_the_newest_verdict_is_never_trimmed_away(budget: int) -> None:
    brief = {"history": {"findings": [_row(1), _row(2, size=12000)]},
             "docs": {"links": [{"url": "d" * 300} for _ in range(20)]}}
    brief["history"]["findings"][1]["findings"] *= 40
    fitted = work_brief.fit_to_budget(brief, budget=budget)
    [row] = fitted["history"]["findings"]
    assert row["revision"] == 2 and row["verdict"] == "fail"
    assert [x["criterion_ref"] for x in row["criteria_not_met"]] == [
        f"AC-2.{n}" for n in range(20)]
    if budget > 100:
        assert len(json.dumps(fitted)) <= budget
        assert row["findings"][0]["severity"] == "blocker"


def test_a_brief_still_over_budget_keeps_the_newest_reviews_reason() -> None:
    """Parts that are never trimmed (the stage, rules, binding decisions) can be over the budget
    on their own; the newest failed review still says why it failed."""
    brief = {"rules": {"guidance": ["r" * 800 for _ in range(40)]},
             "history": {"findings": [_row(1, size=9000)]}}
    fitted = work_brief.fit_to_budget(brief, budget=work_brief.BUDGET_BYTES)
    [row] = fitted["history"]["findings"]
    assert row["verdict"] == "fail"
    assert row["body"].startswith("b")
    assert row["findings"][0] == {"severity": "blocker", "note": row["findings"][0]["note"]}
    assert row["findings"][0]["note"].startswith("B")


def test_a_failed_qa_report_is_kept_without_criteria() -> None:
    brief = {"history": {"findings": [_row(1), _row(2, kind="qa_report", size=9000)]}}
    fitted = work_brief.fit_to_budget(brief, budget=4 * 1024)
    [row] = fitted["history"]["findings"]
    assert row["kind"] == "qa_report" and "criteria_not_met" not in row
    assert len(json.dumps(fitted)) <= 4 * 1024


async def test_a_passed_review_adds_no_criteria_to_the_brief(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    assert (await _review(client, w, [_verdict("AC-1.1", "partly")])).status_code == 200
    brief = (await _claim(client, w, "arch", "qa"))["brief"]
    [finding] = [f for f in brief["history"]["findings"] if f["kind"] == "review"]
    assert "criteria_not_met" not in finding


async def test_a_custom_review_role_is_judged_at_the_review_stage_effort(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    custom = {**POLICIES, "In Review": {**POLICIES["In Review"], "worked_by": "security"}}
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow/policy",
                             headers=w.hdr["arch"], json={"policies": custom})
    assert saved.status_code == 200, saved.text
    await _connect(client, db_session)
    put = await client.put(f"{API}/projects/{w.project_id}/dev-profile", headers=w.hdr["arch"],
                           json={"effort": "medium", "stages": {"review": "heavy"}})
    assert put.status_code == 200, put.text
    await _build(client, w)
    review = await _claim(client, w, "arch", "security")
    assert review["claim"]["profile"]["effort"] == "medium"  # no stage of its own
    assert review["brief"]["stage"]["exit_contract"]["review_heavy"] == HEAVY_SENTENCE
    again = (await _brief(client, w, "security"))["stage"]["exit_contract"]
    assert again["review_heavy"] == HEAVY_SENTENCE
    done = await _review(client, w, [_verdict("AC-1.1"), _verdict("AC-0.1")],
                         claim_id=review["claim"]["id"])
    assert done.status_code == 200, done.text
    assert _codes(done.json()["evaluation"]["advisories"]) == ["review_heavy_suite_only"]


@pytest.mark.parametrize(("profile", "effort"), [
    (None, None),
    ({"stage": "review", "effort": "heavy", "effective": {"effort": "medium"}}, "heavy"),
    ({"stage": None, "effort": "medium",
      "effective": {"effort": "medium", "stages": {"review": "heavy"}}}, "heavy"),
    ({"stage": "verify", "effort": "heavy",
      "effective": {"effort": "light", "stages": {"verify": "heavy"}}}, "light"),
    ({"stage": None, "effort": "heavy", "effective": {}}, "heavy"),
])
def test_the_review_effort_is_the_review_stages(
    profile: dict[str, Any] | None, effort: str | None
) -> None:
    assert review_criteria.review_effort(profile) == effort


# --------------------------------------------------------------------------- #
# Names and the reasons a person cannot decide (C3.3)
# --------------------------------------------------------------------------- #


NAMES: dict[str, tuple[str | None, UserRole, str]] = {
    "arch": ("Ari\nArch \t the\x00 " + "y" * 200, UserRole.architect, "Ari"),
    "eli": (None, UserRole.engineer, "eli@e.com"),  # a record a tracker named by its email
    "bea": (None, UserRole.architect, "Bea Ng"),  # no account name, a named engineer record
}
LONG_NAME = "Ari Arch the " + "y" * 66 + "…"


async def test_reads_name_the_author_and_holder(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, people=NAMES)
    await _build(client, w)
    build = (await _execution(client, w))["claims"][0]
    anonymous = f"user {w.user['eli']}"
    assert build["holder_name"] == anonymous
    claim = (await _claim(client, w, "arch", "reviewer"))["claim"]
    assert claim["holder_name"] == LONG_NAME and len(claim["holder_name"]) == 80
    listed = (await client.get(f"{API}/work/claims", headers=w.hdr["arch"])).json()
    assert {c["holder_name"] for c in listed} == {LONG_NAME, anonymous}
    board = (await client.get(f"{API}/projects/{w.project_id}/board",
                              headers=w.hdr["arch"])).json()
    badge = next(t["claim"] for lane in board["lanes"] for t in lane["tasks"]
                 if t["id"] == w.task_id)
    assert badge["holder_name"] == LONG_NAME
    working = (await client.get(f"{API}/projects/{w.project_id}/agents",
                                headers=w.hdr["arch"])).json()["working"]
    assert [x["claim"]["holder_name"] for x in working] == [LONG_NAME]
    assert (await _review(client, w, claim_id=claim["id"])).status_code == 200

    execution = await _execution(client, w)
    names = {a["kind"]: a["author_name"] for a in execution["artifacts"]}
    assert names == {"handoff": anonymous, "review": LONG_NAME}
    assert {c["holder_name"] for c in execution["claims"]} == {LONG_NAME, anonymous}
    assert "@e.com" not in str([c["holder_name"] for c in execution["claims"]])

    # An account with no name but a named engineer record reads as the record.
    assert (await review_criteria.names_of(db_session, {w.user["bea"]})) == {
        w.user["bea"]: "Bea Ng"}
    assert (await review_criteria.names_of(db_session, {987654})) == {987654: "user 987654"}
    assert await review_criteria.names_of(db_session, set()) == {}


async def test_the_brief_never_names_a_person_by_email(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, people={
        "arch": ("Ari Arch", UserRole.architect, "Ari Arch"),
        "eli": (None, UserRole.engineer, "eli@e.com"),
    })
    from app.models.architecture import ArchitectureComponent

    tracker_only = Engineer(name="dana@e.com")  # no account: a tracker's address-only record
    long_name = Engineer(name="Lee\nLong " + "y" * 200)
    db_session.add_all([tracker_only, long_name])
    await db_session.flush()
    parts = [ArchitectureComponent(project_id=w.project_id, name="Ledger",
                                   owner_engineer_id=tracker_only.id),
             ArchitectureComponent(project_id=w.project_id, name="Payments",
                                   owner_engineer_id=long_name.id),
             ArchitectureComponent(project_id=w.project_id, name="Unowned")]
    db_session.add_all(parts)
    await db_session.commit()
    put = await client.put(f"{API}/tasks/{w.task_id}/components", headers=w.hdr["arch"],
                           json={"component_ids": [p.id for p in parts]})
    assert put.status_code == 200, put.text
    brief = (await _claim(client, w, "eli", "implementer"))["brief"]
    assert brief["task"]["accountable"] == f"user {w.user['eli']}"
    owners = {c["name"]: c["owner"] for c in brief["components"]}
    assert owners == {"Ledger": f"engineer {tracker_only.id}",
                      "Payments": "Lee Long " + "y" * 70 + "\u2026", "Unowned": None}


async def test_gate_labels_never_show_an_email(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, people={
        "arch": (None, UserRole.architect, "arch@e.com"),
        "eli": (None, UserRole.engineer, "eli@e.com"),
    })
    await _build(client, w)
    assert (await _review(client, w)).status_code == 200
    claim = (await _claim(client, w, "arch", "qa"))["claim"]
    passed = await _submit(client, w, "arch", claim["id"],
                           {"review": {"kind": "qa_report", "verdict": "pass"}})
    gate_id = passed.json()["gate"]["id"]
    assert passed.json()["gate"]["requester_name"] == f"user {w.user['arch']}"
    admin = User(email="boss@e.com", role=UserRole.admin,
                 hashed_password=hash_password("secret123"))
    db_session.add(admin)
    await db_session.commit()
    boss = await _login(client, "boss@e.com")
    decided = await client.post(f"{API}/gates/{gate_id}/decide", headers=boss,
                                json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    label = f"user {admin.id}"
    assert decided.json()["decided_by_label"] == label
    execution = await _execution(client, w)
    assert execution["gates"][0]["decided_by_label"] == label
    assert execution["gates"][0]["requester_name"] == f"user {w.user['arch']}"
    brief = await _brief(client, w, "implementer")
    assert [d["decided_by"] for d in brief["history"]["decisions"]] == [label]

    # A label an earlier version stored as an address reads as the person's id; a login stays.
    await db_session.commit()
    row = await db_session.get(Gate, gate_id)
    assert row is not None
    row.decided_by_label = "boss@e.com"
    await db_session.commit()
    shown = (await client.get(f"{API}/gates/{gate_id}", headers=boss)).json()["gate"]
    assert shown["decided_by_label"] == label
    brief = await _brief(client, w, "implementer")
    assert [d["decided_by"] for d in brief["history"]["decisions"]] == [label]
    await db_session.refresh(row)
    row.decided_by_label, row.decided_by_user_id = "ari-gh", None
    await db_session.commit()
    shown = (await client.get(f"{API}/gates/{gate_id}", headers=boss)).json()["gate"]
    assert shown["decided_by_label"] == "ari-gh"


async def test_the_tracker_comment_of_an_approved_plan_never_holds_an_email(
    client: Any, db_session: Any
) -> None:
    db_session.add(IntegrationSetting(provider=Provider.jira, write_strategy=WriteStrategy.mcp))
    await db_session.commit()
    admin, _task_id, gate_id = await _mirrored_plan_gate(client, db_session)
    row = (await db_session.execute(
        select(User).where(col(User.email) == "admin@e.com"))).scalars().one()
    row.full_name = None
    await db_session.commit()
    decided = (await client.post(f"{API}/gates/{gate_id}/decide", headers=admin,
                                 json={"decision": "approve", "subject_revision": 1})).json()
    body = decided["response_data"]["tracker_comment"]["body"]
    assert f"plan approved by user {row.id} " in body and "@e.com" not in body
    assert await _rows(db_session, channel="tracker_comment") == []


async def test_gate_read_says_why_the_caller_cannot_decide(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, people={
        **PEOPLE, "rae": ("Rae Reviewer", UserRole.architect, "Rae Reviewer"),
        "tess": ("Tess Third", UserRole.architect, "Tess Third")})
    await _build(client, w)
    review = (await _claim(client, w, "arch", "reviewer"))["claim"]
    assert (await _review(client, w, claim_id=review["id"])).status_code == 200
    claim = (await _claim(client, w, "rae", "qa"))["claim"]
    passed = await _submit(client, w, "rae", claim["id"],
                           {"review": {"kind": "qa_report", "verdict": "pass"}})
    gate_id = passed.json()["gate"]["id"]

    async def read(who: str) -> tuple[bool, str | None]:
        shown = (await client.get(f"{API}/gates/{gate_id}", headers=w.hdr[who])).json()["gate"]
        return shown["may_decide"], shown["blocked_reason"]

    assert await read("eli") == (False, "handed_off")
    assert await read("rae") == (False, "requester")
    assert await read("tess") == (True, None)
    assert await read("arch") == (True, None)
    # Its holder's own session is told why too, though no token may decide.
    agent = (await client.get(f"{API}/gates/{gate_id}", headers=w.agent["rae"])).json()["gate"]
    assert (agent["may_decide"], agent["blocked_reason"]) == (False, "requester")
    listed = (await client.get(f"{API}/gates", headers=w.hdr["eli"])).json()
    assert [(g["id"], g["blocked_reason"]) for g in listed] == [(gate_id, "handed_off")]
    decided = await client.post(f"{API}/gates/{gate_id}/decide", headers=w.hdr["tess"],
                                json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    assert await read("eli") == (False, None)  # a decided gate blocks nobody


async def test_the_response_keys_the_suite_reads(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, spec=False)
    await _connect(client, db_session)
    # The project's code lives in acme/payments, so the hand-off's pull request is linked.
    db_session.add(ProjectRepository(project_id=w.project_id, repo="acme/payments",
                                     is_primary=True))
    await db_session.commit()
    feature = await client.post(f"{API}/projects/{w.project_id}/features", headers=w.hdr["arch"],
                                json={"title": "Faster refunds", "no_outcome": True})
    assert feature.status_code == 201, feature.text
    await _spec(client, w, feature_id=feature.json()["id"])

    build = (await _claim(client, w, "eli", "implementer"))["claim"]
    plan = await client.post(f"{API}/work/claims/{build['id']}/artifacts",
                             headers=w.agent["eli"], json={
                                 "kind": "plan", "body": "Do it",
                                 "data": {"approach": "x", "affected_paths": ["services/a.py"],
                                          "criteria_map": {"AC-1.1": "services/a.py"}}})
    assert plan.status_code == 200, plan.text
    handed = await _submit(client, w, "eli", build["id"], {"handoff": {
        "summary": "Built it", "head_sha": "1a2b3c4", "branch": "pay-1-refunds",
        "pr_url": "https://github.com/acme/payments/pull/7",
        "provenance": {"suite": "0.39.0"}}})
    assert handed.status_code == 200, handed.text
    reviewed = await _review(client, w, [_verdict("AC-1.1")], head_sha="1a2b3c4",
                             findings=[{"note": "Fine"}],
                             provenance={"suite": "0.39.0"})
    assert reviewed.status_code == 200, reviewed.text
    claim = (await _claim(client, w, "arch", "qa"))["claim"]
    passed = await _submit(client, w, "arch", claim["id"], {"review": {
        "kind": "qa_report", "verdict": "pass",
        "cases": [{"criterion_ref": "AC-1.1", "result": "pass"}]}})
    assert passed.status_code == 200, passed.text

    execution = await _execution(client, w)
    by_kind = {a["kind"]: a for a in execution["artifacts"]}
    for artifact in by_kind.values():
        assert {"id", "kind", "revision", "verdict", "author_kind", "author_name",
                "author_user_id", "work_claim_id", "created_at", "distinct", "data"} <= set(
                    artifact)
    for kind in ("review", "qa_report"):
        assert {"level", "handoff_id"} <= set(by_kind[kind]["distinct"])
    data = {"handoff": {"head_sha", "branch", "pr_url", "provenance"},
            "review": {"head_sha", "findings", "cases", "criteria", "provenance"},
            "qa_report": {"cases"}, "plan": {"affected_paths", "criteria_map"}}
    for kind, keys in data.items():
        assert keys <= set(by_kind[kind]["data"]), kind
    for claimed in execution["claims"]:
        assert {"branch", "pr_url", "holder_name"} <= set(claimed)
    assert {"decision", "decided_at", "decided_by_label"} <= set(execution["gates"][0])

    shown = await client.get(f"{API}/lifecycle/features/{feature.json()['id']}",
                             headers=w.hdr["arch"])
    assert shown.status_code == 200, shown.text
    [task] = [t for t in shown.json()["tasks"] if t["id"] == w.task_id]
    assert {"id", "key", "name", "status", "category", "built", "reviewed", "has_handoff",
            "review_verdict", "has_qa_report", "merged_at", "assignee_name",
            "pull_requests"} <= set(task)
    assert task["has_handoff"] and task["has_qa_report"] and task["review_verdict"] == "pass"
    [pull] = task["pull_requests"]
    assert {"repo", "number", "merged", "url"} <= set(pull)

    # The feature itself, as the suite's hub keeps it (`canopy_feature.keep_feature`) and shows
    # it on its own page of a feature canopy keeps (`canopy_page.py`, from suite 0.53.0).
    cockpit = shown.json()
    assert {"id", "key", "number", "project_id", "project_key", "project_name", "title", "idea",
            "for_whom", "why_now", "size", "owner_engineer_id", "owner_name", "no_outcome",
            "outcome_id", "outcome", "epic", "epic_task_id", "stage", "state",
            "stage_entered_at", "next_step", "waiting", "efforts", "can", "checks", "stages",
            "waits", "profile", "docs", "specs", "decisions", "plans", "tasks"} <= set(cockpit)
    assert "text" in cockpit["next_step"]
    glance = {"key", "label", "status", "cls", "effort", "asked", "blocks"}
    assert cockpit["checks"] and all(glance <= set(check) for check in cockpit["checks"])
    for stage in cockpit["stages"]:
        assert {"stage", "effort", "checks"} <= set(stage)
        for check in stage["checks"]:
            assert glance | {"waivable", "people_only", "detail", "todo"} <= set(check)
    [spec] = cockpit["specs"]
    assert {"id", "title", "status", "stories", "criteria"} <= set(spec)
    assert {"id", "ref", "title", "priority", "task_id", "task_key"} <= set(spec["stories"][0])
    assert {"id", "ref", "status", "story_id", "design_ref", "verification", "kind",
            "priority"} <= set(spec["criteria"][0])
    # The spec whole (`canopy_feature.keep_spec`): the suite's page takes each criterion's text,
    # verdict and evidence from it.
    read = await client.get(f"{API}/specs/{spec['id']}", headers=w.hdr["arch"])
    assert read.status_code == 200, read.text
    assert {"id", "title", "status", "problem", "context", "out_of_scope", "source_url",
            "feature_id", "stories", "criteria"} <= set(read.json())
    assert {"id", "ref", "title", "narrative", "priority", "task_id", "task_key",
            "sort_order"} <= set(read.json()["stories"][0])
    assert {"id", "ref", "text", "verification", "story_id", "kind", "priority", "design_ref",
            "status", "evidence_url", "evidence_note",
            "sort_order"} <= set(read.json()["criteria"][0])
    # The lists this feature leaves empty, by the shapes their answers are made from.
    for shape, keys in (
        (WaitRead, {"what", "since"}),
        (FeatureDocRead, {"id", "kind", "title", "url", "stage", "review_status"}),
        (FeatureDecisionRead, {"id", "number", "title", "status", "reversibility"}),
        (FeaturePlanRead, {"id", "title", "status"}),
        (FeatureOutcomeRead, {"id", "statement", "status", "target_date", "check_at"}),
    ):
        assert keys <= set(shape.model_fields), shape.__name__


async def _waive(client: Any, w: World, ref: str) -> None:
    resp = await client.patch(f"{API}/criteria/{w.criteria[ref]}", headers=w.hdr["arch"],
                              json={"status": "waived"})
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("when", ["before the review", "after the review"])
async def test_the_rework_brief_leaves_out_a_waived_criterion(
    client: Any, db_session: Any, when: str
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    if when == "before the review":
        await _waive(client, w, "AC-1.1")
    done = await _review(client, w, [_verdict("AC-1.1", "not_met"),
                                     _verdict("AC-0.1", "not_met")], verdict="fail")
    assert done.status_code == 200, done.text
    if when == "after the review":
        await _waive(client, w, "AC-1.1")
    brief = (await _claim(client, w, "eli", "implementer"))["brief"]
    [finding] = [f for f in brief["history"]["findings"] if f["kind"] == "review"]
    assert [x["criterion_ref"] for x in finding["criteria_not_met"]] == ["AC-0.1"]
    # The review keeps the reviewer's words.
    [review] = [a for a in (await _execution(client, w))["artifacts"] if a["kind"] == "review"]
    assert [x["criterion_ref"] for x in review["data"]["criteria"]] == ["AC-1.1", "AC-0.1"]


async def test_a_pass_on_a_waived_criterion_gets_no_unmet_advisory(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    await _waive(client, w, "AC-1.1")
    done = await _review(client, w, [_verdict("AC-1.1", "not_met"), _verdict("AC-0.1")])
    assert done.status_code == 200, done.text
    assert "review_criteria_unmet" not in _codes(done.json()["evaluation"]["advisories"])


async def test_the_rework_brief_has_no_criteria_key_when_every_unmet_one_is_waived(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.1", "not_met")], verdict="fail")
    assert done.status_code == 200, done.text
    await _waive(client, w, "AC-1.1")
    brief = (await _claim(client, w, "eli", "implementer"))["brief"]
    [finding] = [f for f in brief["history"]["findings"] if f["kind"] == "review"]
    assert "criteria_not_met" not in finding


def test_waived_lines_are_dropped_before_the_twenty_line_cap() -> None:
    data = {"criteria": [
        {"criterion_ref": f"AC-{n}", "criterion_id": n, "verdict": "not_met"}
        for n in range(1, 31)]}
    lines = review_criteria.rework_lines(data, waived={1, 2, 3})
    assert [x["criterion_ref"] for x in lines] == [f"AC-{n}" for n in range(4, 24)]


async def test_a_read_counts_the_must_criteria_a_review_gave_no_verdict(
    client: Any, db_session: Any
) -> None:
    """The task's musts are AC-1.1 and the feature-wide AC-0.1; AC-1.2 is a should."""
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, [_verdict("AC-1.2")])
    assert done.status_code == 200, done.text
    assert [r["must_not_judged"] for r in await _reviews(client, w)] == [2]
    qa = (await _claim(client, w, "arch", "qa"))["claim"]
    checked = await _submit(client, w, "arch", qa["id"],
                            {"review": {"kind": "qa_report", "verdict": "pass"}})
    assert checked.status_code == 200, checked.text
    gate = (await client.get(f"{API}/gates/{checked.json()['gate']['id']}",
                             headers=w.hdr["arch"])).json()
    assert [r["must_not_judged"] for r in gate["reviews"]] == [2, None]
    assert gate["handoff"]["must_not_judged"] is None
    # A must added since the review wasn't judged by it either.
    added = await client.post(f"{API}/specs/{w.spec_id}/criteria", headers=w.hdr["arch"],
                              json={"text": "A refund names its actor"})
    assert added.status_code == 201, added.text
    assert [r["must_not_judged"] for r in await _reviews(client, w)] == [3]


@pytest.mark.parametrize(("sent", "expected"), [
    (None, None), ([_verdict("AC-1.1"), _verdict("AC-0.1", "partly")], 0),
])
async def test_a_review_with_no_verdict_or_every_must_judged_counts_none(
    client: Any, db_session: Any, sent: list[dict[str, Any]] | None, expected: int | None
) -> None:
    w = await _world(client, db_session)
    await _build(client, w)
    done = await _review(client, w, sent)
    assert done.status_code == 200, done.text
    assert [r["must_not_judged"] for r in await _reviews(client, w)] == [expected]
