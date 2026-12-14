"""The M3 trials' canopy findings, fixed with contract 2.3 (docs/LEARNING_SUITE.md §16.17).

- **2:** a hand-off that leaves a must criterion open, in canopy's own records, moves on with a
  warning in its evaluation, and the brief after the build shows it. It never blocks; a policy
  that checks `criteria_met` on the next column already says it, so nothing is added then.
- **17:** a claim says which attempt it is at its column (`stage_attempt`) beside the task's
  nth claim (`attempt`, which keeps its meaning).
- **18:** the refusal of an address that is not a pull request's names the shapes canopy
  takes."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.models.work import WorkClaim, WorkEvent
from app.services import ingest, stage_policy, work_queue
from app.services.stage_policy import CheckResult, CriterionFact, Evaluation
from tests.test_work_queue_connected import API, World, _fresh, _review_by, _world

# --------------------------------------------------------------------------- #
# Finding 2: must criteria still open, warned of
# --------------------------------------------------------------------------- #


def test_must_criteria_open_reads_status_and_priority() -> None:
    facts = [
        CriterionFact("AC-1.1", "met", "must"),
        CriterionFact("AC-1.2", "open", "must"),
        CriterionFact("AC-1.3", "unmet", "should"),
        CriterionFact("AC-1.4", "waived", "must"),
        CriterionFact("AC-1.5", "unmet", None),  # no priority anywhere: canopy's default, must
        CriterionFact("AC-1.6", "unmet", "could"),
    ]
    assert stage_policy.must_criteria_open(facts) == ["AC-1.2", "AC-1.5"]
    assert stage_policy.must_criteria_open([]) == []


def test_the_message_names_at_most_ten() -> None:
    refs = [f"AC-1.{n}" for n in range(1, 13)]
    message = stage_policy.must_criteria_message(refs)
    assert message.startswith("Must criteria not met in canopy's records: AC-1.1, AC-1.2")
    assert "AC-1.10" in message and "AC-1.11" not in message
    assert message.endswith("and 2 more")
    assert stage_policy.must_criteria_message(["AC-2.1"]) == (
        "Must criteria not met in canopy's records: AC-2.1")


def _passed(check: str) -> CheckResult:
    return CheckResult(check=check, label=check, enforcement="block", fact="observed",
                       passed=True, message="ok")


def test_the_warning_never_blocks_and_never_doubles_a_policys_check() -> None:
    plain = Evaluation(target="In Review", allowed=True, failures=[], warnings=[],
                       results=[_passed("artifact")])
    warned = stage_policy.with_must_criteria_warning(plain, ["AC-1.2"])
    assert warned.allowed and warned.failures == []
    [warning] = warned.warnings
    assert (warning.check, warning.enforcement, warning.passed) == (
        "must_criteria_unmet", "warn", False)
    assert warning.fact == "attested"  # a criterion's verdict is a session's or QA's word
    assert "AC-1.2" in warning.message and "canopy's records" in warning.label
    assert warning in warned.results
    # Nothing open: nothing added.
    assert stage_policy.with_must_criteria_warning(plain, []) is plain
    # The policy checks criteria_met on the column itself: its own result says it.
    checked = Evaluation(target="In Review", allowed=True, failures=[], warnings=[],
                         results=[_passed("criteria_met")])
    assert stage_policy.with_must_criteria_warning(checked, ["AC-1.2"]) is checked
    # The vocabulary the suite mirrors is unchanged: the warning is no check a policy names.
    assert stage_policy.MUST_CRITERIA_UNMET not in stage_policy.CHECKS


async def _task_with_criteria(
    client: Any, w: World, statuses: dict[str, tuple[str, str | None]]
) -> int:
    """A delegated task delivering story S-1, whose criteria have the given status and
    priority (None: the story's, must)."""
    task = (await client.post(f"{API}/tasks", json={
        "project_id": w.project_id, "name": "Refund export", "status": "To Do"},
        headers=w.arch)).json()
    tid = int(task["id"])
    spec = await client.post(f"{API}/specs", json={
        "project_id": w.project_id, "title": "Refunds", "problem": "Refunds by card"},
        headers=w.arch)
    assert spec.status_code == 201, spec.text
    sid = spec.json()["id"]
    story = await client.post(f"{API}/specs/{sid}/stories", json={
        "title": "Refund by card", "ref": "S-1", "task_id": tid}, headers=w.arch)
    assert story.status_code == 201, story.text
    for ref, (status, priority) in statuses.items():
        made = await client.post(f"{API}/specs/{sid}/criteria", json={
            "text": f"Criterion {ref}", "ref": ref, "story_id": story.json()["id"],
            **({"priority": priority} if priority else {})}, headers=w.arch)
        assert made.status_code == 201, made.text
        if status != "open":
            set_ = await client.patch(f"{API}/criteria/{made.json()['id']}",
                                      json={"status": status}, headers=w.arch)
            assert set_.status_code == 200, set_.text
    assert (await client.post(f"{API}/tasks/{tid}/delegation", json={"delegation": "agent"},
                              headers=w.arch)).status_code == 200
    await client.post(f"{API}/projects/{w.project_id}/agent-intake", json={"state": "on"},
                      headers=w.arch)
    return tid


async def _hand_off(client: Any, w: World, tid: int, handoff: dict[str, Any]) -> Any:
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}})
    assert claim.status_code == 200, claim.text
    return await client.post(f"{API}/work/claims/{claim.json()['claim']['id']}/submit",
                             headers=w.agent, json={"handoff": handoff})


@pytest.mark.asyncio
async def test_a_handoff_with_a_must_criterion_open_moves_on_with_a_warning(
    client: Any, db_session: Any
) -> None:
    """The trials' finding 2: AC-1.2, a must, open in canopy's records, went to Review with
    `warnings` empty. Now it goes with a warning naming it, and the review's brief says it."""
    w = await _world(client, db_session)
    tid = await _task_with_criteria(client, w, {
        "AC-1.1": ("met", None), "AC-1.2": ("open", None), "AC-1.3": ("unmet", "should"),
        "AC-1.4": ("waived", None)})
    # The dry run of a hand-off says what the hand-off will (the same evaluation); without
    # a hand-off counted, it is the column's checks alone.
    dry = (await client.get(f"{API}/tasks/{tid}/advance-check",
                            params={"with_handoff": "true"}, headers=w.agent)).json()
    assert [r["message"] for r in dry["warnings"] if r["check"] == "must_criteria_unmet"] == [
        "Must criteria not met in canopy's records: AC-1.2"]
    bare = (await client.get(f"{API}/tasks/{tid}/advance-check", headers=w.agent)).json()
    assert [r for r in bare["results"] if r["check"] == "must_criteria_unmet"] == []
    # The hand-off says every criterion is met; canopy reads its own records, not the claim.
    done = await _hand_off(client, w, tid, {"summary": "Built the export",
                                            "criteria": {"AC-1.2": "met"}})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["moved_to"] == "In Review"
    assert "must_criteria_unmet" in body["warnings"]
    [warning] = [r for r in body["evaluation"]["warnings"]
                 if r["check"] == "must_criteria_unmet"]
    assert warning["enforcement"] == "warn" and warning["passed"] is False
    assert warning["message"] == "Must criteria not met in canopy's records: AC-1.2"

    review = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": "reviewer"},
                               headers=w.agent)).json()
    assert review["intent"]["warnings"] == [{
        "code": "must_criteria_unmet", "criteria": ["AC-1.2"], "omitted": 0,
        "message": "Must criteria not met in canopy's records: AC-1.2"}]
    build = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": "implementer"},
                              headers=w.agent)).json()
    assert "warnings" not in build["intent"]


@pytest.mark.asyncio
async def test_every_must_criterion_settled_warns_of_nothing(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tid = await _task_with_criteria(client, w, {
        "AC-1.1": ("met", None), "AC-1.2": ("waived", None), "AC-1.3": ("open", "could")})
    done = await _hand_off(client, w, tid, {"summary": "Built the export"})
    assert done.status_code == 200, done.text
    assert "must_criteria_unmet" not in done.json()["warnings"]  # the column warns of pr_linked
    assert [r for r in done.json()["evaluation"]["results"]
            if r["check"] == "must_criteria_unmet"] == []
    review = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": "reviewer"},
                               headers=w.agent)).json()
    assert "warnings" not in review["intent"]


# --------------------------------------------------------------------------- #
# Finding 17: the attempt at the column
# --------------------------------------------------------------------------- #


def test_next_stage_attempt_counts_the_column_case_folded() -> None:
    assert work_queue.next_stage_attempt([], "Verify") == 1
    assert work_queue.next_stage_attempt(["In Progress", "In Review", "in review"],
                                         "In Review") == 3
    assert work_queue.next_stage_attempt(["In Progress", "In Review"], "Verify") == 1


@pytest.mark.asyncio
async def test_a_claim_counts_its_attempt_at_its_column(client: Any, db_session: Any) -> None:
    """The trials' finding 17: a first review claim read "attempt 2" — the task's second claim.
    `attempt` keeps that meaning; `stage_attempt` says it is the first at In Review."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _task_with_criteria(client, w, {"AC-1.1": ("met", None)})
    build = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}})
    assert build.status_code == 200, build.text
    claim = build.json()["claim"]
    assert (claim["attempt"], claim["stage_attempt"], claim["stage"]) == (1, 1, "In Progress")
    assert build.json()["brief"]["claim"]["stage_attempt"] == 1
    done = await client.post(f"{API}/work/claims/{claim['id']}/submit", headers=w.agent,
                             json={"handoff": {"summary": "Built the export"}})
    assert done.status_code == 200, done.text

    async def review() -> dict[str, Any]:
        made = await client.post(f"{API}/work/claims", headers=w.agent, json={
            "role": "reviewer", "task_id": tid, "agent": {"session_ref": "sess-review"}})
        assert made.status_code == 200, made.text
        return dict(made.json()["claim"])

    first = await review()
    assert (first["attempt"], first["stage_attempt"], first["stage"]) == (2, 1, "In Review")
    released = await client.post(f"{API}/work/claims/{first['id']}/release", headers=w.agent,
                                 json={"reason": "out of time"})
    assert released.status_code == 200, released.text
    assert released.json()["stage_attempt"] == 1
    second = await review()
    assert (second["attempt"], second["stage_attempt"]) == (3, 2)
    read = await client.get(f"{API}/work/claims/{second['id']}", headers=w.agent)
    assert read.json()["stage_attempt"] == 2

    db = await _fresh(db_session)
    events = (await db.execute(select(WorkEvent).where(
        col(WorkEvent.task_id) == tid, col(WorkEvent.kind) == "claimed")
        .order_by(col(WorkEvent.id)))).scalars().all()
    assert [(e.data["attempt"], e.data["stage_attempt"]) for e in events] == [
        (1, 1), (2, 1), (3, 2)]
    rows = (await db.execute(select(WorkClaim).where(col(WorkClaim.task_id) == tid)
                             .order_by(col(WorkClaim.id)))).scalars().all()
    assert [c.stage_attempt for c in rows] == [1, 1, 2]


# --------------------------------------------------------------------------- #
# Finding 18: the refusal names what canopy takes
# --------------------------------------------------------------------------- #


def test_the_message_names_the_shape_the_matcher_takes() -> None:
    message = ingest.NOT_A_PULL_REQUEST
    assert "https://<host>/<owner>/<repo>/pull/<number>" in message
    # The message's example is an address the matcher takes; the trials' was not.
    example = message.rsplit("For example ", 1)[1].rstrip(".")
    assert ingest.parse_pull_request_url(example) is not None
    assert ingest.parse_pull_request_url("https://example.com/trial-pr/7") is None
    for taken in ("http://ghe.example.com:8443/acme/pay/pull/7",
                  "https://github.com/acme/pay.app/pull/7/files?diff=split#top"):
        assert ingest.parse_pull_request_url(taken) is not None, taken


@pytest.mark.asyncio
async def test_a_handoff_naming_no_pull_request_says_what_canopy_takes(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tid = await _task_with_criteria(client, w, {"AC-1.1": ("met", None)})
    done = await _hand_off(client, w, tid, {"summary": "Built the export",
                                            "pr_url": "https://example.com/trial-pr/7"})
    assert done.status_code == 200, done.text
    link = done.json()["pr_link"]
    assert (link["linked"], link["reason"]) == (False, "not_a_pull_request")
    assert link["message"] == ingest.NOT_A_PULL_REQUEST
