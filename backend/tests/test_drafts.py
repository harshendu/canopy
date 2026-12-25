"""Draft plans (USER_FLOWS §C10): CRUD, and finalising a reviewed plan into the project's
bound tracker — epics before stories, content only, and a re-push updates instead of
duplicating."""

import pytest
from sqlmodel import select

from app.connectors.jira import JiraConnector
from app.core.security import hash_password
from app.models.base import TaskType, TrackingMode, UserRole, utcnow
from app.models.draft import DraftPlan, DraftTask
from app.models.integration import Connection, ExternalRef
from app.models.project import Project, Task
from app.models.user import User
from app.schemas.entities import DraftFinalizeResult, DraftPushRecord
from app.services import draft_sync
from tests.helpers import bind_project, jira_connection


async def _seed_admin(session) -> None:
    session.add(
        User(
            email="architect@example.com",
            hashed_password=hash_password("secret123"),
            role=UserRole.admin,
        )
    )
    await session.commit()


async def _token(client) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": "architect@example.com", "password": "secret123"},
    )
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_draft_plan_crud_via_api(client, db_session):
    await _seed_admin(db_session)
    headers = {"Authorization": f"Bearer {await _token(client)}"}
    project_id = (
        await client.post(
            "/api/v1/projects", json={"key": "PLAT", "name": "Platform"}, headers=headers
        )
    ).json()["id"]

    created = await client.post(
        f"/api/v1/projects/{project_id}/draft-plans",
        json={"title": "Q3 plan", "source": "https://docs/prd"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    plan_id = created.json()["id"]
    assert created.json()["status"] == "draft"

    epic = (
        await client.post(
            f"/api/v1/draft-plans/{plan_id}/tasks",
            json={"name": "Auth epic", "type": "summary"},
            headers=headers,
        )
    ).json()
    story = await client.post(
        f"/api/v1/draft-plans/{plan_id}/tasks",
        json={"name": "Login", "parent_id": epic["id"], "estimate_days": 4, "story_points": 5},
        headers=headers,
    )
    assert story.status_code == 201, story.text

    detail = (await client.get(f"/api/v1/draft-plans/{plan_id}", headers=headers)).json()
    assert {t["name"] for t in detail["tasks"]} == {"Auth epic", "Login"}
    login = next(t for t in detail["tasks"] if t["name"] == "Login")
    assert login["story_points"] == 5
    assert login["external_key"] is None  # not pushed yet

    # The plan shows up in the project listing.
    plans = (
        await client.get(f"/api/v1/projects/{project_id}/draft-plans", headers=headers)
    ).json()
    assert [p["id"] for p in plans] == [plan_id]

    # Delete the plan; its tasks go with it.
    deleted = await client.delete(f"/api/v1/draft-plans/{plan_id}", headers=headers)
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/draft-plans/{plan_id}", headers=headers)).status_code == 404


async def _seed_plan(session) -> tuple[DraftPlan, DraftTask, DraftTask]:
    project = Project(key="PLAT", name="Platform")
    session.add(project)
    await session.flush()
    assert project.id is not None
    # The project mirrors Jira; its binding says which field holds story points.
    connection = await jira_connection(session)
    await bind_project(
        session,
        connection,
        project.id,
        {"project_key": "PLAT"},
        mapping={"estimate_field": "customfield_10016"},
    )
    plan = DraftPlan(project_id=project.id, title="Q3 plan")
    session.add(plan)
    await session.flush()
    epic = DraftTask(plan_id=plan.id, name="Auth epic", type=TaskType.summary, sort_order=0)
    session.add(epic)
    await session.flush()
    story = DraftTask(
        plan_id=plan.id,
        name="Login",
        type=TaskType.task,
        parent_id=epic.id,
        story_points=5,
        sort_order=1,
    )
    session.add(story)
    await session.commit()
    return plan, epic, story


def _fake_jira(monkeypatch, calls: list[dict]) -> None:
    counter = {"n": 0}
    created: dict[str, str] = {}

    async def fake_create(
        self,
        *,
        summary,
        issue_type,
        description=None,
        story_points=None,
        parent_key=None,
        project_key=None,
        estimate_field=None,
    ):
        counter["n"] += 1
        n = counter["n"]
        calls.append(
            {
                "summary": summary,
                "issue_type": issue_type,
                "parent_key": parent_key,
                "story_points": story_points,
                "estimate_field": estimate_field,
            }
        )
        created[f"100{n}"] = f"PLAT-{n}"
        return {"id": f"100{n}", "key": f"PLAT-{n}"}

    async def fake_search(self, client, jql, fields=None, reconcile=None):
        """The scope's search, over what this fake created in PLAT."""
        issue_id = jql.rsplit("issue = ", 1)[-1]
        key = created.get(issue_id) if 'project = "PLAT"' in jql else None
        return [{"id": issue_id, "key": key, "fields": {}}] if key else []

    async def fake_update(
        self,
        issue_id_or_key,
        *,
        summary=None,
        description=None,
        story_points=None,
        estimate_field=None,
    ):
        calls.append({"update": issue_id_or_key, "summary": summary})

    # Jira's REST writes (the connector's `create_item`/`update_item` call these).
    monkeypatch.setattr(JiraConnector, "_create_issue", fake_create)
    monkeypatch.setattr(JiraConnector, "_update_issue", fake_update)
    monkeypatch.setattr(JiraConnector, "_search", fake_search)


async def _finalize(session, plan_id: int) -> DraftFinalizeResult:
    return await draft_sync.finalize_plan(
        session, plan_id, connection_id=None, user_id=None, author=None
    )


@pytest.mark.asyncio
async def test_push_creates_epic_before_story(db_session, monkeypatch):
    plan, _epic, story = await _seed_plan(db_session)
    calls: list[dict] = []
    _fake_jira(monkeypatch, calls)

    result = await _finalize(db_session, plan.id)

    assert (result.mode, result.provider) == ("tracker", "jira")
    assert (result.created, result.updated, result.failed) == (2, 0, 0)
    # Epic is created before its story, and the story is linked to the epic's key.
    assert calls[0]["issue_type"] == "Epic"
    assert calls[1]["issue_type"] == "Story"
    assert calls[1]["parent_key"] == "PLAT-1"
    assert calls[1]["story_points"] == 5
    assert calls[1]["estimate_field"] == "customfield_10016"  # the binding's mapping
    await db_session.refresh(plan)
    await db_session.refresh(story)
    assert plan.status == "synced"
    assert plan.synced_at is not None
    assert (story.external_provider, story.external_key) == ("jira", "PLAT-2")


@pytest.mark.asyncio
async def test_repush_updates_instead_of_duplicating(db_session, monkeypatch):
    plan, _epic, _story = await _seed_plan(db_session)
    calls: list[dict] = []
    _fake_jira(monkeypatch, calls)

    await _finalize(db_session, plan.id)
    calls.clear()
    result = await _finalize(db_session, plan.id)

    assert (result.created, result.updated, result.failed) == (0, 2, 0)
    assert all("update" in c for c in calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("external_id", ["99999", "OTHER-1", "1 OR project = OTHER"])
async def test_a_recorded_id_outside_the_binding_is_never_written_to(
    db_session, monkeypatch, external_id
):
    """The connection reaches more tickets than the project mirrors, and a session records any
    id: one the tracker doesn't show in the binding's scope is refused, and named."""
    plan, epic, _story = await _seed_plan(db_session)
    calls: list[dict] = []
    _fake_jira(monkeypatch, calls)
    await draft_sync.record_external_push(db_session, plan.id, [
        DraftPushRecord(draft_task_id=epic.id, external_id=external_id, external_key="PLAT-1")])

    result = await _finalize(db_session, plan.id)

    assert calls == []  # nor is the story filed under that ticket
    assert (result.created, result.updated, result.failed) == (0, 0, 2)
    refused, child = result.results
    assert "was not updated: Jira doesn't show it in what this project mirrors" in refused.error
    assert "its parent 'Auth epic'" in child.error


@pytest.mark.asyncio
async def test_a_recorded_item_of_the_binding_is_updated(db_session, monkeypatch):
    """`record-push` then finalise stays a re-push; the key shown is the tracker's."""
    plan, epic, _story = await _seed_plan(db_session)
    calls: list[dict] = []
    _fake_jira(monkeypatch, calls)
    await _finalize(db_session, plan.id)
    await draft_sync.record_external_push(db_session, plan.id, [
        DraftPushRecord(draft_task_id=epic.id, external_id="1001", external_key="OTHER-1")])
    calls.clear()
    result = await _finalize(db_session, plan.id)
    assert (result.updated, result.failed) == (2, 0)
    assert [c["update"] for c in calls] == ["1001", "1002"]
    await db_session.refresh(epic)
    assert epic.external_key == "PLAT-1"


@pytest.mark.asyncio
async def test_a_tracker_that_cannot_answer_is_not_written_to(db_session, monkeypatch):
    plan, _epic, _story = await _seed_plan(db_session)
    calls: list[dict] = []
    _fake_jira(monkeypatch, calls)
    await _finalize(db_session, plan.id)
    calls.clear()

    async def down(self, *args, **kwargs):
        raise RuntimeError("503")

    monkeypatch.setattr(JiraConnector, "_search", down)
    result = await _finalize(db_session, plan.id)
    assert (result.updated, result.failed, calls) == (0, 2, [])
    assert "could not confirm that it belongs to this project" in result.results[0].error


@pytest.mark.asyncio
async def test_another_projects_ticket_is_neither_recorded_nor_written_to(
    db_session, monkeypatch
):
    """Two projects may share a tracker project: what canopy mirrors as another one's task is
    that project's, by its id or its key."""
    plan, epic, _story = await _seed_plan(db_session)
    calls: list[dict] = []
    _fake_jira(monkeypatch, calls)
    await _finalize(db_session, plan.id)
    calls.clear()
    other = Project(key="OTHER", name="Other")
    db_session.add(other)
    await db_session.flush()
    theirs = Task(project_id=other.id, name="Theirs", status_owner="jira")
    db_session.add(theirs)
    await db_session.flush()
    connection = (await db_session.execute(select(Connection))).scalars().one()
    ref = ExternalRef(provider="jira", external_id="1001", external_key="PLAT-1",
                      entity_type="task", entity_id=theirs.id, connection_id=connection.id)
    db_session.add(ref)
    await db_session.commit()
    plan_id, epic_id, site = plan.id, epic.id, connection.id

    for named in ({"external_id": "1001"}, {"external_id": "PLAT-1"},
                  {"external_id": "1002", "external_key": "PLAT-1"}):
        with pytest.raises(draft_sync.DraftPushError, match="another canopy project's ticket"):
            await draft_sync.record_external_push(
                db_session, plan_id, [DraftPushRecord(draft_task_id=epic_id, **named)])
        await db_session.rollback()
        await db_session.refresh(ref)
    result = await _finalize(db_session, plan_id)
    assert "another canopy project's ticket" in result.results[0].error
    assert [c["update"] for c in calls] == ["1002"]  # the plan's own story still goes

    # Another site's ticket may have the same id, and a detached link is only history.
    for change in ({"connection_id": site + 1}, {"detached_at": utcnow()}):
        for field, value in {"connection_id": site, "detached_at": None,
                             **change}.items():
            setattr(ref, field, value)
        await db_session.commit()
        await draft_sync.record_external_push(
            db_session, plan_id, [DraftPushRecord(draft_task_id=epic_id, external_id="1001")])


@pytest.mark.asyncio
async def test_finalize_into_a_mirrored_project_without_a_binding_errors(db_session):
    project = Project(key="NOJIRA", name="No Jira", tracking_mode=TrackingMode.mirrored.value)
    db_session.add(project)
    await db_session.flush()
    plan = DraftPlan(project_id=project.id, title="orphan")
    db_session.add(plan)
    await db_session.commit()

    with pytest.raises(draft_sync.DraftPushError, match="no tracker binding"):
        await _finalize(db_session, plan.id)
