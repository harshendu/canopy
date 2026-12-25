"""Sharing your own knowledge index (USER_FLOWS §LS5b): a person shares the entries their own
sessions pushed for one repository of a project, and everyone who uses canopy sees the live ones
until they, a planner of the project or an admin stops it. Never automatic, never an agent's, never
under impersonation; a session's later pushes are shared until sharing stops."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import event
from sqlmodel import select

from app.core import events
from app.core.security import hash_password
from app.models.architecture import ArchitectureComponent
from app.models.base import UserRole, utcnow
from app.models.doc import DocReference
from app.models.learning import KnowledgeEntry, KnowledgeShare
from app.models.project import Task
from app.models.team import Engineer
from app.models.user import User
from app.models.work import WorkClaim
from app.services import knowledge_index
from tests.conftest import IS_SQLITE
from tests.test_knowledge_index import API, _list, _push, _refs, _rule, _world
from tests.test_lifecycle_trace import _world as _trace_world

SHARE_WHAT_TO_DO = (
    "Sharing knowledge is a person's choice: they do it in canopy, on the project's Governance "
    "-> Knowledge tab (Share with everyone). Tell the user; the entries stay theirs until then.")
STOP_WHAT_TO_DO = (
    "Stopping a share is a person's act: the person who shared, a planner of the project or an "
    "admin does it in canopy, on Governance -> Knowledge.")
IMPERSONATING = (
    "A personal index is its owner's alone: it is not shared or stopped while you act as "
    "someone else.")
NOT_ALLOWED = (
    "Sharing on this project needs a part in it: a planner of this project, its owner, or a "
    "task you are assigned or have claimed (viewers cannot).")
NOT_ALLOWED_STOP = (
    "Only the person who shared it, a planner of this project or an admin can stop it.")
NOTHING = "There is nothing to share: every entry from that repository is retired."
CHANGED = "These entries changed since they were listed. Read the list again, then share."


async def _person(client: Any, session: Any, w: dict[str, Any], name: str, role: UserRole,
                  engineer: bool = True, full_name: str | None = None) -> int:
    """One more account on `_world`, logged in as `w["h"][name]`."""
    user = User(email=f"{name}@e.com", hashed_password=hash_password("secret123"), role=role,
                full_name=full_name)
    session.add(user)
    await session.flush()
    assert user.id is not None
    if engineer:
        session.add(Engineer(name=name, user_id=user.id))
    await session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": f"{name}@e.com", "password": "secret123"})
    w["h"][name] = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    w["users"][name] = user.id
    return user.id


async def _indexes(client: Any, w: dict[str, Any], who: str,
                   project: str = "pay") -> list[dict[str, Any]]:
    resp = await client.get(f"{API}/knowledge/indexes", params={"project_id": w[project]},
                            headers=w["h"][who])
    assert resp.status_code == 200, resp.text
    return resp.json()["indexes"]


async def _mine(client: Any, w: dict[str, Any], who: str,
                label: str | None = "acme/pay") -> dict[str, Any]:
    [index] = [i for i in await _indexes(client, w, who)
               if i["yours"] and i["scope_label"] == label]
    return index


async def _share(client: Any, w: dict[str, Any], who: str, index: dict[str, Any],
                 **over: Any) -> Any:
    body = {"project_id": w["pay"], "index_key": index["index_key"], "digest": index["digest"],
            **over}
    return await client.post(f"{API}/knowledge/shares", json=body, headers=w["h"][who])


async def _stop(client: Any, w: dict[str, Any], who: str, share_id: int) -> Any:
    return await client.delete(f"{API}/knowledge/shares/{share_id}", headers=w["h"][who])


async def _entry_seen(client: Any, w: dict[str, Any], who: str) -> list[str]:
    return _refs(await _list(client, w, who))


def _code(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["detail"]["code"]


@pytest.mark.asyncio
async def test_sharing_makes_a_personal_index_seen_by_everyone(client, db_session) -> None:
    w = await _world(client, db_session)
    await _person(client, db_session, w, "viewer", UserRole.viewer, engineer=False)
    user = await db_session.get(User, w["users"]["arch"])
    assert user is not None
    user.full_name = "  Ana\n  Lima  "
    await db_session.commit()
    pushed = await _push(client, w, "arch", [_rule("[ORG:a1]"), _rule("[ORG:a2]")])
    assert pushed.json()["visibility"] == "personal"
    assert await _entry_seen(client, w, "eng") == []
    assert await _entry_seen(client, w, "viewer") == []

    mine = await _mine(client, w, "arch")
    assert (mine["shared"], mine["share_id"], mine["shared_at"], mine["entries"],
            mine["can_share"], mine["can_stop"], mine["owner"]) == (
        False, None, None, 2, True, False, "Ana Lima")
    assert [t["ref"] for t in mine["titles"]] == ["[ORG:a1]", "[ORG:a2]"] and mine["digest"]

    resp = await _share(client, w, "arch", mine)
    assert resp.status_code == 200, resp.text
    shared = resp.json()
    assert (shared["shared"], shared["can_share"], shared["can_stop"]) == (True, False, True)
    assert shared["share_id"] and shared["shared_at"] and shared["stopped_at"] is None

    for who in ("eng", "viewer", "admin", "other"):
        assert await _entry_seen(client, w, who) == ["[ORG:a1]", "[ORG:a2]"]
        [other] = await _indexes(client, w, who)
        assert (other["owner"], other["yours"], other["shared"], other["entries"],
                other["titles"], other["digest"], other["can_share"]) == (
            "Ana Lima", False, True, 2, [], None, False)
    entry = (await _list(client, w, "eng"))["entries"][0]
    assert (entry["shared_by"], entry["yours"], entry["personal"]) == ("Ana Lima", False, False)
    own = (await _list(client, w, "arch"))["entries"][0]
    assert (own["shared_by"], own["yours"], own["personal"]) == ("Ana Lima", True, False)


@pytest.mark.asyncio
async def test_a_name_is_never_the_email(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    assert mine["owner"] == f"user {w['users']['arch']}"
    assert (await _share(client, w, "arch", mine)).status_code == 200
    [entry] = (await _list(client, w, "eng"))["entries"]
    assert entry["shared_by"] == f"user {w['users']['arch']}"


@pytest.mark.asyncio
async def test_only_live_entries_are_shared(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [
        _rule("[ORG:a1]"), _rule("[ORG:a2]", state="proposed"),
        _rule("[ORG:a3]", state="retired")], source_version="r1")
    mine = await _mine(client, w, "arch")
    assert [t["ref"] for t in mine["titles"]] == ["[ORG:a1]", "[ORG:a2]"]
    assert mine["entries"] == 2
    assert (await _share(client, w, "arch", mine)).status_code == 200
    assert await _entry_seen(client, w, "eng") == ["[ORG:a1]", "[ORG:a2]"]
    seen = await _list(client, w, "eng", include_retired=True)
    assert _refs(seen) == ["[ORG:a1]", "[ORG:a2]"]
    # retired later, it leaves everyone's view at once; the owner keeps it
    await _push(client, w, "arch", [], source_version="r2", retired=["[ORG:a1]"])
    assert _refs(await _list(client, w, "eng", include_retired=True)) == ["[ORG:a2]"]
    own = (await _list(client, w, "arch", include_retired=True))["entries"]
    by_ref = {e["ref"]: e for e in own}
    assert (by_ref["[ORG:a1]"]["shared_by"], by_ref["[ORG:a1]"]["personal"]) == (None, True)
    [index] = await _indexes(client, w, "eng")
    assert index["entries"] == 1


@pytest.mark.asyncio
async def test_a_share_covers_one_index_only(client, db_session) -> None:
    w = await _world(client, db_session)
    await _person(client, db_session, w, "viewer", UserRole.viewer, engineer=False)
    await _push(client, w, "arch", [_rule("[ORG:pay]")])
    await _push(client, w, "arch", [_rule("[ORG:web]")], scope_label="acme/web")
    await _push(client, w, "arch", [_rule("[ORG:glob]")], scope_level="workspace",
                scope_label=None)
    await _push(client, w, "other", [_rule("[ORG:theirs]")])  # same label, another person
    await _push(client, w, "arch", [_rule("[ORG:ops]")], project_id=w["ops"])

    index = await _mine(client, w, "arch")
    assert index["scope_label"] == "acme/pay"
    # A pusher's library (Global) entries are never an index of a project
    assert {i["scope_label"] for i in await _indexes(client, w, "arch")} == {
        "acme/pay", "acme/web"}
    assert (await _share(client, w, "arch", index)).status_code == 200
    assert await _entry_seen(client, w, "viewer") == ["[ORG:pay]"]
    assert await _indexes(client, w, "viewer", "ops") == []
    # the same label in another project is another index
    [there] = await _indexes(client, w, "arch", "ops")
    assert there["shared"] is False and there["index_key"] != index["index_key"]
    assert await _entry_seen(client, w, "other") == ["[ORG:pay]", "[ORG:theirs]"]
    # a push that names no repository is its own index, with no label
    await _push(client, w, "arch", [_rule("[ORG:bare]")], scope_label=None)
    bare = await _mine(client, w, "arch", None)
    assert bare["entries"] == 1 and bare["index_key"] != index["index_key"]
    assert (await _share(client, w, "arch", bare)).status_code == 200
    [theirs] = [i for i in await _indexes(client, w, "viewer") if i["scope_label"] is None]
    assert theirs["shared"] is True


@pytest.mark.asyncio
async def test_sharing_names_what_was_listed(client, db_session) -> None:
    w = await _world(client, db_session)
    link = "https://docs.example.com/mine#a1"
    base = _rule("[ORG:a1]", home_url=link)
    recipe = {"ref": "RR:pay", "kind": "run_recipe", "title": "compose",
              "targets": [{"name": "local", "kind": "compose", "on": "anywhere"}]}
    await _push(client, w, "arch", [base, recipe], source_version="r1")

    async def change(entry: dict[str, Any], version: str) -> dict[str, Any]:
        stale = await _mine(client, w, "arch")
        await _push(client, w, "arch", [entry], source_version=version)
        resp = await _share(client, w, "arch", stale)
        assert _code(resp) == (409, "index_changed"), resp.text
        assert resp.json()["detail"]["message"] == CHANGED
        return await _mine(client, w, "arch")

    # a changed link, title, kind or target changes what was listed
    await change(_rule("[ORG:a1]", home_url="https://docs.example.com/mine#other"), "r2")
    await change(_rule("[ORG:a1]", "Another title", home_url=link), "r3")
    await change(_rule("[ORG:a1]", "Another title", home_url=link, kind="decision_check"), "r4")
    fresh = await change({**recipe, "targets": [
        {"name": "local", "kind": "compose", "on": "machine:box"}]}, "r5")
    assert (await _indexes(client, w, "eng")) == []  # nothing was shared by a refusal

    # a new entry too, and a retirement
    stale = fresh
    await _push(client, w, "arch", [_rule("[ORG:new]")], source_version="r5")
    assert _code(await _share(client, w, "arch", stale)) == (409, "index_changed")
    stale = await _mine(client, w, "arch")
    await _push(client, w, "arch", [], source_version="r6", retired=["[ORG:new]"])
    assert _code(await _share(client, w, "arch", stale)) == (409, "index_changed")
    # a push that changes none of those (a new version, a count) does not
    listed = await _mine(client, w, "arch")
    await _push(client, w, "arch", [_rule("[ORG:a1]", "Another title", home_url=link,
                                          kind="decision_check", counts={"citations": 3})],
                source_version="r7")
    assert (await _share(client, w, "arch", listed)).status_code == 200


@pytest.mark.asyncio
async def test_who_may_share(client, db_session) -> None:
    w = await _world(client, db_session)
    await _person(client, db_session, w, "viewer", UserRole.viewer)
    assignee = await _person(client, db_session, w, "assignee", UserRole.engineer)
    claimer = await _person(client, db_session, w, "claimer", UserRole.engineer)
    await _person(client, db_session, w, "stranger", UserRole.engineer)
    await _person(client, db_session, w, "lead", UserRole.engineering_manager)

    async def engineer_of(user_id: int) -> int:
        [eng] = (await db_session.execute(
            select(Engineer).where(Engineer.user_id == user_id))).scalars().all()
        assert eng.id is not None
        return eng.id

    worked = Task(project_id=w["pay"], name="Build", position=1)
    claimed = Task(project_id=w["pay"], name="Past", position=2)
    elsewhere = Task(project_id=w["ops"], name="Elsewhere", position=1,
                     assignee_engineer_id=await engineer_of(w["users"]["stranger"]))
    # a viewer with a part in the project (an engineer record and an assigned task)
    viewing = Task(project_id=w["pay"], name="Watch", position=3,
                   assignee_engineer_id=await engineer_of(w["users"]["viewer"]))
    db_session.add_all([worked, claimed, elsewhere, viewing])
    await db_session.flush()
    worked.assignee_engineer_id = await engineer_of(assignee)
    db_session.add(WorkClaim(
        task_id=claimed.id or 0, role="implementer", stage="In Progress", state="released",
        user_id=claimer, idempotency_key="old-claim", lease_expires_at=utcnow()))
    await db_session.commit()

    everyone = ("admin", "other", "eng", "viewer", "assignee", "claimer", "stranger", "lead",
                "arch")
    for who in everyone:
        pushed = await _push(client, w, who, [_rule(f"[ORG:{who}]")])
        assert pushed.status_code == 200, pushed.text

    # admin, the seated planner (the project's owner), an assignee and a past claimant may
    for who in ("admin", "arch", "assignee", "claimer"):
        mine = await _mine(client, w, who)
        assert mine["can_share"] is True, who
        assert (await _share(client, w, who, mine)).status_code == 200, who
    # a viewer (even with an assigned task here), an engineer with no record, one with no part
    # in this project (an assignment elsewhere is none) and planners not seated here may not
    for who in ("viewer", "eng", "stranger", "other", "lead"):
        mine = await _mine(client, w, who)
        assert mine["can_share"] is False, who
        resp = await _share(client, w, who, mine)
        assert _code(resp) == (403, "not_allowed_to_share"), who
        assert resp.json()["detail"]["message"] == NOT_ALLOWED


@pytest.mark.asyncio
async def test_a_project_owner_who_is_an_engineer_may_share(client, db_session) -> None:
    w = await _world(client, db_session)
    owner = await _person(client, db_session, w, "owner", UserRole.engineer)
    [eng] = (await db_session.execute(
        select(Engineer).where(Engineer.user_id == owner))).scalars().all()
    project = await db_session.get(knowledge_index.Project, w["pay"])
    assert project is not None
    project.owner_engineer_id = eng.id
    await db_session.commit()
    await _push(client, w, "owner", [_rule("[ORG:o]")])
    assert (await _share(client, w, "owner", await _mine(client, w, "owner"))).status_code == 200


@pytest.mark.asyncio
async def test_what_is_not_yours_is_not_found_and_retired_is_nothing(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    await _push(client, w, "arch", [_rule("[ORG:g]")], scope_level="workspace",
                scope_label=None)
    mine = await _mine(client, w, "arch")
    none = "You have no entries under that repository in this project."
    # another's key, a made-up key, your own key in another project, and a Global index
    for who, over in (("other", {}), ("arch", {"index_key": "0" * 64}),
                      ("arch", {"project_id": w["ops"]})):
        resp = await _share(client, w, who, mine, **over)
        assert _code(resp) == (404, "not_found"), over
        assert resp.json()["detail"]["message"] == none
    library = knowledge_index.index_key_for(
        knowledge_index.SOURCE, knowledge_index.WORKSPACE_KEY, f"user:{w['users']['arch']}")
    assert _code(await _share(client, w, "arch", mine, index_key=library)) == (404, "not_found")
    gone = await _share(client, w, "arch", mine, project_id=10_000)
    assert _code(gone) == (404, "not_found")
    assert gone.json()["detail"]["message"] == "Project not found"

    await _push(client, w, "arch", [], source_version="r2", complete=True)
    retired = await _share(client, w, "arch", mine)
    assert _code(retired) == (409, "nothing_to_share")
    assert retired.json()["detail"]["message"] == NOTHING
    # nothing live and never shared: no row to offer anyone
    assert await _indexes(client, w, "arch") == []


@pytest.mark.asyncio
async def test_who_may_stop(client, db_session) -> None:
    w = await _world(client, db_session)
    owner = await _person(client, db_session, w, "owner", UserRole.engineer,
                          full_name="Leo Martins")
    await _person(client, db_session, w, "stranger", UserRole.engineer)
    seated = await _person(client, db_session, w, "claimer", UserRole.engineer)
    task = Task(project_id=w["pay"], name="Past", position=1)
    db_session.add(task)
    await db_session.flush()
    for user in (owner, seated):
        db_session.add(WorkClaim(
            task_id=task.id or 0, role="implementer", stage="In Progress", state="released",
            user_id=user, idempotency_key=f"claim-{user}", lease_expires_at=utcnow()))
    await db_session.commit()
    await _push(client, w, "owner", [_rule("[ORG:o]")])
    shared = (await _share(client, w, "owner", await _mine(client, w, "owner"))).json()
    share_id = shared["share_id"]

    for who in ("stranger", "claimer", "other", "eng"):
        assert (await _indexes(client, w, who))[0]["can_stop"] is False
    # the role changes (the hand-over case): the share is paused, and the owner, a planner of
    # the project and an admin can still stop it
    user = await db_session.get(User, owner)
    assert user is not None
    user.role = UserRole.viewer
    await db_session.commit()

    for who in ("stranger", "claimer", "other", "eng"):
        resp = await _stop(client, w, who, share_id)
        assert _code(resp) == (403, "not_allowed_to_stop"), who
        assert resp.json()["detail"]["message"] == NOT_ALLOWED_STOP
        assert await _indexes(client, w, who) == []
    assert (await _stop(client, w, "arch", 10_000)).status_code == 404
    for who in ("owner", "arch", "admin"):
        assert (await _indexes(client, w, who))[0]["can_stop"] is True, who

    stopped = (await _stop(client, w, "arch", share_id)).json()
    assert (stopped["shared"], stopped["share_id"], stopped["stopped_by"],
            stopped["can_stop"]) == (False, share_id, f"user {w['users']['arch']}", False)
    assert stopped["stopped_by_owner"] is False
    assert stopped["stopped_at"]
    # a stopped share gives nobody a count of the owner's now personal entries
    await _push(client, w, "owner", [_rule("[ORG:later]")])
    again = await _stop(client, w, "arch", share_id)
    assert again.status_code == 200
    assert (again.json()["entries"], again.json()["titles"]) == (0, [])
    assert again.json()["stopped_at"] == stopped["stopped_at"]
    assert await _indexes(client, w, "arch") == []
    assert await _entry_seen(client, w, "arch") == []
    theirs = await _mine(client, w, "owner")
    assert (theirs["stopped_by"], theirs["entries"], theirs["shared"],
            theirs["can_share"]) == (f"user {w['users']['arch']}", 2, False, False)  # a viewer
    assert theirs["stopped_by_owner"] is False


@pytest.mark.asyncio
async def test_the_owner_stops_their_own_and_an_admin_anyones(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    share_id = (await _share(client, w, "arch", await _mine(client, w, "arch"))).json()[
        "share_id"]
    first = await _stop(client, w, "arch", share_id)
    assert first.status_code == 200
    assert first.json()["stopped_by"] == f"user {w['users']['arch']}"
    assert first.json()["stopped_by_owner"] is True
    assert (await _stop(client, w, "arch", share_id)).status_code == 200
    assert (await _share(client, w, "arch", await _mine(client, w, "arch"))).status_code == 200
    by_admin = await _stop(client, w, "admin", share_id)
    assert by_admin.status_code == 200
    assert by_admin.json()["stopped_by"] == f"user {w['users']['admin']}"
    assert by_admin.json()["stopped_by_owner"] is False
    assert (await _mine(client, w, "arch"))["stopped_by_owner"] is False


@pytest.mark.asyncio
async def test_stop_then_share_again(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    first = (await _share(client, w, "arch", mine)).json()
    # sharing twice changes nothing (a double click, a retry): the digest is not asked for
    again = await _share(client, w, "arch", mine, digest="f" * 64)
    assert again.status_code == 200
    assert (again.json()["share_id"], again.json()["shared_at"]) == (
        first["share_id"], first["shared_at"])
    assert (await _stop(client, w, "arch", first["share_id"])).status_code == 200
    assert await _entry_seen(client, w, "eng") == []
    stopped = await _mine(client, w, "arch")
    assert (stopped["shared"], stopped["can_share"], stopped["share_id"]) == (
        False, True, first["share_id"])
    # shared again, the same row: the stop is forgotten
    await _push(client, w, "arch", [_rule("[ORG:a2]")])
    assert stopped["stopped_by_owner"] is True
    assert _code(await _share(client, w, "arch", stopped)) == (409, "index_changed")
    back = (await _share(client, w, "arch", await _mine(client, w, "arch"))).json()
    assert (back["share_id"], back["shared"], back["stopped_at"], back["stopped_by"]) == (
        first["share_id"], True, None, None)
    assert back["stopped_by_owner"] is False
    assert await _entry_seen(client, w, "eng") == ["[ORG:a1]", "[ORG:a2]"]
    rows = (await db_session.execute(select(KnowledgeShare))).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_a_key_is_matched_exactly(client, db_session) -> None:
    """MariaDB's and MySQL's collations ignore case: another spelling of one's own key is not
    that key, on any database (a share stored under it would publish entries that the lists still
    call their owner's alone)."""
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    other_case = mine["index_key"].upper()
    nothing = {"code": "not_found",
               "message": "You have no entries under that repository in this project."}

    async def refused() -> None:
        resp = await _share(client, w, "arch", mine, index_key=other_case)
        assert (resp.status_code, resp.json()["detail"]) == (404, nothing), resp.text

    await refused()
    assert await _entry_seen(client, w, "eng") == []
    assert (await db_session.execute(select(KnowledgeShare))).scalars().all() == []
    # nor does it find the share made under the key itself, stopped or not
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]
    await refused()
    assert (await _stop(client, w, "arch", share_id)).status_code == 200
    await refused()
    assert await _entry_seen(client, w, "eng") == []


@pytest.mark.asyncio
async def test_two_shares_at_once_make_one_row(client, db_session, monkeypatch) -> None:
    """The second of two concurrent shares finds none, then loses to the unique key."""
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    first = (await _share(client, w, "arch", mine)).json()
    real = knowledge_index._share_of
    missed: list[str] = []

    async def late(session: Any, index_key: str, **kw: Any) -> Any:
        if not missed:
            missed.append(index_key)
            return None
        return await real(session, index_key, **kw)

    monkeypatch.setattr(knowledge_index, "_share_of", late)
    resp = await _share(client, w, "arch", mine)
    assert resp.status_code == 200, resp.text
    assert resp.json()["share_id"] == first["share_id"] and missed


@pytest.mark.asyncio
@pytest.mark.skipif(IS_SQLITE, reason="a race needs a server database: its own connections")
async def test_first_shares_at_once_are_all_answered(client, db_session, monkeypatch) -> None:
    """Six first shares of one index, each of which found no row: one makes it, and the five
    that lose to the unique key answer with it. A loser holds a shared lock on that key from its
    refused insert, so asking to lock the row for update deadlocks them (MySQL, MariaDB)."""
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    real = knowledge_index._share_of
    everyone = asyncio.Barrier(6)

    async def together(session: Any, index_key: str, *, latest: bool = False) -> Any:
        found = await real(session, index_key, latest=latest)
        if not latest:
            await asyncio.wait_for(everyone.wait(), timeout=20)
        return found

    monkeypatch.setattr(knowledge_index, "_share_of", together)
    answers = await asyncio.gather(*[_share(client, w, "arch", mine) for _ in range(6)])

    assert [r.status_code for r in answers] == [200] * 6, [r.text for r in answers]
    assert {(r.json()["shared"], r.json()["share_id"]) for r in answers} == {
        (True, answers[0].json()["share_id"])}
    rows = (await db_session.execute(select(KnowledgeShare))).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
@pytest.mark.skipif(IS_SQLITE, reason="a race needs a server database: its own connections")
async def test_share_and_stop_at_once_take_turns(client, db_session) -> None:
    """Sharing again and stopping, several at once: each answers, and the one row is as the
    last of them left it."""
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]
    for _ in range(3):
        assert (await _stop(client, w, "arch", share_id)).status_code == 200
        answers = await asyncio.gather(*[
            call for _ in range(3)
            for call in (_share(client, w, "arch", mine), _stop(client, w, "arch", share_id))])
        assert [r.status_code for r in answers] == [200] * 6, [r.text for r in answers]
    db_session.expire_all()
    [row] = (await db_session.execute(select(KnowledgeShare))).scalars().all()
    assert row.id == share_id


async def _set_user(session: Any, user_id: int, **values: Any) -> None:
    user = await session.get(User, user_id, populate_existing=True)
    assert user is not None
    for name, value in values.items():
        setattr(user, name, value)
    await session.commit()


@pytest.mark.asyncio
async def test_a_share_pauses_while_its_owner_could_not_make_it(client, db_session) -> None:
    """H5: checked at each push and each read; paused, not ended."""
    w = await _world(client, db_session)
    arch = w["users"]["arch"]
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    share = (await _share(client, w, "arch", await _mine(client, w, "arch"))).json()
    assert share["paused"] is False
    await _set_user(db_session, arch, role=UserRole.viewer)

    assert await _entry_seen(client, w, "eng") == []
    assert await _indexes(client, w, "eng") == []
    # the push says so, and what it brings is the owner's alone
    published: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
    events._subscribers.add(published)
    try:
        later = (await _push(client, w, "arch", [_rule("[ORG:a2]")])).json()
    finally:
        events._subscribers.discard(published)
    assert (later["shared_through"], later["visibility"], later["share_paused"]) == (
        None, "personal", True)
    assert published.empty()
    assert await _entry_seen(client, w, "arch") == ["[ORG:a1]", "[ORG:a2]"]
    entry = (await _list(client, w, "arch"))["entries"][0]
    assert (entry["personal"], entry["shared_by"]) == (True, None)
    mine = await _mine(client, w, "arch")
    assert (mine["shared"], mine["paused"], mine["entries"], mine["can_share"],
            mine["can_stop"], mine["stopped_at"]) == (False, True, 2, False, True, None)
    # who may stop it still can, and is told no count of what is now personal
    [seen] = await _indexes(client, w, "admin")
    assert (seen["yours"], seen["shared"], seen["paused"], seen["entries"], seen["titles"],
            seen["can_stop"]) == (False, False, True, 0, [], True)

    # back in their role, the share stands as it was
    await _set_user(db_session, arch, role=UserRole.architect)
    assert await _entry_seen(client, w, "eng") == ["[ORG:a1]", "[ORG:a2]"]
    again = (await _push(client, w, "arch", [_rule("[ORG:a2]")])).json()
    assert (again["shared_through"], again["share_paused"]) == ("share", False)
    assert (await _mine(client, w, "arch"))["shared_at"] == share["shared_at"]
    # an account switched off publishes nothing
    await _set_user(db_session, arch, is_active=False)
    assert await _entry_seen(client, w, "eng") == []
    # stopped while paused, it does not come back
    stopped = await _stop(client, w, "admin", share["share_id"])
    assert (stopped.status_code, stopped.json()["paused"]) == (200, False)
    await _set_user(db_session, arch, is_active=True)
    assert await _entry_seen(client, w, "eng") == []


@pytest.mark.asyncio
async def test_a_share_pauses_once_its_owner_has_no_part_in_the_project(
    client, db_session
) -> None:
    w = await _world(client, db_session)
    user_id = await _person(client, db_session, w, "dev", UserRole.engineer)
    [eng] = (await db_session.execute(
        select(Engineer).where(Engineer.user_id == user_id))).scalars().all()
    task = Task(project_id=w["pay"], name="Build", position=1, assignee_engineer_id=eng.id)
    db_session.add(task)
    await db_session.commit()
    await _push(client, w, "dev", [_rule("[ORG:d]")])
    assert (await _share(client, w, "dev", await _mine(client, w, "dev"))).status_code == 200
    assert await _entry_seen(client, w, "eng") == ["[ORG:d]"]
    task.assignee_engineer_id = None
    await db_session.commit()
    assert await _entry_seen(client, w, "eng") == []


@pytest.mark.asyncio
async def test_a_paused_share_takes_no_push_from_a_token_for_another_project(
    client, db_session
) -> None:
    """It would show to everyone once its owner may share again."""
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    await _share(client, w, "arch", await _mine(client, w, "arch"))
    await _set_user(db_session, w["users"]["arch"], role=UserRole.viewer)
    minted = await client.post(f"{API}/auth/agent-token", headers=w["h"]["arch"],
                               json={"label": "elsewhere", "project_ids": [w["ops"]]})
    w["h"]["elsewhere"] = {"Authorization": f"Bearer {minted.json()['access_token']}"}
    resp = await _push(client, w, "elsewhere", [_rule("[ORG:new]")])
    assert _code(resp) == (403, "token_project_scope")


@pytest.mark.asyncio
async def test_reading_many_shares_takes_no_query_per_share(client, db_session) -> None:
    w = await _world(client, db_session)
    counted: list[str] = []

    def count(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        counted.append(statement)

    async def queries() -> int:
        counted.clear()
        await _list(client, w, "eng")
        return len(counted)

    async def share(n: int) -> None:
        who = f"dev{n}"
        user_id = await _person(client, db_session, w, who, UserRole.engineer)
        [eng] = (await db_session.execute(
            select(Engineer).where(Engineer.user_id == user_id))).scalars().all()
        db_session.add(Task(project_id=w["pay"], name=who, position=n,
                            assignee_engineer_id=eng.id))
        await db_session.commit()
        await _push(client, w, who, [_rule(f"[ORG:{who}]")])
        assert (await _share(client, w, who, await _mine(client, w, who))).status_code == 200

    bind = db_session.get_bind()
    event.listen(bind, "before_cursor_execute", count)
    try:
        await share(1)
        one = await queries()
        for n in range(2, 6):
            await share(n)
        assert await queries() == one and one > 0
    finally:
        event.remove(bind, "before_cursor_execute", count)
    assert len(await _entry_seen(client, w, "eng")) == 5


@pytest.mark.asyncio
async def test_an_agent_token_neither_shares_nor_stops(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    minted = await client.post(f"{API}/auth/agent-token", headers=w["h"]["arch"],
                               json={"label": "bot"})
    assert minted.status_code in (200, 201), minted.text
    w["h"]["bot"] = {"Authorization": f"Bearer {minted.json()['access_token']}"}

    resp = await _share(client, w, "bot", mine)
    assert _code(resp) == (403, "human_only")
    assert resp.json()["detail"]["what_to_do"] == SHARE_WHAT_TO_DO
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]
    resp = await _stop(client, w, "bot", share_id)
    assert _code(resp) == (403, "human_only")
    assert resp.json()["detail"]["what_to_do"] == STOP_WHAT_TO_DO
    assert (await _indexes(client, w, "eng"))[0]["shared"] is True
    # an agent token reads its issuer's indexes, as it reads the list
    assert (await _indexes(client, w, "bot"))[0]["yours"] is True


@pytest.mark.asyncio
async def test_impersonation_neither_shares_nor_reads_personal(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:mine]")])
    await _push(client, w, "eng", [_rule("[ORG:eng]")])
    mine = await _mine(client, w, "arch")

    async def acting_as(who: str) -> str:
        imp = await client.post(f"{API}/auth/impersonate/{w['users'][who]}",
                                headers=w["h"]["admin"])
        w["h"][f"as_{who}"] = {"Authorization": f"Bearer {imp.json()['access_token']}"}
        return f"as_{who}"

    as_arch = await acting_as("arch")
    assert await _indexes(client, w, as_arch) == []
    resp = await _share(client, w, as_arch, mine)
    assert _code(resp) == (403, "impersonating")
    assert resp.json()["detail"]["message"] == IMPERSONATING

    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]
    # shares only, with no titles and nothing to do to them
    [index] = await _indexes(client, w, as_arch)
    assert (index["yours"], index["shared"], index["titles"], index["digest"],
            index["can_share"], index["can_stop"], index["entries"]) == (
        False, True, [], None, False, False, 1)
    [entry] = (await _list(client, w, as_arch))["entries"]
    assert (entry["ref"], entry["yours"], entry["shared_by"]) == (
        "[ORG:mine]", False, f"user {w['users']['arch']}")
    resp = await _stop(client, w, as_arch, share_id)
    assert _code(resp) == (403, "impersonating")
    assert resp.json()["detail"]["message"] == IMPERSONATING


@pytest.mark.asyncio
async def test_link_off_409_and_gate_off_403(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]

    async def answers(code: int, detail: str) -> None:
        for resp in (
            await client.get(f"{API}/knowledge/indexes", params={"project_id": w["pay"]},
                             headers=w["h"]["arch"]),
            await _share(client, w, "arch", mine),
            await _stop(client, w, "arch", share_id),
        ):
            assert _code(resp) == (code, detail), resp.text

    await client.put(f"{API}/admin/learning-suite", json={"mode": "standalone"},
                     headers=w["h"]["admin"])
    await answers(409, "learning_suite_off")
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=w["h"]["admin"])
    await client.patch(f"{API}/admin/features/governance.docs", json={"enabled": False},
                       headers=w["h"]["admin"])
    await answers(403, "feature_disabled")
    await client.patch(f"{API}/admin/features/governance.docs", json={"enabled": True},
                       headers=w["h"]["admin"])
    assert await _entry_seen(client, w, "eng") == ["[ORG:a1]"]


@pytest.mark.asyncio
async def test_sharing_and_stopping_publish_an_event(client, db_session, monkeypatch) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    events: list[dict[str, Any]] = []

    async def note(event: dict[str, Any]) -> None:
        events.append(event)

    from app.api.v1 import knowledge as route

    monkeypatch.setattr(route, "publish", note)
    mine = await _mine(client, w, "arch")
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]
    assert events == [{"type": "knowledge", "project_id": w["pay"]}]
    await _share(client, w, "arch", mine)  # already shared: nothing changed
    assert len(events) == 1
    await _stop(client, w, "arch", share_id)
    await _stop(client, w, "arch", share_id)  # already stopped
    assert events == [{"type": "knowledge", "project_id": w["pay"]}] * 2


@pytest.mark.asyncio
async def test_a_deleted_projects_shares_go_with_it(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    await _share(client, w, "arch", await _mine(client, w, "arch"))
    resp = await client.delete(f"{API}/projects/{w['pay']}", headers=w["h"]["admin"])
    assert resp.status_code in (200, 204), resp.text
    db_session.expire_all()
    assert (await db_session.execute(select(KnowledgeShare))).scalars().all() == []


# --------------------------------------------------------------------------- #
# Pushes into a shared index
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_later_pushes_are_shared_and_publish(client, db_session) -> None:
    w = await _world(client, db_session)
    first = await _push(client, w, "arch", [_rule("[ORG:a1]")], source_version="r1")
    assert (first.json()["shared_through"], first.json()["visibility"]) == (None, "personal")
    assert (await _share(client, w, "arch", await _mine(client, w, "arch"))).status_code == 200
    published: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
    events._subscribers.add(published)
    try:
        later = await _push(client, w, "arch", [_rule("[ORG:a1]"), _rule("[ORG:a2]")],
                            source_version="r1")
        # shared either way: a suite before 0.39.0 reads only `visibility`, so it says shared
        assert (later.json()["shared_through"], later.json()["visibility"]) == (
            "share", "shared")
        assert published.get_nowait() == {"type": "knowledge", "project_id": w["pay"]}
        assert await _entry_seen(client, w, "eng") == ["[ORG:a1]", "[ORG:a2]"]
        # a resend that changes nothing tells nobody
        again = await _push(client, w, "arch", [_rule("[ORG:a2]")], source_version="r1")
        assert again.json()["shared_through"] == "share" and published.empty()
        # another label, another person and Global stay personal and quiet
        for who, over in (("arch", {"scope_label": "acme/web"}), ("other", {}),
                          ("arch", {"scope_level": "workspace", "scope_label": None})):
            resp = await _push(client, w, who, [_rule(f"[ORG:{who}{over!s:.3}]")], **over)
            assert resp.json()["shared_through"] is None, over
        assert published.empty()
        # labels compare case-folded; a push from a personal document is not part of the index
        cased = await _push(client, w, "arch", [_rule("[ORG:cased]")], scope_label="ACME/Pay")
        assert cased.json()["shared_through"] == "share"
        published.get_nowait()
        mine_doc = DocReference(url="https://docs.example.com/arch/register", kind="other",
                                title="Arch's register", private_to_user_id=w["users"]["arch"])
        db_session.add(mine_doc)
        await db_session.commit()
        unshared = await _push(client, w, "arch", [_rule("[ORG:doc]")], home_doc_id=mine_doc.id)
        assert unshared.status_code == 200, unshared.text
        assert unshared.json()["shared_through"] is None and published.empty()
        assert "[ORG:doc]" not in await _entry_seen(client, w, "eng")
        # a shared home document is shared as before
        home = await _push(client, w, "arch", [_rule("[ORG:h]")], home_doc_id=w["shared"])
        assert (home.json()["shared_through"], home.json()["visibility"]) == (
            "home_document", "shared")
        assert published.get_nowait() == {"type": "knowledge", "project_id": w["pay"]}
    finally:
        events._subscribers.discard(published)


@pytest.mark.asyncio
async def test_a_token_for_another_project_cannot_push_into_a_share(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]")], source_version="r1")
    mine = await _mine(client, w, "arch")
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]

    async def token(name: str, projects: list[int]) -> str:
        resp = await client.post(f"{API}/auth/agent-token", headers=w["h"]["arch"],
                                 json={"label": name, "project_ids": projects})
        assert resp.status_code in (200, 201), resp.text
        w["h"][name] = {"Authorization": f"Bearer {resp.json()['access_token']}"}
        return name

    elsewhere = await token("elsewhere", [w["ops"]])
    covering = await token("covering", [w["pay"], w["ops"]])
    rows = (await db_session.execute(select(KnowledgeEntry))).scalars().all()
    before = [(r.ref, r.title, r.state) for r in rows]
    refused = (
        {"entries": [_rule("[ORG:new]")]},
        {"entries": [_rule("[ORG:a1]", "Rewritten by another project's token")]},
        {"entries": [], "source_version": "r2", "complete": True},
        {"entries": [], "source_version": "r2", "retired": ["[ORG:a1]"]},
    )
    for push in refused:
        resp = await _push(client, w, elsewhere, push.pop("entries"), **push)
        assert _code(resp) == (403, "token_project_scope"), resp.text
        assert resp.json()["detail"]["message"] == (
            "This agent token is limited to other projects, and these entries are shared on "
            "one it does not cover.")
    db_session.expire_all()
    rows = (await db_session.execute(select(KnowledgeEntry))).scalars().all()
    assert [(r.ref, r.title, r.state) for r in rows] == before

    # an unshared index of the same project is anyone's token's, and so is Global
    other = await _push(client, w, elsewhere, [_rule("[ORG:b]")], scope_label="acme/web")
    assert other.status_code == 200, other.text
    glob = await _push(client, w, elsewhere, [_rule("[ORG:g]")], scope_level="workspace",
                       scope_label=None)
    assert glob.status_code == 200, glob.text
    # a token that covers the project pushes into the share
    covered = await _push(client, w, covering, [_rule("[ORG:c]")])
    assert covered.status_code == 200 and covered.json()["shared_through"] == "share"
    # once the share is stopped, the refused push is taken
    assert (await _stop(client, w, "arch", share_id)).status_code == 200
    taken = await _push(client, w, elsewhere, [_rule("[ORG:new]")])
    assert taken.status_code == 200 and taken.json()["shared_through"] is None


# --------------------------------------------------------------------------- #
# Every read says who shared it
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_every_read_carries_who_shared(client, db_session) -> None:
    w = await _trace_world(client, db_session)
    linked = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                              headers=w["h"]["admin"])
    assert linked.status_code == 200, linked.text
    arch = (await db_session.execute(
        select(User).where(User.email == "arch@e.com"))).scalar_one()
    arch.full_name = "Ana Lima"
    refunds = (await db_session.execute(
        select(ArchitectureComponent).where(ArchitectureComponent.name == "Refunds"))
    ).scalar_one()
    component_id = refunds.id
    await db_session.commit()
    pushed = await client.post(f"{API}/knowledge/push", headers=w["h"]["arch"], json={
        "project_id": w["pay"], "scope_label": "acme/pay",
        "entries": [{"ref": "DC:ADR-0012", "kind": "decision_check",
                     "title": "ADR-0012: amounts as integers", "adr_id": w["adr"],
                     "components": ["Refunds"]}]})
    assert pushed.status_code == 200, pushed.text

    async def read(path: str, who: str, **params: Any) -> Any:
        resp = await client.get(f"{API}{path}", params=params, headers=w["h"][who])
        assert resp.status_code == 200, resp.text
        return resp.json()

    async def carried(who: str) -> list[tuple[str | None, bool]]:
        """Who shared the check, as each read shows it."""
        entries = (await read("/knowledge", who, project_id=w["pay"]))["entries"]
        of_adr = (await read("/knowledge", who, adr_id=w["adr"]))["entries"]
        panel = (await read(f"/architecture/components/{component_id}/knowledge", who))
        trace = await read(f"/lifecycle/features/{w['key']}/traceability", who)
        found = [*entries, *of_adr, *panel["decision_checks"], *trace["decisions"][0]["checks"]]
        assert len(found) == 4, found
        return [(f["shared_by"], f["yours"]) for f in found]

    assert await carried("arch") == [(None, True)] * 4
    [index] = (await read("/knowledge/indexes", "arch", project_id=w["pay"]))["indexes"]
    resp = await client.post(f"{API}/knowledge/shares", headers=w["h"]["arch"], json={
        "project_id": w["pay"], "index_key": index["index_key"], "digest": index["digest"]})
    assert resp.status_code == 200, resp.text
    assert await carried("viewer") == [("Ana Lima", False)] * 4
    assert await carried("arch") == [("Ana Lima", True)] * 4


@pytest.mark.asyncio
async def test_a_name_that_is_an_address_is_never_shown(client, db_session) -> None:
    """The same rule as the queue's holder names (`work_queue.person_name`)."""
    w = await _world(client, db_session)
    for who, name in (("arch", "arch@example.com"), ("admin", "Ann Admin")):
        user = await db_session.get(User, w["users"][who])
        assert user is not None
        user.full_name = name
    await db_session.commit()
    await _push(client, w, "arch", [_rule("[ORG:a1]")])
    mine = await _mine(client, w, "arch")
    assert mine["owner"] == f"user {w['users']['arch']}"
    share_id = (await _share(client, w, "arch", mine)).json()["share_id"]
    assert (await _stop(client, w, "admin", share_id)).json()["stopped_by"] == "Ann Admin"
