"""CI / observability event ingest. Records an ActivityEvent and, for incidents,
auto-opens a postmortem (§P2) — shared by the authenticated API and the webhook receiver.

An event's time is when it happened: `occurred_at` where the caller said so (a deploy
recorded after the fact), else when it was recorded. `event_time` (a row) and
`event_time_column` (a query) are the one place that reads it, so the `deployed` exit check,
DORA and the feed's order agree."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.models.activity import ActivityEvent
from app.models.base import ActivityKind, RetrospectiveKind
from app.models.retro import Retrospective

OCCURRED_AT_FUTURE_LIMIT = timedelta(minutes=5)  # a clock's skew, never a time to come
OCCURRED_AT_EARLIEST = datetime(1970, 1, 1)  # inside every dialect's range
OCCURRED_AT_CODE = "invalid_occurred_at"
OCCURRED_AT_UNPARSABLE = (
    "occurred_at must be an ISO 8601 date and time, such as 2026-12-14T10:08:00Z; "
    "a time without an offset is read as UTC"
)
OCCURRED_AT_FUTURE = "occurred_at is more than 5 minutes in the future"
OCCURRED_AT_TOO_EARLY = "occurred_at must be on or after 1970-01-01"


class ActivityError(Exception):
    """A refused event: 422 with a code, a message and the field."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "field": self.field}


def parse_occurred_at(value: str | None, now: datetime) -> datetime | None:
    """When an event happened, as canopy keeps it: an ISO 8601 date and time, its offset
    converted to UTC and dropped (naive UTC, as every column), one without an offset read as
    UTC; None or blank = at the call. Refused (`invalid_occurred_at`, 422): not a date and
    time (a date alone included), before 1970, or more than 5 minutes after `now` (naive
    UTC). Pure."""
    if value is None or not value.strip():
        return None
    text = value.strip()
    if len(text) > 64 or ("T" not in text.upper() and " " not in text):
        raise ActivityError(OCCURRED_AT_CODE, OCCURRED_AT_UNPARSABLE, "occurred_at")
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    except (ValueError, OverflowError) as exc:
        raise ActivityError(OCCURRED_AT_CODE, OCCURRED_AT_UNPARSABLE, "occurred_at") from exc
    if parsed < OCCURRED_AT_EARLIEST:
        raise ActivityError(OCCURRED_AT_CODE, OCCURRED_AT_TOO_EARLY, "occurred_at")
    if parsed > now + OCCURRED_AT_FUTURE_LIMIT:
        raise ActivityError(OCCURRED_AT_CODE, OCCURRED_AT_FUTURE, "occurred_at")
    return parsed


def event_time(event: ActivityEvent) -> datetime:
    """When an event happened: its `occurred_at` where given, else when it was recorded."""
    return event.occurred_at if event.occurred_at is not None else event.created_at


def event_time_column() -> ColumnElement[datetime]:
    """`event_time` as a query expression, to filter and order events by when they happened."""
    return func.coalesce(col(ActivityEvent.occurred_at), col(ActivityEvent.created_at))


_POSTMORTEM_TEMPLATE = (
    "# Incident postmortem\n\n_Auto-opened from an incident event._\n\n"
    "## Timeline\n\n## Impact\n\n## Root cause\n\n## Action items\n"
)


async def record_activity(
    session: AsyncSession,
    *,
    project_id: int,
    kind: str,
    summary: str,
    component_id: int | None = None,
    source: str = "webhook",
    reference: str | None = None,
    occurred_at: datetime | None = None,
) -> ActivityEvent:
    """Record an event; `occurred_at` (naive UTC, from `parse_occurred_at`) is when it
    happened, None when at the call."""
    event = ActivityEvent(
        project_id=project_id,
        kind=kind,
        summary=summary,
        component_id=component_id,
        source=source,
        reference=reference,
        occurred_at=occurred_at,
    )
    session.add(event)
    if kind == ActivityKind.incident_open:
        session.add(
            Retrospective(
                project_id=project_id,
                kind=RetrospectiveKind.incident_postmortem,
                title=f"Postmortem: {summary}"[:200],
                body=_POSTMORTEM_TEMPLATE,
                affected_component_ids=[component_id] if component_id is not None else [],
            )
        )
    await session.commit()
    await session.refresh(event)
    return event
