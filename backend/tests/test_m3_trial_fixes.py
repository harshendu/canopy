"""The M3 trials' canopy findings, fixed with contract 2.3 (docs/LEARNING_SUITE.md §16.17), and
the review's fixes to them (C23-1 to C23-5).

- **2:** a hand-off that leaves one of its task's must criteria open, in canopy's own records,
  moves on with a warning (`must_criteria_unmet` in `warnings`, its detail in `advisories`,
  never in `results`), and once a hand-off is recorded the brief shows it to every reader. It
  never blocks; a policy that checks `criteria_met` on the next column already says it, so
  nothing is added then. A dry run carries it only where its stage hands off a hand-off.
- **17:** a claim says which attempt it is at its column (`column_attempt`, computed per read)
  beside the task's nth claim (`attempt`, which keeps its meaning).
- **18:** the refusal of an address that is not a pull request's names what canopy takes."""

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
    # `results` stay the column's own checks; the detail is an advisory (the review's D1).
    assert warned.results == plain.results
    assert warned.advisories == [{"code": "must_criteria_unmet", "criteria": ["AC-1.2"],
                                  "omitted": 0, "message": warning.message}]
    assert warned.to_dict()["advisories"] == warned.advisories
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
    advisory = {"code": "must_criteria_unmet", "criteria": ["AC-1.2"], "omitted": 0,
                "message": "Must criteria not met in canopy's records: AC-1.2"}
    # Before any hand-off, the build's brief has no warning: nothing has been handed off yet.
    before = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": "implementer"},
                               headers=w.agent)).json()
    assert "warnings" not in before["intent"]
    # The dry run of a hand-off says what the hand-off will (the same evaluation); without
    # a hand-off counted, it is the column's checks alone.
    dry = (await client.get(f"{API}/tasks/{tid}/advance-check",
                            params={"with_handoff": "true"}, headers=w.agent)).json()
    assert [r["message"] for r in dry["warnings"] if r["check"] == "must_criteria_unmet"] == [
        "Must criteria not met in canopy's records: AC-1.2"]
    assert dry["advisories"] == [advisory]
    assert "must_criteria_unmet" not in [r["check"] for r in dry["results"]]
    bare = (await client.get(f"{API}/tasks/{tid}/advance-check", headers=w.agent)).json()
    assert bare["advisories"] == []
    assert "must_criteria_unmet" not in [r["check"] for r in bare["warnings"]]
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
    # `results` stay the column's own checks (the review's D1); the detail is `advisories`.
    assert "must_criteria_unmet" not in [r["check"] for r in body["evaluation"]["results"]]
    assert body["evaluation"]["advisories"] == [advisory]

    # Once a hand-off is recorded, every reader's brief says it (the review's D6): keyed on
    # the hand-off, not on the role.
    for role in ("reviewer", "implementer", "qa"):
        brief = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": role},
                                  headers=w.agent)).json()
        assert brief["intent"]["warnings"] == [advisory], role
    anyone = (await client.get(f"{API}/tasks/{tid}/brief", headers=w.arch)).json()
    assert anyone["intent"]["warnings"] == [advisory]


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
    assert done.json()["evaluation"]["advisories"] == []
    review = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": "reviewer"},
                               headers=w.agent)).json()
    assert "warnings" not in review["intent"]


@pytest.mark.asyncio
async def test_a_feature_wide_must_criterion_is_verifys_not_the_builds(
    client: Any, db_session: Any
) -> None:
    """The review's C23-1 (its repro adapted: the docs were wrong, not the code). The warning
    covers what the task's sign-off covers, `specs.criteria_for_task`: where the spec has
    stories, the task's story's criteria. A feature-wide must (AC-0.1) left open is verify's,
    through S-0, and the build's hand-off is not warned of it."""
    w = await _world(client, db_session)
    tid = await _task_with_criteria(client, w, {"AC-1.1": ("met", None)})
    task = (await client.get(f"{API}/tasks/{tid}", headers=w.arch)).json()
    made = await client.post(f"{API}/specs/{task['spec_id']}/criteria", json={
        "text": "Refunds export in under a second", "ref": "AC-0.1", "priority": "must"},
        headers=w.arch)
    assert made.status_code == 201, made.text
    done = await _hand_off(client, w, tid, {"summary": "Built the export"})
    assert done.status_code == 200, done.text
    assert "must_criteria_unmet" not in done.json()["warnings"], done.json()["evaluation"]
    assert done.json()["evaluation"]["advisories"] == []


@pytest.mark.asyncio
async def test_a_reviewers_dry_run_says_what_its_review_will(
    client: Any, db_session: Any
) -> None:
    """The review's C23-2: `check_advance` is documented as the evaluation the submission
    gets. A reviewer's review carries no `must_criteria_unmet` (finding 2 warns hand-offs
    alone), and now neither does its dry run: the warning needs a stage that hands off a
    hand-off."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _task_with_criteria(client, w, {"AC-1.1": ("open", None)})
    built = await _hand_off(client, w, tid, {"summary": "Built the export"})
    assert built.status_code == 200 and built.json()["moved_to"] == "In Review", built.text
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "reviewer", "task_id": tid, "agent": {"session_ref": "sess-review"}})
    assert claim.status_code == 200, claim.text
    dry = (await client.get(f"{API}/tasks/{tid}/advance-check",
                            params={"with_handoff": "true"}, headers=w.agent)).json()
    reviewed = await client.post(
        f"{API}/work/claims/{claim.json()['claim']['id']}/submit", headers=w.agent,
        json={"review": {"kind": "review", "verdict": "pass",
                         # Judged, or the answer advises of a must criterion with no verdict.
                         "criteria": [{"criterion_ref": "AC-1.1", "verdict": "met"}]},
              "session_ref": "sess-review"})
    assert reviewed.status_code == 200, reviewed.text
    real = reviewed.json()["evaluation"]
    assert dry["target"] == real["target"]
    assert [r["check"] for r in dry["warnings"]] == [r["check"] for r in real["warnings"]]
    assert dry["advisories"] == real["advisories"] == []


# --------------------------------------------------------------------------- #
# Finding 17: the attempt at the column
# --------------------------------------------------------------------------- #


def test_column_attempts_count_each_tasks_column_case_folded_by_id() -> None:
    claims = [(4, 1, "In Progress"), (7, 1, "In Review"), (9, 2, "In Review"),
              (12, 1, "in review"), (15, 1, "Verify")]
    assert work_queue.column_attempts(reversed(claims)) == {4: 1, 7: 1, 9: 1, 12: 2, 15: 1}
    assert work_queue.column_attempts([]) == {}


@pytest.mark.asyncio
async def test_a_claim_counts_its_attempt_at_its_column(client: Any, db_session: Any) -> None:
    """The trials' finding 17: a first review claim read "attempt 2" — the task's second claim.
    `attempt` keeps that meaning; `column_attempt` says it is the first at In Review. It is
    computed per read (the review's C23-4), so every claim has one."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _task_with_criteria(client, w, {"AC-1.1": ("met", None)})
    build = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}})
    assert build.status_code == 200, build.text
    claim = build.json()["claim"]
    assert (claim["attempt"], claim["column_attempt"], claim["stage"]) == (1, 1, "In Progress")
    assert build.json()["brief"]["claim"]["column_attempt"] == 1
    assert "stage_attempt" not in claim
    done = await client.post(f"{API}/work/claims/{claim['id']}/submit", headers=w.agent,
                             json={"handoff": {"summary": "Built the export"}})
    assert done.status_code == 200, done.text

    async def review() -> dict[str, Any]:
        made = await client.post(f"{API}/work/claims", headers=w.agent, json={
            "role": "reviewer", "task_id": tid, "agent": {"session_ref": "sess-review"}})
        assert made.status_code == 200, made.text
        return dict(made.json()["claim"])

    first = await review()
    assert (first["attempt"], first["column_attempt"], first["stage"]) == (2, 1, "In Review")
    released = await client.post(f"{API}/work/claims/{first['id']}/release", headers=w.agent,
                                 json={"reason": "out of time"})
    assert released.status_code == 200, released.text
    assert released.json()["column_attempt"] == 1
    second = await review()
    assert (second["attempt"], second["column_attempt"]) == (3, 2)
    read = await client.get(f"{API}/work/claims/{second['id']}", headers=w.agent)
    assert read.json()["column_attempt"] == 2
    listed = await client.get(f"{API}/work/claims", params={"task_id": tid}, headers=w.agent)
    assert sorted((c["id"], c["column_attempt"]) for c in listed.json()) == [
        (claim["id"], 1), (first["id"], 1), (second["id"], 2)]

    db = await _fresh(db_session)
    events = (await db.execute(select(WorkEvent).where(
        col(WorkEvent.task_id) == tid, col(WorkEvent.kind) == "claimed")
        .order_by(col(WorkEvent.id)))).scalars().all()
    assert [(e.data["attempt"], e.data["column_attempt"]) for e in events] == [
        (1, 1), (2, 1), (3, 2)]
    rows = (await db.execute(select(WorkClaim).where(col(WorkClaim.task_id) == tid)
                             .order_by(col(WorkClaim.id)))).scalars().all()
    assert not hasattr(rows[0], "stage_attempt")  # computed, never stored


@pytest.mark.asyncio
async def test_the_briefs_earlier_attempts_show_their_attempt_at_the_column(
    client: Any, db_session: Any
) -> None:
    """The review's C23-3: the brief's `history.attempts` shows each earlier claim's attempt
    at its column beside the task's number."""
    w = await _world(client, db_session)
    tid = await _task_with_criteria(client, w, {"AC-1.1": ("met", None)})
    done = await _hand_off(client, w, tid, {"summary": "Built the export"})
    assert done.status_code == 200, done.text
    brief = (await client.get(f"{API}/tasks/{tid}/brief", params={"role": "reviewer"},
                              headers=w.agent)).json()
    attempts = brief["history"]["attempts"]
    assert [(a["attempt"], a["column_attempt"], a["stage"]) for a in attempts] == [
        (1, 1, "In Progress")]


# --------------------------------------------------------------------------- #
# Finding 18: the refusal names what canopy takes
# --------------------------------------------------------------------------- #


def test_the_message_names_the_shape_the_matcher_takes() -> None:
    message = ingest.NOT_A_PULL_REQUEST
    assert "https://<host>/<owner>/<repo>/pull/<number>" in message
    assert "on any host" not in message and "the repository's own host" in message
    # The message's example is an address the matcher takes; the trials' was not.
    example = message.rsplit("For example ", 1)[1].rstrip(".")
    assert ingest.parse_pull_request_url(example) is not None
    assert ingest.parse_pull_request_url("https://example.com/trial-pr/7") is None
    for taken in ("http://ghe.example.com:8443/acme/pay/pull/7",
                  "https://github.com/acme/pay.app/pull/7/files?diff=split#top"):
        assert ingest.parse_pull_request_url(taken) is not None, taken


@pytest.mark.parametrize(("address", "said"), [
    # The owner and the repository "each up to 100" characters.
    ("https://github.com/acme/" + "a" * 101 + "/pull/7", "each up to 100"),
    # "a suffix on the number is not" ignored: GitHub's own .diff address of a pull request.
    ("https://github.com/acme/payments/pull/7.diff", "/pull/7.diff is refused"),
])
def test_an_address_the_refusal_says_is_refused_is_refused(address: str, said: str) -> None:
    """The review's C23-5 (its repro adapted: the words were wrong, not the matcher). The two
    addresses its repro found the old message describing as taken: the message now says, of
    each, that canopy refuses it, and the matcher does."""
    assert len(address) <= ingest.PR_URL_LIMIT
    assert ingest.parse_pull_request_url(address) is None
    assert said in ingest.NOT_A_PULL_REQUEST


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
