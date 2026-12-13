"""Client references at the API boundary (docs/LEARNING_SUITE.md §5.4).

A create route that takes `client_ref` calls `lookup` before it creates anything: a reference
the same person already used answers the record it made (the route then answers 200 with
`"existing": true`); another person's, or one that names a record somewhere else, is 409
`client_ref_taken`. After the create, `client_refs.remember` keeps the reference in the same
transaction and `commit` turns a lost race on the unique key into the record the winner made —
checked for its `parent` as `lookup` checks it, so a race lost to the same reference somewhere
else is 409 `client_ref_taken` too, never another place's record.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import ClientRefEntity
from app.services import client_refs
from app.services.client_refs import ClientRefError, RefKey


def http(exc: ClientRefError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


def _elsewhere(record: Any, parent: tuple[str, int | None] | None) -> bool:
    if parent is None:
        return False
    field, value = parent
    return getattr(record, field, None) != value


async def lookup(
    session: AsyncSession,
    entity_type: ClientRefEntity,
    client_ref: str | None,
    client_namespace: str | None,
    user_id: int,
    *,
    parent: tuple[str, int | None] | None = None,
) -> tuple[RefKey | None, Any | None]:
    """The checked reference and the record it already names (None when it names none).
    `parent` (a field and its value: `("spec_id", 4)`) says where the request creates; a
    reference whose record is elsewhere is refused."""
    try:
        ref_key = client_refs.key(entity_type, client_ref, client_namespace)
        found = await client_refs.find(session, ref_key, user_id)
    except ClientRefError as exc:
        raise http(exc) from exc
    if found is not None and _elsewhere(found, parent):
        raise _taken_elsewhere()
    return ref_key, found


def _taken_elsewhere() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "client_ref_taken",
            "message": "This client reference already names a record somewhere else: "
            "choose another.",
        },
    )


async def commit(
    session: AsyncSession,
    ref_key: RefKey | None,
    user_id: int,
    *,
    parent: tuple[str, int | None] | None = None,
) -> Any | None:
    """Commit a create; the record another request made when it won the race (None if not).
    `parent` is the one `lookup` was given: a winner whose record is elsewhere is refused as
    `lookup` would have refused it."""
    try:
        winner = await client_refs.commit(session, ref_key, user_id)
    except ClientRefError as exc:
        raise http(exc) from exc
    if winner is not None and _elsewhere(winner, parent):
        raise _taken_elsewhere()
    return winner


def answered(response: Response) -> None:
    """A create answered by its reference is a 200, not a 201."""
    response.status_code = status.HTTP_200_OK
