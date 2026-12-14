"""The M4 trials' canopy findings, fixed (docs/LEARNING_SUITE.md §16.17), each test named for
its finding and built from the trials' evidence.

- **1:** a QA report's case may carry `evidence_url`: checked as the evidence route checks it
  (422 `invalid_field`, `field` `evidence_url`, before anything is saved), and the criterion
  keeps the first deciding case's link, in the report's order.
- **2:** release has a `stories_done` check (a record): each story's task done, its detail
  naming each that is not and where it is.
- **4:** an activity event takes `occurred_at`, when it happened; the `deployed` check, DORA and
  the feed read it (`activity.event_time`), refused when it is not a date and time, before
  1970 or more than 5 minutes ahead.
- **5:** the initiative digest lists the initiative's outcomes and its projects', each named
  with its scope.
- **9:** an agent token on a person's act gets 403 `human_only` with a `what_to_do`: a
  proposal's review, apply and reject say the way on; every other such route says it too.

Every test here runs on SQLite and, in CI, on PostgreSQL, MySQL and MariaDB
(`CANOPY_TEST_DATABASE_URL`, the dialect runs)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlmodel import col, select

from app.api import deps
from app.models.activity import ActivityEvent
from app.models.base import utcnow
from app.models.integration import PullRequest
from app.models.outcome import Outcome
from app.models.project import Initiative, Project
from app.models.spec import Spec, SpecCriterion
from app.services import activity, digest, lifecycle, lifecycle_service, specs, work_service
from app.services.activity import ActivityError
from app.services.lifecycle import FeatureInputs, StoryInput
from app.services.work_service import WorkError
from tests.test_lifecycle_service import _at, _feature, _native_task
from tests.test_lifecycle_service import _world as _service_world
from tests.test_work_queue_connected import (
    API,
    World,
    _artifacts,
    _claim_qa,
    _delegated,
    _fresh,
    _hand_off,
    _qa,
    _qa_columns,
    _story_with_criteria,
    _world,
)

NOW = datetime(2026, 12, 14, 10, 12, 48)

# --------------------------------------------------------------------------- #
# Finding 1: a QA case's evidence link is kept
# --------------------------------------------------------------------------- #


def test_the_first_deciding_cases_link_is_kept() -> None:
    cases: list[dict[str, Any]] = [
        {"ref": "QA-1"}, {"ref": "QA-2", "evidence_url": ""},
        {"ref": "QA-3", "evidence_url": "https://ci.example.com/run/3"},
        {"ref": "QA-4", "evidence_url": "https://ci.example.com/run/4"}]
    assert work_service.qa_evidence_url(cases) == "https://ci.example.com/run/3"
    assert work_service.qa_evidence_url([{"ref": "QA-1"}]) is None
    assert work_service.qa_evidence_url([]) is None


def test_a_cases_link_is_checked_as_the_evidence_route_checks_it() -> None:
    assert specs.check_evidence_url("  https://ci.example.com/run/1 ") == (
        "https://ci.example.com/run/1")
    assert specs.check_evidence_url("   ") is None
    for bad in ("ftp://ci.example.com/run/1", "ci.example.com/run/1",
                "https://ci.example.com/" + "x" * specs.EVIDENCE_URL_LIMIT):
        with pytest.raises(specs.SpecError) as refused:
            specs.check_evidence_url(bad)
        assert refused.value.detail() == {
            "code": "invalid_field", "field": "evidence_url",
            "message": "evidence_url must be an http(s) link of up to 2048 characters"}


@pytest.mark.asyncio
async def test_finding_1_a_qa_cases_link_reaches_its_criterion(
    client: Any, db_session: Any
) -> None:
    """The trials: AC-1.1, 1.2 and 1.3 were met by a QA report's cases, each with its link, and
    every criterion kept `evidence_url` null."""
    w = await _world(client, db_session)
    await _qa_columns(client, w)
    tid = await _delegated(client, w)
    ids = await _story_with_criteria(client, w, tid)
    await _hand_off(client, w, tid, {"summary": "Built the export"})
    qid = await _claim_qa(client, w, tid)

    # A link that is not an http(s) one is refused as the evidence route refuses it, before
    # anything is saved: no report, no verdict.
    refused = await _qa(client, w, qid, "pass", [
        {"criterion_ref": "AC-1.1", "result": "pass", "ref": "QA-1",
         "evidence_url": "ftp://ci.example.com/run/1"}])
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == {
        "code": "invalid_field", "field": "evidence_url",
        "message": "evidence_url must be an http(s) link of up to 2048 characters"}
    assert "qa_report" not in await _artifacts(client, w, tid)
    db = await _fresh(db_session)
    assert {c.ref: c.status for c in (await db.execute(
        select(SpecCriterion).where(col(SpecCriterion.id).in_(list(ids.values())))
    )).scalars()}["AC-1.1"] == "open"

    # Two passing cases for AC-1.1: the first one's link is kept (stripped); AC-1.2's empty
    # link is dropped, so it keeps none.
    passed = await _qa(client, w, qid, "pass", [
        {"criterion_ref": "AC-1.1", "result": "pass", "ref": "QA-1",
         "evidence_url": "  https://ci.example.com/run/1  "},
        {"criterion_ref": "AC-1.1", "result": "pass", "ref": "QA-2",
         "evidence_url": "https://ci.example.com/run/2"},
        {"criterion_ref": "AC-1.2", "result": "pass", "ref": "QA-3", "evidence_url": ""}])
    assert passed.status_code == 200, passed.text
    db = await _fresh(db_session)
    kept = {c.ref: (c.status, c.evidence_url) for c in (await db.execute(
        select(SpecCriterion).where(col(SpecCriterion.id).in_(list(ids.values())))
    )).scalars()}
    assert kept["AC-1.1"] == ("met", "https://ci.example.com/run/1")
    assert kept["AC-1.2"] == ("met", None)
    history = (await client.get(f"{API}/criteria/{ids['AC-1.1']}/history",
                                headers=w.arch)).json()
    [event] = history["events"]
    assert (event["source"], event["evidence_url"]) == (
        "qa_report", "https://ci.example.com/run/1")
    # The report keeps each case's link as checked: stripped, an empty one dropped.
    cases = (await _artifacts(client, w, tid))["qa_report"]["data"]["cases"]
    assert [c.get("evidence_url") for c in cases] == [
        "https://ci.example.com/run/1", "https://ci.example.com/run/2", None]


@pytest.mark.asyncio
async def test_finding_1_a_bad_link_is_refused_by_the_check_itself(db_session: Any) -> None:
    """`check_qa_cases` checks the link before it reads a criterion: a report with no
    criterion named is refused too."""
    w = await _service_world(db_session)
    task = await _native_task(db_session, w["project"], "Export")
    with pytest.raises(WorkError) as refused:
        await work_service.check_qa_cases(db_session, task, {"cases": [
            {"result": "pass", "evidence_url": "javascript:alert(1)"}]})
    assert (refused.value.code, refused.value.status_code, refused.value.extra) == (
        "invalid_field", 422, {"field": "evidence_url"})
    data: dict[str, Any] = {"cases": [{"result": "pass", "evidence_url": None}]}
    await work_service.check_qa_cases(db_session, task, data)
    assert data["cases"] == [{"result": "pass"}]


# --------------------------------------------------------------------------- #
# Finding 2: release asks that every story's task is done
# --------------------------------------------------------------------------- #


def _release(**fields: Any) -> FeatureInputs:
    values: dict[str, Any] = {"key": "CAN-F1", "title": "Refund export", "stage": "release",
                              "state": "active", "stage_entered_at": NOW - timedelta(days=1)}
    values.update(fields)
    return FeatureInputs(**values)


def _stories_done(inputs: FeatureInputs) -> lifecycle.CheckResult:
    return next(r for r in lifecycle.evaluate(inputs) if r.key == "stories_done")


def test_stories_done_is_a_release_record_before_deployed() -> None:
    release = [c.key for c in lifecycle.CHECKS if c.stage == "release"]
    assert release == ["stories_done", "deployed", "release_notes", "rollback_written"]
    check = next(c for c in lifecycle.CHECKS if c.key == "stories_done")
    assert (check.cls, check.label) == (lifecycle.CheckClass.record,
                                        "Every story's task is done")


def test_finding_2_a_story_waiting_in_sign_off_fails_the_check() -> None:
    """The trials: CAN-2 stayed in Sign-off, its pull request `unknown`, and release passed."""
    inputs = _release(stories=[
        StoryInput(2, "CAN-2", "Refund export", "in_progress", status="Sign-off"),
        StoryInput(3, "CAN-3", "Email it", "done", status="Done")])
    result = _stories_done(inputs)
    assert result.status == "fail"
    assert result.detail == "1 of 2 done; not done: CAN-2 in Sign-off."
    assert [e.label for e in result.evidence] == ["CAN-2"]


@pytest.mark.parametrize(("effort", "blocks", "people_only"), [
    ("light", False, False), ("medium", False, False), ("heavy", True, True)])
def test_stories_done_acts_by_effort(effort: str, blocks: bool, people_only: bool) -> None:
    inputs = _release(efforts={"release": effort},
                      stories=[StoryInput(2, "CAN-2", "Refund export", "in_progress",
                                          status="Sign-off")])
    result = _stories_done(inputs)
    assert result.status == "fail"
    assert (result.blocks, result.people_only, result.waivable) == (blocks, people_only, True)


def test_stories_done_passes_and_says_none_yet() -> None:
    done = _release(stories=[StoryInput(2, "CAN-2", "Refund export", "done", status="Done")])
    assert (_stories_done(done).status, _stories_done(done).detail) == ("pass", "All 1 done.")
    none = _release()
    assert (_stories_done(none).status, _stories_done(none).detail) == ("fail", "No tasks yet.")
    # A cancelled task drops out, as it does from every story check.
    cancelled = _release(stories=[
        StoryInput(2, "CAN-2", "Refund export", "done", status="Done"),
        StoryInput(4, "CAN-4", "Dropped", "cancelled", status="Cancelled")])
    assert _stories_done(cancelled).detail == "All 1 done."


def test_stories_done_names_at_most_five() -> None:
    stories = [StoryInput(n, f"CAN-{n}", f"Story {n}", "todo", status="To Do")
               for n in range(1, 8)]
    detail = _stories_done(_release(stories=stories)).detail
    assert detail == ("0 of 7 done; not done: CAN-1 in To Do, CAN-2 in To Do, CAN-3 in To Do, "
                      "CAN-4 in To Do, CAN-5 in To Do and 2 more.")


@pytest.mark.asyncio
async def test_finding_2_the_check_reads_each_storys_column(db_session: Any) -> None:
    """Stored: a spec's story whose task waits in its column, and a story with no task yet."""
    w = await _service_world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    spec = Spec(project_id=w["project"].id or 0, title="Refunds", problem="Slow",
                feature_id=feature.id)
    db_session.add(spec)
    await db_session.flush()
    task = await _native_task(db_session, w["project"], "Refund export")
    await specs.add_story(db_session, spec, title="Export refunds", task_id=task.id)
    await specs.add_story(db_session, spec, title="Email the export")
    await _at(db_session, feature, "release")
    loaded = await lifecycle_service.load(db_session, feature)
    result = next(r for r in lifecycle.evaluate(loaded.inputs) if r.key == "stories_done")
    assert result.status == "fail"
    assert result.detail == (
        f"0 of 2 done; not done: S-1 ({task.key}) in {task.status}, S-2 with no task yet.")
    assert [(e.kind, e.label) for e in result.evidence] == [
        ("task", f"S-1 ({task.key})"), ("story", "S-2")]


# --------------------------------------------------------------------------- #
# Finding 4: a deploy's own time
# --------------------------------------------------------------------------- #


def test_occurred_at_is_parsed_to_naive_utc() -> None:
    parse = activity.parse_occurred_at
    assert parse(None, NOW) is None
    assert parse("  ", NOW) is None
    assert parse("2026-12-14T10:08:00Z", NOW) == datetime(2026, 12, 14, 10, 8)
    assert parse("2026-12-14T10:08:00", NOW) == datetime(2026, 12, 14, 10, 8)  # read as UTC
    assert parse("2026-12-14T12:08:00+02:00", NOW) == datetime(2026, 12, 14, 10, 8)
    assert parse("2026-12-14 02:08:00.250-08:00", NOW) == datetime(2026, 12, 14, 10, 8, 0,
                                                                   250000)
    # Up to 5 minutes ahead is a clock's skew, not a time to come.
    assert parse("2026-12-14T10:17:48Z", NOW) == NOW + timedelta(minutes=5)


@pytest.mark.parametrize(("value", "message"), [
    ("yesterday", activity.OCCURRED_AT_UNPARSABLE),
    ("2026-12-14", activity.OCCURRED_AT_UNPARSABLE),  # a date alone: a deploy has a time
    ("2026-13-14T10:08:00Z", activity.OCCURRED_AT_UNPARSABLE),
    ("2026-12-14T10:17:49Z", activity.OCCURRED_AT_FUTURE),
    ("1969-12-31T23:59:59Z", activity.OCCURRED_AT_TOO_EARLY),
    ("0001-01-01T00:00:00+01:00", activity.OCCURRED_AT_UNPARSABLE),
])
def test_occurred_at_is_refused(value: str, message: str) -> None:
    with pytest.raises(ActivityError) as refused:
        activity.parse_occurred_at(value, NOW)
    assert refused.value.detail() == {"code": "invalid_occurred_at", "message": message,
                                      "field": "occurred_at"}


def test_an_events_time_is_when_it_happened() -> None:
    recorded = ActivityEvent(project_id=1, kind="deploy", summary="v2", created_at=NOW)
    assert activity.event_time(recorded) == NOW
    recorded.occurred_at = datetime(2026, 12, 14, 10, 8)
    assert activity.event_time(recorded) == datetime(2026, 12, 14, 10, 8)


async def _planner(client: Any, db: Any) -> tuple[World, int]:
    w = await _world(client, db)
    return w, w.project_id


@pytest.mark.asyncio
async def test_finding_4_the_api_keeps_the_stated_time(client: Any, db_session: Any) -> None:
    """The trials: the user said the deploy went out at 10:08 UTC; canopy kept the call's
    10:12:48 and `deployed` compared that."""
    w, pid = await _planner(client, db_session)
    stated = (utcnow() - timedelta(minutes=5)).replace(microsecond=0)
    made = await client.post(f"{API}/projects/{pid}/activity", headers=w.agent, json={
        "kind": "deploy", "summary": "v2 to production", "source": "agent",
        "occurred_at": stated.isoformat() + "+00:00"})
    assert made.status_code == 201, made.text
    body = made.json()
    assert datetime.fromisoformat(body["occurred_at"]) == stated
    assert datetime.fromisoformat(body["created_at"]) > stated

    # An offset is converted to UTC.
    shifted = await client.post(f"{API}/projects/{pid}/activity", headers=w.agent, json={
        "kind": "deploy", "summary": "v1", "occurred_at": "2026-11-02T12:00:00+02:00"})
    assert shifted.status_code == 201, shifted.text
    assert datetime.fromisoformat(shifted.json()["occurred_at"]) == datetime(2026, 11, 2, 10)

    # Absent: the event happened at the call.
    plain = await client.post(f"{API}/projects/{pid}/activity", headers=w.agent,
                              json={"kind": "build_failure", "summary": "red"})
    assert plain.status_code == 201 and plain.json()["occurred_at"] is None

    # Refused before anything is saved: unparsable, ahead, a date alone.
    before = len((await client.get(f"{API}/projects/{pid}/activity", headers=w.arch)).json())
    for value, message in (
        ("10:08 this morning", activity.OCCURRED_AT_UNPARSABLE),
        ((utcnow() + timedelta(minutes=10)).isoformat(), activity.OCCURRED_AT_FUTURE),
        ("2026-12-14", activity.OCCURRED_AT_UNPARSABLE),
    ):
        refused = await client.post(f"{API}/projects/{pid}/activity", headers=w.agent, json={
            "kind": "deploy", "summary": "v3", "occurred_at": value})
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"] == {"code": "invalid_occurred_at", "message": message,
                                            "field": "occurred_at"}
    after = (await client.get(f"{API}/projects/{pid}/activity", headers=w.arch)).json()
    assert len(after) == before


@pytest.mark.asyncio
async def test_finding_4_the_feed_orders_by_when_it_happened(
    client: Any, db_session: Any
) -> None:
    w, pid = await _planner(client, db_session)
    now = await client.post(f"{API}/projects/{pid}/activity", headers=w.arch,
                            json={"kind": "deploy", "summary": "today"})
    late = await client.post(f"{API}/projects/{pid}/activity", headers=w.arch, json={
        "kind": "deploy", "summary": "last week, recorded now",
        "occurred_at": (utcnow() - timedelta(days=7)).isoformat()})
    assert now.status_code == late.status_code == 201
    feed = (await client.get(f"{API}/projects/{pid}/activity", headers=w.arch)).json()
    assert [e["summary"] for e in feed] == ["today", "last week, recorded now"]


@pytest.mark.asyncio
async def test_finding_4_dora_reads_when_it_happened(client: Any, db_session: Any) -> None:
    """A deploy recorded today that went out 20 weeks ago is outside a 12-week window, and
    recovery runs from the incident's opening to its close as they happened."""
    w, pid = await _planner(client, db_session)
    base = (utcnow() - timedelta(days=2)).replace(microsecond=0)
    for kind, summary, at in (
        ("deploy", "old", utcnow() - timedelta(weeks=20)),
        ("deploy", "recent", base),
        ("incident_open", "down", base + timedelta(hours=1)),
        ("incident_close", "up", base + timedelta(hours=4)),
    ):
        made = await client.post(f"{API}/projects/{pid}/activity", headers=w.arch, json={
            "kind": kind, "summary": summary, "occurred_at": at.isoformat()})
        assert made.status_code == 201, made.text
    dora = (await client.get(f"{API}/projects/{pid}/delivery?weeks=12",
                             headers=w.arch)).json()["dora"]
    assert dora["deploys"] == 1
    assert dora["recovered_incidents"] == 1
    assert dora["mean_recovery_hours"] == 3.0


@pytest.mark.asyncio
async def test_finding_4_deployed_reads_when_it_happened(db_session: Any) -> None:
    """A deploy that went out before the story's merge, recorded after it, is not a deploy of
    the story; one that went out after it is."""
    w = await _service_world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    feature.created_at = utcnow() - timedelta(days=10)
    spec = Spec(project_id=w["project"].id or 0, title="Refunds", problem="Slow",
                feature_id=feature.id)
    db_session.add(spec)
    await db_session.flush()
    task = await _native_task(db_session, w["project"], "Refund export")
    await specs.add_story(db_session, spec, title="Export refunds", task_id=task.id)
    merged = (utcnow() - timedelta(days=2)).replace(microsecond=0)
    db_session.add(PullRequest(repo="shop/payments", number=7, title="Export", state="merged",
                               task_id=task.id, merged_at=merged))
    await _at(db_session, feature, "release")
    pid = w["project"].id or 0
    db_session.add(ActivityEvent(project_id=pid, kind="deploy", summary="before the merge",
                                 occurred_at=merged - timedelta(days=1)))
    await db_session.commit()

    def deployed(loaded: lifecycle_service.Loaded) -> lifecycle.CheckResult:
        return next(r for r in lifecycle.evaluate(loaded.inputs) if r.key == "deployed")

    db = await _fresh(db_session)
    await db.refresh(feature)
    first = deployed(await lifecycle_service.load(db, feature))
    assert (first.status, first.detail) == ("fail", "No deploy since the stories' merges.")

    went_out = merged + timedelta(hours=6)
    db.add(ActivityEvent(project_id=pid, kind="deploy", summary="after the merge",
                         occurred_at=went_out))
    await db.commit()
    db = await _fresh(db)
    await db.refresh(feature)
    second = deployed(await lifecycle_service.load(db, feature))
    assert (second.status, second.detail) == (
        "pass", f"Deployed on {went_out.date().isoformat()}.")


@pytest.mark.asyncio
async def test_finding_4_occurred_at_round_trips_on_every_dialect(db_session: Any) -> None:
    """The column keeps a naive UTC time to the microsecond, and the query helper orders by it
    with `created_at` standing in where it is null."""
    w = await _service_world(db_session)
    pid = w["project"].id or 0
    stated = datetime(2026, 12, 14, 10, 8, 0, 123456)
    db_session.add_all([
        ActivityEvent(project_id=pid, kind="deploy", summary="stated", occurred_at=stated),
        ActivityEvent(project_id=pid, kind="deploy", summary="at the call",
                      created_at=datetime(2026, 12, 14, 9, 0)),
        ActivityEvent(project_id=pid, kind="deploy", summary="latest",
                      created_at=datetime(2026, 12, 14, 9, 30),
                      occurred_at=datetime(2026, 12, 14, 11, 0)),
    ])
    await db_session.commit()
    db = await _fresh(db_session)
    rows = (await db.execute(
        select(ActivityEvent).where(ActivityEvent.project_id == pid)
        .where(activity.event_time_column() >= datetime(2026, 12, 14, 9, 0))
        .order_by(activity.event_time_column().desc())
    )).scalars().all()
    assert [r.summary for r in rows] == ["latest", "stated", "at the call"]
    stored = next(r for r in rows if r.summary == "stated")
    assert stored.occurred_at == stated and stored.occurred_at.tzinfo is None


# --------------------------------------------------------------------------- #
# Finding 5: the digest's outcomes, the initiative's and its projects'
# --------------------------------------------------------------------------- #


def test_an_outcome_line_names_its_scope() -> None:
    assert digest.outcome_scope("initiative") == "the initiative"
    assert digest.outcome_scope("project", "CAN") == "project CAN"
    assert digest.outcome_line("Refunds in a day", "pending", "project CAN") == (
        "Refunds in a day (pending) — project CAN")


@pytest.mark.asyncio
async def test_finding_5_the_digest_lists_the_projects_outcomes(
    client: Any, db_session: Any
) -> None:
    """The trials: the digest read only the initiative's outcomes and said "No outcomes
    defined" while the project's outcome (33 of 80, check 2027-01-15) stood."""
    w = await _world(client, db_session)
    initiative = Initiative(key="REF", name="Refunds")
    db_session.add(initiative)
    await db_session.flush()
    project = await db_session.get(Project, w.project_id)
    project.initiative_id = initiative.id
    other = Project(key="OPS", name="Operations", initiative_id=initiative.id)
    db_session.add(other)
    await db_session.commit()
    iid = int(initiative.id or 0)

    empty = (await client.get(f"{API}/initiatives/{iid}/digest", headers=w.arch)).json()
    assert empty["outcomes"] == []
    assert "_No outcomes defined._" in empty["markdown"]

    db_session.add(Outcome(scope_level="project", scope_id=w.project_id,
                           statement="Refunds in a day", current_value=33, target_value=80))
    await db_session.commit()
    project_only = (await client.get(f"{API}/initiatives/{iid}/digest", headers=w.arch)).json()
    assert project_only["outcomes"] == ["Refunds in a day (pending) — project PAY"]
    assert "No outcomes defined" not in project_only["markdown"]
    assert "- Refunds in a day (pending) — project PAY" in project_only["markdown"]

    db_session.add_all([
        Outcome(scope_level="project", scope_id=other.id or 0, statement="Fewer tickets"),
        Outcome(scope_level="initiative", scope_id=iid, statement="Refund NPS up"),
        Outcome(scope_level="project", scope_id=999, statement="Another initiative's"),
    ])
    await db_session.commit()
    both = (await client.get(f"{API}/initiatives/{iid}/digest", headers=w.arch)).json()
    order = [p["key"] for p in (await client.get(f"{API}/initiatives/{iid}/rollup",
                                                 headers=w.arch)).json()["projects"]]
    by_project = {"PAY": "Refunds in a day (pending) — project PAY",
                  "OPS": "Fewer tickets (pending) — project OPS"}
    assert both["outcomes"] == ["Refund NPS up (pending) — the initiative",
                                *[by_project[k] for k in order]]


# --------------------------------------------------------------------------- #
# Finding 9: a person's act says what to do
# --------------------------------------------------------------------------- #


async def _proposal(client: Any, w: World) -> int:
    staged = await client.post(f"{API}/proposals", headers=w.agent, json={
        "scope_level": "project", "scope_id": w.project_id, "title": "From the stand-up",
        "items": [{"entity_type": "task", "action": "create",
                   "payload": {"name": "Refund email", "duration": 2}}]})
    assert staged.status_code == 201, staged.text
    return int(staged.json()["id"])


@pytest.mark.asyncio
async def test_finding_9_a_proposals_review_apply_and_reject_say_the_way_on(
    client: Any, db_session: Any
) -> None:
    """The trials: `POST /proposals/1/apply` and `/reject` answered an agent token with the
    generic one-way-door sentence, which named no way on."""
    w = await _world(client, db_session)
    pid = await _proposal(client, w)
    item = (await client.get(f"{API}/proposals/{pid}", headers=w.arch)).json()["items"][0]["id"]
    expected = {"code": "human_only",
                "message": "A proposal's review, apply and reject are a person's, in canopy's "
                           "Reviews queue.",
                "what_to_do": deps.PROPOSAL_REVIEW_WHAT_TO_DO}
    for method, path, body in (
        ("POST", f"/proposals/{pid}/apply", None),
        ("POST", f"/proposals/{pid}/reject", {"note": "Not now"}),
        ("PATCH", f"/proposals/{pid}/items", {"items": [{"id": item, "included": False}]}),
        ("PATCH", f"/proposals/{pid}/items/{item}", {"included": False}),
    ):
        refused = await client.request(method, f"{API}{path}", headers=w.agent, json=body)
        assert refused.status_code == 403, (path, refused.text)
        assert refused.json()["detail"] == expected, path
    assert "revise_proposal" in expected["what_to_do"]
    assert "withdraw_proposal" in expected["what_to_do"]
    # Nothing was decided: the proposal is still open, and a person applies it.
    assert (await client.get(f"{API}/proposals/{pid}", headers=w.arch)).json()["status"] == "open"
    applied = await client.post(f"{API}/proposals/{pid}/apply", headers=w.arch)
    assert applied.status_code == 200, applied.text


@pytest.mark.asyncio
async def test_finding_9_every_persons_act_says_what_to_do(
    client: Any, db_session: Any
) -> None:
    """Every route an agent token may not take answers 403 `human_only` with a `what_to_do`:
    the ones with a way of their own say it, the rest the general one."""
    w = await _world(client, db_session)
    routes: list[tuple[str, str, dict[str, Any] | None, str]] = [
        ("POST", "/gates/999/decide", {"decision": "approve"}, deps.GATE_WHAT_TO_DO),
        ("POST", "/gates/999/reassign", {"to_user_id": 1}, deps.GATE_WHAT_TO_DO),
        ("POST", "/rules", {"scope_level": "project", "scope_id": w.project_id,
                            "kind": "guidance", "title": "x", "body": "y"},
         deps.RULE_WHAT_TO_DO),
        ("PATCH", "/rules/999", {"title": "x"}, deps.RULE_WHAT_TO_DO),
        ("DELETE", "/rules/999", None, deps.RULE_WHAT_TO_DO),
        ("POST", "/draft-plans/999/finalize", {}, deps.DRAFT_FINALISE_WHAT_TO_DO),
        ("POST", "/docs/999/approve", {}, deps.DOC_APPROVAL_WHAT_TO_DO),
        # The general answer: an agent token minting another.
        ("POST", "/auth/agent-token", {"label": "again"}, deps.HUMAN_ONLY_WHAT_TO_DO),
        ("POST", f"/projects/{w.project_id}/agent-intake", {"state": "on"},
         deps.HUMAN_ONLY_WHAT_TO_DO),
    ]
    for method, path, body, what_to_do in routes:
        refused = await client.request(method, f"{API}{path}", headers=w.agent, json=body)
        assert refused.status_code == 403, (path, refused.text)
        detail = refused.json()["detail"]
        assert detail["code"] == "human_only", path
        assert detail["what_to_do"] == what_to_do, path
        assert detail["message"], path


def test_the_general_refusal_keeps_its_sentence() -> None:
    """A client that read the old sentence still finds it, now in `message`."""
    refusal = deps.human_only_refusal()
    assert refusal.status_code == 403
    assert refusal.detail == {"code": "human_only", "message": deps.HUMAN_ONLY_MESSAGE,
                              "what_to_do": deps.HUMAN_ONLY_WHAT_TO_DO}
    assert deps.HUMAN_ONLY_MESSAGE.startswith(
        "This is a one-way-door or external-write action reserved for a human")

