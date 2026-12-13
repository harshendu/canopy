"""Client references (docs/LEARNING_SUITE.md §5.4): a create sent twice makes one record.

A create route that takes `client_ref` asks `find` first: a reference already made by the same
person answers the existing record (the route says `"existing": true`, with 200); another
person's reference is refused with 409 `client_ref_taken`, naming nothing of the record. Once
the record is made (flushed), `remember` keeps the reference in the same transaction, and
`commit` turns a lost race on the unique key into the record the other request made. A
reference whose record is gone (deleted without its references, before C3) is dropped and the
create goes on. Deleting a record deletes its references (`forget`, from `cascade.py` and the
delete routes).

The namespace is the caller's: the learning suite's `learning-suite`, another agent's own. The
references are unique per (namespace, kind, reference); nothing here is specific to the suite.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import ADRComment, ArchitectureDecision
from app.models.base import ClientRefEntity
from app.models.client_ref import CLIENT_REF_LIMIT, NAMESPACE_LIMIT, ClientRef
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.lifecycle import ProductFeature
from app.models.spec import CriterionEvent, Spec, SpecCriterion, SpecStory

DEFAULT_NAMESPACE = "default"
_NAMESPACE = re.compile(rf"^[a-z0-9][a-z0-9._-]{{0,{NAMESPACE_LIMIT - 1}}}$")

MODELS: dict[str, Any] = {
    ClientRefEntity.feature.value: ProductFeature,
    ClientRefEntity.spec.value: Spec,
    ClientRefEntity.spec_story.value: SpecStory,
    ClientRefEntity.criterion.value: SpecCriterion,
    ClientRefEntity.adr.value: ArchitectureDecision,
    ClientRefEntity.draft_plan.value: DraftPlan,
    ClientRefEntity.draft_task.value: DraftTask,
    ClientRefEntity.draft_dependency.value: DraftDependency,
    ClientRefEntity.criterion_evidence.value: CriterionEvent,
    ClientRefEntity.adr_comment.value: ADRComment,
}


class ClientRefError(Exception):
    """A refused client reference, with an HTTP status and a machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class RefKey:
    namespace: str
    entity_type: str
    ref: str


def key(entity_type: ClientRefEntity, ref: str | None, namespace: str | None) -> RefKey | None:
    """The reference a create names, checked; None when it names none. Pure."""
    if ref is None or not ref.strip():
        return None
    text = ref.strip()
    if len(text) > CLIENT_REF_LIMIT:
        raise ClientRefError(
            "invalid_client_ref", f"A client reference is at most {CLIENT_REF_LIMIT} characters.",
            422,
        )
    space = (namespace or DEFAULT_NAMESPACE).strip().lower()
    if not _NAMESPACE.match(space):
        raise ClientRefError(
            "invalid_client_ref",
            "A client namespace is lowercase letters, digits, '.', '_' or '-' (at most "
            f"{NAMESPACE_LIMIT}), starting with a letter or a digit.",
            422,
        )
    return RefKey(space, entity_type.value, text)


async def _row(session: AsyncSession, ref_key: RefKey) -> ClientRef | None:
    return (
        await session.execute(
            select(ClientRef).where(
                ClientRef.namespace == ref_key.namespace,
                ClientRef.entity_type == ref_key.entity_type,
                ClientRef.ref == ref_key.ref,
            )
        )
    ).scalars().first()


async def find(session: AsyncSession, ref_key: RefKey | None, user_id: int) -> Any | None:
    """The record a reference already names, when the same person made it; 409
    `client_ref_taken` when another person did. A reference whose record is gone is dropped."""
    if ref_key is None:
        return None
    row = await _row(session, ref_key)
    if row is None:
        return None
    if row.created_by_user_id != user_id:
        raise ClientRefError(
            "client_ref_taken",
            "Another person's session already used this client reference: choose another.",
            409,
        )
    record = await session.get(MODELS[ref_key.entity_type], row.entity_id)
    if record is None:
        await session.delete(row)
        await session.flush()
        return None
    return record


def remember(
    session: AsyncSession, ref_key: RefKey | None, entity_id: int | None, user_id: int,
    agent_token_id: int | None,
) -> None:
    """Keep the reference of a record just made (flushed), in the create's transaction."""
    if ref_key is None or entity_id is None:
        return
    session.add(ClientRef(
        namespace=ref_key.namespace, entity_type=ref_key.entity_type, ref=ref_key.ref,
        entity_id=entity_id, created_by_user_id=user_id, agent_token_id=agent_token_id,
    ))


async def commit(session: AsyncSession, ref_key: RefKey | None, user_id: int) -> Any | None:
    """Commit a create. When another request with the same reference won the race to the
    unique key, roll this one back and answer the record that one made; None otherwise."""
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if ref_key is None:
            raise
        found = await find(session, ref_key, user_id)
        if found is None:
            raise
        return found
    return None


async def refs_of(session: AsyncSession, entity_type: ClientRefEntity, entity_id: int) -> list[str]:
    rows = await session.execute(
        select(ClientRef.ref).where(
            ClientRef.entity_type == entity_type.value, ClientRef.entity_id == entity_id
        )
    )
    return [str(r) for r in rows.scalars().all()]


async def forget(
    session: AsyncSession, entity_type: ClientRefEntity, ids: Iterable[int | None] | Any
) -> None:
    """Delete the references of records being deleted: a list of ids, or a subquery of them."""
    if isinstance(ids, list | tuple | set | frozenset):
        wanted = [i for i in ids if i is not None]
        if not wanted:
            return
        target: Any = wanted
    else:
        target = ids
    await session.execute(
        delete(ClientRef).where(
            col(ClientRef.entity_type) == entity_type.value, col(ClientRef.entity_id).in_(target)
        )
    )
