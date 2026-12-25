"""A stage-policy template on a mirrored project (USER_FLOWS §AE9, gap G-29): matched to the
tracker's statuses, previewed and applied by one computation, and only policies are written."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.models.integration import TrackerBinding
from app.models.policy import StagePolicy
from app.models.project import Project, Task
from app.models.workflow import Workflow, WorkflowStatus
from app.services import flow, policy_store, stage_policy, tracker_template
from tests.test_work_mirrored import API, _mint, _world

T, P, D, C = flow.TODO, flow.IN_PROGRESS, flow.DONE, flow.CANCELLED
FULL = [("Backlog", T), ("To Do", T), ("In Progress", P), ("Code Review", P), ("Testing", P),
        ("Awaiting approval", P), ("Done", D), ("Won't Do", C)]


def _columns(*rows: tuple[str, str]) -> list[flow.ColumnDef]:
    return [flow.ColumnDef(name=n, category=c, position=i) for i, (n, c) in enumerate(rows)]


def _plan(rows: list[tuple[str, str]], chosen: dict[str, str | None] | None = None,
          stored: dict[str, Any] | None = None, key: str = "feature-stories",
          ) -> tracker_template.TrackerPlan:
    return tracker_template.plan(_columns(*rows), stage_policy.template(key), stored or {},
                                 chosen or {}, label="Jira")


def _statuses(plan: tracker_template.TrackerPlan) -> dict[str, str | None]:
    return {s.slot: s.status for s in plan.stages}


def _checks(doc: dict[str, Any]) -> list[str]:
    return [c["check"] for c in doc["enter"]["checks"]]


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("key", ["feature-stories", "agentic-delivery"])
def test_every_stage_is_matched_and_every_reference_is_the_trackers(key: str) -> None:
    plan = _plan(FULL, key=key)
    assert _statuses(plan) == {
        "ready": "To Do", "work": "In Progress", "review": "Code Review", "qa": "Testing",
        "signoff": "Awaiting approval", "done": "Done", "cancelled": "Won't Do"}
    assert plan.problems == [] and plan.dropped == []
    assert plan.policies["In Progress"]["pulls_from"] == ["To Do"]
    decision = plan.policies["Awaiting approval"]["decision"]
    assert (decision["on_approve"], decision["on_changes"], decision["on_reject"]) == (
        "Done", "In Progress", "Won't Do")
    # Every document is one the policy writer takes, on these columns.
    pipeline = policy_store.validate(_columns(*FULL), plan.policies)
    review = pipeline.stage("Code Review")
    assert review is not None and pipeline.rework_target(review) is pipeline.stage("In Progress")
    if key == "feature-stories":
        assert review.claimants == stage_policy.Claimants("contributors")
        # The instructions speak of Build: they say which status that is.
        assert review.instructions.endswith(
            "In this project's tracker, Build is In Progress; Review is Code Review.")


def test_a_part_of_a_name_or_a_category_never_places_a_judging_stage() -> None:
    plan = _plan([("To Do", T), ("Design", P), ("In Progress", P), ("Design review", P),
                  ("Assigned", P), ("Latest", P), ("Ready for QA", P), ("Done", D)])
    matched = _statuses(plan)
    assert matched["work"] == "In Progress"
    assert matched["review"] is matched["qa"] is matched["signoff"] is None
    assert [(p.code, p.slot) for p in plan.problems] == [
        ("template_incomplete", s) for s in ("review", "qa", "signoff")]


def test_two_statuses_that_could_be_one_stage_are_the_persons_choice() -> None:
    rows = [("To Do", T), ("In Progress", P), ("Code Review", P), ("Peer Review", P),
            ("QA", P), ("Testing", P), ("Approval", P), ("Closed", D), ("Resolved", D)]
    plan = _plan(rows)
    assert {p.slot for p in plan.problems} == {"review", "qa", "done"}
    # The template's own name for a stage wins: agentic delivery calls it QA.
    assert _statuses(_plan(rows, key="agentic-delivery"))["qa"] == "QA"
    # The person's picks settle it.
    chosen = _plan(rows, {"review": "peer review", "qa": "Testing", "done": "Closed"})
    assert chosen.problems == []
    assert {s.slot: s.matched_by for s in chosen.stages}["review"] == "person"


def test_a_category_places_the_only_work_status_and_nothing_to_ask_is_not_asked() -> None:
    plan = _plan([("Open", T), ("Working", P), ("Approval", P), ("Shipped", D)],
                 {"review": None, "qa": None})
    assert plan.problems == []
    assert {s.slot: (s.status, s.matched_by) for s in plan.stages} == {
        "ready": ("Open", "category"), "work": ("Working", "category"),
        "review": (None, "none"), "qa": (None, "none"), "signoff": ("Approval", "name"),
        "done": ("Shipped", "category"), "cancelled": (None, "none")}


# --------------------------------------------------------------------------- #
# A stage with no status
# --------------------------------------------------------------------------- #


def test_no_status_for_a_stage_leaves_out_what_waits_for_it_and_says_so() -> None:
    rows = [r for r in FULL if r[0] != "Testing"]
    asked = _plan(rows)
    assert [p.message for p in asked.problems] == [
        "Choose the status for Verify, or say there is none."]
    plan = _plan(rows, {"qa": None})
    assert plan.problems == []
    # Its sign-off would wait for a QA report nobody can hand off.
    assert _checks(plan.policies["Awaiting approval"]) == ["criteria_met"]
    assert [(d.status, d.check, d.slot) for d in plan.dropped] == [
        ("Awaiting approval", "verdict", "qa")]
    assert any(n.startswith("No status for Verify. Awaiting approval will not wait for a QA "
                            "report. Verify's own checks are left out.") for n in plan.notes)
    # Which ones, as the policy documents hold them: the dialog words them as the editor does.
    left = {s.slot: [c["check"] for c in s.left_out] for s in plan.stages if s.left_out}
    assert list(left) == ["qa"] and "distinct_actor" in left["qa"]

    no_review = _plan([r for r in FULL if r[0] != "Code Review"], {"review": None})
    assert _checks(no_review.policies["Testing"]) == ["distinct_actor"]
    assert [(d.status, d.check) for d in no_review.dropped] == [("Testing", "verdict")]
    three = _plan([("To Do", T), ("In Progress", P), ("Done", D)],
                  {"review": None, "qa": None, "signoff": None})
    assert three.problems == [] and set(three.policies) == {"To Do", "In Progress", "Done"}
    assert any("No person signs the work off in canopy." in n for n in three.notes)


def test_no_left_out_stage_leaves_a_check_that_can_never_pass() -> None:
    """Whatever is left out, no kept check waits for a stage without a status."""
    for key in stage_policy.TEMPLATES:
        for gone in ({"review"}, {"qa"}, {"signoff"}, {"review", "qa"},
                     {"review", "qa", "signoff"}):
            plan = _plan(FULL, dict.fromkeys(gone), key=key)
            assert plan.problems == []
            for doc in plan.policies.values():
                for check in doc["enter"]["checks"]:
                    assert tracker_template._needs(check) not in gone, (key, gone, check)


def test_the_build_status_is_required() -> None:
    for chosen in ({}, {"work": None}):
        plan = _plan([("To Do", T), ("Alpha", P), ("Beta", P), ("Done", D)],
                     {"review": None, "qa": None, "signoff": None, **chosen})
        assert [(p.code, p.message, p.slot) for p in plan.problems] == [
            ("template_incomplete", "Choose the status where work is built.", "work")]


def test_a_ready_stage_left_out_pulls_from_nowhere() -> None:
    plan = _plan(FULL, {"ready": None})
    assert plan.policies["In Progress"]["pulls_from"] == []
    assert "No status for Ready. Sessions take only work that is already in In Progress." in (
        plan.notes)


@pytest.mark.parametrize(("chosen", "code"), [
    ({"review": "Nowhere"}, "unknown_status"),
    ({"review": "Done"}, "status_unfit"),
    ({"done": "Testing"}, "status_unfit"),
    ({"review": "In Progress", "work": "In Progress"}, "status_taken"),
    ({"review": "Testing", "qa": "Code Review"}, "out_of_order"),
])
def test_a_choice_that_cannot_work_is_a_problem(chosen: dict[str, str | None], code: str) -> None:
    assert code in [p.code for p in _plan(FULL, chosen).problems]


def test_a_status_in_between_is_said() -> None:
    rows = [("To Do", T), ("In Progress", P), ("Waiting for review", P), ("In Review", P),
            ("QA", P), ("Approval", P), ("Done", D)]
    assert ("Work handed on from In Progress goes to Waiting for review first, which the "
            "template sets no rules for.") in _plan(rows).notes


def test_rules_on_unmatched_statuses_stay_and_the_rest_are_replaced() -> None:
    rows = [("To Do", T), ("In Progress", P), ("Security check", P), ("In Review", P),
            ("QA", P), ("Approval", P), ("Done", D)]
    kept = {"worked_by": "security", "artifact": "review"}
    plan = _plan(rows, stored={"Security check": kept, "In Review": {"worked_by": "reviewer"}})
    assert plan.keeps == ["Security check"] and plan.replaces == ["In Review"]
    assert plan.policies["Security check"] == kept
    assert plan.digest != _plan(rows).digest


def test_rules_on_a_status_the_tracker_no_longer_has_are_said_to_go() -> None:
    gone = {"Testing": {"worked_by": "qa"}, "Old review": {"worked_by": "reviewer"}}
    plan = _plan([r for r in FULL if r[0] != "Testing"], {"qa": None},
                 stored={**gone, "code review": {"worked_by": "reviewer"}})
    assert plan.removes == ["Old review", "Testing"]
    assert plan.replaces == ["Code Review"] and plan.keeps == []
    assert not {"Testing", "Old review"} & set(plan.policies)
    assert _plan(FULL).removes == []


# --------------------------------------------------------------------------- #
# The route
# --------------------------------------------------------------------------- #


async def _map(db: Any, pid: int, rows: list[tuple[str, str]]) -> None:
    db.expire_all()
    binding = (await db.execute(
        select(TrackerBinding).where(TrackerBinding.target_id == pid))).scalars().one()
    binding.status_map = [
        {"name": n, "category": c, "position": i} for i, (n, c) in enumerate(rows)]
    await db.commit()


async def _everything_else(db: Any, pid: int) -> dict[str, Any]:
    db.expire_all()
    binding = (await db.execute(
        select(TrackerBinding).where(TrackerBinding.target_id == pid))).scalars().one()
    tasks = (await db.execute(select(Task).order_by(col(Task.id)))).scalars().all()
    project = await db.get(Project, pid)
    return {
        "binding": binding.model_dump(), "tasks": [t.model_dump() for t in tasks],
        "project": project.model_dump(),
        "columns": [len((await db.execute(select(m))).scalars().all())
                    for m in (Workflow, WorkflowStatus)],
    }


@pytest.mark.asyncio
async def test_applying_saves_exactly_the_preview_and_only_policies(
    client: Any, db_session: Any
) -> None:
    arch, pid, _, _ = await _world(client, db_session)
    await _map(db_session, pid, FULL)
    url = f"{API}/projects/{pid}/workflow/apply-template"
    before = await _everything_else(db_session, pid)
    preview = await client.post(url, json={"template": "feature-stories"}, headers=arch)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["applied"] is False and body["moves"] == [] and body["wip_enforcement"] == "off"
    assert body["current_columns"] == [n for n, _ in FULL] == [c["name"] for c in body["columns"]]
    assert body["tracker"]["tracker"] == "Jira" and body["tracker"]["problems"] == []
    apply = {"template": "feature-stories", "dry_run": False}
    unseen = await client.post(url, json=apply, headers=arch)
    assert unseen.status_code == 409
    assert unseen.json()["detail"]["code"] == "preview_required"
    apply["digest"] = body["tracker"]["digest"]
    agent = await _mint(client, arch, label="agent")
    refused = await client.post(url, json=apply, headers=agent)
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "human_only"
    assert (await db_session.execute(select(StagePolicy))).scalars().all() == []

    applied = await client.post(url, json=apply, headers=arch)
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] is True
    stored = (await client.get(f"{API}/projects/{pid}/workflow/policy", headers=arch)).json()
    assert stored["scope"] == "tracker" and stored["configured"]
    assert {c["status"]: c["policy"] for c in stored["columns"]} == {
        c["name"]: c["policy"] for c in body["columns"]}
    assert await _everything_else(db_session, pid) == before


@pytest.mark.asyncio
async def test_statuses_or_rules_that_changed_since_the_preview_refuse_it(
    client: Any, db_session: Any
) -> None:
    arch, pid, _, _ = await _world(client, db_session)
    await _map(db_session, pid, FULL)
    url = f"{API}/projects/{pid}/workflow/apply-template"

    async def digest() -> str:
        body = (await client.post(url, json={}, headers=arch)).json()
        return str(body["tracker"]["digest"])

    seen = await digest()
    await _map(db_session, pid, [*FULL[:3], ("Blocked", P), *FULL[3:]])
    stale = await client.post(url, json={"dry_run": False, "digest": seen}, headers=arch)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "preview_stale"
    assert "Jira's statuses" in stale.json()["detail"]["message"]

    seen = await digest()
    await client.put(f"{API}/projects/{pid}/workflow/policy", headers=arch,
                     json={"policies": {"Blocked": {"worked_by": "human"}}})
    stale = await client.post(url, json={"dry_run": False, "digest": seen}, headers=arch)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "preview_stale"
    # Another match than the one previewed is another preview.
    seen = await digest()
    other = await client.post(url, headers=arch, json={
        "dry_run": False, "digest": seen, "statuses": {"qa": None}})
    assert other.status_code == 409
    ok = await client.post(url, json={"dry_run": False, "digest": seen}, headers=arch)
    assert ok.status_code == 200, ok.text
    assert {c["status"] for c in ok.json()["pipeline"]["columns"] if c["policy"]} >= {"Blocked"}


@pytest.mark.asyncio
async def test_a_board_with_no_review_is_refused_until_a_person_says_so(
    client: Any, db_session: Any
) -> None:
    arch, pid, _, _ = await _world(client, db_session)
    await _map(db_session, pid, [("To Do", T), ("In Progress", P), ("Done", D)])
    url = f"{API}/projects/{pid}/workflow/apply-template"
    body = (await client.post(url, json={}, headers=arch)).json()
    refused = await client.post(url, headers=arch, json={
        "dry_run": False, "digest": body["tracker"]["digest"]})
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "template_incomplete"
    none = {"statuses": {"review": None, "qa": None, "signoff": None}}
    body = (await client.post(url, json=none, headers=arch)).json()
    assert body["tracker"]["problems"] == []
    applied = await client.post(url, headers=arch, json={
        **none, "dry_run": False, "digest": body["tracker"]["digest"]})
    assert applied.status_code == 200, applied.text
    unknown = await client.post(url, json={"statuses": {"deploy": "Done"}}, headers=arch)
    assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_no_column_is_ever_written_for_a_mirrored_project(
    client: Any, db_session: Any
) -> None:
    arch, pid, _, _ = await _world(client, db_session)
    url = f"{API}/projects/{pid}/workflow/apply-template"
    await _map(db_session, pid, [])  # not synced yet
    for dry_run in (True, False):
        early = await client.post(url, json={"dry_run": dry_run}, headers=arch)
        assert early.status_code == 409
        assert early.json()["detail"]["code"] == "no_tracker_statuses"
    # Previewed on its tracker, then unlinked: the person agreed to policies, not to columns.
    project = await db_session.get(Project, pid)
    project.tracking_mode = "native"
    await db_session.commit()
    late = await client.post(url, json={"dry_run": False, "digest": "x"}, headers=arch)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "preview_stale"
    assert (await db_session.execute(select(Workflow))).scalars().all() == []


@pytest.mark.asyncio
async def test_the_preview_names_the_rules_applying_removes(client: Any, db_session: Any
                                                            ) -> None:
    arch, pid, _, _ = await _world(client, db_session)
    await _map(db_session, pid, FULL)
    url = f"{API}/projects/{pid}/workflow/apply-template"
    body: dict[str, Any] = {"template": "feature-stories"}
    for rows in (FULL, [r for r in FULL if r[0] != "Testing"]):
        await _map(db_session, pid, rows)
        if rows is not FULL:
            body["statuses"] = {"qa": None}
        shown = (await client.post(url, json=body, headers=arch)).json()["tracker"]
        assert shown["removes"] == ([] if rows is FULL else ["Testing"])
        applied = await client.post(url, headers=arch, json={
            **body, "dry_run": False, "digest": shown["digest"]})
        assert applied.status_code == 200, applied.text
    db_session.expire_all()
    left = (await db_session.execute(select(StagePolicy.status_name))).scalars().all()
    assert "Testing" not in left
    again = (await client.post(url, json=body, headers=arch)).json()["tracker"]
    assert again["removes"] == []
