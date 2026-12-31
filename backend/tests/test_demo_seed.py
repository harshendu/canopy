from collections import Counter
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlmodel import select

from app.core.config import settings
from app.core.security import hash_password
from app.models.base import UserFunction, UserRole
from app.models.leadership import LeadershipNote
from app.models.project import Task
from app.models.user import User
from app.services import policy_service, seed, suite_vocabulary
from app.services.links import collect_task_links
from app.services.seed.catalog import Dataset


async def _admin(session) -> User:
    user = User(
        email="admin@example.com", hashed_password=hash_password("secret123"),
        role=UserRole.admin, full_name="Op Admin",
    )
    session.add(user)
    await session.commit()
    return user


async def _token(client, email: str, password: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    return resp.json()["access_token"]


def _hdr(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_seed_loader_builds_a_full_coherent_dataset(db_session):
    counts = await seed.load_seed_data(db_session, set())

    assert counts["initiatives"] == 5
    assert counts["projects"] == 10
    assert counts["users"] >= 20  # every role and every function, incl. leads + executives
    assert counts["tasks"] > 60
    assert counts["dependencies"] > 0
    assert counts["decisions"] >= 25  # ADRs spread across every project
    assert counts["components"] >= 40
    assert counts["risks"] >= 15  # project + initiative scope
    assert counts["specs"] >= 10  # every project has a spec
    assert counts["outcomes"] >= 15
    assert counts["blockers"] >= 5
    assert counts["scenarios"] == 5  # one rich what-if per initiative
    assert counts["status_history"] > 0
    assert counts["connections"] == 4  # jira, github, gdrive + the Claude artifact sync
    assert counts["proposals"] == 3  # open change proposals awaiting review
    assert counts["stage_policies"] >= 4  # the agentic-delivery template on PAYMENTS
    assert counts["rules"] == len(seed.get_dataset().rules)
    assert counts["webhooks"] == len(seed.get_dataset().webhooks)


@pytest.mark.asyncio
async def test_seed_agent_work_covers_every_state(db_session):
    """The demo's agent work is built through the real work-queue services, so each state the
    UI renders exists: ready, working, a question, a hand-off into review, a parked task."""
    from app.models.gate import Gate
    from app.models.project import Project
    from app.models.work import TaskArtifact, WorkClaim
    from app.services import work_service

    await seed.load_seed_data(db_session, set())
    projects = {
        p.key: p for p in (await db_session.execute(select(Project))).scalars().all()
    }
    assert projects["ONEPAGE"].agent_intake == "on" and projects["PAYMENTS"].agent_intake == "on"

    async def task(project: str, name: str) -> Task:
        row = (await db_session.execute(select(Task).where(
            Task.project_id == projects[project].id, Task.name == name))).scalars().one()
        assert row.delegation == "agent", name
        return row

    handed = await task("ONEPAGE", "Order review & place order")
    assert handed.status == "In Review" and handed.active_claim_id is None
    kinds = (await db_session.execute(
        select(TaskArtifact.kind).where(TaskArtifact.task_id == handed.id)
    )).scalars().all()
    assert sorted(kinds) == ["handoff", "plan"]

    asked = await task("ONEPAGE", "Digital wallet buttons")
    question = (await db_session.execute(
        select(Gate).where(Gate.task_id == asked.id))).scalars().one()
    assert question.kind == "question" and question.status == "open"
    assert len(question.options) == 3

    working = await task("PAYMENTS", "Payment webhooks & retries")
    claim = await db_session.get(WorkClaim, working.active_claim_id)
    assert claim is not None and claim.state == "active" and claim.progress_note

    parked = await task("PAYMENTS", "Refunds & partial captures")
    park = (await db_session.execute(select(Gate).where(Gate.task_id == parked.id))).scalars().one()
    assert park.kind == "escalation" and park.origin == "system" and park.status == "open"

    ready = await task("ONEPAGE", "A/B test vs legacy checkout")
    rahul = (await db_session.execute(
        select(User).where(User.email == "rahul@shop.example.com"))).scalars().one()
    caller = await work_service.caller_for(db_session, rahul, None, is_agent=False)
    queue = await work_service.find_work(db_session, caller, "implementer")
    assert ready.id in {item.task.id for item in queue.ready}

    # PAYMENTS adopted the agentic-delivery template after its work began: its own columns
    # carry the Appendix A policies, so its delegated cut-over task waits on predecessors
    # (a blocking entry check) instead of being offered.
    held = await task("PAYMENTS", "Dual-run reconciliation")
    assert held.status == "Ready"
    payments = await work_service.find_work(db_session, caller, "implementer",
                                            project_id=projects["PAYMENTS"].id)
    assert payments.ready == [] and payments.reasons.get("waiting_on_dependencies") == 1
    work = await work_service.load_project_work(db_session, projects["PAYMENTS"])
    assert [s.status_name for s in work.pipeline.stages if s.worked_by] == [
        "In Progress", "In Review", "QA", "Sign-off"]

    # The flagship is mirrored from Jira, and a Jira-owned ticket can be delegated (§17); this
    # one waits on its open blocker, so nothing is offered or cleared.
    jira_task = await task("ONEPAGE", "Integrate tokenized payments")
    assert jira_task.status_owner == "jira" and jira_task.clearance_status is None
    onepage = await work_service.find_work(db_session, caller, "implementer",
                                           project_id=projects["ONEPAGE"].id)
    assert jira_task.id not in {item.task.id for item in onepage.ready}
    assert onepage.reasons.get("blocked")
    # No webhook is switched on in the demo, so nothing was queued to send.
    from app.models.notify import OutboxMessage

    assert (await db_session.execute(select(OutboxMessage))).scalars().all() == []


@pytest.mark.asyncio
async def test_seed_learning_suite_is_connected_with_maps_and_profiles(db_session):
    """The demo connects the learning suite with one handshake, maps the checkout monorepo by
    path prefix, and sets a few profiles — every one written through the API's checks."""
    from app.models.learning import DevProfile, ProjectRepository, SuiteLink
    from app.models.project import Project
    from app.services import dev_profile_service, repositories

    ds = seed.get_dataset()
    assert ds.learning_suite is not None
    counts = await seed.load_seed_data(db_session, set())
    assert counts["dev_profiles"] == len(ds.learning_suite.profiles)
    assert counts["repositories"] == sum(len(p.repositories) for p in ds.projects)

    link = (await db_session.execute(select(SuiteLink))).scalars().one()
    assert link.mode == "connected" and link.enabled_by_user_id is not None
    assert link.suite_version == ds.learning_suite.suite_version
    assert link.suite_name == suite_vocabulary.SUITE_HUB  # the briefs name its commands
    assert link.last_handshake_at is not None and link.contract_version == "2.5"
    assert not link.vocabulary_change  # one handshake: nothing to compare yet

    projects = {p.key: p for p in (await db_session.execute(select(Project))).scalars().all()}
    found = await repositories.find_projects(
        db_session, "example-shop/checkout", ["services/payments/vault.py"])
    assert [f.project_id for f in found] == [projects["PAYMENTS"].id]
    rows = (await db_session.execute(select(ProjectRepository))).scalars().all()
    assert {r.repo for r in rows} == {"example-shop/checkout", "example-shop/search"}

    task = (await db_session.execute(select(Task).where(
        Task.project_id == projects["PAYMENTS"].id,
        Task.name == "Card tokenization API"))).scalars().one()
    target = await dev_profile_service.target_for(db_session, "task", task.id)
    effective = await dev_profile_service.effective(db_session, target)
    assert effective["effective"]["effort"] == "heavy"
    assert effective["effective"]["minimum"] == "medium"
    assert effective["violations"] == [] and effective["unknown"] == []
    assert len((await db_session.execute(select(DevProfile))).scalars().all()) == 4


@pytest.mark.asyncio
async def test_seed_knowledge_index_fills_its_surfaces(db_session):
    """The demo's knowledge index (docs/LEARNING_SUITE.md §7), in the suite's 0.34.2 shape
    (item ids, `component:<pack id>`, `lesson:<item id>`, links to the knowledge sheet's rows,
    a decision check's ADR by key), every push taken through the index's one writer: the
    library's Global (one rule stale after a partial push, one proposed: to verify in the
    suite's review store), the checkout repository's packs (a complete push retired a
    profile), the rules' citation and waiver counts (one rule never cited, one often waived),
    a personal lesson its pusher alone sees, and one a teammate shares on the project."""
    from app.models.architecture import ArchitectureComponent
    from app.models.project import Project
    from app.models.user import User
    from app.services import knowledge_index

    ds = seed.get_dataset()
    await seed.load_seed_data(db_session, set())
    projects = {p.key: p for p in (await db_session.execute(select(Project))).scalars().all()}
    users = {u.email: u for u in (await db_session.execute(select(User))).scalars().all()}
    pid = projects["PAYMENTS"].id
    rahul = users[ds.agent_owner_email or ""]
    priya = next(u for u in users.values() if u.full_name == "Priya Shah")
    leo = next(u for u in users.values() if u.full_name == "Leo Martins")

    shown = await knowledge_index.list_entries(db_session, rahul, project_id=pid,
                                               include_retired=True)
    states = {s.entry.ref: s.shown_state for s in shown}
    pushed = {e.ref for push in ds.knowledge
              if push.by == rahul.email or push.share for e in push.entries}
    assert set(states) == pushed  # every entry of every push was taken, shared ones included
    assert states["house.money-minor-units"] == "active"
    assert states["house.refunds-through-ledger"] == "proposed"
    assert states["house.log-identifiers"] == "stale"  # the next list's first part left it out
    # the complete push left it out
    assert states["component:checkout.fraud-screening"] == "retired"
    priyas = "lesson:checkout.payment-provider.sandbox-off-peak"
    assert priyas not in states
    mine = await knowledge_index.list_entries(db_session, priya, project_id=pid)
    assert priyas in {s.entry.ref for s in mine}
    assert all(not s.personal for s in shown)
    # Leo Martins shares his own index of the checkout repository: the others see it as his.
    leos = "lesson:checkout.payment-provider.threeds-blocked-frame"
    (theirs,) = [s for s in shown if s.entry.ref == leos]
    assert theirs.shared_by == "Leo Martins" and not theirs.yours and not theirs.personal
    assert [s.shared_by for s in shown if s.entry.ref != leos] == [None] * (len(shown) - 1)
    (own,) = [s for s in await knowledge_index.list_entries(db_session, leo, project_id=pid)
              if s.entry.ref == leos]
    assert own.yours and own.shared_by == "Leo Martins"
    views = await knowledge_index.list_indexes(db_session, rahul, None, pid)
    assert [(v.owner, v.shared, v.entries, v.scope_label) for v in views] == [
        ("Leo Martins", True, 1, "example-shop/checkout")]  # Priya's is not listed
    # The suite's forms: no reference of the old rulebook's, every link a knowledge-sheet row.
    assert not [ref for ref in states if ref.startswith(("[ORG:", "profile:", "me:", "LES-"))]
    assert all(s.entry.home_url and s.entry.home_url.startswith(
        "https://docs.google.com/spreadsheets/d/") for s in shown)
    globals_ = {s.entry.scope_label for s in shown if s.entry.scope_level == "workspace"}
    assert globals_ == {"Global"}

    live = await knowledge_index.list_entries(db_session, rahul, project_id=pid)
    tab = await knowledge_index.summary(db_session, pid, live)
    # every rule carries the suite's citation and waiver counts (0.34.2, a team-wide read)
    assert tab["rule_counts_sent"] is True
    assert [r["ref"] for r in tab["rules_never_cited"]] == ["house.refunds-through-ledger"]
    assert [r["ref"] for r in tab["rules_often_waived"]] == ["house.provider-timeouts"]
    assert {c["name"] for c in tab["components_without_profile"]} == {
        "fraud-screening", "payment-provider", "token-vault"}
    assert [(r["repo"], r["repo_key"], r["mapped"]) for r in tab["run_recipes"]] == [
        ("example-shop/checkout", "example-shop/checkout", True)]
    assert [(t["name"], t["on"]) for t in tab["run_recipes"][0]["targets"]] == [
        ("compose", "machine:workstation"), ("processes", "anywhere")]
    # a decision check is an item of kind decision: the item's id, the ADR it checks
    check = next(s for s in live if s.entry.ref == "checkout.payments-service.vault-only")
    assert check.entry.kind == "decision_check"
    # (pushed by its key, ADR-<nnnn>, as the suite sends it: canopy found the decision)
    assert check.entry.adr_id is not None and len(check.component_ids) == 1

    service = (await db_session.execute(select(ArchitectureComponent).where(
        ArchitectureComponent.project_id == pid,
        ArchitectureComponent.name == "payments-service"))).scalars().one()
    known = await knowledge_index.component_knowledge(db_session, rahul, None, service)
    assert [s.entry.ref for s in known["component_profile"]] == [
        "component:checkout.payments-service"]
    assert {s.entry.ref for s in known["house_rule"]} == {
        "checkout.payments-service.webhook-idempotency"}
    assert [s.entry.ref for s in known["lesson"]] == [
        "lesson:checkout.payments-service.idempotency-key-ttl"]


@pytest.mark.asyncio
async def test_seed_one_review_column_lets_any_engineer_claim(db_session):
    """"Who may claim" (the high-gaps design 2.2) is shown on one review column, stored through
    the policy service, and on no other."""
    from app.models.policy import StagePolicy
    from app.models.project import Project

    await seed.load_seed_data(db_session, set())
    rows = [r for r in (await db_session.execute(select(StagePolicy))).scalars().all()
            if r.claimants]
    assert [(r.status_name, r.claimants) for r in rows] == [
        ("In Review", {"also": "contributors"})]
    payments = (await db_session.execute(
        select(Project).where(Project.key == "PAYMENTS"))).scalars().one()
    pipeline = await policy_service.resolve_pipeline(db_session, payments)
    stage = next(s for s in pipeline.stages if s.status_name == "In Review")
    assert stage.claimants is not None and stage.claimants.also == "contributors"


@pytest.mark.asyncio
async def test_seed_connected_work_carries_provenance_and_qa_sets_criteria(db_session):
    """Work taken through the queue while the learning suite is connected (docs/
    LEARNING_SUITE.md §6): each claim keeps its profile, the pull request is the task's by the
    sync's key match (its branch starts with the task's key) and the hand-off names it, every
    artifact — the plan too — carries the suite's provenance and citations, each citing the
    decision the work follows, and QA's cases set the spec's criteria. It waits on a person's
    sign-off."""
    from app.models.gate import Gate
    from app.models.integration import PullRequest
    from app.models.learning import SuiteLink
    from app.models.project import Project
    from app.models.spec import CriterionEvent, SpecCriterion
    from app.models.team import Engineer
    from app.models.user import User
    from app.models.work import TaskArtifact, WorkClaim
    from app.services import work_service

    ds = seed.get_dataset()
    await seed.load_seed_data(db_session, set())
    link = (await db_session.execute(select(SuiteLink))).scalars().one()
    payments = (await db_session.execute(
        select(Project).where(Project.key == "PAYMENTS"))).scalars().one()
    run = next(r for p in ds.projects for r in p.suite_runs)
    task = (await db_session.execute(select(Task).where(
        Task.project_id == payments.id, Task.name == run.task))).scalars().one()
    assert task.status == "Sign-off" and task.delegation == "agent"
    assert task.active_claim_id is None
    signoff = (await db_session.execute(select(Gate).where(
        Gate.task_id == task.id, Gate.status == "open"))).scalars().one()
    assert signoff.kind == "signoff"

    claims = (await db_session.execute(select(WorkClaim).where(
        WorkClaim.task_id == task.id).order_by(WorkClaim.id))).scalars().all()
    # The plan went to a person (the claim ended gated); the build resumed once it was approved.
    outcomes = [(c.role, c.outcome) for c in claims]
    assert outcomes == [
        ("implementer", "gated"), ("implementer", "advanced"), ("reviewer", "advanced"),
        ("qa", "advanced")], outcomes
    assert [(c.profile or {}).get("stage") for c in claims] == [
        "build", "build", "review", "verify"]
    assert [(c.profile or {}).get("effort") for c in claims] == [
        "medium", "medium", "heavy", "heavy"]
    # The plan waited three hours for its approver, and the run moved back with its gate: the
    # claim came first, then its plan, then the gate the plan opened, then the approval.
    plan_gate = (await db_session.execute(select(Gate).where(
        Gate.task_id == task.id, Gate.kind == "plan_approval"))).scalars().one()
    plan = await db_session.get(TaskArtifact, plan_gate.subject_artifact_id)
    assert plan is not None and plan_gate.decided_at is not None
    assert claims[0].claimed_at <= plan.created_at <= plan_gate.created_at
    assert plan_gate.requested_by_claim_id == claims[0].id
    assert plan_gate.decided_at - plan_gate.created_at >= timedelta(hours=3)
    assert plan_gate.decided_at <= claims[1].claimed_at

    pr = (await db_session.execute(select(PullRequest).where(
        PullRequest.number == run.pr_number))).scalars().one()
    assert pr.task_id == task.id and pr.state == "open" and pr.link_basis == "keys"
    assert task.key is not None and (pr.head_branch or "").upper().startswith(task.key)

    arts = {a.kind: a for a in (await db_session.execute(select(TaskArtifact).where(
        TaskArtifact.task_id == task.id))).scalars().all()}
    assert set(arts) == {"plan", "handoff", "review", "qa_report"}
    for kind in ("plan", "handoff", "review", "qa_report"):
        provenance = arts[kind].data["provenance"]
        assert provenance["suite"] == link.suite_version, kind
        assert provenance["contract"] == link.contract_version, kind
        assert arts[kind].data["citations"][0].startswith("ADR-"), kind
    assert arts["review"].data["provenance"]["profile"]["effort"] == "heavy"
    distinct = await work_service.artifact_distinctness(
        db_session, [arts["review"], arts["qa_report"]])
    assert distinct[arts["review"].id]["label"] == "a different person"
    assert distinct[arts["qa_report"].id]["label"] == "a different token"

    criteria = {c.ref: c for c in (await db_session.execute(select(SpecCriterion).where(
        SpecCriterion.spec_id == task.spec_id))).scalars().all()}
    assert criteria["AC-2"].status == "met" and criteria["AC-3"].status == "open"
    # Leo Martins reviewed Gabriel Silva's task: the Review column lets anyone with an engineer
    # record claim it, and his review keeps a verdict per criterion, which sets none of them.
    leo = (await db_session.execute(select(User).where(
        User.full_name == "Leo Martins"))).scalars().one()
    gabriel = (await db_session.execute(select(Engineer).where(
        Engineer.name == "Gabriel Silva"))).scalars().one()
    assert task.assignee_engineer_id == gabriel.id and claims[2].user_id == leo.id
    verdicts = arts["review"].data["criteria"]
    assert [(v["criterion_ref"], v["verdict"]) for v in verdicts] == [
        ("AC-1", "met"), ("AC-2", "met"), ("AC-3", "cannot_tell"), ("AC-4", "cannot_tell")]
    assert [v["criterion_id"] for v in verdicts] == [
        criteria[f"AC-{i}"].id for i in range(1, 5)]
    assert all(v["text"] == criteria[v["criterion_ref"]].text for v in verdicts)
    assert [bool(v.get("deferred_reason")) for v in verdicts] == [False, False, True, True]
    assert criteria["AC-4"].status == "open"
    event = (await db_session.execute(select(CriterionEvent).where(
        CriterionEvent.criterion_id == criteria["AC-2"].id).order_by(
        CriterionEvent.id.desc()))).scalars().first()
    assert event is not None and event.source == "qa_report"
    assert event.case_refs == ["QA-3DS-1"] and event.claim_id == claims[-1].id


@pytest.mark.asyncio
@pytest.mark.parametrize("label", [
    "payments-ci",  # the owner holds it already (his agent work), then the reviewer takes it
    "payments-shared",  # the reviewer takes it first, then the owner's QA session
])
async def test_seed_each_persons_session_runs_under_a_token_of_their_own(db_session, label):
    """``reviewer_by`` gives a second person agent sessions: a label both use is still a token
    each, so no claim carries another person's token (which the API cannot produce)."""
    from app.models.agent_token import AgentTokenRecord
    from app.models.work import WorkClaim

    ds = seed.get_dataset()
    ds = replace(ds, projects=tuple(
        replace(p, suite_runs=tuple(
            replace(r, reviewer=label, qa=label) for r in p.suite_runs))
        for p in ds.projects))
    await seed.load_seed_data(db_session, set(), ds)

    tokens = {t.id: t for t in (await db_session.execute(
        select(AgentTokenRecord))).scalars().all()}
    claims = (await db_session.execute(select(WorkClaim).where(
        WorkClaim.agent_label == label))).scalars().all()
    held = {(c.role, tokens[c.agent_token_id].user_id == c.user_id) for c in claims
            if c.role in ("reviewer", "qa")}
    assert held == {("reviewer", True), ("qa", True)}
    assert len({c.user_id for c in claims if c.role in ("reviewer", "qa")}) == 2


@pytest.mark.asyncio
async def test_seed_features_fill_the_lifecycle(db_session):
    """Every seeded feature is made and moved through the lifecycle service and lands where the
    dataset says, its history dated back move by move (canopy's own moves among them); each
    record it links names it; and the board shows a wait past the SLA and a stalled idea."""
    from sqlmodel import col

    from app.models.architecture import ArchitectureDecision
    from app.models.base import utcnow
    from app.models.doc import DocLink
    from app.models.draft import DraftPlan
    from app.models.lifecycle import FeatureStageEvent, ProductFeature
    from app.models.project import Project
    from app.models.spec import Spec
    from app.services import alerts, lifecycle_service

    ds = seed.get_dataset()
    counts = await seed.load_seed_data(db_session, set())
    assert counts["features"] == len(ds.features) >= 8
    now = utcnow()
    projects = {p.key: p for p in (await db_session.execute(select(Project))).scalars().all()}
    features = {
        (f.project_id, f.title): f
        for f in (await db_session.execute(select(ProductFeature))).scalars().all()
    }
    assert {(f.stage, f.state) for f in features.values()} >= {
        ("idea", "active"), ("idea", "paused"), ("requirements", "active"),
        ("design", "active"), ("plan", "active"), ("build", "active"), ("verify", "active"),
        ("learn", "closed"), ("requirements", "abandoned")}
    for spec in ds.features:
        project = projects[spec.project_key]
        feature = features[(project.id, spec.title)]
        assert (feature.stage, feature.state) == (spec.stage, spec.state), spec.title
        events = (await db_session.execute(
            select(FeatureStageEvent).where(FeatureStageEvent.feature_id == feature.id)
            .order_by(col(FeatureStageEvent.id))
        )).scalars().all()
        people = [e for e in events if e.actor_kind != "system"]
        assert len(people) == 1 + len(spec.moves), spec.title  # made, then each move
        assert len(events) - len(people) == sum(len(m.followed_days_ago) for m in spec.moves)
        ats = [e.at for e in events]
        assert ats == sorted(ats) and ats[-1] < now, spec.title
        assert abs((now - ats[0]).total_seconds() / 86400 - spec.created_days_ago) < 0.01
        assert feature.created_at == ats[0]
        entered = [e.at for e in events if e.move == "created" or e.to_stage != e.from_stage]
        assert feature.stage_entered_at == entered[-1], spec.title
        assert (feature.closed_at is not None) == (spec.state in ("closed", "abandoned"))
        waived = {(w["check"], w["reason"]) for e in events for w in e.waived}
        for move in spec.moves:
            assert set(move.waivers) <= waived, (spec.title, move.to)
        for model, titles in ((Spec, spec.specs), (ArchitectureDecision, spec.decisions),
                              (DraftPlan, spec.plans)):
            for title in titles:
                row = (await db_session.execute(select(model).where(
                    model.project_id == project.id, model.title == title))).scalars().one()
                assert row.feature_id == feature.id, (spec.title, title)
        links = (await db_session.execute(select(DocLink).where(
            DocLink.entity_type == "feature", DocLink.entity_id == feature.id))).scalars().all()
        assert len(links) == len(spec.docs), spec.title

    # Every seeded feature's card and cockpit fit the API's schemas (the cockpit once declared
    # a profile's `verify_on` a string); the Payments profile names where verify runs.
    from app.schemas.lifecycle import FeatureCard, FeatureCockpit
    from app.services import work_service

    admin = (await db_session.execute(select(User).where(User.role == "admin"))).scalars().first()
    caller = await work_service.caller_for(db_session, admin, None, is_agent=False)
    verify_on = {}
    for loaded in await lifecycle_service.load_many(db_session, list(features.values())):
        FeatureCard.model_validate(lifecycle_service.card(loaded))
        view = FeatureCockpit.model_validate(
            await lifecycle_service.cockpit(db_session, loaded, caller))
        verify_on[(loaded.project.key, loaded.feature.title)] = view.verify_on
    assert verify_on[("PAYMENTS", "Separate payments ledger")] == ["staging"]
    assert verify_on[("ONEPAGE", "One-page checkout")] is None

    # The two alerts the demo shows: a wait on a person past the SLA, and a stalled idea.
    found = []
    for key in ("ONEPAGE", "PAYMENTS", "SEARCH"):
        facts = await lifecycle_service.alert_facts(db_session, projects[key])
        found += [(key, a.kind) for a in alerts.feature_alerts(facts)]
    assert sorted(found) == [("ONEPAGE", "feature_waiting"), ("PAYMENTS", "feature_stalled")]


@pytest.mark.asyncio
async def test_seed_shows_the_measures_the_trace_and_the_checks_due(client, db_session):
    """C6 on the demo (docs/LEARNING_SUITE.md §8): the Checkout initiative's and the Shop
    team's lifecycle measures have enough features to read percentiles from, and the plan
    approval the suite run waited on is a wait answered; the tokenized payments feature's
    trace follows its 3-D Secure task to the pull request, the review and the QA report, with
    their citations (connected) and the vault decision with its suite check; the flagship's
    stories span the verdicts; the failed-payments bet is due for its check, in the alerts and
    the digest; and a retro opened on Search has its feature-lifecycle section."""
    from app.models.project import Project

    admin_user = await _admin(db_session)
    await seed.load_seed_data(db_session, {admin_user.id})
    admin = _hdr(await _token(client, "admin@example.com", "secret123"))
    projects = {
        p.key: p for p in (await db_session.execute(select(Project))).scalars().all()
    }
    api = "/api/v1"
    checkout = projects["ONEPAGE"].initiative_id

    initiative = (await client.get(f"{api}/initiatives/{checkout}/lifecycle/metrics",
                                   headers=admin)).json()
    assert initiative["sufficient"] is True and initiative["features"]["total"] >= 8
    idea = next(s for s in initiative["stages"] if s["stage"] == "idea")
    assert idea["p50_days"] is not None and idea["p85_days"] is not None
    # One answer: counted, its median and P85 held back as thin (a median needs three).
    assert {"kind": "plan_approval", "stage": None, "answered": 1, "median_hours": None,
            "p85_hours": None} in initiative["waits"]["by_kind"]
    assert initiative["waits"]["open_now"] >= 2  # the wallet's PRD, the ledger's sign-off
    assert initiative["waivers"]["total"] > 0
    teams = (await client.get(f"{api}/teams", headers=admin)).json()
    shop = next(t for t in teams if t["key"] == "SHOP")
    team = (await client.get(f"{api}/teams/{shop['id']}/lifecycle/metrics",
                             headers=admin)).json()
    assert team["sufficient"] is True and team["features"]["closed"] == 1
    search = (await client.get(f"{api}/projects/{projects['SEARCH'].id}/lifecycle/metrics",
                               headers=admin)).json()
    assert search["rework"]["reopens"] == [
        {"from_stage": "design", "to_stage": "requirements", "count": 1}]

    features = (await client.get(f"{api}/projects/{projects['PAYMENTS'].id}/features",
                                 headers=admin)).json()
    tokenized = next(f for f in features["features"] if f["title"] == "Tokenized card payments")
    assert (tokenized["stage"], tokenized["state"]) == ("build", "active")
    trace = (await client.get(f"{api}/lifecycle/features/{tokenized['key']}/traceability",
                              headers=admin)).json()
    assert trace["connected"] is True and trace["checks_shown"] is True
    # Its spec has no stories: each of the spec's tasks is a unit with a verdict and the
    # spec's criteria (C6's review, the trace decision), none left in other_tasks.
    assert [o["task"]["name"] for o in trace["spec_tasks"]] == [
        "Card tokenization API", "3-D Secure challenge flow", "Refunds & partial captures",
        "Dual-run reconciliation"]
    assert all(len(o["criteria"]) == 4 and o["verdict"] for o in trace["spec_tasks"])
    assert trace["other_tasks"] == [] and trace["feature_criteria"] == []
    assert trace["totals"]["spec_tasks"] == 4
    assert {k: v for k, v in trace["totals"]["by_verdict"].items() if v} == {
        "reviewed": 1, "in_progress": 3}
    threeds = next(o for o in trace["spec_tasks"]
                   if o["task"]["name"] == "3-D Secure challenge flow")
    assert [p["number"] for p in threeds["prs"]] == [421]
    (review,) = threeds["reviews"]
    (qa,) = threeds["qa_reports"]
    assert review["citations"] and review["citations"][0].startswith("ADR-")
    assert qa["cases"] and all(set(c) == {"ref", "criterion_ref", "criterion_id", "result"}
                               for c in qa["cases"])
    vault = next(d for d in trace["decisions"]
                 if d["title"] == "Tokenize cards through the provider vault")
    assert vault["verdict"] == "at_risk"
    assert [c["ref"] for c in vault["checks"]] == ["checkout.payments-service.vault-only"]
    assert trace["totals"]["criteria"] == 4 and trace["totals"]["met"] >= 2

    onepage = (await client.get(f"{api}/projects/{projects['ONEPAGE'].id}/features",
                                headers=admin)).json()
    flagship = next(f for f in onepage["features"] if f["title"] == "One-page checkout")
    flag_trace = (await client.get(f"{api}/lifecycle/features/{flagship['key']}/traceability",
                                   headers=admin)).json()
    assert {k: v for k, v in flag_trace["totals"]["by_verdict"].items() if v} == {
        "verified": 2, "failing": 1, "in_progress": 1}

    alerts = (await client.get(f"{api}/projects/{projects['ONEPAGE'].id}/alerts",
                               headers=admin)).json()
    due = [a for a in alerts["alerts"] if a["kind"] == "outcome_check_due"]
    assert len(due) == 1 and "Fewer failed payments" in due[0]["message"]
    digest = (await client.get(f"{api}/initiatives/{checkout}/digest", headers=admin)).json()
    assert len(digest["outcome_checks_due"]) == 1
    assert "Fewer failed payments" in digest["outcome_checks_due"][0]
    assert digest["features_waiting"] and digest["features_stalled"]

    retro = (await client.post(f"{api}/projects/{projects['SEARCH'].id}/retrospectives",
                               json={"kind": "project_retro"}, headers=admin)).json()
    assert "## Feature lifecycle" in retro["body"]
    assert "- Closed in the last 8 weeks: SEARCH-F1 Typo-tolerant search." in retro["body"]
    assert "- Reopened: 1 feature(s) (design → requirements: 1)." in retro["body"]


@pytest.mark.asyncio
async def test_seed_requirements_are_records(db_session):
    """Requirements as records (C3) in the demo: the flagship's spec holds a story per task with
    its criteria under it (references, kinds, design references), a seeded verdict starts each
    criterion's history with its evidence, a spec without stories numbers its criteria AC-1…,
    and the fast-follows plan delivers its feature's stories, with a dependency and the client
    reference its session gave — the stories wait for the tasks finalising will make."""
    from sqlmodel import col

    from app.models.client_ref import ClientRef
    from app.models.draft import DraftDependency, DraftPlan, DraftTask
    from app.models.lifecycle import ProductFeature
    from app.models.project import Project
    from app.models.spec import CriterionEvent, Spec, SpecCriterion, SpecStory
    from app.services import lifecycle, lifecycle_service, work_service

    ds = seed.get_dataset()
    await seed.load_seed_data(db_session, set())
    projects = {p.key: p for p in (await db_session.execute(select(Project))).scalars().all()}
    onepage = projects["ONEPAGE"]
    tasks = {t.id: t for t in (await db_session.execute(select(Task).where(
        Task.project_id == onepage.id))).scalars().all()}

    async def spec(key: str, title: str) -> Spec:
        return (await db_session.execute(select(Spec).where(
            Spec.project_id == projects[key].id, Spec.title == title))).scalars().one()

    async def stories_of(row: Spec) -> list[SpecStory]:
        return list((await db_session.execute(select(SpecStory).where(
            SpecStory.spec_id == row.id).order_by(col(SpecStory.sort_order)))).scalars().all())

    async def criteria_of(row: Spec) -> list[SpecCriterion]:
        return list((await db_session.execute(select(SpecCriterion).where(
            SpecCriterion.spec_id == row.id).order_by(col(SpecCriterion.sort_order)))
        ).scalars().all())

    # Nothing the dataset declares was skipped, and every criterion has its reference.
    every_story = (await db_session.execute(select(SpecStory))).scalars().all()
    every_criterion = (await db_session.execute(select(SpecCriterion))).scalars().all()
    assert len(every_story) == sum(len(s.stories) for p in ds.projects for s in p.specs)
    assert len(every_criterion) == sum(len(s.criteria) for p in ds.projects for s in p.specs)
    assert all(c.ref for c in every_criterion)

    # The flagship: a story per task, each criterion under its story, speed feature-wide.
    flagship = await spec("ONEPAGE", "One-page checkout")
    stories = await stories_of(flagship)
    assert [(s.ref, tasks[s.task_id].name) for s in stories] == [
        ("S-1", "Order review & place order"), ("S-2", "Checkout session service"),
        ("S-3", "Guest checkout"), ("S-4", "Integrate tokenized payments")]
    assert stories[2].narrative == ("As a first-time shopper, I want to check out without an "
                                    "account, so that I can buy before I decide to sign up.")
    assert stories[2].priority == "should"
    criteria = await criteria_of(flagship)
    by_story = {s.id: s.ref for s in stories}
    assert [(c.ref, by_story.get(c.story_id), c.kind, c.status) for c in criteria] == [
        ("AC-1.1", "S-1", "functional", "met"), ("AC-2.1", "S-2", "functional", "met"),
        ("AC-4.1", "S-4", "non_functional", "open"), ("AC-3.1", "S-3", "functional", "unmet"),
        ("AC-0.1", None, "non_functional", "open")]
    assert all(c.design_ref for c in criteria)

    # A seeded verdict starts the criterion's history: one event, canopy's, with its evidence.
    events = (await db_session.execute(select(CriterionEvent).where(
        col(CriterionEvent.criterion_id).in_([c.id for c in criteria])))).scalars().all()
    by_criterion = {e.criterion_id: e for e in events}
    assert len(events) == len(by_criterion) == 3  # met, met, unmet; open makes no event
    met = by_criterion[criteria[1].id]
    assert (met.from_status, met.to_status, met.actor_kind, met.source) == (
        "open", "met", "system", "seed")
    assert met.case_refs == ["V-2", "V-3"] and met.evidence_url == criteria[1].evidence_url
    assert criteria[1].verified_by_kind == "system" and criteria[1].verified_at is not None

    # A spec without stories numbers its criteria AC-1 to AC-4.
    tokens = await spec("PAYMENTS", "Tokenized card payments")
    assert await stories_of(tokens) == []
    assert [c.ref for c in await criteria_of(tokens)] == ["AC-1", "AC-2", "AC-3", "AC-4"]

    # The fast-follows feature: its spec's stories have no task yet; its draft plan delivers
    # each, the address book first; and the plan carries its session's client reference.
    follows = await spec("ONEPAGE", "Checkout fast-follows")
    waiting = await stories_of(follows)
    assert [(s.ref, s.task_id) for s in waiting] == [("S-1", None), ("S-2", None), ("S-3", None)]
    plan = (await db_session.execute(select(DraftPlan).where(
        DraftPlan.project_id == onepage.id, DraftPlan.title == "Checkout fast-follows"
    ))).scalars().one()
    feature = (await db_session.execute(select(ProductFeature).where(
        ProductFeature.project_id == onepage.id,
        ProductFeature.title == "Checkout fast-follows"))).scalars().one()
    assert plan.feature_id == follows.feature_id == feature.id
    drafts_ = {d.id: d for d in (await db_session.execute(select(DraftTask).where(
        DraftTask.plan_id == plan.id))).scalars().all()}
    refs_of = {s.id: s.ref for s in waiting}
    assert sorted((d.name, refs_of[d.story_id]) for d in drafts_.values() if d.story_id) == [
        ("Edit an order within 30 minutes", "S-3"), ("Gift messages and gift wrap", "S-2"),
        ("Saved addresses for signed-in shoppers", "S-1")]
    deps = (await db_session.execute(select(DraftDependency).where(
        DraftDependency.plan_id == plan.id))).scalars().all()
    assert [(drafts_[d.predecessor_id].name, drafts_[d.successor_id].name, d.type, d.lag)
            for d in deps] == [("Saved addresses for signed-in shoppers",
                                "Edit an order within 30 minutes", "FS", 0)]
    ref = (await db_session.execute(select(ClientRef).where(
        ClientRef.entity_type == "draft_plan"))).scalars().one()
    rahul = (await db_session.execute(select(User).where(
        User.email == "rahul@shop.example.com"))).scalars().one()
    assert (ref.namespace, ref.entity_id, ref.created_by_user_id) == (
        "learning-suite", plan.id, rahul.id)
    assert ref.ref == f"example-shop/checkout:{feature.key}:plan"

    # The plan stage says what the stories wait for; the flagship's cockpit shows each story
    # with its task's key.
    loaded = await lifecycle_service.load(db_session, feature)
    checks = {r.key: r for r in lifecycle.evaluate(loaded.inputs, "plan")}
    failed = lifecycle.CheckStatus.failed.value
    assert checks["stories_have_tasks"].status == failed
    assert checks["stories_have_tasks"].detail == "S-1, S-2, S-3 have no task yet."
    assert checks["plan_finalised"].status == failed
    admin = (await db_session.execute(select(User).where(User.role == "admin"))).scalars().first()
    caller = await work_service.caller_for(db_session, admin, None, is_agent=False)
    top = (await db_session.execute(select(ProductFeature).where(
        ProductFeature.project_id == onepage.id,
        ProductFeature.title == "One-page checkout"))).scalars().one()
    view = await lifecycle_service.cockpit(
        db_session, await lifecycle_service.load(db_session, top), caller)
    shown = next(s for s in view["specs"] if s["title"] == "One-page checkout")
    assert [(s["ref"], s["task_key"]) for s in shown["stories"]] == [
        (s.ref, tasks[s.task_id].key or tasks[s.task_id].name) for s in stories]


@pytest.mark.asyncio
async def test_seed_rules_resolve_per_project(db_session):
    """Workspace, team and project rules resolve the way §10 says: nearest wins, locks hold,
    a switched-off rule disappears, and a rule names the decision it comes from."""
    from app.models.project import Project
    from app.services import rules

    await seed.load_seed_data(db_session, set())
    projects = {
        p.key: p for p in (await db_session.execute(select(Project))).scalars().all()
    }

    async def effective(key: str) -> dict:
        return {e.key: e for e in await rules.effective_rules(db_session, projects[key])}

    payments = await effective("PAYMENTS")
    assert set(payments) == {"small-prs", "tests-added", "escalation", "flags", "card-data"}
    assert payments["small-prs"].origin == "project"
    assert payments["small-prs"].overrides == ["workspace"]
    assert payments["tests-added"].rule.locked and payments["tests-added"].origin == "workspace"
    assert payments["flags"].origin == "team"  # the Shopping Experience team's
    card = payments["card-data"]
    assert card.rule.kind == "attestation" and card.enforcement == "block"
    assert card.rule.source_adr_id is not None and not card.stale
    search = await effective("SEARCH")
    assert "escalation" not in search  # switched off for this project
    assert {"small-prs", "tests-added", "flags"} <= set(search)
    tracking = await effective("TRACKING")
    assert "runbook" in tracking and "flags" not in tracking  # the operations team's


@pytest.mark.asyncio
async def test_seed_traceability_ledger_tells_each_story(db_session):
    """The demo's decisions span the ledger's verdicts: violated and unimplemented (seeded
    with the drift scan's own keys), at risk (open drift on what they govern), in progress
    and honored."""
    from app.models.architecture import ArchitectureDecision
    from app.models.project import Project
    from app.services import traceability, traceability_service

    await seed.load_seed_data(db_session, set())
    projects = {
        p.key: p for p in (await db_session.execute(select(Project))).scalars().all()
    }

    async def verdicts(key: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for adr in (await db_session.execute(select(ArchitectureDecision).where(
                ArchitectureDecision.project_id == projects[key].id))).scalars().all():
            facts = await traceability_service.decision_facts(db_session, adr)
            out[adr.title] = traceability.verdict(facts)[0]
        return out

    onepage = await verdicts("ONEPAGE")
    assert onepage["Server-side checkout session as the source of truth"] == "violated"
    assert onepage["Guest checkout without account creation"] == "pending"
    assert (await verdicts("PAYMENTS"))["Tokenize cards through the provider vault"] == (
        "at_risk")
    assert (await verdicts("SEARCH"))["Search index fed by catalog change events"] == "honored"
    assert (await verdicts("INVENTORY"))["Inventory as an event stream"] == "honored"
    assert (await verdicts("RECS"))["Respect consent for personalization"] == "unimplemented"
    peak = await verdicts("PEAKSCALE")
    assert peak["Queue shoppers instead of failing under overload"] == "in_progress"

    session_adr = (await db_session.execute(select(ArchitectureDecision).where(
        ArchitectureDecision.title == "Server-side checkout session as the source of truth"
    ))).scalar_one()
    facts = await traceability_service.decision_facts(db_session, session_adr)
    assert [(t.key is not None, t.implements, t.done) for t in facts.tasks if t.implements] == [
        (True, True, True)]
    assert any(p.merged and p.number == 398 for p in facts.prs)


@pytest.mark.asyncio
async def test_seed_proposals_are_reviewable(db_session):
    """Every seeded proposal lands whole (the loader drops one on any unresolved name) and
    is ready to review: the plan preview computes and an apply would succeed."""
    from sqlmodel import select

    from app.models.proposal import Proposal, ProposalItem
    from app.services.proposal_preview import build_proposal_preview

    await seed.load_seed_data(db_session, set())
    ds = seed.get_dataset()
    by_title = {
        p.title: p for p in (await db_session.execute(select(Proposal))).scalars().all()
    }
    assert set(by_title) == {spec.title for spec in ds.proposals}
    previews = {}
    for spec in ds.proposals:
        proposal = by_title[spec.title]
        staged = (
            await db_session.execute(
                select(ProposalItem).where(ProposalItem.proposal_id == proposal.id)
            )
        ).scalars().all()
        assert len(staged) == len(spec.items)
        preview = await build_proposal_preview(db_session, proposal)
        assert preview.can_apply, preview.issues
        previews[spec.title] = preview

    # The flagship proposal visibly reshapes a schedule: new work, edits, knock-on moves,
    # and a later finish — the whole point of the current ⇄ proposed toggle.
    payments = previews["Payments: tokenization slip + pre-freeze PCI pentest"]
    assert payments.counts.tasks_added == 3 and payments.counts.tasks_edited == 2
    assert payments.counts.tasks_shifted > 0
    plan = payments.projects[0]
    assert plan.end_delta_days and plan.end_delta_days > 0
    assert plan.live_schedule_stale is False
    # The second one only touches registers and a milestone — the schedule stands still.
    tracking = previews["Tracking: carrier sync follow-ups"]
    assert tracking.projects[0].end_delta_days == 0
    assert tracking.counts.milestones_edited == 1 and tracking.counts.risks_edited == 1
    assert tracking.counts.features_added == 1  # an idea raised in the sync
    # The third binds a component to the code a session learned it lives in (C5, §16.10):
    # the schedule stands still, and the binding is one apply would make.
    ledger = by_title["Payments: where the ledger lives in the code"]
    item = (await db_session.execute(
        select(ProposalItem).where(ProposalItem.proposal_id == ledger.id))).scalars().one()
    assert item.entity_type == "code_binding" and item.payload["repo"] == "example-shop/checkout"
    assert item.payload["path_glob"] == "services/payments/ledger/**"
    assert previews["Payments: where the ledger lives in the code"].projects[0].end_delta_days == 0


@pytest.mark.asyncio
async def test_seed_reviews_keep_coming_back(db_session):
    """The Payments reviews that raised concerns cluster into two rule suggestions while the
    suite is connected (C5, §16.10): one for the code — it names the suite's security lens, so
    it becomes a proposal for one of the suite's knowledge packs — and one for the process, a
    rule canopy keeps."""
    from sqlmodel import select

    from app.api.v1 import rules
    from app.models.project import Project

    await seed.load_seed_data(db_session, set())
    pid = (await db_session.execute(
        select(Project.id).where(Project.key == "PAYMENTS"))).scalars().one()
    themes = {t.kind: t for t in await rules.rule_suggestions(db_session, None, pid, 12)}
    assert set(themes) == {"code", "process"}
    assert themes["code"].count == 3 and len(themes["code"].tasks) == 3
    assert "pythonic" in themes["code"].words
    assert themes["process"].count == 3 and "release" in themes["process"].words


@pytest.mark.asyncio
async def test_seed_scenarios_are_rich_whatifs(db_session):
    """Each seeded scenario is a real clone-plus-edits, not an empty branch — so the Compare,
    Capacity, Gantt and Milestones tabs all have content and a non-trivial delta vs live."""
    from app.models.scenario import (
        Scenario,
        ScenarioAllocation,
        ScenarioAvailability,
        ScenarioMilestone,
        ScenarioTask,
    )

    await seed.load_seed_data(db_session, set())
    scenarios = (await db_session.execute(select(Scenario))).scalars().all()

    # Lifecycle is demonstrated: at least one reviewed ("ready") and one in-flight ("draft").
    statuses = {s.status for s in scenarios}
    assert "ready" in statuses and "draft" in statuses

    # Across the scenarios, every editable dimension is exercised at least once.
    all_tasks = (await db_session.execute(select(ScenarioTask))).scalars().all()
    assert any(t.live_task_id is None for t in all_tasks)  # an added task
    assert any(t.removed for t in all_tasks)  # a tombstoned (deferred) task
    assert (await db_session.execute(select(ScenarioAllocation))).scalars().first() is not None
    assert (await db_session.execute(select(ScenarioAvailability))).scalars().first() is not None
    assert (await db_session.execute(select(ScenarioMilestone))).scalars().first() is not None

    # Every scenario is a faithful full clone (milestones + allocations carried over) carrying at
    # least one explicit edit (an added/removed row) — never an empty branch.
    for scenario in scenarios:
        sid = scenario.id
        s_tasks = [t for t in all_tasks if t.scenario_id == sid]
        s_allocs = (await db_session.execute(
            select(ScenarioAllocation).where(ScenarioAllocation.scenario_id == sid)
        )).scalars().all()
        s_avail = (await db_session.execute(
            select(ScenarioAvailability).where(ScenarioAvailability.scenario_id == sid)
        )).scalars().all()
        assert any(t.live_task_id is not None for t in s_tasks)  # cloned the live plan
        edits = (
            sum(t.live_task_id is None for t in s_tasks)
            + sum(t.removed for t in s_tasks)
            + sum(a.live_allocation_id is None for a in s_allocs)
            + sum(av.live_availability_id is None for av in s_avail)
        )
        assert edits > 0, f"scenario {scenario.title!r} has no edits vs live"


@pytest.mark.asyncio
async def test_flagship_task_surfaces_external_links(db_session):
    await seed.load_seed_data(db_session, set())
    task = (
        await db_session.execute(select(Task).where(Task.name == "Integrate tokenized payments"))
    ).scalars().one()
    assert task.id is not None

    links = await collect_task_links(db_session, task.id)
    # A clickable Jira issue built from the demo connection's browsable base_url.
    assert links.tracker is not None
    assert (links.tracker.provider, links.tracker.label) == ("jira", "Jira")
    assert links.tracker.key.startswith("SHOP-")
    assert links.tracker.url == f"https://jira.example.com/browse/{links.tracker.key}"
    # The GitHub PRs that implement it.
    assert {pr.number for pr in links.pull_requests} == {412, 415}
    # A design doc that lives in GitHub (source=repo).
    assert any(d.source == "repo" for d in links.docs)


@pytest.mark.asyncio
async def test_clear_wipes_everything_but_kept_users(db_session):
    keeper = await _admin(db_session)
    await seed.load_seed_data(db_session, {keeper.id})
    await seed.clear_all_data(db_session, {keeper.id})

    after = await seed.seed_summary(db_session)
    assert after["projects"] == 0
    assert after["tasks"] == 0
    assert after["connections"] == 0
    # The acting admin is preserved so they stay logged in.
    assert after["users"] == 1


@pytest.mark.asyncio
async def test_reseed_endpoint_double_gated(client, db_session, monkeypatch):
    await _admin(db_session)
    admin = _hdr(await _token(client, "admin@example.com", "secret123"))

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    blocked = await client.post("/api/v1/admin/demo/reseed", headers=admin)
    assert blocked.status_code == 403

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    ok = await client.post("/api/v1/admin/demo/reseed", headers=admin)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["seeded"] is True
    assert body["counts"]["projects"] >= 5
    assert body["password"] and len(body["accounts"]) >= 6

    cleared = await client.post("/api/v1/admin/demo/clear", headers=admin)
    assert cleared.status_code == 200
    assert cleared.json()["counts"]["projects"] == 0


@pytest.mark.asyncio
async def test_reseed_requires_admin(client, db_session, monkeypatch):
    await _admin(db_session)
    admin = _hdr(await _token(client, "admin@example.com", "secret123"))
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    await client.post(
        "/api/v1/auth/register",
        json={"email": "eng@example.com", "password": "pw12345678", "role": "engineer"},
        headers=admin,
    )
    eng = _hdr(await _token(client, "eng@example.com", "pw12345678"))
    denied = await client.post("/api/v1/admin/demo/reseed", headers=eng)
    assert denied.status_code == 403


@pytest.mark.asyncio
async def test_public_demo_info_reflects_mode(client, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    off = (await client.get("/api/v1/admin/demo/public")).json()
    assert off["demo_mode"] is False
    assert off["accounts"] == []

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    on = (await client.get("/api/v1/admin/demo/public")).json()
    assert on["demo_mode"] is True
    assert on["password"]
    assert len(on["accounts"]) >= 6


@pytest.mark.asyncio
async def test_demo_jira_sync_uses_offline_mock(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    await _admin(db_session)
    admin = _hdr(await _token(client, "admin@example.com", "secret123"))
    await client.post("/api/v1/admin/demo/reseed", headers=admin)

    conns = (await client.get("/api/v1/connectors/connections", headers=admin)).json()
    jira = next(c for c in conns if c["provider"] == "jira")
    synced = await client.post(
        f"/api/v1/connectors/connections/{jira['id']}/sync", headers=admin
    )
    assert synced.status_code == 200, synced.text
    # The offline mock returns one epic + three stories — the first sync imports them.
    assert synced.json()["created"] >= 1

    # GitHub PR reads also work fully offline.
    github = next(c for c in conns if c["provider"] == "github")
    pulls = await client.get(
        f"/api/v1/connectors/github/{github['id']}/pulls", headers=admin
    )
    assert pulls.status_code == 200
    assert len(pulls.json()) >= 1

    # The Claude artifact sync (USER_FLOWS §V11) lists the demo organization offline: the
    # seeded artifacts pair, and the republished guest-checkout page leaves its decision behind.
    claude = next(c for c in conns if c["provider"] == "claude")
    synced = await client.post(
        f"/api/v1/connectors/connections/{claude['id']}/sync", headers=admin
    )
    assert synced.status_code == 200, synced.text
    status = (await client.get("/api/v1/docs/artifact-sync", headers=admin)).json()
    last = status["last_sync"]
    assert last["paired"] >= 4 and last["new_versions"] >= 1 and last["missing"] == 0
    docs = (await client.get("/api/v1/docs", params={"provider": "claude"},
                             headers=admin)).json()
    guest = next(d for d in docs if d["title"] == "Guest checkout: options compared")
    assert guest["current_version"] == "v3"
    assert "behind_pin" in {f["flag"] for f in guest["health"]}


def _check_references(ds: Dataset) -> None:
    engineers = {e.name for e in ds.engineers}
    users = {u.email for u in ds.users}
    teams = {t.key for t in ds.teams}
    pods = [pod for t in ds.teams for pod in t.pods]
    projects = {p.key: p for p in ds.projects}
    initiatives = {i.key: i for i in ds.initiatives}
    tasks = {p.key: [t.name for ph in p.phases for t in ph.tasks] for p in ds.projects}

    def eng(name: str | None) -> None:
        assert name is None or name in engineers, f"{ds.key}: unknown engineer {name!r}"

    # People + org.
    assert len(users) == len(ds.users) and len(engineers) == len(ds.engineers)
    assert len(pods) == len(set(pods)), "pod names are looked up by name, so must be unique"
    for e in ds.engineers:
        assert e.role_name in ds.team_roles and (e.user_email is None or e.user_email in users)
    for av in ds.availability:
        eng(av.engineer)
    for name, key, _ in ds.allocations:
        eng(name)
        assert key in projects
    for t in ds.teams:
        for name in (*t.directors, *t.managers):
            eng(name)
    for i in ds.initiatives:
        assert i.team_key in teams
        eng(i.owner_engineer)
        for name, _ in i.leads:
            eng(name)
        for owned in (*i.outcomes, *i.risks):
            eng(owned.owner)

    # Projects: every name a builder looks up must exist in the same project.
    for p in ds.projects:
        assert p.initiative_key in initiatives and p.pod in pods
        eng(p.owner)
        names = set(tasks[p.key])
        assert len(names) == len(tasks[p.key]), f"{p.key}: duplicate task names"
        comps = {c.name for c in p.components}
        adr_titles = {a.title for a in p.adrs}
        for t in (t for ph in p.phases for t in ph.tasks):
            eng(t.assignee)
            assert t.implements is None or t.implements in adr_titles, (p.key, t.name)
        for c in p.components:
            eng(c.owner)
        for link in p.component_links:
            assert {link.source, link.target} <= comps, (p.key, link)
        for b in p.bindings:
            assert b.component in comps
        for a in p.adrs:
            for name in (a.owner, a.proposer, *a.stakeholders, *(c.author for c in a.comments)):
                eng(name)
            assert set(a.components) <= comps, (p.key, a.title)
            if a.fitness is not None:
                assert {a.fitness.source, a.fitness.target} <= comps, (p.key, a.title)
        for d in p.drift:
            assert set(d.components) <= comps
            assert d.adr is None or d.adr in adr_titles, (p.key, d.summary)
        story_titles: Counter[str] = Counter()
        for sp in p.specs:
            eng(sp.owner)
            assert set(sp.task_names) <= names, (p.key, sp.title)
            assert sp.adr_title is None or sp.adr_title in {a.title for a in p.adrs}
            # C3: a story's task is a leaf of the project, one story's at most; a criterion's
            # story is one of its spec's; kinds and priorities are the API's.
            own = [st.title for st in sp.stories]
            assert len(own) == len(set(own)), (p.key, sp.title)
            story_titles.update(own)
            story_tasks = [st.task for st in sp.stories if st.task is not None]
            assert set(story_tasks) <= names and len(story_tasks) == len(set(story_tasks))
            assert all(st.priority in ("must", "should", "could") for st in sp.stories)
            for c in sp.criteria:
                assert c.story is None or c.story in own, (p.key, sp.title, c.text)
                assert c.kind in ("functional", "non_functional"), c.text
                assert c.priority in (None, "must", "should", "could"), c.text
                assert c.status in ("open", "met", "unmet", "waived"), c.text
        # A draft task's story is found by its title among the project's stories (so titles
        # are unique there), one draft task per story; dependencies join the draft's own tasks.
        assert all(n == 1 for n in story_titles.values()), (p.key, story_titles)
        if p.draft is not None:
            drafted = {t.name for t in p.draft.tasks}
            delivered = [t.story for t in p.draft.tasks if t.story is not None]
            assert set(delivered) <= set(story_titles), (p.key, delivered)
            assert len(delivered) == len(set(delivered)), p.key
            for dep in p.draft.dependencies:
                assert {dep.predecessor, dep.successor} <= drafted, (p.key, dep)
                assert dep.predecessor != dep.successor and dep.type in ("FS", "SS", "FF", "SF")
            assert p.draft.client_ref is None or p.draft.made_by in users, p.key
        for owned in (*p.risks, *p.mitigations, *p.outcomes):
            eng(owned.owner)
        adr_titles = {a.title for a in p.adrs}
        spec_titles = {sp.title for sp in p.specs}
        milestone_names = {m.name for m in p.milestones}
        for doc in p.docs:
            assert doc.task_name is None or doc.task_name in names
            assert doc.personal_for is None or doc.personal_for in users, doc.title
            for link in doc.links:
                pool = {
                    "task": names,
                    "decision": adr_titles,
                    "spec": spec_titles,
                    "milestone": milestone_names,
                }[link.entity_type]
                assert link.name in pool, (p.key, doc.title, link)
        for b in p.blockers:
            assert b.task_name in names
            eng(b.owner)
            eng(b.raised_by)
        if p.retro is not None:
            assert set(p.retro.components) <= comps
            for c in p.retro.comments:
                eng(c.author)
        for inc in p.incidents:
            assert inc.component is None or inc.component in comps
        # Agent work: real tasks in agent-pullable columns, real components, a known state.
        assert p.agent_intake in ("off", "on", "paused")
        leaves = {t.name: t for ph in p.phases for t in ph.tasks}
        for w in p.agent_work:
            assert w.task in leaves, (p.key, w.task)
            assert leaves[w.task].status in ("To Do", "In Progress"), (p.key, w.task)
            assert w.state in ("ready", "working", "question", "handed_off", "parked"), w.state
            assert set(w.components) <= comps, (p.key, w.task)
            assert w.state != "parked" or len(w.attempt_notes) == 3, (p.key, w.task)
            assert w.state != "question" or (w.question and w.options), (p.key, w.task)
        if p.agent_work:
            assert ds.agent_owner_email in users, f"{ds.key}: agent work needs an owner"
        assert p.stage_policy in (None, "agentic-delivery"), (p.key, p.stage_policy)
        assert p.stage_policy is None or ds.agent_owner_email in users, p.key
        # Work through the connected queue (§6): Appendix A's columns, a planner who is not the
        # tokens' issuer, one token per role (its distinct_actor is by token), a decision and
        # rules of the project's, a pull request of its own, and QA cases that name criteria of
        # the task's spec (a spec without stories: AC-1, AC-2, …).
        prs = {pr.number for pr in ds.pull_requests}
        rule_keys = {r.key for r in ds.rules}
        for run in p.suite_runs:
            assert p.stage_policy == "agentic-delivery" and ds.learning_suite is not None, p.key
            assert run.task in leaves and leaves[run.task].status == "In Progress", run.task
            eng(run.approver)
            assert len({run.implementer, run.reviewer, run.qa}) == 3, run.task
            assert set(run.components) <= comps, run.task
            assert run.decision is None or run.decision in {a.title for a in p.adrs}, run.task
            assert {key for key, _, _ in run.attestations} <= rule_keys, run.task
            assert run.pr_number not in prs, run.task
            prs.add(run.pr_number)
            homes = [sp for sp in p.specs if run.task in sp.task_names]
            assert len(homes) == 1 and not homes[0].stories, run.task
            refs = {f"AC-{i}" for i in range(1, len(homes[0].criteria) + 1)}
            for case in run.cases:
                assert case.criterion in refs and case.result in ("pass", "fail", "skipped"), case
            assert run.reviewer_by is None or run.reviewer_by in users, run.task
            judged = [v.criterion for v in run.verdicts]
            assert set(judged) <= refs and len(judged) == len(set(judged)), run.task
            assert all(v.verdict in ("met", "partly", "not_met", "cannot_tell")
                       for v in run.verdicts), run.task
        # "Who may claim" widens only a column of the template that hands off a review or QA.
        assert set(p.open_columns) <= ({"In Review", "QA"} if p.stage_policy else set()), p.key

    # Rules name real scopes (and decisions in their own project); keys are unique per scope.
    seen: set[tuple[str, str]] = set()
    for r in ds.rules:
        level, _, key = r.scope.partition(":")
        assert level in ("workspace", "team", "project"), r.scope
        assert (level == "workspace") == (key == ""), r.scope
        assert level != "team" or key in teams, r.scope
        assert level != "project" or key in projects, r.scope
        assert (r.scope, r.key) not in seen, (r.scope, r.key)
        seen.add((r.scope, r.key))
        assert r.kind in ("guidance", "attestation") and r.enforcement in ("off", "warn", "block")
        if r.source_adr is not None:
            assert level == "project", r.key
            assert r.source_adr in {a.title for a in projects[key].adrs}, (r.key, r.source_adr)

    # The repository map: real repositories, one row per repository and at most one primary
    # per project (the service merges a second row and unsets other primaries).
    from app.services import dev_profile, repositories, suite_vocabulary

    for p in ds.projects:
        repos = [r.repo for r in p.repositories]
        assert all(repositories.normalize_repo(r) == r for r in repos), (p.key, repos)
        assert len(repos) == len(set(repos)), p.key
        assert sum(r.primary for r in p.repositories) <= 1, p.key

    # The learning suite: people who log in, a vocabulary the handshake keeps whole, and
    # profiles on real projects and tasks that pass the checks the API applies.
    if ds.learning_suite is not None:
        suite = ds.learning_suite
        assert suite.enabled_by_email in users
        assert suite.handshake_by_email is None or suite.handshake_by_email in users
        checked = suite_vocabulary.check_vocabulary(suite.vocabulary)
        assert checked.problems == [] and checked.dropped == []
        assert suite.profiles == () or ds.agent_owner_email in users
        for prof in suite.profiles:
            assert prof.project_key in projects, prof
            assert prof.task is None or prof.task in tasks[prof.project_key], prof
            assert dev_profile.validate(dict(prof.profile), checked.vocabulary) == [], prof

    # The knowledge index: people who log in, names and documents in the push's own project,
    # kinds and levels the index takes, and a version on every shared push (staleness reads it).
    from app.models.base import KnowledgeKind, KnowledgeScope

    for push in ds.knowledge:
        assert push.project_key in projects and push.by in users, push
        p = projects[push.project_key]
        assert push.scope_level in {s.value for s in KnowledgeScope}, push
        assert push.home_doc is None or push.home_doc in {d.title for d in p.docs}, push
        # A share is of the pusher's own index of the project's scope (a home document's push
        # is shared through the document, never by a share; Global is never shareable).
        assert not push.share or (push.home_doc is None and push.scope_level == "project"), push
        assert push.home_doc is None or push.source_version is not None, push
        for e in push.entries:
            assert e.kind in {k.value for k in KnowledgeKind}, e.ref
            assert e.level in (None, "must-fix", "should-fix", "fix-when-touching", "note"), e.ref
            assert e.state in ("active", "proposed"), e.ref
            assert set(e.components) <= {c.name for c in p.components}, e.ref
            assert e.adr is None or e.adr in {a.title for a in p.adrs}, e.ref
            assert e.home_url is None or e.home_url.startswith("https://"), e.ref

    # The feature lifecycle: people who log in, names in the feature's own project, real
    # stages, actions and checks, moves in the order they happened, and each spec, decision
    # and plan linked to one feature at most (it holds a single `feature_id`).
    from app.services import lifecycle

    states = ("active", "paused", "closed", "abandoned")
    actions = ("pause", "resume", "close", "abandon")
    linked: Counter[tuple[str, str, str]] = Counter()
    assert len({(f.project_key, f.title) for f in ds.features}) == len(ds.features)
    for f in ds.features:
        assert f.project_key in projects, f.title
        p = projects[f.project_key]
        assert f.by in users and all(m.by is None or m.by in users for m in f.moves), f.title
        eng(f.owner)
        if f.outcome is not None:
            bets = {o.statement for o in (*p.outcomes,
                                          *initiatives[p.initiative_key or ""].outcomes)}
            assert f.outcome in bets, f.title
        assert set(f.specs) <= {s.title for s in p.specs}, f.title
        assert set(f.decisions) <= {a.title for a in p.adrs}, f.title
        assert set(f.plans) <= {p.draft.title} if p.draft else not f.plans, f.title
        assert set(f.docs) <= {d.title for d in p.docs}, f.title
        assert f.stage in lifecycle.STAGES and f.state in states, f.title
        when = [f.created_days_ago]
        for m in f.moves:
            assert m.to in lifecycle.STAGES or m.to in actions, (f.title, m.to)
            assert {k for k, _ in m.waivers} <= set(lifecycle.CHECKS_BY_KEY), (f.title, m.to)
            when += [m.days_ago, *m.followed_days_ago]
        assert when == sorted(when, reverse=True), f.title
        linked.update((f.project_key, kind, title) for kind, titles in (
            ("spec", f.specs), ("decision", f.decisions), ("plan", f.plans)) for title in titles)
        # A feature's plan delivers that feature's stories (the draft routes refuse others).
        if f.plans and p.draft is not None:
            mine = {st.title for s in p.specs if s.title in f.specs for st in s.stories}
            assert {t.story for t in p.draft.tasks if t.story} <= mine, f.title
    assert all(n == 1 for n in linked.values()), linked

    # Webhooks live at real scopes and hear real events.
    from app.services.notify import EVENTS, FORMATS

    for h in ds.webhooks:
        level, _, key = h.scope.partition(":")
        assert level != "team" or key in teams, h.scope
        assert level != "project" or key in projects, h.scope
        assert set(h.events) <= set(EVENTS) and h.format in FORMATS, h.name
        assert h.url.startswith("https://"), h.url

    # Hand-offs name real tasks and stay inside one initiative (the API enforces the same).
    for (pk, t_pred), (sk, t_succ) in ds.cross_project_handoffs:
        assert t_pred in tasks[pk] and t_succ in tasks[sk]
        assert projects[pk].initiative_key == projects[sk].initiative_key

    for sc in ds.scenarios:
        assert projects[sc.project_key].initiative_key == sc.initiative_key
        names = set(tasks[sc.project_key])
        assert {n for n, _ in sc.duration_overrides} | set(sc.removed_tasks) <= names
        for added in sc.added_tasks:
            eng(added.assignee)
            assert added.after_task is None or added.after_task in names
        for alloc in sc.allocations:
            eng(alloc.engineer)
            assert alloc.project_key in projects
        for av in sc.availability:
            eng(av.engineer)
        assert {m.name for m in sc.milestone_pulls} <= {
            m.name for m in projects[sc.project_key].milestones
        }

    flagship = set(tasks[ds.flagship_key])
    assert ds.baseline_inflight_task in flagship
    assert {pr.task_name for pr in ds.pull_requests} <= flagship
    assert {name for _, _, name in ds.jira_task_keys} <= flagship

    # Leadership notes: authors log in, and each target is found by its (globally unique)
    # title inside the note's scope — the loader resolves targets by title.
    adrs = Counter(a.title for p in ds.projects for a in p.adrs)
    milestones = Counter(m.name for p in ds.projects for m in p.milestones)
    risks = Counter(r.title for p in ds.projects for r in p.risks)
    risks.update(r.title for i in ds.initiatives for r in i.risks)
    outcomes = Counter(o.statement for p in ds.projects for o in p.outcomes)
    outcomes.update(o.statement for i in ds.initiatives for o in i.outcomes)
    by_kind = {"decision": adrs, "milestone": milestones, "risk": risks, "outcome": outcomes}
    for note in ds.leadership_notes:
        assert note.author_email in users
        assert note.responder_email is None or note.responder_email in users
        scope = initiatives if note.scope_level == "initiative" else projects
        assert note.scope_key in scope
        if note.target_kind is not None:
            assert by_kind[note.target_kind][note.target_title] == 1, note.target_title


def test_every_dataset_reference_resolves():
    """The loader quietly skips names it cannot resolve (an unknown engineer, task, component or
    milestone just drops that row), so a typo in the declarative data would silently thin out
    the demo. Pin every cross-reference of every registered dataset instead."""
    assert seed.DATASETS
    for ds in seed.DATASETS.values():
        _check_references(ds)


@pytest.mark.asyncio
async def test_dataset_covers_the_org_model_and_every_persona(db_session):
    ds = seed.get_dataset()
    await seed.load_seed_data(db_session, set(), ds)

    # Org model (§R6): every initiative has owners and a team; every project one owner and a
    # pod; some people own several initiatives; some initiatives span several pods.
    assert all(i.leads and i.team_key for i in ds.initiatives)
    assert all(p.owner and p.pod for p in ds.projects)
    seats = Counter(name for i in ds.initiatives for name, _ in i.leads)
    assert {"Sarah Chen", "Oliver Grant", "Jakub Novak"} <= {n for n, c in seats.items() if c > 1}
    pods_of = {
        i.key: {p.pod for p in ds.projects if p.initiative_key == i.key} for i in ds.initiatives
    }
    assert {k for k, pods in pods_of.items() if len(pods) > 1} >= {"DELIVERY", "PEAK"}

    # Every access role and every persona function has a login, so each landing page has data.
    users = (await db_session.execute(select(User))).scalars().all()
    assert {u.role for u in users} == set(UserRole)
    assert {u.function for u in users} == set(UserFunction)
    leads = {u.function for u in users if u.role == UserRole.architect}
    assert {UserFunction.engineering, UserFunction.product, UserFunction.design} <= leads
    assert {u.full_name for u in users if u.function == UserFunction.leadership} == {
        "Elena Rossi", "Kwame Mensah",
    }

    # Every targeted leadership note resolved its target.
    notes = (await db_session.execute(select(LeadershipNote))).scalars().all()
    assert len(notes) == len(ds.leadership_notes)
    assert all(n.target_id is not None for n in notes if n.target_kind is not None)


def test_unknown_dataset_keys(monkeypatch):
    # An explicit unknown key is an error (the reseed endpoint turns it into a 400)...
    with pytest.raises(KeyError):
        seed.get_dataset("no-such-dataset")
    # ...but a stale DEMO_DATASET (e.g. from an older .env) falls back to the default instead
    # of breaking the login screen and the admin panel.
    monkeypatch.setattr(settings, "DEMO_DATASET", "no-such-dataset")
    assert seed.get_dataset().key == seed.DEFAULT_DATASET
    assert seed.demo_accounts()
