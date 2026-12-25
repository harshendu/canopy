"""Specs — the spec-driven self-audit, and (C3) requirements as records
(docs/LEARNING_SUITE.md §5).

Pure: `readiness` (how much of a spec's intent is verified met), the references a story or a
criterion takes when none is given (`S-3`; `AC-2.1` on a story, `AC-0.1` feature-wide on a spec
with stories, `AC-4` on a spec without), and a story's narrative from its three parts.

Stored:

* **Stories** (`add_story`, `update_story`, `delete_story`): a story's reference is unique per
  spec, and its task is one of the spec's project's leaf tasks; giving a story its task makes
  the task implement the spec. Deleting a story deletes its criteria, as deleting a spec does.
* **Criteria** (`add_criterion`, `update_criterion`): a criterion's story is one of its spec's;
  its reference is unique per spec; its priority, unset, is its story's.
* **Verdicts** — `set_criterion_status` is the ONLY writer of `SpecCriterion.status`
  (`tests/test_criterion_single_writer.py`). It records the verdict with its evidence, who set
  it and when, and appends a `CriterionEvent` whenever the verdict or its evidence changes, so
  the history says what showed each verdict. Evidence is bounded: an http(s) link of up to
  2048 characters, a note of up to 4000, up to 100 case references of up to 128 each.
* **History** is read in pages (`history_page`, oldest first by a cursor), and a spec's bundle
  carries each criterion's latest few events (`recent_history`) with a count of the rest.
* **What a task's sign-off reads** (`criteria_for_task`): for a task whose spec has stories, the
  criteria of the story whose task it is (feature-wide criteria are the feature's verify stage's,
  not each story's sign-off); for a spec without stories, every criterion, as before.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import delete, func, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import (
    ActorKind,
    ClientRefEntity,
    CriterionKind,
    CriterionSource,
    CriterionStatus,
    StoryPriority,
    TaskType,
    utcnow,
)
from app.models.draft import DraftTask
from app.models.project import Task
from app.models.spec import (
    CASE_REFS_LIMIT,
    EVIDENCE_NOTE_LIMIT,
    EVIDENCE_URL_LIMIT,
    REF_LIMIT,
    CriterionEvent,
    Spec,
    SpecCriterion,
    SpecStory,
)
from app.services import client_refs

_REF = re.compile(rf"^[A-Za-z0-9][A-Za-z0-9._:/-]{{0,{REF_LIMIT - 1}}}$")
_URL = re.compile(r"^https?://[^\s]+$")  # an evidence link, as C2's source_url
HISTORY_SHOWN = 5  # each criterion's latest events in a spec's bundle
SUMMARY_NOTE = 280  # a note's characters in a spec's bundle (the whole: the history routes)
HISTORY_PAGE = 200  # a history read's page, by default
HISTORY_PAGE_MAX = 1000
_STORY_NUMBER = re.compile(r"^S-(\d+)$", re.IGNORECASE)
_CRITERION_NUMBER = re.compile(r"^AC-(?:(\d+)\.)?(\d+)$", re.IGNORECASE)
_VERDICTS = (CriterionStatus.met.value, CriterionStatus.unmet.value,
             CriterionStatus.waived.value)
_UNSET: Any = object()


class SpecError(Exception):
    """A refused change to a spec's records, with an HTTP status and a machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


# --------------------------------------------------------------------------- #
# Pure
# --------------------------------------------------------------------------- #


def readiness(criteria: list[SpecCriterion]) -> tuple[int, int, float]:
    """Return (met, effective_total, ratio). `ratio` is met / effective_total (0.0 if none).
    Waived criteria are consciously dropped: out of both numerator and denominator."""
    effective = [c for c in criteria if c.status != CriterionStatus.waived]
    met = sum(1 for c in effective if c.status == CriterionStatus.met)
    total = len(effective)
    ratio = round(met / total, 3) if total else 0.0
    return met, total, ratio


def _as(role: str) -> str:
    """"As a shopper", "As an admin"; a role that brings its own article keeps it ("As the
    owner"). A role starting with a vowel letter takes "an", except `u` ("a user")."""
    first = role.split(" ", 1)[0].lower()
    if first in {"a", "an", "the"}:
        return f"As {role}"
    return f"As {'an' if role[:1].lower() in 'aeio' else 'a'} {role}"


def narrative(as_a: str | None, i_want: str | None, so_that: str | None) -> str | None:
    """"As a …, I want …, so that …" from the parts given (None when none is)."""
    role = (as_a or "").strip()
    given = [_as(role)] if role else []
    given += [f"{label} {value}" for label, value in
              (("I want", (i_want or "").strip()), ("so that", (so_that or "").strip()))
              if value]
    if not given:
        return None
    text = ", ".join(given)
    return text[0].upper() + text[1:] + ("" if text.endswith(".") else ".")


def story_number(ref: str | None) -> int | None:
    match = _STORY_NUMBER.match(ref or "")
    return int(match.group(1)) if match else None


def next_story_ref(existing: Iterable[str]) -> str:
    """`S-<n>`, one past the highest `S-` number in use on the spec."""
    numbers = [n for n in (story_number(r) for r in existing) if n is not None]
    return f"S-{max(numbers, default=0) + 1}"


def next_criterion_ref(
    existing: Iterable[str | None], story_ref: str | None, *, has_stories: bool
) -> str:
    """`AC-<story>.<n>` for a story's criterion (`AC-0.<n>` feature-wide on a spec with
    stories), `AC-<n>` on a spec without stories; one past the highest in use."""
    refs = [r for r in existing if r]
    if story_ref is not None or has_stories:
        number = story_number(story_ref) if story_ref is not None else 0
        prefix = number if number is not None else 0
        used = []
        for ref in refs:
            match = _CRITERION_NUMBER.match(ref)
            if match and match.group(1) is not None and int(match.group(1)) == prefix:
                used.append(int(match.group(2)))
        return f"AC-{prefix}.{max(used, default=0) + 1}"
    used = [int(m.group(2)) for m in (_CRITERION_NUMBER.match(r) for r in refs)
            if m and m.group(1) is None]
    return f"AC-{max(used, default=0) + 1}"


def check_ref(ref: str) -> str:
    text = ref.strip()
    if not _REF.match(text):
        raise SpecError(
            "invalid_ref",
            f"A reference is up to {REF_LIMIT} letters, digits, '.', '_', ':', '/' or '-', "
            "starting with a letter or a digit (S-2, AC-2.1).", 422, field="ref",
        )
    return text


def _choice(value: str | None, allowed: type[StrEnum], field: str) -> str | None:
    if value is None:
        return None
    try:
        return str(allowed(value).value)
    except ValueError as exc:
        names = ", ".join(str(m.value) for m in allowed)
        raise SpecError("invalid_field", f"{field} is one of {names}.", 422,
                        field=field) from exc


def effective_priority(criterion: SpecCriterion, story: SpecStory | None) -> str | None:
    """A criterion's priority: its own, or its story's."""
    return criterion.priority or (story.priority if story is not None else None)


# --------------------------------------------------------------------------- #
# Stories
# --------------------------------------------------------------------------- #


async def stories_of(session: AsyncSession, spec_ids: Iterable[int]) -> list[SpecStory]:
    ids = sorted(set(spec_ids))
    if not ids:
        return []
    rows = await session.execute(
        select(SpecStory).where(col(SpecStory.spec_id).in_(ids))
        .order_by(col(SpecStory.spec_id), col(SpecStory.sort_order), col(SpecStory.id))
    )
    return list(rows.scalars().all())


async def criteria_of(session: AsyncSession, spec_id: int) -> list[SpecCriterion]:
    rows = await session.execute(
        select(SpecCriterion).where(SpecCriterion.spec_id == spec_id)
        .order_by(col(SpecCriterion.sort_order), col(SpecCriterion.id))
    )
    return list(rows.scalars().all())


async def _ref_taken(session: AsyncSession, model: Any, spec_id: int, ref: str,
                     own_id: int | None = None) -> bool:
    found = (
        await session.execute(
            select(model.id).where(model.spec_id == spec_id, model.ref == ref,
                                   col(model.id) != (own_id or -1))
        )
    ).scalars().first()
    return found is not None


async def _check_story_task(session: AsyncSession, spec: Spec, task_id: int) -> Task:
    """A story's task: a leaf task of the spec's project, implementing this spec or none."""
    task = await session.get(Task, task_id)
    if task is None or task.project_id != spec.project_id:
        raise SpecError("invalid_task", "The task is not in the spec's project.", 422,
                        field="task_id")
    if task.type == TaskType.summary:
        raise SpecError("invalid_task", "A story's task is a leaf task, not a summary.", 422,
                        field="task_id")
    if task.spec_id is not None and task.spec_id != spec.id:
        raise SpecError("invalid_task", "That task implements another spec.", 422,
                        field="task_id")
    return task


async def add_story(
    session: AsyncSession, spec: Spec, *, title: str, narrative_text: str | None = None,
    ref: str | None = None, priority: str | None = None, sort_order: int | None = None,
    task_id: int | None = None,
) -> SpecStory:
    """A story on `spec` (flushed; the caller commits)."""
    assert spec.id is not None
    existing = await stories_of(session, [spec.id])
    chosen = check_ref(ref) if ref else next_story_ref(s.ref for s in existing)
    if await _ref_taken(session, SpecStory, spec.id, chosen):
        raise SpecError("ref_taken", f"{chosen} is already a story of this spec.", 409,
                        field="ref")
    story = SpecStory(
        spec_id=spec.id, ref=chosen, title=title.strip(), narrative=narrative_text,
        priority=_choice(priority, StoryPriority, "priority") or StoryPriority.must.value,
        sort_order=sort_order if sort_order is not None else (
            max((s.sort_order for s in existing), default=-1) + 1),
    )
    if task_id is not None:
        task = await _check_story_task(session, spec, task_id)
        story.task_id = task.id
        task.spec_id = spec.id
    session.add(story)
    await session.flush()
    return story


async def update_story(
    session: AsyncSession, story: SpecStory, changes: dict[str, Any]
) -> SpecStory:
    """The fields `changes` names; `task_id` gives the story its task (None takes it away)."""
    spec = await session.get(Spec, story.spec_id)
    assert spec is not None and spec.id is not None
    if "ref" in changes and changes["ref"] is not None:
        ref = check_ref(str(changes["ref"]))
        if await _ref_taken(session, SpecStory, spec.id, ref, story.id):
            raise SpecError("ref_taken", f"{ref} is already a story of this spec.", 409,
                            field="ref")
        story.ref = ref
    if changes.get("title") is not None:
        story.title = str(changes["title"]).strip()
    if "narrative" in changes:
        story.narrative = changes["narrative"]
    if changes.get("priority") is not None:
        story.priority = _choice(changes["priority"], StoryPriority, "priority") or story.priority
    if changes.get("sort_order") is not None:
        story.sort_order = int(changes["sort_order"])
    if "task_id" in changes:
        if changes["task_id"] is None:
            story.task_id = None
        else:
            task = await _check_story_task(session, spec, int(changes["task_id"]))
            story.task_id = task.id
            task.spec_id = spec.id
    story.updated_at = utcnow()
    await session.flush()
    return story


async def _delete_criteria(
    session: AsyncSession, criterion_ids: Any, *, spec_ids: Any = None
) -> None:
    """Criteria (a list of ids or a subquery), their events and references first. With
    `spec_ids`, the criteria rows go by their spec: MySQL refuses a DELETE whose subquery reads
    the table it deletes from."""
    events = select(col(CriterionEvent.id)).where(
        col(CriterionEvent.criterion_id).in_(criterion_ids))
    await client_refs.forget(session, ClientRefEntity.criterion_evidence, events)
    await session.execute(
        delete(CriterionEvent).where(col(CriterionEvent.criterion_id).in_(criterion_ids)))
    await client_refs.forget(session, ClientRefEntity.criterion, criterion_ids)
    if spec_ids is not None:
        await session.execute(
            delete(SpecCriterion).where(col(SpecCriterion.spec_id).in_(spec_ids)))
    else:
        await session.execute(
            delete(SpecCriterion).where(col(SpecCriterion.id).in_(criterion_ids)))


async def delete_story(session: AsyncSession, story: SpecStory) -> None:
    """A story with its criteria (and their history); draft tasks that delivered it forget it.
    The caller commits."""
    assert story.id is not None
    await session.execute(
        update(DraftTask).where(col(DraftTask.story_id) == story.id).values(story_id=None))
    ids = [i for i in (await session.execute(
        select(SpecCriterion.id).where(SpecCriterion.story_id == story.id)
    )).scalars().all() if i is not None]
    if ids:
        await _delete_criteria(session, ids)
    await client_refs.forget(session, ClientRefEntity.spec_story, [story.id])
    await session.delete(story)


async def delete_records(session: AsyncSession, spec_ids: Any) -> None:
    """Everything a spec holds, child before parent (a list of ids or a subquery): its criteria's
    events, its criteria, its stories (draft tasks forget them), and their references. The spec
    row and the tasks implementing it are the caller's."""
    criterion_ids = select(col(SpecCriterion.id)).where(col(SpecCriterion.spec_id).in_(spec_ids))
    await _delete_criteria(session, criterion_ids, spec_ids=spec_ids)
    story_ids = select(col(SpecStory.id)).where(col(SpecStory.spec_id).in_(spec_ids))
    await session.execute(
        update(DraftTask).where(col(DraftTask.story_id).in_(story_ids)).values(story_id=None))
    await client_refs.forget(session, ClientRefEntity.spec_story, story_ids)
    await session.execute(delete(SpecStory).where(col(SpecStory.spec_id).in_(spec_ids)))
    await client_refs.forget(session, ClientRefEntity.spec, spec_ids)


# --------------------------------------------------------------------------- #
# Criteria
# --------------------------------------------------------------------------- #


async def _story_of_spec(session: AsyncSession, spec: Spec, story_id: int) -> SpecStory:
    story = await session.get(SpecStory, story_id)
    if story is None or story.spec_id != spec.id:
        raise SpecError("invalid_story", "The story is not one of this spec's.", 422,
                        field="story_id")
    return story


async def add_criterion(
    session: AsyncSession, spec: Spec, *, text: str, verification: str | None = None,
    sort_order: int = 0, story_id: int | None = None, ref: str | None = None,
    kind: str | None = None, priority: str | None = None, design_ref: str | None = None,
) -> SpecCriterion:
    """A criterion on `spec`, a story's or feature-wide (flushed; the caller commits). Without
    a reference it takes the next one (`AC-2.3`). A new criterion is open."""
    assert spec.id is not None
    story = await _story_of_spec(session, spec, story_id) if story_id is not None else None
    if ref:
        chosen = check_ref(ref)
    else:
        criteria = await criteria_of(session, spec.id)
        has_stories = bool(await stories_of(session, [spec.id]))
        chosen = next_criterion_ref([c.ref for c in criteria],
                                    story.ref if story is not None else None,
                                    has_stories=has_stories)
    if await _ref_taken(session, SpecCriterion, spec.id, chosen):
        raise SpecError("ref_taken", f"{chosen} is already a criterion of this spec.", 409,
                        field="ref")
    criterion = SpecCriterion(
        spec_id=spec.id, text=text, verification=verification, sort_order=sort_order,
        story_id=story.id if story is not None else None, ref=chosen,
        kind=_choice(kind, CriterionKind, "kind") or CriterionKind.functional.value,
        priority=_choice(priority, StoryPriority, "priority"),
        design_ref=(design_ref or "").strip() or None,
    )
    session.add(criterion)
    await session.flush()
    return criterion


async def update_criterion(
    session: AsyncSession, criterion: SpecCriterion, changes: dict[str, Any]
) -> SpecCriterion:
    """The criterion's own fields (never its verdict: `set_criterion_status`)."""
    spec = await session.get(Spec, criterion.spec_id)
    assert spec is not None and spec.id is not None
    if "story_id" in changes:
        story_id = changes["story_id"]
        criterion.story_id = (
            (await _story_of_spec(session, spec, int(story_id))).id
            if story_id is not None else None
        )
    if "ref" in changes:
        if changes["ref"] is None:
            criterion.ref = None
        else:
            ref = check_ref(str(changes["ref"]))
            if await _ref_taken(session, SpecCriterion, spec.id, ref, criterion.id):
                raise SpecError("ref_taken", f"{ref} is already a criterion of this spec.", 409,
                                field="ref")
            criterion.ref = ref
    if changes.get("text") is not None:
        criterion.text = str(changes["text"])
    if "verification" in changes:
        criterion.verification = changes["verification"]
    if changes.get("sort_order") is not None:
        criterion.sort_order = int(changes["sort_order"])
    if changes.get("kind") is not None:
        criterion.kind = _choice(changes["kind"], CriterionKind, "kind") or criterion.kind
    if "priority" in changes:
        criterion.priority = _choice(changes["priority"], StoryPriority, "priority")
    if "design_ref" in changes:
        criterion.design_ref = (changes["design_ref"] or "").strip() or None
    criterion.updated_at = utcnow()
    await session.flush()
    return criterion


async def delete_criterion(session: AsyncSession, criterion: SpecCriterion) -> None:
    await _delete_criteria(session, [criterion.id])


@dataclass(frozen=True)
class Verdictor:
    """Who records a verdict: a person, an agent token acting for one, or canopy (a claim's QA
    report, the seed). Plain ids, as on every history canopy keeps."""

    kind: str = ActorKind.human.value
    user_id: int | None = None
    agent_token_id: int | None = None
    claim_id: int | None = None


def _status_value(status: Any) -> str:
    return str(status.value if hasattr(status, "value") else status)


async def set_criterion_status(
    session: AsyncSession,
    criterion: SpecCriterion,
    status: CriterionStatus | str | None,
    *,
    by: Verdictor,
    source: CriterionSource = CriterionSource.update,
    evidence_url: str | None = _UNSET,
    evidence_note: str | None = _UNSET,
    case_refs: list[str] | None = _UNSET,
) -> CriterionEvent | None:
    """THE writer of `SpecCriterion.status`: set the verdict (None keeps it) and the evidence
    named, and append a `CriterionEvent` when either changed. Returns the event, or None when
    nothing changed (a resend). Evidence out of bounds is refused (422 `invalid_field`) before
    anything changes, and so is a waiver from an agent token (`check_waiver`). The caller
    commits."""
    before = _status_value(criterion.status)
    after = before if status is None else _choice(_status_value(status), CriterionStatus,
                                                  "status") or before
    url = None if evidence_url is _UNSET else _evidence_url(evidence_url)
    note = None if evidence_note is _UNSET else _evidence_note(evidence_note)
    refs = None if case_refs is _UNSET else _case_refs(case_refs)
    new_url = evidence_url is not _UNSET and url != criterion.evidence_url
    new_note = evidence_note is not _UNSET and note != criterion.evidence_note
    new_refs = refs is not None and refs != list(criterion.case_refs or [])
    changed_evidence = new_url or new_note or new_refs
    if after == before and not changed_evidence:
        return None
    check_waiver(by, before, after)
    if new_url:
        criterion.evidence_url = url
    if new_note:
        criterion.evidence_note = note
    if new_refs and refs is not None:
        criterion.case_refs = refs
    now = utcnow()
    if after != before:
        criterion.status = CriterionStatus(after)
        if after in _VERDICTS:
            criterion.verified_at = now
            criterion.verified_by_kind = by.kind
            criterion.verified_by_user_id = by.user_id
        else:  # back to open: no one has verified it
            criterion.verified_at = None
            criterion.verified_by_kind = None
            criterion.verified_by_user_id = None
    criterion.updated_at = now
    event = CriterionEvent(
        criterion_id=int(criterion.id or 0), at=now, from_status=before, to_status=after,
        evidence_url=criterion.evidence_url, evidence_note=criterion.evidence_note,
        case_refs=list(criterion.case_refs or []), actor_kind=by.kind, user_id=by.user_id,
        agent_token_id=by.agent_token_id, claim_id=by.claim_id, source=source.value,
    )
    session.add(event)
    await session.flush()
    return event


WAIVER_WHAT_TO_DO = (
    "Record met or unmet with what showed it, and tell the user why the criterion might be "
    "waived (a note on it, or in the chat): waiving a criterion, and changing one a person "
    "waived, is theirs to do in canopy."
)


def check_waiver(by: Verdictor, before: str, after: str) -> None:
    """`waived` is a person's verdict: it takes a criterion out of the spec's readiness and
    passes `criteria_met`, which at heavy only a person may waive. A session (an agent token)
    that sets it, or changes a criterion a person waived (its verdict or the evidence behind
    the waiver), is refused (403 `human_only`); a resend that changes nothing is not. Pure."""
    waived = CriterionStatus.waived.value
    if by.kind == ActorKind.agent.value and waived in (before, after):
        raise SpecError(
            "human_only",
            "A criterion's waiver is a person's: a session records met or unmet.", 403,
            field="status", what_to_do=WAIVER_WHAT_TO_DO,
        )


# A criterion's own fields, as `update_criterion` writes them (its verdict and evidence are
# `set_criterion_status`'s).
_CRITERION_FIELDS = ("text", "verification", "sort_order", "story_id", "ref", "kind", "priority",
                     "design_ref")


def criterion_fields(criterion: SpecCriterion) -> tuple[Any, ...]:
    """The criterion's own fields, to compare after an edit (`check_waived_edit`). Pure."""
    return tuple(getattr(criterion, name) for name in _CRITERION_FIELDS)


def check_waived_edit(by: Verdictor, criterion: SpecCriterion, before: tuple[Any, ...]) -> None:
    """A criterion a person waived stays as they waived it: a session (an agent token) that
    edits its text, verification or structure would change what the waiver covers, so it is
    refused (403 `human_only`), as a change of its verdict or evidence is (`check_waiver`). An
    edit that changes nothing passes. Called after `update_criterion` and before the commit;
    the route rolls the request back on a refusal, so nothing the edit flushed survives, and
    nothing on the path publishes an event or queues a story. Pure."""
    if by.kind != ActorKind.agent.value:
        return
    if _status_value(criterion.status) != CriterionStatus.waived.value:
        return
    after = criterion_fields(criterion)
    changed = [name for name, old, new in zip(_CRITERION_FIELDS, before, after, strict=True)
               if old != new]
    if changed:
        raise SpecError(
            "human_only",
            "A criterion a person waived stays as they waived it: a session does not edit it.",
            403, field=changed[0], what_to_do=WAIVER_WHAT_TO_DO,
        )


DELETE_WHAT_TO_DO = (
    "Leave it, and ask the user to remove it in canopy (or to take the waiver back there "
    "first): a criterion a person waived records their decision. Criteria that are not "
    "waived, and stories and specs that hold none, are yours to remove."
)
# The waived criteria a refused delete names; the rest are counted.
_DELETE_NAMES = 20


def check_delete(by: Verdictor, criteria: Iterable[SpecCriterion]) -> None:
    """A criterion a person waived is removed by a person, and so is a story or a spec that
    holds one: the delete takes their decision away with it, as changing it would
    (`check_waiver`). A session (an agent token) is refused (403 `human_only`, the waived
    criteria named); a criterion that is not waived, and a story or a spec that holds none, stay
    its to remove, as the suite does while it drafts requirements. Called before the delete
    changes anything. Pure."""
    if by.kind != ActorKind.agent.value:
        return
    waived = [c for c in criteria if _status_value(c.status) == CriterionStatus.waived.value]
    if waived:
        raise SpecError(
            "human_only",
            "A criterion a person waived is removed by a person in canopy, and so is a story "
            "or a spec that holds one.", 403, field="status",
            waived=[{"id": c.id, "ref": c.ref} for c in waived[:_DELETE_NAMES]],
            waived_count=len(waived), what_to_do=DELETE_WHAT_TO_DO,
        )


def _invalid(field: str, message: str) -> SpecError:
    return SpecError("invalid_field", message, 422, field=field)


def _evidence_url(value: str | None) -> str | None:
    url = (value or "").strip() or None
    if url is not None and (len(url) > EVIDENCE_URL_LIMIT or not _URL.match(url)):
        raise _invalid("evidence_url", f"evidence_url must be an http(s) link of up to "
                       f"{EVIDENCE_URL_LIMIT} characters")
    return url


def check_evidence_url(value: str | None) -> str | None:
    """An evidence link as every path keeps it (the evidence route, the PATCH, a QA case's):
    stripped, None when empty, else an http(s) link of up to `EVIDENCE_URL_LIMIT` characters,
    or 422 `invalid_field` (`field` `evidence_url`). Pure."""
    return _evidence_url(value)


def _evidence_note(value: str | None) -> str | None:
    note = value or None
    if note is not None and len(note) > EVIDENCE_NOTE_LIMIT:
        raise _invalid("note", f"A note is up to {EVIDENCE_NOTE_LIMIT} characters")
    return note


def _case_refs(value: list[str] | None) -> list[str]:
    refs = [str(r).strip() for r in (value or [])]
    if len(refs) > CASE_REFS_LIMIT or any(not r or len(r) > REF_LIMIT for r in refs):
        raise _invalid("case_refs", f"Up to {CASE_REFS_LIMIT} case references, each of 1 to "
                       f"{REF_LIMIT} characters")
    return refs


async def history(session: AsyncSession, criterion_id: int) -> list[CriterionEvent]:
    """A criterion's whole history, oldest first (canopy's own reads; a route pages it)."""
    rows = await session.execute(
        select(CriterionEvent).where(CriterionEvent.criterion_id == criterion_id)
        .order_by(col(CriterionEvent.at), col(CriterionEvent.id))
    )
    return list(rows.scalars().all())


async def history_page(
    session: AsyncSession, *, criterion_id: int | None = None, spec_id: int | None = None,
    limit: int = HISTORY_PAGE, cursor: int | None = None,
) -> tuple[list[CriterionEvent], int | None]:
    """A page of a criterion's (or every criterion's on a spec) events, oldest first: those
    after the event `cursor` names, at most `limit`, and the cursor of the next page (None:
    this is the last)."""
    query = select(CriterionEvent)
    if criterion_id is not None:
        query = query.where(CriterionEvent.criterion_id == criterion_id)
    if spec_id is not None:
        query = query.join(
            SpecCriterion, col(SpecCriterion.id) == col(CriterionEvent.criterion_id)
        ).where(SpecCriterion.spec_id == spec_id)
    if cursor is not None:
        query = query.where(col(CriterionEvent.id) > cursor)
    size = max(1, min(limit, HISTORY_PAGE_MAX))
    rows = list((await session.execute(
        query.order_by(col(CriterionEvent.id)).limit(size + 1)
    )).scalars().all())
    more = len(rows) > size
    page = rows[:size]
    return page, (page[-1].id if more and page else None)


def cut_note(note: str | None) -> tuple[str | None, bool]:
    """A note as a spec's bundle shows it: its first `SUMMARY_NOTE` characters, and whether it
    was cut. Pure."""
    if note is None or len(note) <= SUMMARY_NOTE:
        return note, False
    return note[:SUMMARY_NOTE], True


def event_summary(event: CriterionEvent, current_url: str | None) -> dict[str, Any]:
    """One change as a spec's bundle shows it (docs/LEARNING_SUITE.md §16.5): its note cut
    (`cut_note`), its case references as a count, and its link — left out when it is the
    criterion's current link, which the criterion carries (`evidence_url_current`). Pure."""
    note, cut = cut_note(event.evidence_note)
    current = event.evidence_url is not None and event.evidence_url == current_url
    return {
        "id": event.id, "criterion_id": event.criterion_id, "at": event.at,
        "from_status": event.from_status, "to_status": event.to_status,
        "evidence_url": None if current else event.evidence_url,
        "evidence_url_current": current, "evidence_note": note, "evidence_note_cut": cut,
        "case_refs_count": len(event.case_refs or []), "actor_kind": event.actor_kind,
        "user_id": event.user_id, "agent_token_id": event.agent_token_id,
        "claim_id": event.claim_id, "source": event.source,
    }


async def recent_history(
    session: AsyncSession, criterion_ids: list[int], shown: int = HISTORY_SHOWN
) -> tuple[dict[int, list[CriterionEvent]], dict[int, int]]:
    """Each criterion's latest `shown` events, oldest first, and how many events it has."""
    if not criterion_ids:
        return {}, {}
    counts = {
        int(row[0]): int(row[1]) for row in (await session.execute(
            select(CriterionEvent.criterion_id, func.count())
            .where(col(CriterionEvent.criterion_id).in_(criterion_ids))
            .group_by(col(CriterionEvent.criterion_id))
        )).all()
    }
    rank = func.row_number().over(
        partition_by=col(CriterionEvent.criterion_id),
        order_by=(col(CriterionEvent.at).desc(), col(CriterionEvent.id).desc()),
    ).label("rank")
    ranked = (
        select(col(CriterionEvent.id).label("event_id"), rank)
        .where(col(CriterionEvent.criterion_id).in_(criterion_ids))
        .subquery()
    )
    rows = (await session.execute(
        select(CriterionEvent)
        .join(ranked, ranked.c.event_id == col(CriterionEvent.id))
        .where(ranked.c.rank <= shown)
        .order_by(col(CriterionEvent.criterion_id), col(CriterionEvent.at),
                  col(CriterionEvent.id))
    )).scalars().all()
    latest: dict[int, list[CriterionEvent]] = {}
    for event in rows:
        latest.setdefault(event.criterion_id, []).append(event)
    return latest, counts


# --------------------------------------------------------------------------- #
# What a task's sign-off reads (the stage policy's `criteria_met`)
# --------------------------------------------------------------------------- #


async def story_of_task(session: AsyncSession, task: Task) -> SpecStory | None:
    """The story whose task this is, on the spec it implements."""
    if task.id is None or task.spec_id is None:
        return None
    return (
        await session.execute(
            select(SpecStory).where(SpecStory.spec_id == task.spec_id,
                                    SpecStory.task_id == task.id)
            .order_by(col(SpecStory.id))
        )
    ).scalars().first()


async def criteria_for_task(session: AsyncSession, task: Task) -> list[SpecCriterion]:
    """For a task whose spec has stories: the criteria of the story whose task it is (none when
    it is no story's task). For a spec without stories: every criterion, as before C3."""
    return (await criteria_for_tasks(session, [task])).get(task.id or 0, [])


async def criteria_for_tasks(
    session: AsyncSession, tasks: Iterable[Task]
) -> dict[int, list[SpecCriterion]]:
    """`criteria_for_task` for many tasks at once, by task id, in two queries."""
    wanted = {t.id: t.spec_id for t in tasks if t.id is not None and t.spec_id is not None}
    if not wanted:
        return {}
    stories: dict[int, list[SpecStory]] = {}
    for story in await stories_of(session, wanted.values()):
        stories.setdefault(story.spec_id, []).append(story)
    criteria: dict[int, list[SpecCriterion]] = {}
    for criterion in (await session.execute(
        select(SpecCriterion).where(col(SpecCriterion.spec_id).in_(set(wanted.values())))
        .order_by(col(SpecCriterion.sort_order), col(SpecCriterion.id))
    )).scalars().all():
        criteria.setdefault(criterion.spec_id, []).append(criterion)
    out: dict[int, list[SpecCriterion]] = {}
    for task_id, spec_id in wanted.items():
        found = criteria.get(spec_id, [])
        if spec_id in stories:
            mine = {s.id for s in stories[spec_id] if s.task_id == task_id}
            found = [c for c in found if c.story_id is not None and c.story_id in mine]
        out[task_id] = found
    return out
