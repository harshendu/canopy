"""The queue, connected (C4) — docs/LEARNING_SUITE.md §6: distinctness by session, the story
template, an artifact's provenance and citations, a hand-off's pull request, QA cases that set
their criteria, and the profile on a claim."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.architecture import ArchitectureDecision
from app.models.base import ADRStatus, Provider, UserRole
from app.models.integration import Connection, PullRequest
from app.models.learning import ProjectRepository
from app.models.org import Team
from app.models.policy import StagePolicy
from app.models.project import Project, Task
from app.models.team import Engineer
from app.models.user import User
from app.models.work import TaskArtifact, WorkClaim
from app.services import (
    flow,
    ingest,
    policy_template,
    stage_policy,
    suite_vocabulary,
    traceability_service,
)
from app.services.stage_policy import ActorFact, CheckSpec, EvalContext, PolicyError, StageDef

API = "/api/v1"


# --------------------------------------------------------------------------- #
# Distinctness by session (§6.2), pure
# --------------------------------------------------------------------------- #


def _stage(**params: Any) -> StageDef:
    return StageDef(
        status_name="In Review", category="in_progress", position=2, worked_by="reviewer",
        enter_checks=[CheckSpec("distinct_actor", {"role": "implementer", **params}, "block")],
    )


def _claim_check(stage: StageDef, before: ActorFact, now: ActorFact) -> tuple[bool, str]:
    ctx = EvalContext(current=now, stage_actors={"implementer": before})
    result = stage_policy.evaluate(stage, ctx, phase="claim")
    return result.allowed, result.results[0].message


def test_distinct_actor_by_session_tells_one_persons_sessions_apart() -> None:
    by_session = _stage(by="session")
    built = ActorFact(agent_token_id=7, user_id=1, session_ref="sess-build")
    # The same person and token, another session: distinct by session, not by token.
    other = ActorFact(agent_token_id=7, user_id=1, session_ref="sess-review")
    assert _claim_check(by_session, built, other) == (
        True, "The same person as the implementer, in a separate session (as the sessions say)")
    assert _claim_check(_stage(), built, other) == (
        False, "The same token that did the implementer work")
    assert _claim_check(_stage(by="token"), built, other)[0] is False
    # The same session is never distinct.
    same = ActorFact(agent_token_id=7, user_id=1, session_ref="sess-build")
    assert _claim_check(by_session, built, same) == (
        False, "The same session that did the implementer work")
    # A reference missing on either side: the token rule decides, and says so.
    for before, now in ((built, ActorFact(7, 1)), (ActorFact(7, 1), other),
                        (ActorFact(7, 1), ActorFact(7, 1, "  "))):
        allowed, message = _claim_check(by_session, before, now)
        assert allowed is False
        assert "no session reference" in message and "token rule" in message
    # Another token, or another person, passes by either rule.
    assert _claim_check(by_session, built, ActorFact(8, 1, "sess-build")) == (
        True, "A different token than the implementer")
    assert _claim_check(_stage(), built, ActorFact(None, 2)) == (
        True, "A different person than the implementer")


def test_distinctness_says_how_distinct_two_actors_were() -> None:
    label = stage_policy.distinctness
    assert label(ActorFact(1, 1, "a"), ActorFact(2, 2, "a")) == ("person", "a different person")
    assert label(ActorFact(1, 1, "a"), ActorFact(2, 1, "a")) == ("token", "a different token")
    # A person's own session (no token) against their token is a different token too.
    assert label(ActorFact(None, 1), ActorFact(2, 1))[0] == "token"
    assert label(ActorFact(1, 1, "a"), ActorFact(1, 1, "b")) == (
        "session", "the same person, a separate session (as the sessions say)")
    assert label(ActorFact(1, 1, "a"), ActorFact(1, 1, "a")) == ("same", "the same session")
    assert label(ActorFact(1, 1), ActorFact(1, 1, "b"))[0] == "same"


def test_by_must_be_token_or_session() -> None:
    doc = {"check": "distinct_actor", "params": {"role": "implementer", "by": "session"}}
    assert stage_policy.parse_check(doc, "In Review").params["by"] == "session"
    with pytest.raises(PolicyError, match=r"must be token\|session"):
        stage_policy.parse_check({**doc, "params": {"role": "implementer", "by": "mood"}},
                                 "In Review")
    # distinct_issuer compares people: it takes no `by`.
    with pytest.raises(PolicyError, match="no parameter"):
        stage_policy.parse_check({"check": "distinct_issuer",
                                  "params": {"role": "implementer", "by": "session"}}, "QA")


# --------------------------------------------------------------------------- #
# The API: one person, one token, two sessions
# --------------------------------------------------------------------------- #


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login", data={"username": email,
                                                        "password": "secret123"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _mint(client: Any, headers: dict[str, str], **body: Any) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/agent-token", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class World:
    arch: dict[str, str]
    agent: dict[str, str]
    project_id: int
    connection_id: int


async def _world(client: Any, db: Any) -> World:
    """One person — an architect with an engineer record — and their one token."""
    arch = User(email="arch@e.com", full_name="Ari Arch", role=UserRole.architect,
                hashed_password=hash_password("secret123"))
    db.add(arch)
    await db.flush()
    project = Project(key="PAY", name="Payments")
    connection = Connection(provider=Provider.github, name="gh",
                            config={"owner": "acme", "repo": "payments"})
    db.add_all([Engineer(name="Ari Arch", email="arch@e.com", user_id=arch.id,
                         github_login="ari-gh"), project, connection])
    await db.commit()
    assert project.id is not None
    # The project's code lives in acme/payments: a hand-off may name its pull requests (§6.4).
    db.add(ProjectRepository(project_id=project.id, repo="acme/payments", is_primary=True))
    await db.commit()
    w = World()
    w.arch = await _login(client, "arch@e.com")
    w.agent = await _mint(client, w.arch, label="ari")
    assert project.id is not None and connection.id is not None
    w.project_id, w.connection_id = project.id, connection.id
    return w


async def _review_by(client: Any, w: World, by: str | None) -> None:
    """The built-in columns as the project's own, with In Review worked by a reviewer who must
    be distinct from the implementer (`by`, when given)."""
    wf = (await client.get(f"{API}/projects/{w.project_id}/workflow", headers=w.arch)).json()
    cols = [{"name": c["name"], "category": c["category"]} for c in wf["columns"]]
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow", json={"columns": cols},
                             headers=w.arch)
    assert saved.status_code == 200, saved.text
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    read = (await client.get(url, headers=w.arch)).json()
    policies = {c["status"]: c["policy"] for c in read["columns"] if c["policy"]}
    params: dict[str, Any] = {"role": "implementer", **({"by": by} if by else {})}
    policies["In Review"] = {
        "worked_by": "reviewer", "artifact": "review",
        "enter": {"checks": [
            {"check": "artifact", "params": {"kind": "handoff"}, "enforcement": "block"},
            {"check": "distinct_actor", "params": params, "enforcement": "block"},
        ]},
    }
    put = await client.put(url, json={"policies": policies}, headers=w.arch)
    assert put.status_code == 200, put.text


async def _built(client: Any, w: World, name: str = "Refund export") -> int:
    """A delegated task, claimed and handed off in the session `sess-build`."""
    task = (await client.post(f"{API}/tasks", json={
        "project_id": w.project_id, "name": name, "status": "To Do"}, headers=w.arch)).json()
    tid = int(task["id"])
    assert (await client.post(f"{API}/tasks/{tid}/delegation", json={"delegation": "agent"},
                              headers=w.arch)).status_code == 200
    await client.post(f"{API}/projects/{w.project_id}/agent-intake", json={"state": "on"},
                      headers=w.arch)
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}})
    assert claim.status_code == 200, claim.text
    cid = claim.json()["claim"]["id"]
    done = await client.post(f"{API}/work/claims/{cid}/submit", headers=w.agent,
                             json={"handoff": {"summary": "Built the export"}})
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "In Review"
    return tid


async def _claim_review(client: Any, w: World, tid: int, ref: str | None) -> Any:
    body: dict[str, Any] = {"role": "reviewer", "task_id": tid}
    if ref is not None:
        body["agent"] = {"session_ref": ref}
    return await client.post(f"{API}/work/claims", json=body, headers=w.agent)


@pytest.mark.asyncio
async def test_one_person_reviews_their_build_in_a_separate_session(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _built(client, w)

    # The queue tells the build's session from another, when the session names itself.
    queue = f"{API}/work/queue"
    same = (await client.get(queue, params={"role": "reviewer", "session_ref": "sess-build"},
                             headers=w.agent)).json()
    assert same["ready"] == [] and same["reasons"] == {"same_actor": 1}
    other = (await client.get(queue, params={"role": "reviewer", "session_ref": "sess-review"},
                              headers=w.agent)).json()
    assert [t["task_id"] for t in other["ready"]] == [tid]

    # A claim from the build's session is refused, and so is one that names no session: the
    # token rule decides, and the refusal says so.
    refused = await _claim_review(client, w, tid, "sess-build")
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["reasons"] == ["same_actor"]
    assert "same session" in refused.json()["detail"]["detail_text"]
    unnamed = await _claim_review(client, w, tid, None)
    assert unnamed.status_code == 409
    assert "token rule" in unnamed.json()["detail"]["detail_text"]

    # Another session of the same person and token reviews it.
    claim = await _claim_review(client, w, tid, "sess-review")
    assert claim.status_code == 200, claim.text
    cid = claim.json()["claim"]["id"]
    assert claim.json()["claim"]["session_ref"] == "sess-review"
    reviewed = await client.post(f"{API}/work/claims/{cid}/submit", headers=w.agent, json={
        "review": {"kind": "review", "verdict": "pass", "body": "Looks right"}})
    assert reviewed.status_code == 200, reviewed.text

    # The review shows how distinct its session was from the build's.
    execution = (await client.get(f"{API}/tasks/{tid}/execution", headers=w.arch)).json()
    review = next(a for a in execution["artifacts"] if a["kind"] == "review")
    assert review["distinct"]["level"] == "session"
    assert review["distinct"]["label"] == (
        "the same person, a separate session (as the sessions say)")
    assert review["distinct"]["role"] == "implementer"
    handoff = next(a for a in execution["artifacts"] if a["kind"] == "handoff")
    assert handoff["distinct"] is None and review["distinct"]["handoff_id"] == handoff["id"]
    listed = (await client.get(f"{API}/tasks/{tid}/artifacts", params={"kind": "review"},
                               headers=w.arch)).json()
    assert listed[0]["distinct"]["level"] == "session"
    one = (await client.get(f"{API}/artifacts/{review['id']}", headers=w.arch)).json()
    assert one["distinct"]["label"] == (
        "the same person, a separate session (as the sessions say)")


@pytest.mark.asyncio
async def test_the_execution_read_answers_readiness_for_the_session_asking(
    client: Any, db_session: Any
) -> None:
    """A task's execution read says why it is or isn't ready for each role; where a column
    tells sessions apart, it says so for the session asking (`session_ref`, as the queue
    takes it, and as canopy's plugin sends it from its own environment). Without one, the
    token rule decides, as a claim naming no session is decided."""
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _built(client, w)
    url = f"{API}/tasks/{tid}/execution"

    def reviewer(read: Any) -> tuple[bool, str | None]:
        assert read.status_code == 200, read.text
        verdict = read.json()["readiness"]["by_role"]["reviewer"]
        return verdict["ready"], verdict["reason"]

    assert reviewer(await client.get(url, params={"session_ref": "sess-build"},
                                     headers=w.agent)) == (False, "same_actor")
    assert reviewer(await client.get(url, params={"session_ref": "sess-review"},
                                     headers=w.agent))[0] is True
    assert reviewer(await client.get(url, params={"session_ref": "  "},
                                     headers=w.agent)) == (False, "same_actor")
    assert reviewer(await client.get(url, headers=w.agent)) == (False, "same_actor")
    # What the read says is what a claim from that session is answered.
    assert (await _claim_review(client, w, tid, "sess-build")).status_code == 409
    assert (await _claim_review(client, w, tid, "sess-review")).status_code == 200


@pytest.mark.asyncio
async def test_by_token_one_token_never_reviews_its_own_build(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _review_by(client, w, None)  # today's rule, the default
    tid = await _built(client, w)
    refused = await _claim_review(client, w, tid, "sess-review")
    assert refused.status_code == 409
    assert "same token" in refused.json()["detail"]["detail_text"]
    # A second token from Agent Setup is a different token.
    second = await _mint(client, w.arch, label="ari-review")
    claim = await client.post(f"{API}/work/claims", headers=second, json={
        "role": "reviewer", "task_id": tid})
    assert claim.status_code == 200, claim.text
    cid = claim.json()["claim"]["id"]
    await client.post(f"{API}/work/claims/{cid}/submit", headers=second, json={
        "review": {"kind": "review", "verdict": "pass"}})
    execution = (await client.get(f"{API}/tasks/{tid}/execution", headers=w.arch)).json()
    review = next(a for a in execution["artifacts"] if a["kind"] == "review")
    assert review["distinct"] == {
        "level": "token", "label": "a different token", "compared_with": "handoff",
        "handoff_id": review["distinct"]["handoff_id"], "role": "implementer", "kind": None,
        "artifact_id": None}


@pytest.mark.asyncio
async def test_a_token_at_its_limit_never_hands_one_role_anothers_claim(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _review_by(client, w, "session")
    tid = await _built(client, w)
    # The build's session takes the next story while another session wants the review.
    nxt = (await client.post(f"{API}/tasks", json={
        "project_id": w.project_id, "name": "Refund import", "status": "To Do"},
        headers=w.arch)).json()["id"]
    await client.post(f"{API}/tasks/{nxt}/delegation", json={"delegation": "agent"},
                      headers=w.arch)
    building = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "agent": {"session_ref": "sess-build"}})
    assert building.json()["claim"]["task_id"] == nxt
    # A retried implementer claim still gets its own claim back...
    again = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "agent": {"session_ref": "sess-build"}})
    assert again.json()["claim"]["id"] == building.json()["claim"]["id"]
    # ...but a reviewer's is refused rather than handed the implementer's claim.
    review = await _claim_review(client, w, tid, "sess-review")
    assert review.status_code == 409, review.text
    detail = review.json()["detail"]
    assert detail["code"] == "claim_limit" and detail["held_roles"] == ["implementer"]
    assert detail["claim_ids"] == [building.json()["claim"]["id"]]


# --------------------------------------------------------------------------- #
# The story template (§6.1)
# --------------------------------------------------------------------------- #


def test_the_story_template_is_valid_and_asks_for_another_session() -> None:
    chosen = stage_policy.template("feature-stories")
    columns, policies = chosen.build()
    assert [name for name, _ in columns] == [
        "Backlog", "Ready", "Build", "Review", "Verify", "Sign-off", "Done", "Cancelled"]
    defs = [flow.ColumnDef(name=n, category=c, position=i) for i, (n, c) in enumerate(columns)]
    pipeline = stage_policy.pipeline_from_policies(defs, policies)  # strict: every check exists
    assert pipeline.roles() == ["implementer", "reviewer", "qa"]
    build, review, verify = (pipeline.stage(n) for n in ("Build", "Review", "Verify"))
    assert build is not None and review is not None and verify is not None
    assert build.pulls_from == ["Ready"] and build.hands_off == "handoff"
    for stage in (review, verify):
        claim_checks = [c for c in stage.enter_checks
                        if c.check in stage_policy.CLAIM_TIME_CHECKS]
        assert [(c.check, dict(c.params)) for c in claim_checks] == [
            ("distinct_actor", {"role": "implementer", "by": "session"})]
        assert pipeline.rework_target(stage) is build  # a failed review or QA goes back to Build
    signoff = pipeline.stage("Sign-off")
    assert signoff is not None and signoff.worked_by == stage_policy.HUMAN
    assert signoff.decision is not None and signoff.decision.on_changes == "Build"
    assert {c.check for c in signoff.enter_checks} == {"verdict", "criteria_met"}
    # The default stays Appendix A's, and an unknown template is refused.
    assert stage_policy.template(None).key == "agentic-delivery"
    with pytest.raises(PolicyError, match="Unknown template"):
        stage_policy.template("waterfall")


def test_the_story_template_opens_review_and_verify_only() -> None:
    """Anyone with an engineer record may take a story's review and its checks (gap G-02); the
    agentic-delivery template keeps the default on every column."""
    _, stories = stage_policy.template("feature-stories").build()
    assert {n: d["claimants"] for n, d in stories.items() if "claimants" in d} == {
        "Review": {"also": "contributors"}, "Verify": {"also": "contributors"}}
    _, appendix_a = stage_policy.template("agentic-delivery").build()
    assert not [n for n, d in appendix_a.items() if "claimants" in d]


def test_cards_move_to_the_story_columns_by_what_their_column_was_for() -> None:
    chosen = stage_policy.template("feature-stories")
    columns, _ = chosen.build()
    appendix_a, _ = stage_policy.template("agentic-delivery").build()
    current = [flow.ColumnDef(name=n, category=c, position=i)
               for i, (n, c) in enumerate(appendix_a)]
    moves = policy_template.suggest_moves(current, columns, {}, chosen.slots)
    assert moves == {"In Progress": "Build", "In Review": "Review", "QA": "Verify"}
    # Without slots, Appendix A's names, as before.
    builtin = [flow.ColumnDef(name=n, category=c, position=i) for i, (n, c) in enumerate(
        [("To Do", flow.TODO), ("In Progress", flow.IN_PROGRESS), ("Done", flow.DONE)])]
    assert policy_template.suggest_moves(builtin, appendix_a, {}) == {"To Do": "Ready"}
    assert policy_template.suggest_moves(builtin, columns, {}, chosen.slots) == {
        "To Do": "Ready", "In Progress": "Build"}


async def _pr(client: Any, w: World, **fields: Any) -> None:
    pr = {"number": 7, "title": "PAY-1 Refund export", "state": "open", "head_sha": "abc",
          **fields}
    resp = await client.post(f"{API}/connectors/connections/{w.connection_id}/ingest/"
                             "pull-requests", json={"pull_requests": [pr]}, headers=w.arch)
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_one_person_takes_a_story_through_the_story_template(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tpl = f"{API}/projects/{w.project_id}/workflow/apply-template"
    await client.post(f"{API}/tasks", json={"project_id": w.project_id, "name": "Earlier",
                                            "status": "In Progress"}, headers=w.arch)
    preview = await client.post(tpl, json={"template": "feature-stories"}, headers=w.arch)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["template"] == "feature-stories" and body["applied"] is False
    assert [c["name"] for c in body["columns"]] == [
        "Backlog", "Ready", "Build", "Review", "Verify", "Sign-off", "Done", "Cancelled"]
    assert {(m["from_status"], m["to_status"]) for m in body["moves"]} >= {
        ("To Do", "Ready"), ("In Progress", "Build")}
    # Saving is a person's, and an unknown template is refused before anything is read.
    refused = await client.post(tpl, json={"template": "feature-stories", "dry_run": False},
                                headers=w.agent)
    assert refused.status_code == 403
    assert (await client.post(tpl, json={"template": "waterfall"},
                              headers=w.arch)).status_code == 422
    applied = (await client.post(tpl, json={"template": "feature-stories", "dry_run": False},
                                 headers=w.arch)).json()
    assert applied["applied"] is True
    assert applied["pipeline"]["roles"] == ["implementer", "reviewer", "qa"]
    wf = (await client.get(f"{API}/projects/{w.project_id}/workflow", headers=w.arch)).json()
    assert wf["name"] == "A feature's stories" and wf["wip_enforcement"] == "block"

    # One person, one token: the story is built in one session...
    task = (await client.post(f"{API}/tasks", json={
        "project_id": w.project_id, "name": "Refund export", "status": "Ready"},
        headers=w.arch)).json()
    tid = int(task["id"])
    assert task["key"] == "PAY-2"
    await client.post(f"{API}/tasks/{tid}/delegation", json={"delegation": "agent"},
                      headers=w.arch)
    await client.post(f"{API}/projects/{w.project_id}/agent-intake", json={"state": "on"},
                      headers=w.arch)
    build = {"role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}}
    claim = (await client.post(f"{API}/work/claims", json=build, headers=w.agent)).json()
    cid = claim["claim"]["id"]
    plan = (await client.post(f"{API}/work/claims/{cid}/artifacts", headers=w.agent, json={
        "kind": "plan", "body": "Export refunds as CSV",
        "data": {"approach": "Export refunds as CSV"}})).json()
    # No spec, and no agent-worked task done yet: a person approves the plan — here the one
    # person there is, since no one else may decide.
    assert plan["approval"]["required"] is True
    approved = await client.post(f"{API}/gates/{plan['approval']['gate_id']}/decide",
                                 json={"decision": "approve", "subject_revision": 1},
                                 headers=w.arch)
    assert approved.status_code == 200, approved.text
    cid = (await client.post(f"{API}/work/claims", json=build,
                             headers=w.agent)).json()["claim"]["id"]
    handoff = {"handoff": {"summary": "Refunds export as CSV"}}
    refused = await client.post(f"{API}/work/claims/{cid}/submit", json=handoff,
                                headers=w.agent)
    assert refused.status_code == 409, refused.text
    failed = {f["check"] for f in refused.json()["detail"]["evaluation"]["failures"]}
    assert failed == {"pr_linked"}
    await _pr(client, w, title="PAY-2 Refund export")
    moved = await client.post(f"{API}/work/claims/{cid}/submit", json=handoff,
                              headers=w.agent)
    assert moved.status_code == 200, moved.text
    assert moved.json()["moved_to"] == "Review"

    # ...reviewed and verified in others, never in the build's.
    def claim_as(role: str, ref: str) -> dict[str, Any]:
        return {"role": role, "task_id": tid, "agent": {"session_ref": ref}}

    same = await client.post(f"{API}/work/claims", json=claim_as("reviewer", "sess-build"),
                             headers=w.agent)
    assert same.status_code == 409
    rid = (await client.post(f"{API}/work/claims", json=claim_as("reviewer", "sess-review"),
                             headers=w.agent)).json()["claim"]["id"]
    reviewed = (await client.post(f"{API}/work/claims/{rid}/submit", headers=w.agent, json={
        "review": {"kind": "review", "verdict": "pass", "head_sha": "abc"}})).json()
    assert reviewed["moved_to"] == "Verify"
    qid = (await client.post(f"{API}/work/claims", json=claim_as("qa", "sess-verify"),
                             headers=w.agent)).json()["claim"]["id"]
    verified = (await client.post(f"{API}/work/claims/{qid}/submit", headers=w.agent, json={
        "review": {"kind": "qa_report", "verdict": "pass", "head_sha": "abc"}})).json()
    assert verified["moved_to"] == "Sign-off"
    gate = verified["gate"]
    assert gate["kind"] == "signoff" and gate["satisfied_by"] == ["canopy"]
    # The gate says how distinct the review and the QA were from the build.
    assert [(d["kind"], d["level"]) for d in gate["distinct"]] == [
        ("review", "session"), ("qa_report", "session")]

    # The person signs off; Done waits for the merge, which the sync sees.
    signed = await client.post(f"{API}/gates/{gate['id']}/decide",
                               json={"decision": "approve"}, headers=w.arch)
    assert signed.status_code == 200, signed.text
    await _pr(client, w, title="PAY-2 Refund export", state="closed", merged=True,
              merged_by="ari-gh")
    final = (await db_session.execute(select(Task).where(Task.id == tid))).scalar_one()
    await db_session.refresh(final)
    assert final.status == "Done"


@pytest.mark.asyncio
async def test_a_team_takes_the_story_template_for_its_shared_columns(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    admin = User(email="admin@e.com", role=UserRole.admin,
                 hashed_password=hash_password("secret123"))
    team = Team(key="PLAT", name="Platform")
    db_session.add_all([admin, team])
    await db_session.commit()
    adm = await _login(client, "admin@e.com")
    url = f"{API}/teams/{team.id}/workflow/apply-template"
    # A team's columns are its directors' and managers' (and an admin's) to change.
    assert (await client.post(url, json={"template": "feature-stories", "dry_run": False},
                              headers=w.arch)).status_code == 403
    preview = (await client.post(url, json={"template": "feature-stories"},
                                 headers=adm)).json()
    assert preview["template"] == "feature-stories" and preview["applied"] is False
    applied = (await client.post(url, json={"template": "feature-stories", "dry_run": False},
                                 headers=adm)).json()
    assert applied["applied"] is True
    wf = (await client.get(f"{API}/teams/{team.id}/workflow", headers=adm)).json()
    assert [c["name"] for c in wf["columns"]][2:5] == ["Build", "Review", "Verify"]
    rows = (await db_session.execute(select(StagePolicy))).scalars().all()  # the team's alone
    assert {r.status_name for r in rows} == {"Ready", "Build", "Review", "Verify", "Sign-off",
                                            "Done"}


# --------------------------------------------------------------------------- #
# Provenance and citations (§6.3)
# --------------------------------------------------------------------------- #

# The umbrella plan's Appendix A.4, with a key canopy does not know.
_PROVENANCE = {
    "suite": "0.23.0", "contract": "2.1",
    "profile": {"effort": "heavy", "kits": ["pythonic", "frontend"], "skipped": ["source:slack"],
                "waived": []},
    "reasoning": {"change-reviewer": "default", "finding-verifier": "high"},
    "cross_validation": {"blind_second_review": True, "verified": 6, "refuted": 2},
    "distinct": "session",
    "mood": "upbeat",
}


def test_provenance_keeps_the_suites_shape_and_drops_the_rest() -> None:
    kept = suite_vocabulary.check_provenance(_PROVENANCE)
    assert kept.problems == [] and kept.dropped == ["mood"]
    assert kept.provenance == {k: v for k, v in _PROVENANCE.items() if k != "mood"}
    # Tokens and numbers only: prose, a bad version or a negative count is a problem.
    bad = suite_vocabulary.check_provenance({
        "suite": "the latest", "profile": {"effort": "very heavy", "kits": ["a kit name"]},
        "reasoning": {"change-reviewer": "as much as it takes"},
        "cross_validation": {"blind_second_review": "yes", "verified": -1, "refuted": True},
    })
    assert len(bad.problems) == 7, bad.problems
    assert suite_vocabulary.check_provenance("heavy").problems == ["provenance: an object"]
    assert suite_vocabulary.check_provenance({"distinct": "x" * 5000}).problems == [
        "provenance: over 4 KB"]
    assert suite_vocabulary.check_provenance(None).provenance == {}


def test_provenance_keeps_the_run_packs_and_item_counts() -> None:
    raw = {"run": "2026-12-18-review-1a2b3c4d5e", "packs": ["pay.base", "tech.python"],
           "items": {"applied": 3, "violated": 1, "not_applicable": 0, "cited": 2, "unmarked": 5}}
    checked = suite_vocabulary.check_provenance(raw)
    assert (checked.provenance, checked.problems, checked.dropped) == (raw, [], [])


def test_provenance_refuses_a_malformed_run_packs_or_items() -> None:
    checked = suite_vocabulary.check_provenance({
        "run": "two words", "packs": ["x"] * 65,
        "items": {"cited": -1, "applied": True, "violated": 100_001}})
    assert len(checked.problems) == 5


def test_provenance_drops_an_unknown_item_count_and_names_it() -> None:
    checked = suite_vocabulary.check_provenance({"items": {"applied": 1, "guessed": 2}})
    assert checked.provenance == {"items": {"applied": 1}} and checked.dropped == ["items.guessed"]


def test_provenance_items_must_be_an_object() -> None:
    checked = suite_vocabulary.check_provenance({"items": [1, 2]})
    assert checked.problems == ["provenance.items: an object of counts"]


def test_citations_are_references_of_bounded_length() -> None:
    # canopy's own rules as suite 0.34.2 cites them (`DR:<key>`, a key with `_` and `.` too),
    # and as before (`[ORG:canopy.<project>.<slug>]`) where it does not know the key
    cited = suite_vocabulary.check_citations(
        ["[ORG:a1b2]", "ADR-0012", " ADR-0012 ", "PAY-F3:AC-1.2", "CTX:services/refunds/x.py",
         "DR:no_raw.sql", "[ORG:canopy.pay.no-raw-sql-7ea925]"])
    assert cited.problems == []
    assert cited.citations == ["[ORG:a1b2]", "ADR-0012", "PAY-F3:AC-1.2",
                               "CTX:services/refunds/x.py", "DR:no_raw.sql",
                               "[ORG:canopy.pay.no-raw-sql-7ea925]"]
    assert len(suite_vocabulary.check_citations(["", "x" * 301, "a\nb", 7]).problems) == 4
    assert suite_vocabulary.check_citations(["ADR-1"] * 101).problems == ["citations: at most 100"]
    assert suite_vocabulary.check_citations("ADR-1").problems == [
        "citations: a list of references"]


def test_a_review_names_a_decision_padded_or_not() -> None:
    adr12 = ArchitectureDecision(id=3, project_id=1, number=12, title="Vault")
    adr120 = ArchitectureDecision(id=4, project_id=1, number=120, title="Queue")
    mentions = traceability_service._mentions
    for named in (["ADR-0012"], ["ADR-12"], ["adr-0012: card data stays out"], ["adr 12"],
                  ["3"], ["#3"]):
        assert mentions(named, adr12), named
    for named in (["ADR-120"], ["ADR-1200"], ["ADR-1"], ["see ADR-12"], ["12"]):
        assert not mentions(named, adr12), named
    assert mentions(["ADR-120"], adr120) and not mentions(["ADR-0012"], adr120)


async def _connect(client: Any, db: Any) -> dict[str, str]:
    """An admin turns the learning-suite link on (the gate is on by default)."""
    db.add(User(email="admin@e.com", role=UserRole.admin,
                hashed_password=hash_password("secret123")))
    await db.commit()
    admin = await _login(client, "admin@e.com")
    await _mode(client, admin, "connected")
    return admin


async def _mode(client: Any, admin: dict[str, str], mode: str) -> None:
    resp = await client.put(f"{API}/admin/learning-suite", json={"mode": mode}, headers=admin)
    assert resp.status_code == 200, resp.text


async def _hand_off(client: Any, w: World, tid: int, handoff: dict[str, Any]) -> None:
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}})
    assert claim.status_code == 200, claim.text
    done = await client.post(f"{API}/work/claims/{claim.json()['claim']['id']}/submit",
                             headers=w.agent, json={"handoff": handoff})
    assert done.status_code == 200, done.text


async def _delegated(client: Any, w: World, name: str = "Refund export") -> int:
    task = (await client.post(f"{API}/tasks", json={
        "project_id": w.project_id, "name": name, "status": "To Do"}, headers=w.arch)).json()
    await client.post(f"{API}/tasks/{task['id']}/delegation", json={"delegation": "agent"},
                      headers=w.arch)
    await client.post(f"{API}/projects/{w.project_id}/agent-intake", json={"state": "on"},
                      headers=w.arch)
    return int(task["id"])


async def _artifacts(client: Any, w: World, tid: int) -> dict[str, dict[str, Any]]:
    execution = (await client.get(f"{API}/tasks/{tid}/execution", headers=w.arch)).json()
    return {a["kind"]: a for a in execution["artifacts"]}


@pytest.mark.asyncio
async def test_a_connected_session_records_provenance_and_citations(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _connect(client, db_session)
    await _review_by(client, w, "session")
    adr = ArchitectureDecision(project_id=w.project_id, number=12, title="Card data stays out",
                               status=ADRStatus.accepted)
    db_session.add(adr)
    await db_session.commit()
    tid = await _delegated(client, w)
    await client.patch(f"{API}/tasks/{tid}", json={"implements_adr_id": adr.id}, headers=w.arch)
    await _hand_off(client, w, tid, {"summary": "Built the export", "provenance": _PROVENANCE,
                                     "citations": ["ADR-0012", "CTX:services/refunds/x.py"]})

    # A bad shape is refused before anything is saved, and the claim stays the session's.
    rclaim = await _claim_review(client, w, tid, "sess-review")
    rid = rclaim.json()["claim"]["id"]
    refused = await client.post(f"{API}/work/claims/{rid}/submit", headers=w.agent, json={
        "review": {"kind": "review", "verdict": "pass",
                   "provenance": {"suite": "the latest"}}})
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "invalid_provenance"
    assert refused.json()["detail"]["problems"] == ["provenance.suite: a version such as 2.1"]
    reviewed = await client.post(f"{API}/work/claims/{rid}/submit", headers=w.agent, json={
        "review": {"kind": "review", "verdict": "pass", "checked": ["services/refunds/x.py"],
                   "provenance": {"suite": "0.23.0", "distinct": "session"},
                   "citations": ["ADR-12", "DR:migrations-reversible"]}})
    assert reviewed.status_code == 200, reviewed.text

    arts = await _artifacts(client, w, tid)
    handoff, review = arts["handoff"], arts["review"]
    assert handoff["data"]["provenance"] == {k: v for k, v in _PROVENANCE.items() if k != "mood"}
    assert handoff["data"]["citations"] == ["ADR-0012", "CTX:services/refunds/x.py"]
    assert review["data"]["provenance"] == {"suite": "0.23.0", "distinct": "session"}
    # The citations stay the suite's: `checked` is the session's own list, and the ledger
    # reads the citations while connected, so the review counts the decision it cites.
    assert review["data"]["checked"] == ["services/refunds/x.py"]
    assert review["data"]["citations"] == ["ADR-12", "DR:migrations-reversible"]
    trace = (await client.get(f"{API}/architecture/adrs/{adr.id}/traceability",
                              headers=w.arch)).json()
    assert [(r["artifact_id"], r["checked"]) for r in trace["reviews"]] == [(review["id"], True)]
    assert [(c["kind"], c["artifact_id"]) for c in trace["cited_by"]] == [
        ("handoff", handoff["id"]), ("review", review["id"])]


@pytest.mark.asyncio
async def test_standalone_canopy_neither_keeps_nor_shows_provenance(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tid = await _delegated(client, w)
    await _hand_off(client, w, tid, {"summary": "Built", "provenance": _PROVENANCE,
                                     "citations": ["ADR-0012"]})
    row = (await db_session.execute(
        select(TaskArtifact).where(TaskArtifact.task_id == tid))).scalar_one()
    assert "provenance" not in row.data and "citations" not in row.data
    assert row.data["summary"] == "Built"

    # Kept while connected, hidden while the link is off, shown again when it is back on.
    admin = await _connect(client, db_session)
    other = await _delegated(client, w, "Refund import")
    await _hand_off(client, w, other, {"summary": "Built", "provenance": {"suite": "0.23.0"}})
    assert (await _artifacts(client, w, other))["handoff"]["data"]["provenance"] == {
        "suite": "0.23.0"}
    await _mode(client, admin, "standalone")
    hidden = (await _artifacts(client, w, other))["handoff"]
    assert "provenance" not in hidden["data"] and hidden["data"]["summary"] == "Built"
    one = (await client.get(f"{API}/artifacts/{hidden['id']}", headers=w.arch)).json()
    assert "provenance" not in one["data"]
    await _mode(client, admin, "connected")
    assert (await _artifacts(client, w, other))["handoff"]["data"]["provenance"] == {
        "suite": "0.23.0"}
    # A person's own note in canopy keeps neither, connected or not.
    note = await client.post(f"{API}/tasks/{other}/artifacts", headers=w.arch, json={
        "kind": "note", "body": "Mind the currency", "data": {"provenance": {"suite": "1.0"}}})
    assert note.status_code == 200, note.text
    assert "provenance" not in note.json()["data"]


# --------------------------------------------------------------------------- #
# A hand-off's pull request (§6.4)
# --------------------------------------------------------------------------- #


def test_a_pull_requests_address_names_its_repository_and_number() -> None:
    parse = ingest.parse_pull_request_url
    found = parse(" https://GitHub.com/Acme/Payments/pull/41/files?w=1#diff ")
    assert found is not None
    assert (found.repo, found.number, found.url) == (
        "Acme/Payments", 41, "https://github.com/Acme/Payments/pull/41")
    enterprise = parse("https://git.example.com:8443/acme/payments/pull/7")
    assert enterprise is not None and enterprise.repo == "acme/payments"
    for other in ("https://github.com/acme/payments/issues/41",
                  "https://github.com/acme/payments/pull/0",
                  "https://github.com/acme/payments/pull/",
                  "javascript:alert(1)//github.com/acme/payments/pull/1",
                  "github.com/acme/payments/pull/41", "", None):
        assert parse(other) is None, other


async def _in_review(client: Any, w: World, checks: list[dict[str, Any]]) -> None:
    """The built-in columns as the project's own, with In Review's entry checks `checks`."""
    wf = (await client.get(f"{API}/projects/{w.project_id}/workflow", headers=w.arch)).json()
    cols = [{"name": c["name"], "category": c["category"]} for c in wf["columns"]]
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow", json={"columns": cols},
                             headers=w.arch)
    assert saved.status_code == 200, saved.text
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    read = (await client.get(url, headers=w.arch)).json()
    policies = {c["status"]: c["policy"] for c in read["columns"] if c["policy"]}
    policies["In Review"] = {"worked_by": "reviewer", "artifact": "review",
                             "enter": {"checks": checks}}
    put = await client.put(url, json={"policies": policies}, headers=w.arch)
    assert put.status_code == 200, put.text


async def _submit(client: Any, w: World, tid: int, handoff: dict[str, Any]) -> Any:
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "implementer", "task_id": tid, "agent": {"session_ref": "sess-build"}})
    assert claim.status_code == 200, claim.text
    return await client.post(f"{API}/work/claims/{claim.json()['claim']['id']}/submit",
                             headers=w.agent, json={"handoff": handoff})


async def _fresh(db: Any) -> Any:
    """The test's session, reading what the API has committed since: its transaction ends
    first, so a server database at repeatable read (MariaDB's default) takes a new snapshot."""
    await db.commit()
    db.expire_all()
    return db


async def _rows(db: Any) -> list[PullRequest]:
    db = await _fresh(db)
    return list((await db.execute(select(PullRequest).order_by(PullRequest.id))).scalars())


@pytest.mark.asyncio
async def test_a_hand_off_links_the_pull_request_it_names(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _in_review(client, w, [{"check": "pr_linked", "enforcement": "block"}])
    tid = await _delegated(client, w)
    refused = await _submit(client, w, tid, {"summary": "Built the export"})
    assert refused.status_code == 409
    assert "pr_link" not in refused.json()["detail"]

    # The hand-off names its pull request, which canopy has not seen: a row is made from the
    # address, its state unknown — enough for pr_linked, which reads no state.
    url = "https://github.com/Acme/Payments/pull/41/files"
    moved = await _submit(client, w, tid, {"summary": "Built the export", "pr_url": url,
                                           "branch": "refund-export"})
    assert moved.status_code == 200, moved.text
    body = moved.json()
    assert body["moved_to"] == "In Review"
    link = body["pr_link"]
    assert (link["linked"], link["created"], link["state"], link["repo"], link["number"]) == (
        True, True, "unknown", "Acme/Payments", 41)
    assert link["url"] == "https://github.com/Acme/Payments/pull/41"
    assert (link["kept"], link["link_basis"]) == (True, "named")
    assert link["message"] == (
        "Acme/Payments#41 is linked to the task on the hand-off's word; its state is unknown "
        "until the GitHub sync sees it. Its state counts once the sync finds PAY-1 in its title "
        "or branch.")
    assert body["claim"]["pr_url"] == link["url"] and body["claim"]["branch"] == "refund-export"
    # The row holds the address alone: the hand-off's branch is the session's text, not the
    # pull request's (the review of C4, §16.9).
    [row] = await _rows(db_session)
    assert (row.repo, row.number, row.state, row.task_id, row.head_branch, row.link_basis) == (
        "Acme/Payments", 41, "unknown", tid, None, "named")

    # The sync sees it later: the same row, in the source's spelling, still the task's — though
    # its title names no task, so still only on the hand-off's word.
    await _pr(client, w, number=41, title="Refund export", state="open", head_sha="f00")
    [row] = await _rows(db_session)
    assert (row.repo, row.state, row.task_id, row.head_sha, row.link_basis) == (
        "acme/payments", "open", tid, "f00", "named")
    # Once its title names the task, the sync's own match corroborates it.
    await _pr(client, w, number=41, title="PAY-1 Refund export", state="open", head_sha="f00")
    [row] = await _rows(db_session)
    assert (row.task_id, row.link_basis) == (tid, "keys")


@pytest.mark.asyncio
async def test_a_hand_off_never_takes_another_tasks_pull_request(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _in_review(client, w, [{"check": "pr_linked", "enforcement": "block"}])
    first = await _delegated(client, w)
    await _pr(client, w)  # #7, "PAY-1 Refund export": the sync links it to the first task
    second = await _delegated(client, w, "Refund import")
    taken = await _submit(client, w, second, {
        "summary": "Built the import", "pr_url": "https://github.com/acme/payments/pull/7"})
    assert taken.status_code == 409
    detail = taken.json()["detail"]
    assert detail["code"] == "checks_failed"
    assert (detail["pr_link"]["linked"], detail["pr_link"]["reason"],
            detail["pr_link"]["kept"]) == (False, "linked_elsewhere", False)
    nowhere = await _submit(client, w, second, {
        "summary": "Built the import", "pr_url": "https://github.com/acme/payments/issues/7"})
    assert nowhere.json()["detail"]["pr_link"]["reason"] == "not_a_pull_request"
    rows = await _rows(db_session)
    assert [(r.number, r.task_id) for r in rows] == [(7, first)]


@pytest.mark.asyncio
async def test_an_open_pull_request_waits_for_the_sync(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _in_review(client, w, [
        {"check": "pr_linked", "params": {"state": "open"}, "enforcement": "block"}])
    tid = await _delegated(client, w)
    url = "https://github.com/acme/payments/pull/9"
    # The dry run says what the hand-off would link, and writes nothing.
    params = {"to_status": "In Review", "with_handoff": "true", "pr_url": url}
    check = await client.get(f"{API}/tasks/{tid}/advance-check", headers=w.agent,
                             params=params)
    assert check.status_code == 200, check.text
    dry = check.json()
    assert dry["allowed"] is False
    assert [f["check"] for f in dry["failures"]] == ["pr_linked"]
    assert dry["failures"][0]["message"] == (
        "acme/payments#9 is linked on the hand-off's word: canopy reads its state once the sync "
        "matches it to the task by its key")
    # It says what would be linked, never that anything is.
    assert (dry["pr_link"]["linked"], dry["pr_link"]["created"], dry["pr_link"]["kept"]) == (
        True, True, False)
    would = ("acme/payments#9 would be linked to the task on the hand-off's word; its state is "
             "unknown until the GitHub sync sees it. Its state counts once the sync finds PAY-1 "
             "in its title or branch.")
    assert dry["pr_link"]["message"] == would
    assert await _rows(db_session) == []
    # The hand-off is refused alike, and the link it made is undone with everything else: its
    # answer says so.
    refused = await _submit(client, w, tid, {"summary": "Built", "pr_url": url})
    assert refused.status_code == 409
    undone = refused.json()["detail"]["pr_link"]
    assert (undone["state"], undone["kept"], undone["message"]) == ("unknown", False, would)
    assert await _rows(db_session) == []
    # Once the sync has seen it open, with the task's key in its title, the dry run and the
    # hand-off pass: an open state counts on the sync's own match, never on the hand-off's word.
    await _pr(client, w, number=9, title="PAY-1 Refund export", state="open")
    check = await client.get(f"{API}/tasks/{tid}/advance-check", headers=w.agent,
                             params=params)
    assert check.json()["allowed"] is True
    assert (check.json()["pr_link"]["created"], check.json()["pr_link"]["state"]) == (
        False, "open")
    moved = await _submit(client, w, tid, {"summary": "Built", "pr_url": url})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["pr_link"]["created"], moved.json()["pr_link"]["kept"]) == (
        False, True)
    assert moved.json()["pr_link"]["message"] == "acme/payments#9 is linked to the task."
    [row] = await _rows(db_session)
    assert (row.number, row.task_id) == (9, tid)


# --------------------------------------------------------------------------- #
# QA cases set their criteria (§6.5)
# --------------------------------------------------------------------------- #


async def _qa_columns(client: Any, w: World) -> None:
    """The built-in columns as the project's own: In Review worked by QA, and Done only for a
    task whose criteria are met or waived."""
    wf = (await client.get(f"{API}/projects/{w.project_id}/workflow", headers=w.arch)).json()
    cols = [{"name": c["name"], "category": c["category"]} for c in wf["columns"]]
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow", json={"columns": cols},
                             headers=w.arch)
    assert saved.status_code == 200, saved.text
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    read = (await client.get(url, headers=w.arch)).json()
    policies = {c["status"]: c["policy"] for c in read["columns"] if c["policy"]}
    policies["In Review"] = {"worked_by": "qa", "artifact": "qa_report", "enter": {"checks": [
        {"check": "artifact", "params": {"kind": "handoff"}, "enforcement": "block"}]}}
    policies["Done"] = {"enter": {"checks": [
        {"check": "criteria_met", "enforcement": "block"}]}}
    put = await client.put(url, json={"policies": policies}, headers=w.arch)
    assert put.status_code == 200, put.text


async def _story_with_criteria(client: Any, w: World, tid: int) -> dict[str, int]:
    """A spec whose story S-1 is the task's, with two criteria of its own, a feature-wide one
    and another story's: their ids by reference."""
    spec = await client.post(f"{API}/specs", json={
        "project_id": w.project_id, "title": "Refund export", "problem": "Refunds take a week"},
        headers=w.arch)
    assert spec.status_code == 201, spec.text
    sid = spec.json()["id"]
    mine = (await client.post(f"{API}/specs/{sid}/stories", json={
        "title": "Export refunds", "task_id": tid}, headers=w.arch)).json()
    other = (await client.post(f"{API}/specs/{sid}/stories", json={"title": "Email it"},
                               headers=w.arch)).json()
    ids: dict[str, int] = {}
    for text, story in (("Every refund is listed", mine["id"]),
                        ("Amounts keep their currency", mine["id"]),
                        ("Exports finish in a minute", None),
                        ("The email has the file", other["id"])):
        made = await client.post(f"{API}/specs/{sid}/criteria", json={
            "text": text, **({"story_id": story} if story else {})}, headers=w.arch)
        assert made.status_code == 201, made.text
        ids[made.json()["ref"]] = made.json()["id"]
    assert sorted(ids) == ["AC-0.1", "AC-1.1", "AC-1.2", "AC-2.1"]
    return ids


async def _claim_qa(client: Any, w: World, tid: int) -> int:
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": "qa", "task_id": tid, "agent": {"session_ref": "sess-verify"}})
    assert claim.status_code == 200, claim.text
    return int(claim.json()["claim"]["id"])


async def _qa(client: Any, w: World, qid: int, verdict: str, cases: list[dict[str, Any]]) -> Any:
    return await client.post(f"{API}/work/claims/{qid}/submit", headers=w.agent, json={
        "review": {"kind": "qa_report", "verdict": verdict, "cases": cases}})


async def _statuses(client: Any, w: World, ids: dict[str, int]) -> dict[str, str]:
    out: dict[str, str] = {}
    for ref, cid in ids.items():
        history = (await client.get(f"{API}/criteria/{cid}/history", headers=w.arch)).json()
        out[ref] = history["events"][-1]["to_status"] if history["events"] else "open"
    return out


@pytest.mark.asyncio
async def test_qa_cases_set_the_criteria_they_name(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _qa_columns(client, w)
    tid = await _delegated(client, w)
    ids = await _story_with_criteria(client, w, tid)
    await _hand_off(client, w, tid, {"summary": "Built the export"})
    qid = await _claim_qa(client, w, tid)

    # Another story's criterion is not this task's to verify: refused, nothing saved.
    refused = await _qa(client, w, qid, "pass", [
        {"criterion_id": ids["AC-1.1"], "result": "pass"},
        {"criterion_id": ids["AC-2.1"], "result": "pass"}])
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "invalid_criterion"
    assert refused.json()["detail"]["criterion_ids"] == [ids["AC-2.1"]]
    assert "qa_report" not in await _artifacts(client, w, tid)

    # A failed case makes its criterion unmet, a passed one met; skipped cases leave it be.
    failed = await _qa(client, w, qid, "fail", [
        {"criterion_id": ids["AC-1.1"], "result": "pass", "ref": "QA-1"},
        {"criterion_id": ids["AC-1.2"], "result": "fail", "ref": "QA-2",
         "steps": "Export a refund in euros", "expected": "EUR 12.00", "actual": "12.00"},
        {"criterion_id": ids["AC-0.1"], "result": "skipped"},
        {"steps": "A case for no criterion", "result": "pass"}])
    assert failed.status_code == 200, failed.text
    body = failed.json()
    assert body["moved_to"] == "In Progress"
    assert [(c["ref"], c["from_status"], c["to_status"], c["changed"])
            for c in body["criteria"]["updated"]] == [
        ("AC-1.1", "open", "met", True), ("AC-1.2", "open", "unmet", True)]
    assert [(c["ref"], c["reason"]) for c in body["criteria"]["skipped"]] == [
        ("AC-0.1", "skipped")]
    assert await _statuses(client, w, ids) == {
        "AC-1.1": "met", "AC-1.2": "unmet", "AC-0.1": "open", "AC-2.1": "open"}
    # The case's evidence and the claim are in the criterion's history.
    history = (await client.get(f"{API}/criteria/{ids['AC-1.2']}/history",
                                headers=w.arch)).json()
    [event] = history["events"]
    assert (event["source"], event["actor_kind"], event["claim_id"], event["case_refs"]) == (
        "qa_report", "agent", qid, ["QA-2"])
    assert event["evidence_note"] == (
        "QA report r1 on PAY-1: unmet\nCase: QA-2 · Steps: Export a refund in euros · "
        "Expected: EUR 12.00 · Actual: 12.00")


@pytest.mark.asyncio
async def test_a_waiver_stays_and_a_pass_must_agree_with_its_cases(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _qa_columns(client, w)
    tid = await _delegated(client, w)
    ids = await _story_with_criteria(client, w, tid)
    await _hand_off(client, w, tid, {"summary": "Built the export"})
    qid = await _claim_qa(client, w, tid)
    first = await _qa(client, w, qid, "fail", [
        {"criterion_id": ids["AC-1.1"], "result": "pass"},
        {"criterion_id": ids["AC-1.2"], "result": "fail", "actual": "12.00"}])
    assert first.status_code == 200, first.text
    # A person waives the currency criterion for now.
    waived = await client.post(f"{API}/criteria/{ids['AC-1.2']}/evidence",
                               json={"verdict": "waived", "evidence_note": "Euros only, for now"},
                               headers=w.arch)
    assert waived.status_code == 200, waived.text

    await _hand_off(client, w, tid, {"summary": "Fixed the amounts"})
    qid = await _claim_qa(client, w, tid)
    # A pass whose case failed would leave a criterion unmet, so Done refuses it, and nothing
    # the cases set is kept.
    disagree = await _qa(client, w, qid, "pass", [
        {"criterion_id": ids["AC-1.1"], "result": "fail", "actual": "One refund missing"}])
    assert disagree.status_code == 409, disagree.text
    detail = disagree.json()["detail"]
    assert [f["check"] for f in detail["evaluation"]["failures"]] == ["criteria_met"]
    assert [(c["ref"], c["to_status"], c["kept"]) for c in detail["criteria"]["updated"]] == [
        ("AC-1.1", "unmet", False)]
    assert detail["criteria"]["kept"] is False
    assert (await _statuses(client, w, ids))["AC-1.1"] == "met"
    # The waiver stays as the person left it, whatever a case says.
    passed = await _qa(client, w, qid, "pass", [
        {"criterion_id": ids["AC-1.1"], "result": "pass"},
        {"criterion_id": ids["AC-1.2"], "result": "fail"},
        {"criterion_id": ids["AC-0.1"], "result": "pass"}])
    assert passed.status_code == 200, passed.text
    body = passed.json()
    assert body["moved_to"] == "Done"
    assert [(c["ref"], c["from_status"], c["to_status"]) for c in body["criteria"]["updated"]] == [
        ("AC-1.1", "met", "met"), ("AC-0.1", "open", "met")]
    assert [(c["ref"], c["reason"]) for c in body["criteria"]["skipped"]] == [
        ("AC-1.2", "waived")]
    assert await _statuses(client, w, ids) == {
        "AC-1.1": "met", "AC-1.2": "waived", "AC-0.1": "met", "AC-2.1": "open"}


# --------------------------------------------------------------------------- #
# The profile on a claim (§6.6)
# --------------------------------------------------------------------------- #


async def _claim_as(client: Any, w: World, tid: int, role: str, ref: str) -> dict[str, Any]:
    claim = await client.post(f"{API}/work/claims", headers=w.agent, json={
        "role": role, "task_id": tid, "agent": {"session_ref": ref}})
    assert claim.status_code == 200, claim.text
    return dict(claim.json()["claim"])


async def _release(client: Any, w: World, cid: int) -> None:
    done = await client.post(f"{API}/work/claims/{cid}/release", headers=w.agent,
                             json={"reason": "done looking"})
    assert done.status_code == 200, done.text


@pytest.mark.asyncio
async def test_a_claim_keeps_the_profile_it_was_made_under(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _connect(client, db_session)
    await _review_by(client, w, "session")
    put = await client.put(f"{API}/projects/{w.project_id}/dev-profile", headers=w.arch, json={
        "effort": "heavy", "stages": {"review": "light"}, "kits": ["backend"]})
    assert put.status_code == 200, put.text

    # Each role's claim records the stage it works and that stage's effort.
    tid = await _delegated(client, w)
    build = await _claim_as(client, w, tid, "implementer", "sess-build")
    effective = {"effort": "heavy", "stages": {"review": "light"}, "kits": ["backend"]}
    assert build["profile"] == {"stage": "build", "effort": "heavy", "effective": effective,
                                "violations": []}
    done = await client.post(f"{API}/work/claims/{build['id']}/submit", headers=w.agent,
                             json={"handoff": {"summary": "Built the export"}})
    assert done.status_code == 200, done.text
    assert done.json()["claim"]["profile"]["stage"] == "build"
    review = await _claim_as(client, w, tid, "reviewer", "sess-review")
    assert (review["profile"]["stage"], review["profile"]["effort"]) == ("review", "light")
    await _release(client, w, review["id"])

    # A run below the floor shows on its claim: the task chose light before a person set the
    # project's floor at heavy (and dropped the project's light review, which it would refuse).
    audit = await _delegated(client, w, "Refund audit")
    light = await client.put(f"{API}/tasks/{audit}/dev-profile", headers=w.arch,
                             json={"effort": "light"})
    assert light.status_code == 200, light.text
    floor = await client.put(f"{API}/projects/{w.project_id}/dev-profile", headers=w.arch,
                             json={"minimum": "heavy", "stages": {}})
    assert floor.status_code == 200, floor.text
    below = await _claim_as(client, w, audit, "implementer", "sess-audit")
    assert below["profile"]["effort"] == "light"
    assert below["profile"]["effective"]["minimum"] == "heavy"
    assert below["profile"]["violations"] == [{
        "field": "effort", "stage": None, "value": "light", "floor": "heavy",
        "chosen_at": "task", "floor_at": "project"}]

    # Every read of a claim carries it.
    listed = (await client.get(f"{API}/work/claims", params={"task_id": audit},
                               headers=w.arch)).json()
    one = (await client.get(f"{API}/work/claims/{below['id']}", headers=w.arch)).json()
    execution = (await client.get(f"{API}/tasks/{audit}/execution", headers=w.arch)).json()
    agents = (await client.get(f"{API}/projects/{w.project_id}/agents",
                               headers=w.arch)).json()
    assert listed[0]["profile"] == one["profile"] == below["profile"]
    assert execution["active_claim"]["profile"] == below["profile"]
    assert [c["claim"]["profile"] for c in agents["working"]] == [below["profile"]]


@pytest.mark.asyncio
async def test_standalone_canopy_neither_keeps_nor_shows_a_claims_profile(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    admin = await _connect(client, db_session)
    put = await client.put(f"{API}/projects/{w.project_id}/dev-profile", headers=w.arch,
                           json={"effort": "heavy"})
    assert put.status_code == 200, put.text
    await _mode(client, admin, "standalone")
    tid = await _delegated(client, w)
    alone = await _claim_as(client, w, tid, "implementer", "sess-build")
    assert alone["profile"] is None
    row = await (await _fresh(db_session)).get(WorkClaim, alone["id"])
    assert row is not None and row.profile is None
    await _release(client, w, alone["id"])

    # Connected, the claim keeps it; back to standalone, every read hides it and the row
    # keeps it for when the link comes back.
    await _mode(client, admin, "connected")
    kept = await _claim_as(client, w, tid, "implementer", "sess-build-2")
    assert kept["profile"]["effort"] == "heavy"
    await _mode(client, admin, "standalone")
    one = (await client.get(f"{API}/work/claims/{kept['id']}", headers=w.arch)).json()
    execution = (await client.get(f"{API}/tasks/{tid}/execution", headers=w.arch)).json()
    assert one["profile"] is None
    assert [c["profile"] for c in execution["claims"]] == [None, None]
    row = await (await _fresh(db_session)).get(WorkClaim, kept["id"])
    assert row is not None and row.profile is not None and row.profile["effort"] == "heavy"
