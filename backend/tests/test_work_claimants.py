"""Who may claim a review or a QA report (docs/superpowers/specs/2026-12-22-high-gaps-design.md
§2.1 to §2.3): the per-column setting and who writes it, what it admits, what a refusal says, and
what a claim admitted by it may not do."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.policy import StagePolicy
from app.models.project import Project
from app.models.team import Engineer
from app.models.user import User

API = "/api/v1"

COLUMNS = [
    ("To Do", "todo"), ("In Progress", "in_progress"), ("In Review", "in_progress"),
    ("Sign-off", "in_progress"), ("Done", "done"), ("Cancelled", "cancelled"),
]
REVIEW: dict[str, Any] = {
    "worked_by": "reviewer",
    "enter": {"checks": [{"check": "artifact", "params": {"kind": "handoff"},
                          "enforcement": "block"}]},
}
POLICIES: dict[str, Any] = {
    "In Progress": {"worked_by": "implementer", "pulls_from": ["To Do"]},
    "In Review": REVIEW,
    "Sign-off": {"worked_by": "human"},
}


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
    """An architect (planner), a builder, a second engineer, a viewer with an engineer record
    and an engineer without one, over a project whose own board has a review column."""

    hdr: dict[str, dict[str, str]]
    agent: dict[str, dict[str, str]]
    engineer: dict[str, int]
    project_id: int


PEOPLE = {
    "arch": ("Ari Arch", UserRole.architect, True),
    "eli": ("Eli Eng", UserRole.engineer, True),
    "rae": ("Rae Reviewer", UserRole.engineer, True),
    "vee": ("Vee Viewer", UserRole.viewer, True),
    "nel": ("Nel Nobody", UserRole.engineer, False),
}


async def _world(client: Any, db: Any) -> World:
    users: dict[str, User] = {}
    for key, (name, role, _) in PEOPLE.items():
        users[key] = User(email=f"{key}@e.com", full_name=name, role=role,
                          hashed_password=hash_password("secret123"))
    db.add_all(list(users.values()))
    await db.flush()
    engineers = {
        key: Engineer(name=name, user_id=users[key].id)
        for key, (name, _, has_record) in PEOPLE.items() if has_record
    }
    project = Project(key="PAY", name="Payments")
    db.add_all([*engineers.values(), project])
    await db.commit()
    w = World()
    assert project.id is not None
    w.project_id = project.id
    w.engineer = {key: int(e.id or 0) for key, e in engineers.items()}
    w.hdr = {key: await _login(client, f"{key}@e.com") for key in PEOPLE}
    w.agent = {key: await _mint(client, w.hdr[key], label=f"{key}-session")
               for key in PEOPLE if PEOPLE[key][1] != UserRole.viewer}
    columns = await client.put(f"{API}/projects/{w.project_id}/workflow", headers=w.hdr["arch"],
                               json={"columns": [{"name": n, "category": c} for n, c in COLUMNS]})
    assert columns.status_code == 200, columns.text
    await _policies(client, w, POLICIES)
    intake = await client.post(f"{API}/projects/{w.project_id}/agent-intake",
                               headers=w.hdr["arch"], json={"state": "on"})
    assert intake.status_code == 200, intake.text
    return w


def _url(w: World) -> str:
    return f"{API}/projects/{w.project_id}/workflow/policy"


async def _policies(client: Any, w: World, policies: dict[str, Any]) -> Any:
    resp = await client.put(_url(w), json={"policies": policies}, headers=w.hdr["arch"])
    assert resp.status_code == 200, resp.text
    return resp


async def _widen(client: Any, w: World, claimants: dict[str, Any] | None,
                 column: str = "In Review") -> None:
    doc = {**POLICIES[column], **({"claimants": claimants} if claimants is not None else {})}
    await _policies(client, w, {**POLICIES, column: doc})


async def _task(client: Any, w: World, name: str, assignee: str | None = "eli") -> int:
    resp = await client.post(f"{API}/tasks", headers=w.hdr["arch"], json={
        "project_id": w.project_id, "name": name, "status": "To Do",
        "assignee_engineer_id": w.engineer[assignee] if assignee else None})
    assert resp.status_code == 201, resp.text
    tid = int(resp.json()["id"])
    delegated = await client.post(f"{API}/tasks/{tid}/delegation", json={"delegation": "agent"},
                                  headers=w.hdr["arch"])
    assert delegated.status_code == 200, delegated.text
    return tid


async def _claim(client: Any, headers: dict[str, str], role: str = "reviewer",
                 task_id: int | None = None, **body: Any) -> Any:
    payload: dict[str, Any] = {"role": role, **body}
    if task_id is not None:
        payload["task_id"] = task_id
    return await client.post(f"{API}/work/claims", json=payload, headers=headers)


async def _submit(client: Any, headers: dict[str, str], claim_id: int, **body: Any) -> Any:
    return await client.post(f"{API}/work/claims/{claim_id}/submit", json=body, headers=headers)


async def _built(client: Any, w: World, name: str = "Refunds", by: str = "eli") -> int:
    """A task assigned to `by`, built by their session and waiting in the review column."""
    tid = await _task(client, w, name, assignee=by)
    claim = await _claim(client, w.agent[by], "implementer", tid)
    assert claim.status_code == 200, claim.text
    done = await _submit(client, w.agent[by], claim.json()["claim"]["id"],
                         handoff={"summary": f"{name} done"})
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "In Review"
    return tid


PASS = {"review": {"kind": "review", "verdict": "pass"}}


async def _stored(client: Any, w: World) -> dict[str, Any]:
    read = await client.get(_url(w), headers=w.hdr["arch"])
    assert read.status_code == 200, read.text
    return {c["status"]: (c["policy"] or {}).get("claimants") for c in read.json()["columns"]}


# --------------------------------------------------------------------------- #
# Stored: the policy routes (C1.2)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_setting_survives_put_get_rename_and_mirrored_binding(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    named = {"also": "engineers", "engineer_ids": [w.engineer["rae"], w.engineer["eli"]]}
    await _widen(client, w, named)
    assert (await _stored(client, w))["In Review"] == named
    # Saving back what was read keeps it.
    read = (await client.get(_url(w), headers=w.hdr["arch"])).json()
    again = {c["status"]: c["policy"] for c in read["columns"] if c["policy"]}
    await _policies(client, w, again)
    assert (await _stored(client, w))["In Review"] == named

    renamed = [{"name": "Code Review" if n == "In Review" else n, "category": c,
                "previous_name": n} for n, c in COLUMNS]
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow", headers=w.hdr["arch"],
                             json={"columns": renamed})
    assert saved.status_code == 200, saved.text
    assert (await _stored(client, w))["Code Review"] == named

    from app.models.base import Provider
    from app.models.integration import Connection, TrackerBinding
    from tests.test_work_mirrored import STATUSES, _Tracker

    mirrored = Project(key="SHOP", name="Shop", tracking_mode="mirrored")
    connection = Connection(provider=Provider.jira, name="jira", config={})
    db_session.add_all([mirrored, connection])
    await db_session.flush()
    assert mirrored.id is not None and connection.id is not None
    db_session.add(TrackerBinding(
        connection_id=connection.id, provider=Provider.jira, target_type="project",
        target_id=mirrored.id, scope={"project_key": "SHOP"}, status_map=STATUSES))
    await db_session.commit()
    await _Tracker(db_session, connection, mirrored.id).show("SHOP-1", "To Do")
    url = f"{API}/projects/{mirrored.id}/workflow/policy"
    put = await client.put(url, headers=w.hdr["arch"], json={"policies": {
        "In Review": {"worked_by": "reviewer", "claimants": {"also": "contributors"}}}})
    assert put.status_code == 200, put.text
    assert put.json()["scope"] == "tracker"
    stage = next(c for c in (await client.get(url, headers=w.hdr["arch"])).json()["columns"]
                 if c["status"] == "In Review")
    assert stage["policy"]["claimants"] == {"also": "contributors"}
    await db_session.commit()
    row = (await db_session.execute(select(StagePolicy).where(
        StagePolicy.owner_type == "binding"))).scalar_one()
    assert row.claimants == {"also": "contributors"}


@pytest.mark.asyncio
async def test_agent_token_cannot_write_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    doc = {**POLICIES, "In Review": {**REVIEW, "claimants": {"also": "contributors"}}}
    refused = await client.put(_url(w), json={"policies": doc}, headers=w.agent["arch"])
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "human_only"
    assert (await _stored(client, w))["In Review"] is None


@pytest.mark.asyncio
async def test_unknown_engineer_422(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "contributors"})
    bad = await client.put(_url(w), headers=w.hdr["arch"], json={"policies": {
        **POLICIES, "In Review": {**REVIEW, "claimants": {
            "also": "engineers", "engineer_ids": [w.engineer["rae"], 99]}}}})
    assert bad.status_code == 422, bad.text
    assert bad.json()["detail"] == {"code": "policy_invalid", "message": "No such engineer: 99",
                                    "column": "In Review"}
    assert (await _stored(client, w))["In Review"] == {"also": "contributors"}  # nothing saved


@pytest.mark.asyncio
async def test_deleting_an_engineer_drops_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    extra = []
    for name in ("Uma", "Vic"):
        resp = await client.post(f"{API}/team/engineers", json={"name": name},
                                 headers=w.hdr["arch"])
        assert resp.status_code == 201, resp.text
        extra.append(resp.json()["id"])
    qa = {"worked_by": "qa", "claimants": {"also": "engineers", "engineer_ids": [extra[0]]}}
    await _policies(client, w, {
        **POLICIES, "In Review": {**REVIEW, "claimants": {
            "also": "engineers", "engineer_ids": extra}}, "Sign-off": qa})
    assert (await client.delete(f"{API}/team/engineers/{extra[0]}",
                                headers=w.hdr["arch"])).status_code == 204
    stored = await _stored(client, w)
    assert stored["In Review"] == {"also": "engineers", "engineer_ids": [extra[1]]}
    assert stored["Sign-off"] is None  # an empty list is the default again
    await db_session.commit()
    rows = (await db_session.execute(
        select(StagePolicy).order_by(col(StagePolicy.id)))).scalars().all()
    assert {r.status_name: r.claimants for r in rows}["Sign-off"] is None
    # A `contributors` setting names nobody, so deleting an engineer leaves it.
    await _widen(client, w, {"also": "contributors"})
    assert (await client.delete(f"{API}/team/engineers/{extra[1]}",
                                headers=w.hdr["arch"])).status_code == 204
    assert (await _stored(client, w))["In Review"] == {"also": "contributors"}


@pytest.mark.asyncio
async def test_applying_a_template_resets_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "contributors"})
    applied = await client.post(f"{API}/projects/{w.project_id}/workflow/apply-template",
                                headers=w.hdr["arch"], json={"dry_run": False})
    assert applied.status_code == 200, applied.text
    stored = await _stored(client, w)
    assert "In Review" in stored and set(stored.values()) == {None}


@pytest.mark.asyncio
async def test_the_story_template_lets_another_engineer_take_the_review_not_the_build(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    other = Project(key="OLD", name="Older")  # a project whose policies are already stored
    db_session.add(other)
    await db_session.commit()
    old = World()
    old.hdr, old.project_id = w.hdr, int(other.id or 0)
    await client.put(f"{API}/projects/{old.project_id}/workflow", headers=w.hdr["arch"],
                     json={"columns": [{"name": n, "category": c} for n, c in COLUMNS]})
    await _policies(client, old, POLICIES)
    before = await _stored(client, old)
    applied = await client.post(f"{API}/projects/{w.project_id}/workflow/apply-template",
                                headers=w.hdr["arch"],
                                json={"template": "feature-stories", "dry_run": False})
    assert applied.status_code == 200, applied.text
    assert await _stored(client, old) == before
    assert {k for k, v in (await _stored(client, w)).items() if v} == {"Review", "Verify"}

    async def standing(status: str) -> int:
        made = await client.post(f"{API}/tasks", headers=w.hdr["arch"], json={
            "project_id": w.project_id, "name": f"At {status}", "status": status,
            "assignee_engineer_id": w.engineer["eli"]})
        assert made.status_code == 201, made.text
        await client.post(f"{API}/tasks/{made.json()['id']}/delegation", headers=w.hdr["arch"],
                          json={"delegation": "agent"})
        return int(made.json()["id"])

    build = await _claim(client, w.agent["rae"], "implementer", await standing("Build"))
    assert build.status_code == 409 and build.json()["detail"]["reasons"] == ["not_permitted"]
    review = await _claim(client, w.agent["rae"], "reviewer", await standing("Review"))
    assert review.status_code == 200, review.text


# --------------------------------------------------------------------------- #
# Admitted (C1.3)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_second_engineer_reviews_after_opt_in_and_assignee_is_unchanged(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tid = await _built(client, w)
    refused = await _claim(client, w.agent["rae"], task_id=tid)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["reasons"] == ["not_permitted"]
    queue = (await client.get(f"{API}/work/queue?role=reviewer", headers=w.agent["rae"])).json()
    assert queue["ready"] == [] and queue["reasons"] == {"not_permitted": 1}

    await _widen(client, w, {"also": "contributors"})
    queue = (await client.get(f"{API}/work/queue?role=reviewer", headers=w.agent["rae"])).json()
    assert [r["task_id"] for r in queue["ready"]] == [tid]
    # Viewers and people with no engineer record are still not admitted.
    nel = (await client.get(f"{API}/work/queue?role=reviewer", headers=w.agent["nel"])).json()
    assert nel["ready"] == [] and nel["reasons"] == {"not_permitted": 1}
    assert (await _claim(client, w.hdr["vee"], task_id=tid)).status_code == 403
    execution = (await client.get(f"{API}/tasks/{tid}/execution", headers=w.hdr["vee"])).json()
    assert execution["readiness"]["by_role"]["reviewer"]["reason"] == "not_permitted"

    claim = await _claim(client, w.agent["rae"], task_id=tid)
    assert claim.status_code == 200, claim.text
    done = await _submit(client, w.agent["rae"], claim.json()["claim"]["id"], **PASS)
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "Sign-off"
    assert done.json()["task"]["assignee_engineer_id"] == w.engineer["eli"]


@pytest.mark.asyncio
async def test_a_named_engineer_reviews_and_others_do_not(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "engineers", "engineer_ids": [w.engineer["rae"]]})
    tid = await _built(client, w)
    mine = await _claim(client, w.agent["rae"], task_id=tid)
    assert mine.status_code == 200, mine.text
    assert (await _submit(client, w.agent["rae"], mine.json()["claim"]["id"],
                          **PASS)).status_code == 200
    other = await _built(client, w, "Exports")
    await _widen(client, w, {"also": "engineers", "engineer_ids": [w.engineer["vee"]]})
    refused = await _claim(client, w.agent["rae"], task_id=other)
    assert refused.status_code == 409
    assert refused.json()["detail"]["reasons"] == ["not_permitted"]


@pytest.mark.asyncio
async def test_the_engineer_list_marks_a_viewers_record(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    listed = (await client.get(f"{API}/team/engineers", headers=w.hdr["rae"])).json()
    marks = {e["id"]: e["viewer"] for e in listed}
    assert marks[w.engineer["vee"]] is True
    assert marks[w.engineer["rae"]] is False


@pytest.mark.asyncio
async def test_the_task_panel_says_who_may_delegate(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    built = await _built(client, w)
    for who, may in (("arch", True), ("eli", True), ("rae", False), ("vee", False)):
        seen = (await client.get(f"{API}/tasks/{built}/execution", headers=w.hdr[who])).json()
        assert seen["may_manage"] is may, who


@pytest.mark.asyncio
async def test_narrowing_leaves_a_held_claim(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    tid, claim = await _admitted_review(client, w)
    await _widen(client, w, None)
    held = await _claim(client, w.agent["rae"], task_id=tid)
    assert held.status_code == 200 and held.json()["claim"]["id"] == claim, held.text
    beat = await client.post(f"{API}/work/claims/{claim}/heartbeat", json={},
                             headers=w.agent["rae"])
    assert beat.status_code == 200 and beat.json()["directive"] == "continue", beat.text
    done = await _submit(client, w.agent["rae"], claim, **PASS)
    assert done.status_code == 200, done.text
    # The next one is refused again.
    other = await _built(client, w, "Exports")
    assert (await _claim(client, w.agent["rae"], task_id=other)).status_code == 409


@pytest.mark.asyncio
async def test_distinct_actor_still_refuses_the_builder(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    distinct = {"check": "distinct_actor", "params": {"role": "implementer"}}
    await _policies(client, w, {**POLICIES, "In Review": {
        "worked_by": "reviewer", "claimants": {"also": "contributors"},
        "enter": {"checks": [*REVIEW["enter"]["checks"], distinct]}}})
    tid = await _built(client, w)
    # The task is handed to someone else: the builder is now admitted by the setting alone.
    moved = await client.patch(f"{API}/tasks/{tid}", headers=w.hdr["arch"],
                               json={"assignee_engineer_id": w.engineer["rae"]})
    assert moved.status_code == 200, moved.text
    refused = await _claim(client, w.agent["eli"], task_id=tid)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["reasons"] == ["same_actor"]


async def _review_distinct(
    client: Any, w: World, check: str = "distinct_actor", enforcement: str = "block",
    **params: Any,
) -> None:
    """In Review open to contributors, to be worked by another actor than the implementers."""
    distinct = {"check": check, "params": {"role": "implementer", **params},
                "enforcement": enforcement}
    await _policies(client, w, {**POLICIES, "In Review": {
        "worked_by": "reviewer", "claimants": {"also": "contributors"},
        "enter": {"checks": [*REVIEW["enter"]["checks"], distinct]}}})


async def _rebuilt_by_rae(client: Any, w: World) -> int:
    """Eli builds, the architect's session sends it back, Rae rebuilds and hands off."""
    tid = await _built(client, w)
    review = await _claim(client, w.agent["arch"], task_id=tid)
    assert review.status_code == 200, review.text
    back = await _submit(client, w.agent["arch"], review.json()["claim"]["id"],
                         review={"kind": "review", "verdict": "fail", "body": "Not yet"})
    assert back.status_code == 200, back.text
    moved = await client.patch(f"{API}/tasks/{tid}", headers=w.hdr["arch"],
                               json={"assignee_engineer_id": w.engineer["rae"]})
    assert moved.status_code == 200, moved.text
    again = await _claim(client, w.agent["rae"], "implementer", tid)
    assert again.status_code == 200, again.text
    done = await _submit(client, w.agent["rae"], again.json()["claim"]["id"],
                         handoff={"summary": "Rebuilt"})
    assert done.status_code == 200 and done.json()["moved_to"] == "In Review", done.text
    return tid


@pytest.mark.asyncio
@pytest.mark.parametrize(("check", "who"), [
    ("distinct_actor", "A person or an agent token that handed off none"),
    ("distinct_issuer", "Only a person who handed off none"),
])
async def test_an_earlier_builder_cannot_review_after_another_rebuilds(
    client: Any, db_session: Any, check: str, who: str
) -> None:
    """The first builder's code is still in the work after someone else hands it off again, so
    they are not distinct; the refusal says who can claim it, and somebody can."""
    w = await _world(client, db_session)
    await _review_distinct(client, w, check)
    tid = await _rebuilt_by_rae(client, w)
    for builder in ("eli", "rae"):
        refused = await _claim(client, w.agent[builder], task_id=tid)
        assert refused.status_code == 409, (builder, refused.text)
        detail = refused.json()["detail"]
        assert detail["reasons"] == ["same_actor"]
        assert who in detail["detail_text"], detail
    if check == "distinct_actor":  # another token of the first builder's is distinct by token
        second = await _mint(client, w.hdr["eli"], label="eli-review")
        assert (await _claim(client, second, task_id=tid)).status_code == 200
    else:
        assert "a planner can change the column's check" in detail["detail_text"]
        assert (await _claim(client, w.agent["arch"], task_id=tid)).status_code == 200


@pytest.mark.asyncio
async def test_a_review_shows_the_weakest_distinctness_over_every_hand_off(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _review_distinct(client, w, enforcement="warn")
    tid = await _rebuilt_by_rae(client, w)
    claim = await _claim(client, w.agent["eli"], task_id=tid)
    assert claim.status_code == 200, claim.text
    done = await _submit(client, w.agent["eli"], claim.json()["claim"]["id"], **PASS)
    assert done.status_code == 200, done.text
    artifacts = (await client.get(f"{API}/tasks/{tid}/artifacts",
                                  headers=w.hdr["arch"])).json()
    handoffs = sorted(a["id"] for a in artifacts if a["kind"] == "handoff")
    first, second = sorted((a for a in artifacts if a["kind"] == "review"),
                           key=lambda a: int(a["id"]))
    assert first["distinct"]["level"] == "person"  # the architect's, before the rebuild
    assert first["distinct"]["handoff_id"] == handoffs[0]
    assert second["distinct"]["level"] == "same"
    assert second["distinct"]["handoff_id"] == handoffs[-1]
    assert set(second["distinct"]) == set(first["distinct"])


@pytest.mark.asyncio
async def test_a_builder_whose_hand_off_a_person_approved_cannot_review_it(
    client: Any, db_session: Any
) -> None:
    """A hand-off held by an approval ends its claim `gated`, not `advanced`; it is the build
    all the same."""
    w = await _world(client, db_session)
    distinct = {"check": "distinct_actor", "params": {"role": "implementer"}}
    await _policies(client, w, {
        **POLICIES,
        "In Progress": {**POLICIES["In Progress"], "checkpoints": {
            "handoff": {"approval_when": ["always"]}}},
        "In Review": {"worked_by": "reviewer", "claimants": {"also": "contributors"},
                      "enter": {"checks": [*REVIEW["enter"]["checks"], distinct]}},
    })
    tid = await _task(client, w, "Refunds")
    claim = await _claim(client, w.agent["eli"], "implementer", tid)
    held = await _submit(client, w.agent["eli"], claim.json()["claim"]["id"],
                         handoff={"summary": "Done"})
    assert held.status_code == 200, held.text
    gate = held.json()["gate"]
    assert gate is not None and gate["kind"] == "handoff_approval"
    decided = await client.post(f"{API}/gates/{gate['id']}/decide", headers=w.hdr["arch"],
                                json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    refused = await _claim(client, w.agent["eli"], task_id=tid)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["reasons"] == ["same_actor"]
    assert (await _claim(client, w.agent["rae"], task_id=tid)).status_code == 200


@pytest.mark.asyncio
async def test_ready_work_is_unchanged(client: Any, db_session: Any) -> None:
    from app.services.agent_flow_service import ready_work

    w = await _world(client, db_session)
    tid = await _built(client, w)

    async def ready() -> list[tuple[int, str]]:
        await db_session.commit()
        rows = await ready_work(db_session, [w.project_id])
        return [(r.task_id, r.role) for r in rows]

    before = await ready()
    assert [t for t, _ in before] == [tid]
    await _widen(client, w, {"also": "contributors"})
    assert await ready() == before


@pytest.mark.asyncio
async def test_next_ready_offers_admitted_reviews_only_within_token_roles_and_projects(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    other = Project(key="OTH", name="Other")
    db_session.add(other)
    await db_session.commit()
    implementer = await _mint(client, w.hdr["rae"], label="rae-impl", roles=["implementer"])
    elsewhere = await _mint(client, w.hdr["rae"], label="rae-oth", project_ids=[other.id])
    reviewer = await _mint(client, w.hdr["rae"], label="rae-rev", roles=["reviewer"])
    tid = await _built(client, w)

    # By default nobody else's runner picks it up.
    none = await _claim(client, reviewer)
    assert none.status_code == 200 and none.json()["claim"] is None
    assert none.json()["reasons"] == {"not_permitted": 1}

    await _widen(client, w, {"also": "contributors"})
    refused = await _claim(client, implementer)
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "role_not_allowed"
    assert (await _claim(client, implementer, "implementer")).json()["claim"] is None
    assert (await _claim(client, elsewhere)).json()["claim"] is None
    queue = (await client.get(f"{API}/work/queue?role=reviewer", headers=elsewhere)).json()
    assert queue["ready"] == []
    # Nothing was claimed by either, so nothing counts toward parking the task.
    assert [c["role"] for c in (await client.get(
        f"{API}/work/claims?task_id={tid}", headers=w.hdr["arch"])).json()] == ["implementer"]
    taken = await _claim(client, reviewer)
    assert taken.json()["claim"]["task_id"] == tid, taken.text


# --------------------------------------------------------------------------- #
# The refusal says who may (C1.4)
# --------------------------------------------------------------------------- #

BUILD = "Assigned to {a}: only they or a project planner ({p}) can claim it."
DEFAULT = "Assigned to {a}: only they or a planner ({p}) can claim it. {w}"
NAMED = "Assigned to {a}: only they, a planner ({p}) or the engineers named for {c} can claim it."
CONTRIBUTORS = ("Assigned to {a}: they, a planner or anyone with an engineer record (not a viewer) "
                "can claim it.")
PROJECT_W = "A planner can widen this: Agents > Pipeline > {c} > Who may claim."
TEAM_W = "A director or manager of the team can widen it on {c}."
TEMPLATE_W = "An admin can widen it on {c}."


async def _refusal(client: Any, headers: dict[str, str], tid: int, role: str = "reviewer") -> str:
    """The `{detail}` a claim is refused with, checked in every place it is said."""
    refused = await _claim(client, headers, role, tid)
    assert refused.status_code == 409, refused.text
    error = refused.json()["detail"]
    assert error["code"] == "not_ready" and error["reasons"] == ["not_permitted"], error
    detail = error["detail_text"]
    assert error["message"] == f"Task isn't ready for {role}: {detail}"
    assert len(detail) <= 200 and "\n" not in detail, detail
    read = await client.get(f"{API}/tasks/{tid}/execution", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["readiness"]["by_role"][role]["detail"] == detail
    return str(detail)


@pytest.mark.asyncio
async def test_refusal_names_who_may_on_each_column(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    built = await _built(client, w)
    open_task = await _task(client, w, "Unbuilt")
    who = {"a": "Eli Eng", "p": "Ari Arch"}
    assert await _refusal(client, w.agent["rae"], open_task, "implementer") == BUILD.format(**who)
    assert await _refusal(client, w.agent["rae"], built) == DEFAULT.format(
        **who, w=PROJECT_W.format(c="In Review"))
    # A viewer reading the drawer is not told a column can be widened for them: none can.
    seen = (await client.get(f"{API}/tasks/{built}/execution", headers=w.hdr["vee"])).json()
    assert seen["readiness"]["by_role"]["reviewer"]["detail"] == (
        "Assigned to Eli Eng: only they or a planner (Ari Arch) can claim it. Viewers can't claim "
        "work.")
    # A contributor who may not: no engineer record, or a viewer (who reads it on the drawer).
    await _widen(client, w, {"also": "contributors"})
    assert await _refusal(client, w.agent["nel"], built) == CONTRIBUTORS.format(a="Eli Eng")
    viewer = (await client.get(f"{API}/tasks/{built}/execution", headers=w.hdr["vee"])).json()
    assert viewer["readiness"]["by_role"]["reviewer"]["detail"] == CONTRIBUTORS.format(a="Eli Eng")
    await _widen(client, w, {"also": "engineers", "engineer_ids": [w.engineer["vee"]]})
    assert await _refusal(client, w.agent["rae"], built) == NAMED.format(**who, c="In Review")
    # Named or not, a viewer can't.
    seen = (await client.get(f"{API}/tasks/{built}/execution", headers=w.hdr["vee"])).json()
    assert seen["readiness"]["by_role"]["reviewer"]["detail"] == (
        NAMED.format(**who, c="In Review") + " Viewers can't claim work, named or not.")

    # A token limited to other projects says so, whatever the column.
    other = Project(key="OTH", name="Other")
    db_session.add(other)
    await db_session.commit()
    narrowed = await _mint(client, w.hdr["rae"], label="rae-oth", project_ids=[other.id])
    assert await _refusal(client, narrowed, built) == (
        "This agent token is limited to other projects.")
    assert await _refusal(client, narrowed, open_task, "implementer") == (
        "This agent token is limited to other projects.")

    # Other reasons keep their words.
    await client.post(f"{API}/projects/{w.project_id}/agent-intake", headers=w.hdr["arch"],
                      json={"state": "paused"})
    paused = await _claim(client, w.agent["rae"], task_id=built)
    assert paused.json()["detail"]["message"] == "Task isn't ready for reviewer: intake_paused"


@pytest.mark.asyncio
async def test_refusal_counts_the_other_planners_and_names_an_admin_when_none(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    built = await _built(client, w)
    for email, name, role in (("ana@e.com", "Ana Arch", UserRole.architect),
                              ("root@e.com", "Ro Admin", UserRole.admin)):
        db_session.add(User(email=email, full_name=name, role=role,
                            hashed_password=hash_password("secret123")))
    await db_session.commit()
    detail = await _refusal(client, w.agent["rae"], built)
    assert detail.startswith("Assigned to Eli Eng: only they or a planner (Ari Arch +2) can")

    # No planner left but an admin.
    for user in (await db_session.execute(select(User).where(
            col(User.role) == UserRole.architect))).scalars().all():
        user.role = UserRole.viewer if user.email == "ana@e.com" else UserRole.admin
    await db_session.commit()
    assert await _refusal(client, w.agent["rae"], built) == (
        "Assigned to Eli Eng: only they or an admin can claim it. "
        + PROJECT_W.format(c="In Review"))
    open_task = await _task(client, w, "Unbuilt")
    assert await _refusal(client, w.agent["rae"], open_task, "implementer") == (
        "Assigned to Eli Eng: only they or an admin can claim it.")


@pytest.mark.asyncio
async def test_refusal_clips_names_and_fits_200(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    long_column = "Review by someone else entirely, twice"
    columns = [{"name": long_column if n == "In Review" else n, "category": c,
                "previous_name": n} for n, c in COLUMNS]
    assert (await client.put(f"{API}/projects/{w.project_id}/workflow", headers=w.hdr["arch"],
                             json={"columns": columns})).status_code == 200
    built = await _task(client, w, "Refunds")
    claim = await _claim(client, w.agent["eli"], "implementer", built)
    assert (await _submit(client, w.agent["eli"], claim.json()["claim"]["id"],
                          handoff={"summary": "done"})).json()["moved_to"] == long_column
    assignee = await db_session.get(Engineer, w.engineer["eli"])
    assignee.name = "Eli\nEng " + "Longname " * 8
    planner = (await db_session.execute(
        select(User).where(User.email == "arch@e.com"))).scalar_one()
    planner.full_name = "Ari\tArch " + "Verylong " * 8
    for n in range(12):
        db_session.add(User(email=f"p{n}@e.com", full_name=f"Planner {n}",
                            role=UserRole.architect,
                            hashed_password=hash_password("secret123")))
    await db_session.commit()
    clipped = {"a": "Eli Eng Longname Lo\u2026", "p": "Ari Arch Verylong V\u2026 +12"}
    column = "Review by someone e\u2026"
    assert await _refusal(client, w.agent["rae"], built) == DEFAULT.format(
        **clipped, w=PROJECT_W.format(c=column))
    named = {"also": "engineers", "engineer_ids": [w.engineer["vee"]]}
    await _policies(client, w, {**{k: v for k, v in POLICIES.items() if k != "In Review"},
                                long_column: {**REVIEW, "claimants": named}})
    assert await _refusal(client, w.agent["rae"], built) == NAMED.format(**clipped, c=column)


@pytest.mark.asyncio
async def test_an_account_with_no_name_is_never_shown_as_an_email(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    built = await _built(client, w)
    planner = (await db_session.execute(
        select(User).where(User.email == "arch@e.com"))).scalar_one()
    planner.full_name = None
    await db_session.commit()
    detail = await _refusal(client, w.agent["rae"], built)
    assert f"planner (user {planner.id})" in detail and "@" not in detail


@pytest.mark.asyncio
async def test_a_name_is_printable_and_never_an_email_address(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    built = await _built(client, w)
    # A record a tracker made from an address alone, and a name carrying control characters.
    assignee = await db_session.get(Engineer, w.engineer["eli"])
    assignee.name = "eli@corp.example"
    planner = (await db_session.execute(
        select(User).where(User.email == "arch@e.com"))).scalar_one()
    planner.full_name = "\x1b[31mAri\u202e Arch"
    await db_session.commit()
    detail = await _refusal(client, w.agent["rae"], built)
    assert detail.startswith(
        "Assigned to Eli Eng: only they or a planner ([31mAri Arch) can claim it.")
    # With no other name for the person, nobody is named rather than their address.
    user = (await db_session.execute(
        select(User).where(User.email == "eli@e.com"))).scalar_one()
    user.full_name = "eli@e.com"
    planner.full_name = "arch@e.com"
    await db_session.commit()
    detail = await _refusal(client, w.agent["rae"], built)
    assert detail.startswith(
        f"Assigned to someone else: only they or a planner (user {planner.id}) can claim it.")
    assert "@" not in detail


@pytest.mark.asyncio
async def test_team_and_template_columns_say_who_widens_them(
    client: Any, db_session: Any
) -> None:
    from app.models.org import Pod, Team

    w = await _world(client, db_session)
    team = Team(key="core", name="Core")
    db_session.add(team)
    await db_session.flush()
    pod = Pod(team_id=team.id, name="one")
    db_session.add(pod)
    await db_session.flush()
    project = await db_session.get(Project, w.project_id)
    project.pod_id = pod.id
    root = User(email="root@e.com", full_name="Ro Admin", role=UserRole.admin,
                hashed_password=hash_password("secret123"))
    db_session.add(root)
    await db_session.commit()
    admin = await _login(client, "root@e.com")
    columns = [{"name": n, "category": c} for n, c in COLUMNS]
    assert (await client.delete(f"{API}/projects/{w.project_id}/workflow",
                                headers=admin)).status_code == 204
    built: dict[str, int] = {}
    for where, scope, widen in (("template", "/workflows/template", TEMPLATE_W),
                                (f"teams/{team.id}", f"/teams/{team.id}/workflow", TEAM_W)):
        assert (await client.put(f"{API}{scope}", headers=admin,
                                 json={"columns": columns})).status_code == 200, where
        put = await client.put(f"{API}{scope}/policy", headers=admin,
                               json={"policies": POLICIES})
        assert put.status_code == 200, put.text
        built[where] = await _built(client, w, f"Refunds {len(built)}")
        assert await _refusal(client, w.agent["rae"], built[where]) == DEFAULT.format(
            a="Eli Eng", p="Ari Arch +1", w=widen.format(c="In Review"))


@pytest.mark.asyncio
async def test_planners_of_is_project_can_edit_for_everyone(client: Any, db_session: Any) -> None:
    from app.models.leadership import InitiativeLead
    from app.models.org import Team, TeamMember
    from app.models.project import Initiative
    from app.services import access

    roles = [UserRole.admin, UserRole.architect, UserRole.engineering_manager, UserRole.member,
             UserRole.engineer, UserRole.viewer]
    people: list[tuple[User, Engineer]] = []
    for n, role in enumerate(roles * 3):
        user = User(email=f"u{n}@e.com", full_name=f"U {n}", role=role, hashed_password="x")
        db_session.add(user)
        await db_session.flush()
        engineer = Engineer(name=f"U {n}", user_id=user.id)
        db_session.add(engineer)
        await db_session.flush()
        people.append((user, engineer))
    inactive = people[1][0]
    inactive.is_active = False
    team = Team(key="t", name="T")
    db_session.add(team)
    await db_session.flush()
    led = Initiative(key="LED", name="Led")
    teamed = Initiative(key="TMD", name="Teamed", team_id=team.id)
    loose = Initiative(key="LSE", name="Loose")
    db_session.add_all([led, teamed, loose])
    await db_session.flush()
    # One lead and one director of each role; the director seat only counts where governed.
    for _, engineer in people[0:6]:
        db_session.add(InitiativeLead(initiative_id=led.id, engineer_id=engineer.id))
    for _, engineer in people[6:12]:
        db_session.add(TeamMember(team_id=team.id, engineer_id=engineer.id, role="director"))
    db_session.add(TeamMember(team_id=team.id, engineer_id=people[13][1].id, role="manager"))
    owner = people[14][1]
    projects = [
        Project(key=f"P{n}", name=f"P{n}", initiative_id=initiative, owner_engineer_id=who)
        for n, (initiative, who) in enumerate(
            (i, o) for i in (None, led.id, teamed.id, loose.id) for o in (None, owner.id))
    ]
    db_session.add_all(projects)
    await db_session.commit()
    for project in projects:
        expected = {u.id for u, _ in people
                    if u.is_active and await access.project_can_edit(db_session, u, project)}
        found = await access.planners_of(db_session, project)
        assert {u.id for u in found} == expected, project.key
        assert [u.role == UserRole.admin for u in found] == sorted(
            u.role == UserRole.admin for u in found), "admins last"


# --------------------------------------------------------------------------- #
# What an admitted claim may not do (C1.5)
# --------------------------------------------------------------------------- #

ELSEWHERE = ("You can claim this column's work, so the card moves only to Sign-off or back for "
             "rework; a planner or the assignee can move it elsewhere.")
NOT_THEIR_PLAN = ("You can claim this column's work, so you can't replace the task's plan; a "
                  "planner or the assignee can.")


async def _execution(client: Any, w: World, tid: int) -> dict[str, Any]:
    resp = await client.get(f"{API}/tasks/{tid}/execution", headers=w.hdr["arch"])
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _admitted_review(client: Any, w: World, name: str = "Refunds") -> tuple[int, int]:
    """(task, claim): Rae, admitted by the setting alone, reviewing Eli's task."""
    await _widen(client, w, {"also": "contributors"})
    tid = await _built(client, w, name)
    claim = await _claim(client, w.agent["rae"], task_id=tid)
    assert claim.status_code == 200, claim.text
    return tid, int(claim.json()["claim"]["id"])


async def _plan(client: Any, headers: dict[str, str], claim_id: int, body: str, path: str,
                component: int | None = None) -> Any:
    data = {"approach": body, "affected_paths": [path],
            "affected_component_ids": [component] if component is not None else []}
    return await client.post(f"{API}/work/claims/{claim_id}/artifacts", headers=headers,
                             json={"kind": "plan", "body": body, "data": data})


async def _beat(client: Any, headers: dict[str, str], claim_id: int, step: str,
                **body: Any) -> Any:
    return await client.post(f"{API}/work/claims/{claim_id}/heartbeat", headers=headers,
                             json={"steps": [{"content": step}], **body})


async def _dry(client: Any, headers: dict[str, str], tid: int, **params: Any) -> Any:
    return await client.get(f"{API}/tasks/{tid}/advance-check", headers=headers, params=params)


@pytest.mark.asyncio
async def test_admitted_reviewer_cannot_move_the_card_elsewhere(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tid, claim = await _admitted_review(client, w)
    # Cancelled, past the decision column, back without a fail, and staying put: all refused.
    for column in ("Cancelled", "Done", "In Progress", "To Do", "In Review"):
        refused = await _submit(client, w.agent["rae"], claim, to_status=column, **PASS)
        assert refused.status_code == 422, (column, refused.text)
        assert refused.json()["detail"] == {"code": "to_status_not_allowed", "message": ELSEWHERE}
        dry = await _dry(client, w.agent["rae"], tid, to_status=column)
        assert dry.status_code == 422, (column, dry.text)
        assert dry.json()["detail"] == {"code": "to_status_not_allowed", "message": ELSEWHERE}
    after = await _execution(client, w, tid)
    assert after["stage"] == "In Review" and after["active_claim"]["id"] == claim
    assert [a["kind"] for a in after["artifacts"]] == ["handoff"]  # nothing was saved
    assert after["gates"] == []

    # The next column, named or not, is accepted by both.
    for params in ({}, {"to_status": "sign-off"}):
        assert (await _dry(client, w.agent["rae"], tid, **params)).status_code == 200
    done = await _submit(client, w.agent["rae"], claim, to_status="sign-off", **PASS)
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "Sign-off"


@pytest.mark.asyncio
async def test_admitted_reviewer_can_send_the_work_back(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    _, claim = await _admitted_review(client, w)
    back = await _submit(client, w.agent["rae"], claim,
                         review={"kind": "review", "verdict": "fail"})
    assert back.status_code == 200, back.text
    assert back.json()["moved_to"] == "In Progress"
    assert back.json()["task"]["assignee_engineer_id"] == w.engineer["eli"]


@pytest.mark.asyncio
async def test_a_planner_and_the_assignee_still_choose_the_column(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "contributors"})
    for who, name in (("arch", "Refunds"), ("eli", "Exports")):
        tid = await _built(client, w, name)
        claim = await _claim(client, w.agent[who], task_id=tid)
        assert claim.status_code == 200, claim.text
        assert (await _dry(client, w.agent[who], tid, to_status="Done")).status_code == 200
        done = await _submit(client, w.agent[who], claim.json()["claim"]["id"],
                             to_status="Done", **PASS)
        assert done.status_code == 200, done.text
        assert done.json()["moved_to"] == "Done"


@pytest.mark.asyncio
async def test_admitted_reviewer_cannot_replace_components(
    client: Any, db_session: Any
) -> None:
    from app.models.architecture import ArchitectureComponent

    w = await _world(client, db_session)
    component = ArchitectureComponent(project_id=w.project_id, name="payments")
    db_session.add(component)
    await db_session.commit()
    tid, _ = await _admitted_review(client, w)
    url = f"{API}/tasks/{tid}/components"
    refused = await client.put(url, json={"component_ids": [component.id]},
                               headers=w.agent["rae"])
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "not_permitted"
    assert (await client.get(url, headers=w.hdr["arch"])).json()["component_ids"] == []
    # The assignee's own holder session still can, as can a planner's.
    mine = await _task(client, w, "Exports")
    held = await _claim(client, w.agent["eli"], "implementer", mine)
    assert held.status_code == 200, held.text
    put = await client.put(f"{API}/tasks/{mine}/components",
                           json={"component_ids": [component.id]}, headers=w.agent["eli"])
    assert put.status_code == 200, put.text
    assert (await client.put(url, json={"component_ids": [component.id]},
                             headers=w.hdr["arch"])).status_code == 200


@pytest.mark.asyncio
async def test_admitted_reviewer_cannot_replace_the_plan(client: Any, db_session: Any) -> None:
    """The latest plan supplies the components that choose the governing decisions, the paths
    rules select on and what `plan_approved` judges, and the plan's steps are the builder's
    (spec 2.1 D6, 8.1)."""
    from app.models.architecture import ArchitectureComponent

    w = await _world(client, db_session)
    payments, docs = (ArchitectureComponent(project_id=w.project_id, name=name)
                      for name in ("payments", "docs"))
    db_session.add_all([payments, docs])
    await db_session.commit()
    await _widen(client, w, {"also": "contributors"})
    tid = await _task(client, w, "Refunds")
    build = await _claim(client, w.agent["eli"], "implementer", tid)
    assert build.status_code == 200, build.text
    built = int(build.json()["claim"]["id"])
    planned = await _plan(client, w.agent["eli"], built, "BUILDER PLAN", "pay/x.py", payments.id)
    assert planned.status_code == 200, planned.text
    assert (await _beat(client, w.agent["eli"], built, "eli step")).status_code == 200
    done = await _submit(client, w.agent["eli"], built, handoff={"summary": "done"})
    assert done.status_code == 200, done.text
    claim = await _claim(client, w.agent["rae"], task_id=tid)
    assert claim.status_code == 200, claim.text
    review = int(claim.json()["claim"]["id"])

    refused = await _plan(client, w.agent["rae"], review, "REVIEWER PLAN", "docs/readme", docs.id)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == {"code": "not_permitted", "message": NOT_THEIR_PLAN}
    # The heartbeat still keeps the lease and the note; it leaves the plan's steps alone.
    beat = await _beat(client, w.agent["rae"], review, "rae step", note="reading the diff")
    assert beat.status_code == 200, beat.text
    assert beat.json()["directive"] == "continue"

    brief = (await client.get(f"{API}/tasks/{tid}/brief", headers=w.hdr["arch"])).json()
    plan = brief["history"]["plan"]
    assert (plan["revision"], plan["body"]) == (1, "BUILDER PLAN")
    assert plan["steps"] == [{"content": "eli step", "status": "pending"}]
    assert [c["id"] for c in brief["components"]] == [payments.id]
    held = (await _execution(client, w, tid))["active_claim"]
    assert held["id"] == review and held["progress_note"] == "reading the diff"


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["eli", "arch"])
async def test_a_planner_and_the_assignee_still_plan_in_review(
    client: Any, db_session: Any, who: str
) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "contributors"})
    tid = await _built(client, w)
    claim = await _claim(client, w.agent[who], task_id=tid)
    assert claim.status_code == 200, claim.text
    cid = int(claim.json()["claim"]["id"])
    planned = await _plan(client, w.agent[who], cid, "HOW I WILL REVIEW", "pay/x.py")
    assert planned.status_code == 200, planned.text
    assert (await _beat(client, w.agent[who], cid, "read the diff")).status_code == 200
    brief = (await client.get(f"{API}/tasks/{tid}/brief", headers=w.hdr["arch"])).json()
    assert brief["history"]["plan"]["steps"] == [{"content": "read the diff",
                                                  "status": "pending"}]


@pytest.mark.asyncio
async def test_a_dry_run_without_the_claim_is_not_refused(client: Any, db_session: Any) -> None:
    """The rule is about a submit, which only the claim's holder makes: anyone else asking what
    a column requires gets the checks."""
    w = await _world(client, db_session)
    tid = await _task(client, w, "Unassigned", assignee=None)
    for who in ("rae", "vee"):
        dry = await _dry(client, w.hdr[who], tid, to_status="In Review")
        assert dry.status_code == 200, (who, dry.text)
        assert dry.json()["target"] == "In Review"
    # Nor another session of the holder, which could not submit under the claim.
    held, _ = await _admitted_review(client, w, "Refunds")
    other = await _mint(client, w.hdr["rae"], label="rae-other")
    for headers in (other, w.hdr["rae"], w.hdr["vee"]):
        assert (await _dry(client, headers, held, to_status="Done")).status_code == 200


WITHDRAW = {"code": "not_requester", "message": "Only a planner can withdraw a sign-off"}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["signoff", "handoff_approval"])
async def test_the_reviewer_who_opened_a_sign_off_cannot_withdraw_it(
    client: Any, db_session: Any, kind: str
) -> None:
    """The reviewer's pass opens the gate that excludes them, so they are its requester: only a
    planner withdraws it (the decision column's gate, and a hand-off approval)."""
    w = await _world(client, db_session)
    review = {**REVIEW, "claimants": {"also": "contributors"}}
    if kind == "handoff_approval":
        review["checkpoints"] = {"handoff": {"approval_when": "always"}}
    await _policies(client, w, {**POLICIES, "In Review": review})
    tid = await _built(client, w)
    claim = await _claim(client, w.agent["rae"], task_id=tid)
    assert claim.status_code == 200, claim.text
    done = await _submit(client, w.agent["rae"], claim.json()["claim"]["id"], **PASS)
    assert done.status_code == 200, done.text
    gate = done.json()["gate"]
    assert gate["kind"] == kind

    url = f"{API}/gates/{gate['id']}/cancel"
    # Whether or not they asked (rae did; eli and the planner's agent session did not), only a
    # planner withdraws a sign-off, and that is what they are told.
    for headers in (w.agent["rae"], w.hdr["rae"], w.hdr["eli"], w.agent["arch"]):
        refused = await client.post(url, headers=headers)
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"] == WITHDRAW
    assert [g["status"] for g in (await _execution(client, w, tid))["gates"]] == ["open"]

    withdrawn = await client.post(url, headers=w.hdr["arch"])
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "cancelled"


@pytest.mark.asyncio
async def test_a_builder_still_withdraws_their_own_plan_checkpoint(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    build = {**POLICIES["In Progress"], "checkpoints": {"plan": {"approval_when": "always"}}}
    await _policies(client, w, {**POLICIES, "In Progress": build})
    tid = await _task(client, w, "Refunds")
    claim = await _claim(client, w.agent["eli"], "implementer", tid)
    assert claim.status_code == 200, claim.text
    planned = await _plan(client, w.agent["eli"], claim.json()["claim"]["id"], "PLAN", "a.py")
    assert planned.status_code == 200, planned.text
    [gate] = (await _execution(client, w, tid))["gates"]
    assert (gate["kind"], gate["status"]) == ("plan_approval", "open")
    withdrawn = await client.post(f"{API}/gates/{gate['id']}/cancel", headers=w.agent["eli"])
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "cancelled"


def _gone(role: str = "reviewer") -> dict[str, str]:
    return {"code": "wrong_artifact",
            "message": f"In Review is no longer worked as {role}: release it"}


async def _change_column(client: Any, w: World, **change: Any) -> None:
    """A planner changes who works In Review, or what it hands off (claimants are only for a
    review or QA column, so a save that stops it being one drops them)."""
    await _policies(client, w, {**POLICIES, "In Review": {**REVIEW, **change}})


# Each way a column stops being the review column a claim was made on.
NOT_A_REVIEW_ANY_MORE: list[dict[str, Any]] = [
    {"worked_by": "implementer"},
    {"worked_by": None},
    {"worked_by": "reviewer", "artifact": "handoff"},  # only what it hands off changes
]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", NOT_A_REVIEW_ANY_MORE)
async def test_an_admitted_reviewer_never_becomes_the_builder(
    client: Any, db_session: Any, change: dict[str, Any]
) -> None:
    w = await _world(client, db_session)
    tid, claim = await _admitted_review(client, w)
    await _change_column(client, w, **change)
    await _cannot_build(client, w, tid, claim, "reviewer")


@pytest.mark.asyncio
async def test_an_admitted_reviewer_in_a_teams_own_role_never_becomes_the_builder(
    client: Any, db_session: Any
) -> None:
    """The role's name says nothing about what it hands off: the claim remembers."""
    w = await _world(client, db_session)
    await _change_column(client, w, worked_by="security", artifact="review",
                         claimants={"also": "contributors"})
    tid = await _built(client, w)
    held = await _claim(client, w.agent["rae"], "security", tid)
    assert held.status_code == 200, held.text
    await _change_column(client, w, worked_by="security", artifact="handoff")
    await _cannot_build(client, w, tid, int(held.json()["claim"]["id"]), "security")


@pytest.mark.asyncio
async def test_a_builder_reassigned_mid_claim_still_hands_off(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    tid = await _task(client, w, "Refunds")
    claim = await _claim(client, w.agent["eli"], "implementer", tid)
    assert claim.status_code == 200, claim.text
    cid = int(claim.json()["claim"]["id"])
    moved = await client.patch(f"{API}/tasks/{tid}", headers=w.hdr["arch"],
                               json={"assignee_engineer_id": w.engineer["rae"]})
    assert moved.status_code == 200, moved.text
    planned = await _plan(client, w.agent["eli"], cid, "PLAN", "pay/x.py")
    assert planned.status_code == 200, planned.text
    done = await _submit(client, w.agent["eli"], cid, handoff={"summary": "built it"})
    assert done.status_code == 200, done.text


async def _cannot_build(client: Any, w: World, tid: int, claim: int, role: str) -> None:
    """Rae's claim can't hand off, dry-run or plan; it is still theirs to release."""
    # The claim is not ended by the policy save; it just cannot build.
    for body in ({"handoff": {"summary": "my code"}}, PASS):
        refused = await _submit(client, w.agent["rae"], claim, **body)
        assert refused.status_code == 409, (body, refused.text)
        assert refused.json()["detail"] == _gone(role)
    for params in ({}, {"to_status": "Sign-off"}, {"with_handoff": "true"}):
        dry = await _dry(client, w.agent["rae"], tid, **params)
        assert dry.status_code == 409, (params, dry.text)
        assert dry.json()["detail"] == _gone(role)
    planned = await _plan(client, w.agent["rae"], claim, "MY PLAN", "pay/x.py")
    assert planned.status_code == 403, planned.text
    assert planned.json()["detail"] == {"code": "not_permitted", "message": NOT_THEIR_PLAN}
    after = await _execution(client, w, tid)
    assert after["active_claim"]["id"] == claim and after["stage"] == "In Review"
    assert [a["kind"] for a in after["artifacts"]] == ["handoff"]  # nothing was saved
    released = await client.post(f"{API}/work/claims/{claim}/release",
                                 json={"reason": "the column changed"}, headers=w.agent["rae"])
    assert released.status_code == 200, released.text


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["eli", "arch"])
@pytest.mark.parametrize("change", [NOT_A_REVIEW_ANY_MORE[0], NOT_A_REVIEW_ANY_MORE[2]])
async def test_a_planner_and_the_assignee_keep_a_review_claim_when_the_column_changes(
    client: Any, db_session: Any, who: str, change: dict[str, Any]
) -> None:
    w = await _world(client, db_session)
    tid = await _built(client, w)
    claim = await _claim(client, w.agent[who], task_id=tid)
    assert claim.status_code == 200, claim.text
    cid = int(claim.json()["claim"]["id"])
    await _change_column(client, w, **change)
    planned = await _plan(client, w.agent[who], cid, "PLAN", "pay/x.py")
    assert planned.status_code == 200, planned.text
    assert (await _dry(client, w.agent[who], tid)).status_code == 200
    done = await _submit(client, w.agent[who], cid, handoff={"summary": "finished it"})
    assert done.status_code == 200, done.text
    assert done.json()["moved_to"] == "Sign-off"
