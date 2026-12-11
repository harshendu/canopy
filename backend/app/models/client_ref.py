"""Client references (docs/LEARNING_SUITE.md §5.4): so that a session can send a record twice
without making two.

A create that names a `client_ref` is remembered here as (`namespace`, `entity_type`, `ref`) →
the record's id, with who made it. A create whose reference exists answers the existing record
(`"existing": true`); another person's reference is refused. The namespace is the caller's
(`learning-suite` for the learning suite); nothing in the table is specific to the suite, and any
agent may use it. Deleting a record deletes its references (`app/services/client_refs.forget`,
called from `cascade.py` and the delete routes).
"""

from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field

from app.models.base import TimestampMixin

NAMESPACE_LIMIT = 64
CLIENT_REF_LIMIT = 128


class ClientRef(TimestampMixin, table=True):
    __table_args__ = (
        UniqueConstraint("namespace", "entity_type", "ref", name="uq_clientref_ref"),
        Index("ix_clientref_entity", "entity_type", "entity_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    namespace: str = Field(max_length=NAMESPACE_LIMIT)
    entity_type: str = Field(max_length=32)  # ClientRefEntity
    ref: str = Field(max_length=CLIENT_REF_LIMIT)
    entity_id: int  # a plain id: the record may be any of the entity types
    # Who made it: the person, and the agent token acting for them (plain ids, audit metadata).
    created_by_user_id: int
    agent_token_id: int | None = None
