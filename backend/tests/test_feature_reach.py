"""What a feature's own records reach (the demo's gaps G-08, G-10 and G-21): its decisions reach
its stories' briefs and count the stories as their work, a delegated card says everything it
still waits for and who does it, and the features waiting on a person are one list."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import event

from app.core.security import hash_password
from app.models.architecture import (
    ADRComponentLink,
    ArchitectureComponent,
    ArchitectureDecision,
    TaskComponentLink,
)
from app.models.base import ADRStatus, Delegation, DependencyType, Reversibility
from app.models.draft import DraftPlan, DraftTask
from app.models.gate import Gate
from app.models.lifecycle import ProductFeature
from app.models.org import Pod, Team
from app.models.project import Dependency, Project, Task
from app.models.spec import Spec, SpecStory
from app.models.sprint import Sprint
from app.services import (
    draft_sync,
    gates,
    lifecycle_service,
    lifecycle_trace_service,
    traceability,
    traceability_service,
    work_brief,
    work_queue,
    work_service,
)
from app.services.flow import ColumnDef
from app.services.stage_policy import default_pipeline
from app.services.work_queue import TaskFacts
from tests.conftest import test_engine
from tests.test_lifecycle_service import _at, _feature, _gate_off, _prd_in_review, _world

API = "/api/v1"
NOW = datetime(2026, 6, 1, 9, 0)


@contextmanager
def _counting() -> Iterator[list[str]]:
    seen: list[str] = []

    def record(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", record)


async def _adr(session: Any, project: Project, feature: ProductFeature | None, number: int,
               status: ADRStatus = ADRStatus.accepted,
               reversibility: Reversibility | None = Reversibility.one_way,
               **fields: Any) -> ArchitectureDecision:
    adr = ArchitectureDecision(
        project_id=project.id or 0, number=number, title=f"Decision {number}", status=status,
        reversibility=reversibility, feature_id=feature.id if feature else None, **fields)
    session.add(adr)
    await session.flush()
    return adr


async def _stories(session: Any, project: Project, feature: ProductFeature,
                   *tasks: Task | None) -> None:
    spec = Spec(project_id=project.id or 0, title="Refunds", problem="Slow",
                feature_id=feature.id)
    session.add(spec)
    await session.flush()
    for n, task in enumerate(tasks, start=1):
        session.add(SpecStory(spec_id=spec.id or 0, ref=f"S-{n}", title=f"Story {n}",
                              sort_order=n, task_id=task.id if task else None))
    await session.flush()


async def _task(session: Any, project: Project, name: str, **fields: Any) -> Task:
    values = {"key": name, "status": "Backlog", "status_category": "todo", **fields}
    task = Task(project_id=project.id or 0, name=name, **values)
    session.add(task)
    await session.flush()
    return task


# --------------------------------------------------------------------------- #
# G-10: a feature's decisions and its stories
# --------------------------------------------------------------------------- #


async def test_a_features_decisions_reach_its_storys_brief(db_session: Any) -> None:
    w = await _world(db_session)
    project = w["project"]
    feature = await _feature(db_session, w)
    task = await _task(db_session, project, "PAY-1")
    await _stories(db_session, project, feature, task)
    old = await _adr(db_session, project, feature, 1, ADRStatus.superseded)
    new = await _adr(db_session, project, None, 2, supersedes_id=old.id)
    draft = await _adr(db_session, project, feature, 3, ADRStatus.proposed)
    await _adr(db_session, project, feature, 4, ADRStatus.rejected)
    await _adr(db_session, project, None, 5)  # another's
    brief = await work_brief.build_brief(db_session, task)
    shown = brief["decisions"]
    assert [(d["adr_id"], d["why"]) for d in shown["binding"]] == [
        (new.id, "a decision of its feature")]
    assert [(d["adr_id"], d["why"]) for d in shown["unsettled"]] == [
        (draft.id, "a decision of its feature")]
    # A closer reason wins, and no link was written.
    task.implements_adr_id = new.id
    binding, _ = await work_service.decisions_for(db_session, task, [])
    assert [(d.why, d.feature_only) for d in binding] == [("the task implements it", False)]
    # A hidden or an abandoned feature's decisions bind nothing.
    task.implements_adr_id = None
    feature.state = "abandoned"
    assert await work_service.decisions_for(db_session, task, []) == ([], [])
    feature.state = "active"
    await _gate_off(db_session)
    assert await work_service.decisions_for(db_session, task, []) == ([], [])


async def test_what_a_features_decision_asks_at_the_plan_checkpoint(db_session: Any) -> None:
    """The feature alone never asks a person again for a decision already accepted, nor holds a
    story for a reversible one still proposed; an unsettled door, or an unclassified one, does."""
    w = await _world(db_session)
    project = w["project"]
    feature = await _feature(db_session, w)
    task = await _task(db_session, project, "PAY-1", tags=["docs"])
    await _stories(db_session, project, feature, task)
    accepted = await _adr(db_session, project, feature, 1)
    proposed = await _adr(db_session, project, feature, 2, ADRStatus.proposed,
                          Reversibility.two_way)
    conditions = ["one_way_door", "unsettled_decision"]

    async def asked() -> list[str]:
        return (await gates.checkpoint_decision(
            db_session, task, conditions, pre_approved=["tag:docs"]))[0]

    assert await asked() == []
    proposed.reversibility = None
    assert ["ADR-0002" in r for r in await asked()] == [True]
    proposed.reversibility = Reversibility.one_way
    assert ["ADR-0002" in r for r in await asked()] == [True]
    # A task that touches what the decisions govern is asked as before.
    proposed.reversibility = Reversibility.two_way
    comp = ArchitectureComponent(project_id=project.id or 0, name="Refunds")
    db_session.add(comp)
    await db_session.flush()
    db_session.add_all([TaskComponentLink(task_id=task.id or 0, component_id=comp.id or 0),
                        *(ADRComponentLink(adr_id=a.id or 0, component_id=comp.id or 0)
                          for a in (accepted, proposed))])
    await db_session.flush()
    assert len(await asked()) == 2


def test_the_verdict_reads_the_features_stories() -> None:
    def verdict(*tasks: traceability.TaskFact, missing: int = 0) -> str:
        return traceability.verdict(traceability.DecisionFacts(
            1, 1, "D", "accepted", None, tasks=tasks, stories_without_task=missing))[0]

    def story(done: bool, implements: bool = False) -> traceability.TaskFact:
        return traceability.TaskFact(1, "P-1", "a", None, done, implements, False, True)

    assert verdict() == "no_linked_work"
    assert verdict(story(True), story(False)) == "in_progress"
    assert verdict(story(True), missing=1) == "in_progress"
    assert verdict(story(True)) == "honored"
    # A task linked by hand says exactly what implements it.
    assert verdict(story(True, implements=True), story(False)) == "honored"


async def test_the_trace_and_the_ledger_agree(client: Any, db_session: Any) -> None:
    w = await _world(db_session)
    project = w["project"]
    w["architect"].hashed_password = hash_password("secret123")
    feature = await _feature(db_session, w)
    done = {"status": "Done", "status_category": "done"}
    t1 = await _task(db_session, project, "PAY-1", **done)
    t2 = await _task(db_session, project, "PAY-2")
    await _stories(db_session, project, feature, t1, t2)
    adr = await _adr(db_session, project, feature, 4)
    await _adr(db_session, project, feature, 5, ADRStatus.proposed, Reversibility.two_way)
    other = await _adr(db_session, project, None, 6)
    await db_session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": "arch@example.com", "password": "secret123"})
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    async def rows() -> dict[int, tuple[Any, ...]]:
        trace = await lifecycle_trace_service.trace_for(db_session, feature, w["architect"], None)
        ledger = {r["adr_id"]: r for r in (await client.get(
            f"{API}/architecture/traceability?project_id={project.id}", headers=headers)).json()}
        one = (await client.get(f"{API}/architecture/adrs/{adr.id}/traceability",
                                headers=headers)).json()
        for row in trace["decisions"]:
            assert {k: ledger[row["adr_id"]][k] for k in ("verdict", "reason", "tasks", "done")
                    } == {k: row[k] for k in ("verdict", "reason", "tasks", "done")}
        assert one["verdict"] == ledger[adr.id]["verdict"]
        assert [t["feature"] for t in one["tasks"]] == [True, True]
        assert ledger[other.id]["verdict"] == "no_linked_work"
        return {n: (ledger[i]["verdict"], ledger[i]["tasks"]) for n, i in (("adr", adr.id),)}

    assert await rows() == {"adr": ("in_progress", 2)}
    t2.status, t2.status_category = "Done", "done"
    await db_session.commit()
    assert await rows() == {"adr": ("honored", 2)}


async def test_the_ledgers_queries_do_not_grow_with_the_features(db_session: Any) -> None:
    w = await _world(db_session)
    project = w["project"]

    async def add(n: int) -> None:
        feature = await _feature(db_session, w, title=f"F {n}")
        task = await _task(db_session, project, f"PAY-{n}")
        await _stories(db_session, project, feature, task)
        await _adr(db_session, project, feature, n)

    await add(1)
    with _counting() as one:
        await traceability_service.project_context(db_session, project.id or 0)
    for n in range(2, 8):
        await add(n)
    with _counting() as many:
        await traceability_service.project_context(db_session, project.id or 0)
    assert len(many) <= len(one)


# --------------------------------------------------------------------------- #
# G-08: what a delegated card still waits for
# --------------------------------------------------------------------------- #


PIPELINE = default_pipeline([
    ColumnDef("Backlog", "todo", 0), ColumnDef("Ready", "todo", 1),
    ColumnDef("In Progress", "in_progress", 2), ColumnDef("In Review", "in_progress", 3),
    ColumnDef("Done", "done", 4)])


def _facts(status: str, category: str = "todo", **fields: Any) -> TaskFacts:
    return TaskFacts(1, 1, status, category, False, True, None, 0, **fields)


def test_everything_a_card_waits_for_at_once() -> None:
    waits = work_queue.card_waits(
        _facts("Backlog", in_active_sprint=False, open_blockers=1), PIPELINE, intake="off",
        now=NOW, sprint="Sprint 12", depends_on=["PAY-1"])
    assert [(x.code, x.what) for x in waits] == [
        ("intake_off", "Switch the project's agent intake on"),
        ("not_in_stage", "Move it to Ready, where the implementer pulls from"),
        ("not_in_sprint", "Add it to the active sprint (Sprint 12)"),
        ("blocked", "Resolve its open blocker"),
        ("waiting_on_dependencies", "Waits for PAY-1 first")]
    assert waits[0].who == "a planner of the project" and waits[4].who is None
    # Claimable, past the last agent stage, or closed: nothing.
    for facts in (_facts("Ready"), _facts("In Review", "in_progress"), _facts("Done", "done")):
        assert work_queue.card_waits(facts, PIPELINE, intake="on", now=NOW) == []
    # A mirrored card moves in its tracker; a team between sprints starts one.
    moved, sprint = work_queue.card_waits(
        _facts("Backlog", in_active_sprint=False), PIPELINE, intake="on", now=NOW,
        tracker="jira", sprint_tracker="jira")
    assert moved.what.endswith("pulls from, in jira") and moved.who == "whoever may move it there"
    assert sprint.what == "Start a sprint with it: the team has none active, in jira"


async def test_the_finalise_and_the_feature_say_what_each_card_waits_for(
    db_session: Any,
) -> None:
    w = await _world(db_session)
    project = w["project"]
    team = Team(key="PAYT", name="Payments", delivery_method="sprint")
    db_session.add(team)
    await db_session.flush()
    pod = Pod(name="Core", team_id=team.id or 0)
    db_session.add_all([pod, Sprint(team_id=team.id or 0, name="Sprint 12", state="active")])
    await db_session.flush()
    project.pod_id = pod.id
    feature = await _feature(db_session, w)
    plan = DraftPlan(project_id=project.id or 0, title="Plan", feature_id=feature.id)
    db_session.add(plan)
    await db_session.flush()
    db_session.add_all([DraftTask(plan_id=plan.id or 0, name=n, estimate_days=1)
                        for n in ("Export", "Email")])
    await db_session.commit()
    result = await draft_sync.finalize_plan(
        db_session, plan.id or 0, connection_id=None, user_id=w["arch"].user_id, author="arch",
        person=w["arch"], delegate=True, open_intake=True)
    assert result.links is not None
    cards = result.links.waits
    assert len(cards) == 2 and cards[0].task_key == "PAY-1"
    codes = [x.code for x in cards[0].waits]
    assert "not_in_sprint" in codes and "intake_off" not in codes
    assert any("Sprint 12" in x.what and x.who for x in cards[0].waits)
    loaded = await lifecycle_service.load(db_session, feature)
    view = await lifecycle_service.cockpit(db_session, loaded, w["arch"])
    assert [[x["code"] for x in t["waits"]] for t in view["tasks"]] == [codes, codes]
    # The queue off: the answer says nothing of it.
    await _gate_off(db_session, "ai.work_queue")
    assert await work_service.card_waits(db_session, project, [t["id"] for t in view["tasks"]]
                                         ) == {}


async def test_a_dependency_holds_only_where_the_stage_blocks_on_it(db_session: Any) -> None:
    from app.services import policy_template

    w = await _world(db_session)
    project = w["project"]
    first = await _task(db_session, project, "PAY-1")
    second = await _task(db_session, project, "PAY-2", delegation=Delegation.agent.value)
    db_session.add(Dependency(predecessor_id=first.id or 0, successor_id=second.id or 0,
                              type=DependencyType.FS))
    await db_session.flush()
    ids = [second.id or 0]

    async def codes() -> list[str]:
        waits = await work_service.card_waits(db_session, project, ids)
        return [x.code for x in waits.get(ids[0], [])]

    assert "waiting_on_dependencies" not in await codes()
    await policy_template.apply_template(
        db_session, w["architect"], actor="arch", team_id=None, project_id=project.id)
    await db_session.flush()
    assert await codes() == ["intake_off", "not_in_stage", "waiting_on_dependencies"]
    first.status, first.status_category = "Done", "done"
    await db_session.flush()
    assert await codes() == ["intake_off", "not_in_stage"]


# --------------------------------------------------------------------------- #
# G-21: the features waiting for you
# --------------------------------------------------------------------------- #


async def _ready(session: Any, feature: ProductFeature) -> None:
    """Every check of idea passes."""
    feature.no_outcome = True
    await session.flush()


async def test_the_features_waiting_for_you(client: Any, db_session: Any) -> None:
    w = await _world(db_session)
    project = w["project"]
    for user in (w["architect"], w["dev_user"], w["admin"]):
        user.hashed_password = hash_password("secret123")
    ready = await _feature(db_session, w, title="Gift wrap", owner_engineer_id=w["dana"].id)
    await _ready(db_session, ready)
    prd = await _feature(db_session, w, title="Refunds")
    await _at(db_session, prd, "requirements")
    await _prd_in_review(db_session, w, prd, asked_days_ago=5)
    door = await _feature(db_session, w, title="Ledger")
    await _at(db_session, door, "design")
    await _adr(db_session, project, door, 1, ADRStatus.proposed)
    await _adr(db_session, project, door, 2, ADRStatus.proposed)  # one row per feature
    planned = await _feature(db_session, w, title="Export")
    await _at(db_session, planned, "plan")
    plan = DraftPlan(project_id=project.id or 0, title="Plan", feature_id=planned.id)
    db_session.add(plan)
    await db_session.commit()

    async def mine(email: str) -> dict[str, tuple[str, str]]:
        resp = await client.post(f"{API}/auth/login",
                                 data={"username": email, "password": "secret123"})
        rows = (await client.get(f"{API}/me/features", headers={
            "Authorization": f"Bearer {resp.json()['access_token']}"})).json()
        return {r["title"]: (r["kind"], r["action"]) for r in rows}

    expected = {"Refunds": ("approval", "Approve the requirements"),
                "Ledger": ("decision", "Settle a decision"),
                "Gift wrap": ("advance", "Ready to move to Requirements")}
    got = await mine("arch@example.com")
    assert got == expected and list(got)[-1] == "Gift wrap"  # what only a person clears first
    # An empty draft plan waits for nobody; with its tasks, for the finalise.
    db_session.add(DraftTask(plan_id=plan.id or 0, name="Export"))
    await db_session.commit()
    assert (await mine("arch@example.com"))["Export"] == ("plan", "Finalise the plan")
    # The owner moves their feature on, and decides nothing else here.
    assert await mine("dev@example.com") == {"Gift wrap": expected["Gift wrap"]}
    # A session's list is the same one.
    lines = await lifecycle_service.waiting_for(
        db_session, w["architect"], [project.id or 0], limit=20)
    assert sorted(line.split(":")[0] for line in lines) == sorted(
        f.key for f in (ready, prd, door, planned))
    assert f"{ready.key}: every check of idea passes, so it can move on to requirements in " \
        "canopy" in lines
    ready.state = "paused"
    await db_session.commit()
    assert await mine("dev@example.com") == {}
    await _gate_off(db_session)
    await db_session.commit()
    assert await mine("arch@example.com") == {}


async def test_a_sign_off_waits_for_who_may_decide_it(db_session: Any) -> None:
    w = await _world(db_session)
    project = w["project"]
    feature = await _feature(db_session, w)
    task = await _task(db_session, project, "PAY-1", status="In Progress",
                       status_category="in_progress")
    await _stories(db_session, project, feature, task)
    await _at(db_session, feature, "verify")
    gate = Gate(task_id=task.id or 0, project_id=project.id or 0, kind="signoff",
                origin="column", title="Sign off", approvers="project_planners",
                requested_by_user_id=w["architect"].id, exclude_requester=True)
    db_session.add(gate)
    await db_session.flush()
    excluded = w["architect"].id in gates.excluded_users(gate)
    steps = await lifecycle_service.steps_for(db_session, w["architect"])
    assert excluded and steps == []
    assert [s.action for _, s in await lifecycle_service.steps_for(db_session, w["admin"])] == [
        "Sign off QA"]


async def test_the_lists_queries_do_not_grow_with_the_features(db_session: Any) -> None:
    w = await _world(db_session)
    await _ready(db_session, await _feature(db_session, w, title="One"))
    with _counting() as one:
        assert len(await lifecycle_service.steps_for(db_session, w["architect"])) == 1
    for n in range(8):
        await _ready(db_session, await _feature(db_session, w, title=f"F {n}"))
    with _counting() as many:
        assert len(await lifecycle_service.steps_for(db_session, w["architect"])) == 9
    assert len(many) == len(one)

