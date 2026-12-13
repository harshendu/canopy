"""Client references (docs/LEARNING_SUITE.md §5.4): a create sent twice makes one record — the
same person's reference answers what it made, another person's is refused, a lost race answers
the winner's record, and a reference whose record is gone is dropped."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import select

from app.models.base import ClientRefEntity, UserRole
from app.models.client_ref import ClientRef
from app.models.project import Project
from app.models.spec import Spec
from app.models.user import User
from app.services import client_refs
from app.services.client_refs import ClientRefError


async def _user(session: Any, email: str) -> User:
    user = User(email=email, hashed_password="x", role=UserRole.architect)
    session.add(user)
    await session.flush()
    return user


async def _spec(session: Any, project_id: int, title: str = "Refund export") -> Spec:
    spec = Spec(project_id=project_id, title=title, problem="p")
    session.add(spec)
    await session.flush()
    return spec


def test_a_key_is_checked() -> None:
    assert client_refs.key(ClientRefEntity.spec, None, None) is None
    assert client_refs.key(ClientRefEntity.spec, "  ", "learning-suite") is None
    ref_key = client_refs.key(ClientRefEntity.spec, " acme/pay:PAY-F1 ", None)
    assert ref_key is not None
    assert (ref_key.namespace, ref_key.entity_type, ref_key.ref) == (
        "default", "spec", "acme/pay:PAY-F1")
    assert client_refs.key(ClientRefEntity.spec, "x", "Learning-Suite").namespace == (  # type: ignore[union-attr]
        "learning-suite")
    for ref, namespace in (("x" * 129, None), ("x", "has space"), ("x", "-dash-first")):
        with pytest.raises(ClientRefError) as raised:
            client_refs.key(ClientRefEntity.spec, ref, namespace)
        assert (raised.value.code, raised.value.status_code) == ("invalid_client_ref", 422)


async def test_the_same_person_gets_their_record_back(db_session: Any) -> None:
    ann = await _user(db_session, "ann@example.com")
    bob = await _user(db_session, "bob@example.com")
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    ref_key = client_refs.key(ClientRefEntity.spec, "acme/pay:PAY-F1", "learning-suite")
    assert await client_refs.find(db_session, ref_key, ann.id or 0) is None
    spec = await _spec(db_session, project.id or 0)
    client_refs.remember(db_session, ref_key, spec.id, ann.id or 0, None)
    assert await client_refs.commit(db_session, ref_key, ann.id or 0) is None

    assert await client_refs.find(db_session, ref_key, ann.id or 0) is spec
    with pytest.raises(ClientRefError) as raised:
        await client_refs.find(db_session, ref_key, bob.id or 0)
    assert (raised.value.code, raised.value.status_code) == ("client_ref_taken", 409)
    # Another namespace, or another kind of record, is another reference.
    other = client_refs.key(ClientRefEntity.spec, "acme/pay:PAY-F1", "default")
    assert await client_refs.find(db_session, other, bob.id or 0) is None
    story_key = client_refs.key(ClientRefEntity.spec_story, "acme/pay:PAY-F1", "learning-suite")
    assert await client_refs.find(db_session, story_key, bob.id or 0) is None
    assert await client_refs.refs_of(db_session, ClientRefEntity.spec, spec.id or 0) == [
        "acme/pay:PAY-F1"]


async def test_a_lost_race_answers_the_winners_record(db_session: Any) -> None:
    ann = await _user(db_session, "ann@example.com")
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    ref_key = client_refs.key(ClientRefEntity.spec, "r-1", None)
    first = await _spec(db_session, project.id or 0, "first")
    client_refs.remember(db_session, ref_key, first.id, ann.id or 0, None)
    await db_session.commit()
    first_id = first.id

    # A second request that checked before the first committed makes its own record…
    second = await _spec(db_session, project.id or 0, "second")
    client_refs.remember(db_session, ref_key, second.id, ann.id or 0, None)
    # …and the unique key turns it into the first's.
    winner = await client_refs.commit(db_session, ref_key, ann.id or 0)
    assert winner is not None and winner.id == first_id
    titles = (await db_session.execute(select(Spec.title))).scalars().all()
    assert titles == ["first"]


async def test_a_race_lost_to_a_record_elsewhere_is_refused(db_session: Any) -> None:
    """`refs.commit` checks the winner's record for the parent `refs.lookup` was given: a race
    lost to the same reference somewhere else is 409 `client_ref_taken`, never that place's
    record."""
    from fastapi import HTTPException

    from app.api import refs

    ann_id = (await _user(db_session, "ann@example.com")).id or 0
    projects = [Project(key=key, name=key) for key in ("PAY", "OPS")]
    db_session.add_all(projects)
    await db_session.flush()
    pay, ops = (p.id or 0 for p in projects)
    ref_key = client_refs.key(ClientRefEntity.spec, "r-1", None)
    first = await _spec(db_session, pay, "first")
    client_refs.remember(db_session, ref_key, first.id, ann_id, None)
    await db_session.commit()

    second = await _spec(db_session, ops, "second")
    client_refs.remember(db_session, ref_key, second.id, ann_id, None)
    with pytest.raises(HTTPException) as raised:
        await refs.commit(db_session, ref_key, ann_id, parent=("project_id", ops))
    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "client_ref_taken"  # type: ignore[index]
    # The same parent answers the winner, as before.
    third = await _spec(db_session, pay, "third")
    client_refs.remember(db_session, ref_key, third.id, ann_id, None)
    winner = await refs.commit(db_session, ref_key, ann_id, parent=("project_id", pay))
    assert winner is not None and winner.title == "first"
    titles = (await db_session.execute(select(Spec.title))).scalars().all()
    assert titles == ["first"]


async def test_a_reference_whose_record_is_gone_is_dropped(db_session: Any) -> None:
    ann = await _user(db_session, "ann@example.com")
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    ref_key = client_refs.key(ClientRefEntity.spec, "r-1", None)
    spec = await _spec(db_session, project.id or 0)
    client_refs.remember(db_session, ref_key, spec.id, ann.id or 0, None)
    await db_session.flush()
    await db_session.delete(spec)  # deleted without its reference (as before C3)
    await db_session.flush()
    assert await client_refs.find(db_session, ref_key, ann.id or 0) is None
    assert (await db_session.execute(select(ClientRef))).scalars().first() is None


async def test_forgetting_by_ids_or_by_a_subquery(db_session: Any) -> None:
    ann = await _user(db_session, "ann@example.com")
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    specs_made = [await _spec(db_session, project.id or 0, f"s{i}") for i in range(3)]
    for i, spec in enumerate(specs_made):
        client_refs.remember(db_session, client_refs.key(ClientRefEntity.spec, f"r-{i}", None),
                             spec.id, ann.id or 0, None)
    await db_session.flush()
    await client_refs.forget(db_session, ClientRefEntity.spec, [specs_made[0].id, None])
    await client_refs.forget(db_session, ClientRefEntity.spec, [])
    remaining = (await db_session.execute(select(ClientRef.ref))).scalars().all()
    assert sorted(remaining) == ["r-1", "r-2"]
    await client_refs.forget(db_session, ClientRefEntity.spec,
                             select(Spec.id).where(Spec.title == "s1"))
    assert (await db_session.execute(select(ClientRef.ref))).scalars().all() == ["r-2"]
    # Another kind with the same id is untouched.
    await client_refs.forget(db_session, ClientRefEntity.feature, [specs_made[2].id])
    assert (await db_session.execute(select(ClientRef.ref))).scalars().all() == ["r-2"]
