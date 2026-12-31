"""A feature's traceability — docs/LEARNING_SUITE.md §8: from each story to its task, pull
requests, reviews, QA reports and criteria, with a verdict computed on each read; the
feature-wide criteria; the tasks no story owns; the decisions with their fitness rules and,
connected, their decision checks. Citations and decision checks show only while the learning
suite is connected; a QA case's text never shows."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from app.core.security import hash_password
from app.models.architecture import (
    ADRFitnessFunction,
    ArchitectureComponent,
    ArchitectureDecision,
)
from app.models.base import ADRStatus, CriterionStatus, UserRole
from app.models.doc import DocReference
from app.models.integration import PullRequest
from app.models.project import Project, Task
from app.models.spec import Spec, SpecCriterion, SpecStory
from app.models.team import Engineer
from app.models.user import User
from app.models.work import TaskArtifact
from app.services import lifecycle_trace
from app.services.lifecycle_trace import (
    TraceCase,
    TraceCriterion,
    TraceInputs,
    TracePr,
    TraceReview,
    TraceStory,
    TraceTask,
)

API = "/api/v1"
AT = datetime(2026, 6, 1, 9, 0)


def _crit(cid: int, status: str, story: int | None = 1, **kw: Any) -> TraceCriterion:
    return TraceCriterion(cid, 1, story, f"AC-{cid}", f"Criterion {cid}", "functional",
                          status, **kw)


def _review(kind: str, verdict: str, revision: int = 1, task: int = 10,
            **kw: Any) -> TraceReview:
    return TraceReview(task, revision * 100 + len(kind), kind, revision, verdict, AT, **kw)


TASK = TraceTask(10, "PAY-10", "Refund API", "In progress", False)


# --------------------------------------------------------------------------- #
# Pure: a story's verdict, the first that holds
# --------------------------------------------------------------------------- #


def test_a_storys_verdict() -> None:
    v = lifecycle_trace.story_verdict
    assert v(None, [], [], [])[0] == "not_started"
    assert v(TASK, [], [], [])[0] == "in_progress"
    merged = [TracePr(10, "acme/pay", 7, None, "merged", True)]
    assert v(TASK, [_crit(1, "open")], [], merged) == (
        "built", "Its task is done or its pull request merged. 1 criterion(s) still open.")
    assert v(TASK, [], [_review("review", "concerns")], [])[0] == "reviewed"
    assert v(TASK, [_crit(1, "met"), _crit(2, "waived")], [], [])[0] == "verified"
    assert v(TASK, [], [_review("qa_report", "pass")], [])[0] == "verified"
    # Failing beats everything after it: an unmet criterion, then the latest QA, the latest
    # review.
    code, why = v(TASK, [_crit(1, "met"), _crit(2, "unmet")], [_review("review", "pass")], [])
    assert code == "failing" and "AC-2" in why
    assert v(TASK, [], [_review("qa_report", "fail")], [])[0] == "failing"
    # Only the latest revision counts: a failed review answered by a passing one.
    assert v(TASK, [], [_review("review", "fail", 1), _review("review", "pass", 2)],
             [])[0] == "reviewed"
    assert v(TASK, [], [_review("review", "pass", 1), _review("review", "fail", 2)],
             [])[0] == "failing"


def test_the_trace_hides_citations_standalone_and_never_shows_a_cases_text() -> None:
    inputs = TraceInputs(
        stories=[TraceStory(1, 1, "S-1", "Refund to card", "must", 10),
                 TraceStory(2, 1, "S-2", "Refund to wallet", "should", None)],
        criteria=[_crit(1, "met", evidence_note="x" * 300, case_refs=["QA-1", "QA-2"]),
                  _crit(2, "open", story=None)],
        tasks=[TASK, TraceTask(11, "PAY-11", "Docs", "Done", True)],
        reviews=[_review("review", "pass", citations=["[ORG:a1b2]"], checked=2),
                 _review("qa_report", "pass",
                         cases=[TraceCase("QA-1", "AC-1", 1, "pass"),
                                TraceCase("QA-2", None, None, "fail")])],
    )
    standalone = lifecycle_trace.trace(inputs)
    story = standalone["stories"][0]
    assert story["verdict"] == "verified" and story["task"]["key"] == "PAY-10"
    assert "citations" not in story["reviews"][0] and story["reviews"][0]["checked"] == 2
    qa = story["qa_reports"][0]
    assert qa["cases"] == [
        {"ref": "QA-1", "criterion_ref": "AC-1", "criterion_id": 1, "result": "pass"},
        {"ref": "QA-2", "criterion_ref": None, "criterion_id": None, "result": "fail"}]
    assert (qa["cases_count"], qa["cases_failed"]) == (2, 1)
    crit = story["criteria"][0]
    assert len(crit["evidence_note"]) == 280 and crit["evidence_note_cut"] is True
    assert crit["case_refs_count"] == 2
    assert standalone["stories"][1]["verdict"] == "not_started"
    assert [c["ref"] for c in standalone["feature_criteria"]] == ["AC-2"]
    assert [t["task"]["key"] for t in standalone["other_tasks"]] == ["PAY-11"]
    totals = standalone["totals"]
    assert totals["by_verdict"]["verified"] == 1 and totals["by_verdict"]["not_started"] == 1
    assert (totals["criteria"], totals["met"], totals["open"]) == (2, 1, 1)

    inputs.connected = True
    connected = lifecycle_trace.trace(inputs)
    assert connected["stories"][0]["reviews"][0]["citations"] == ["[ORG:a1b2]"]


# --------------------------------------------------------------------------- #
# The route
# --------------------------------------------------------------------------- #


async def _world(client: Any, session: Any) -> dict[str, Any]:
    users = {name: User(email=f"{name}@e.com", hashed_password=hash_password("secret123"),
                        role=role, full_name=name.title())
             for name, role in {"admin": UserRole.admin, "arch": UserRole.architect,
                                "viewer": UserRole.viewer}.items()}
    session.add_all(users.values())
    await session.flush()
    owner = Engineer(name="Arch", user_id=users["arch"].id)
    session.add(owner)
    await session.flush()
    pay = Project(key="PAY", name="Payments", owner_engineer_id=owner.id)
    session.add(pay)
    await session.commit()
    h: dict[str, dict[str, str]] = {}
    for name in users:
        resp = await client.post(f"{API}/auth/login",
                                 data={"username": f"{name}@e.com", "password": "secret123"})
        h[name] = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    feature = (await client.post(f"{API}/projects/{pay.id}/features",
                                 json={"title": "Faster refunds", "no_outcome": True},
                                 headers=h["arch"])).json()
    fid = feature["id"]
    spec = Spec(project_id=pay.id or 0, title="Refunds", problem="Slow", feature_id=fid)
    session.add(spec)
    await session.flush()
    t1 = Task(project_id=pay.id or 0, name="Refund API", status="Done", status_category="done")
    t2 = Task(project_id=pay.id or 0, name="Wallet refunds", status="In Progress",
              status_category="in_progress")
    t3 = Task(project_id=pay.id or 0, name="Runbook", status="To Do", spec_id=None)
    session.add_all([t1, t2, t3])
    await session.flush()
    t3.spec_id = spec.id
    s1 = SpecStory(spec_id=spec.id or 0, ref="S-1", title="Refund to card", task_id=t1.id)
    s2 = SpecStory(spec_id=spec.id or 0, ref="S-2", title="Refund to wallet", task_id=t2.id,
                   sort_order=1)
    s3 = SpecStory(spec_id=spec.id or 0, ref="S-3", title="Refund in store", sort_order=2)
    session.add_all([s1, s2, s3])
    await session.flush()
    session.add_all([
        SpecCriterion(spec_id=spec.id or 0, story_id=s1.id, ref="AC-1.1", text="Card refunded",
                      status=CriterionStatus.met, evidence_url="https://ci.example.com/run/1",
                      evidence_note="n" * 400, case_refs=["QA-1", "QA-2"]),
        SpecCriterion(spec_id=spec.id or 0, story_id=s2.id, ref="AC-2.1",
                      text="Wallet refunded", status=CriterionStatus.unmet, sort_order=1),
        SpecCriterion(spec_id=spec.id or 0, ref="AC-0.1", text="Audit log kept",
                      sort_order=2),
        PullRequest(repo="acme/pay", number=7, state="merged", merged=True, task_id=t1.id,
                    title="Refund API"),
        TaskArtifact(task_id=t1.id or 0, kind="review", verdict="pass",
                     data={"checked": ["ADR-12"], "citations": ["[ORG:a1b2]", "ADR-12"]}),
        TaskArtifact(task_id=t1.id or 0, kind="qa_report", verdict="pass", data={"cases": [
            {"ref": "QA-1", "criterion_ref": "AC-1.1", "steps": "Secret steps text",
             "expected": "Expected text", "actual": "Actual text", "result": "pass"}]}),
        TaskArtifact(task_id=t2.id or 0, kind="review", verdict="fail", data={}),
    ])
    refunds = ArchitectureComponent(project_id=pay.id or 0, name="Refunds")
    ledger = ArchitectureComponent(project_id=pay.id or 0, name="Ledger")
    adr = ArchitectureDecision(project_id=pay.id or 0, number=12, title="Integer minor units",
                               status=ADRStatus.accepted, feature_id=fid)
    register = DocReference(url="https://docs.example.com/rulebook/register", kind="other",
                            title="Rulebook register")
    session.add_all([refunds, ledger, adr, register])
    await session.flush()
    session.add(ADRFitnessFunction(adr_id=adr.id or 0, source_component_id=refunds.id or 0,
                                   target_component_id=ledger.id or 0))
    await session.commit()
    return {"h": h, "pay": pay.id, "key": feature["key"], "adr": adr.id,
            "register": register.id}


@pytest.mark.asyncio
async def test_the_route_traces_the_feature(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    resp = await client.get(f"{API}/lifecycle/features/{w['key']}/traceability",
                            headers=w["h"]["viewer"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "Secret steps" not in resp.text and "Expected text" not in resp.text
    assert body["connected"] is False and body["checks_shown"] is False
    assert body["project_id"] == w["pay"]  # where its page is, for the plugin's `feature_url`
    stories = {s["ref"]: s for s in body["stories"]}
    assert {k: s["verdict"] for k, s in stories.items()} == {
        "S-1": "verified", "S-2": "failing", "S-3": "not_started"}
    one = stories["S-1"]
    assert one["prs"] == [{"repo": "acme/pay", "number": 7, "url": None, "state": "merged",
                           "merged": True}]
    assert one["reviews"][0]["citations"] is None and one["reviews"][0]["checked"] == 1
    assert one["qa_reports"][0]["cases"] == [
        {"ref": "QA-1", "criterion_ref": "AC-1.1", "criterion_id": None, "result": "pass"}]
    crit = one["criteria"][0]
    assert crit["evidence_url"] == "https://ci.example.com/run/1"
    assert len(crit["evidence_note"]) == 280 and crit["case_refs_count"] == 2
    assert [c["ref"] for c in body["feature_criteria"]] == ["AC-0.1"]
    assert [t["task"]["name"] for t in body["other_tasks"]] == ["Runbook"]
    [decision] = body["decisions"]
    assert decision["number"] == 12 and decision["verdict"]
    assert [(f["kind"], f["source"], f["target"]) for f in decision["fitness_rules"]] == [
        ("forbid", "Refunds", "Ledger")]
    assert decision["checks"] is None
    assert body["totals"]["unmet"] == 1 and body["totals"]["reviews_failed"] == 1
    missing = await client.get(f"{API}/lifecycle/features/PAY-F9/traceability",
                               headers=w["h"]["viewer"])
    assert missing.status_code == 404

    # Connected: the citations, and the decision checks the caller may see.
    linked = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                              headers=w["h"]["admin"])
    assert linked.status_code == 200, linked.text
    pushed = await client.post(f"{API}/knowledge/push", headers=w["h"]["arch"], json={
        "project_id": w["pay"], "scope_label": "acme/pay", "home_doc_id": w["register"],
        "entries": [{"ref": "DC:ADR-0012", "kind": "decision_check",
                     "title": "ADR-0012: amounts as integers", "adr_id": w["adr"]}]})
    assert pushed.status_code == 200, pushed.text
    body = (await client.get(f"{API}/lifecycle/features/{w['key']}/traceability",
                             headers=w["h"]["viewer"])).json()
    assert body["connected"] is True and body["checks_shown"] is True
    one = next(s for s in body["stories"] if s["ref"] == "S-1")
    assert one["reviews"][0]["citations"] == ["[ORG:a1b2]", "ADR-12"]
    assert [c["ref"] for c in body["decisions"][0]["checks"]] == ["DC:ADR-0012"]

    # The knowledge index's gate off: no decision checks; the citations stay (connected).
    off = await client.patch(f"{API}/admin/features/governance.docs", json={"enabled": False},
                             headers=w["h"]["admin"])
    assert off.status_code == 200
    body = (await client.get(f"{API}/lifecycle/features/{w['key']}/traceability",
                             headers=w["h"]["viewer"])).json()
    assert body["checks_shown"] is False and body["decisions"][0]["checks"] is None
    assert next(s for s in body["stories"] if s["ref"] == "S-1")["reviews"][0]["citations"]

    gate = await client.patch(f"{API}/admin/features/planning.lifecycle",
                              json={"enabled": False}, headers=w["h"]["admin"])
    assert gate.status_code == 200
    gated = await client.get(f"{API}/lifecycle/features/{w['key']}/traceability",
                             headers=w["h"]["viewer"])
    assert gated.status_code == 403 and gated.json()["detail"]["code"] == "feature_disabled"
