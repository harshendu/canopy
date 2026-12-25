"""A review's verdicts per acceptance criterion, what canopy advises beside them, and the name a
record's author or holder is shown by (the high-gaps design, 3.1 D10 to D16).

The verdicts are the reviewer's words, kept on the review (`data.criteria`): canopy writes no
criterion's status from them (`specs.set_criterion_status` stays its only writer) and couples
them to no verdict. The advisories never block.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import ArtifactKind, CriterionStatus
from app.models.project import Task
from app.models.spec import SpecCriterion
from app.models.team import Engineer
from app.models.user import User
from app.models.work import TaskArtifact
from app.services import learning_suite, specs, stage_policy, work_queue

MET = "met"
# A criterion's text as a review keeps it, and a note as a rework brief repeats it.
TEXT_LIMIT = 300
NOTE_LIMIT = 300
REWORK_LIMIT = 20
NAME_LIMIT = 80

# The brief lists the other stories' criteria too, as context, and `prepare` drops a verdict
# on one: ask for this task's only, as the reviewing skill and submit_review's text do.
REVIEW_INSTRUCTION = (
    "One verdict per acceptance criterion of this task (met | partly | not_met | cannot_tell) in "
    "submit_review's criteria: where the spec has stories, those of intent.story, of any story "
    "intent.note names and the feature-wide ones, never the other stories'; send head_sha, the "
    "commit you reviewed.")
HEAVY_SENTENCE = (
    "This story is reviewed at heavy: the learning suite counts only a review it ran itself. "
    "Yours is recorded and moves the card.")
_COUNTED_SENTENCE = (
    " A feature in the learning suite will not count this review until every must criterion "
    "has one.")


# --------------------------------------------------------------------------- #
# The verdicts a review keeps
# --------------------------------------------------------------------------- #


async def prepare(
    session: AsyncSession, task: Task, kind: ArtifactKind, data: dict[str, Any]
) -> list[str]:
    """Rewrite a review's `data["criteria"]` as it is stored, in the order sent: each with the
    criterion's canonical reference, id and text now. A reference the task does not have
    (`work_service.qa_criteria`) is left out and returned as sent; with none kept the key goes,
    as does a `head_sha` the caller did not send. 422 `invalid_criterion` for a reference judged
    twice, or for verdicts on a QA report. A hand-off is left as it is."""
    from app.services import work_service

    if kind not in (ArtifactKind.review, ArtifactKind.qa_report):
        return []
    if not data.get("head_sha"):
        data.pop("head_sha", None)
    sent_verdicts = data.pop("criteria", None) or []
    if not sent_verdicts:
        return []
    if kind == ArtifactKind.qa_report:
        raise work_service.WorkError(
            "invalid_criterion",
            "Criteria verdicts belong on a review; a QA report judges criteria through its "
            "cases.", 422)
    mine = {c.ref.casefold(): c for c in (await work_service.qa_criteria(session, task)).values()
            if c.ref}
    kept: list[dict[str, Any]] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for item in sent_verdicts:
        sent = str(item["criterion_ref"]).strip()
        found = mine.get(sent.casefold())
        ref = found.ref if found is not None and found.ref else sent
        if ref.casefold() in seen:
            raise work_service.WorkError(
                "invalid_criterion",
                f"{work_queue.one_line(ref, 32)} is judged twice.", 422)
        seen.add(ref.casefold())
        if found is None:
            dropped.append(sent)
            continue
        entry: dict[str, Any] = {"criterion_ref": ref, "criterion_id": found.id,
                                 "verdict": item["verdict"]}
        for name in ("note", "deferred_reason"):
            if item.get(name):
                entry[name] = item[name]
        entry["text"] = (found.text or "")[:TEXT_LIMIT]
        kept.append(entry)
    if kept:
        data["criteria"] = kept
    return dropped


# --------------------------------------------------------------------------- #
# Advisories (never blocking) and the rework brief's lines
# --------------------------------------------------------------------------- #


async def must_criteria_of(session: AsyncSession, task: Task) -> list[SpecCriterion]:
    """The must criteria a review on `task` may judge (`work_service.qa_criteria`), in id order.
    A criterion with no priority of its own or its story's is must."""
    from app.services import work_service

    criteria: list[SpecCriterion] = sorted(
        (await work_service.qa_criteria(session, task)).values(), key=lambda c: int(c.id or 0))
    if not criteria or task.spec_id is None:
        return []
    stories = {s.id: s for s in await specs.stories_of(session, [task.spec_id])}
    return [c for c in criteria
            if (specs.effective_priority(c, stories.get(c.story_id))
                or stage_policy.MUST) == stage_policy.MUST]


async def must_not_judged(
    session: AsyncSession, artifacts: Sequence[TaskArtifact]
) -> dict[int, int]:
    """By artifact id, for each review that gave a verdict: how many of its task's must criteria
    (as they are now, a waived one included) it gave none."""
    musts: dict[int, list[int | None]] = {}
    counts: dict[int, int] = {}
    for artifact in artifacts:
        judged = {v.get("criterion_id") for v in (artifact.data or {}).get("criteria") or []
                  if isinstance(v, dict)}
        if artifact.kind != ArtifactKind.review or not judged:
            continue
        if artifact.task_id not in musts:
            task = await session.get(Task, artifact.task_id)
            musts[artifact.task_id] = (
                [c.id for c in await must_criteria_of(session, task)] if task is not None else [])
        counts[int(artifact.id or 0)] = sum(1 for c in musts[artifact.task_id] if c not in judged)
    return counts


def _ref(criterion: SpecCriterion) -> str:
    return criterion.ref or f"#{criterion.id}"


def _named(refs: Sequence[str]) -> str:
    more = len(refs) - stage_policy.MUST_WARNING_REFS
    return (", ".join(refs[:stage_policy.MUST_WARNING_REFS])
            + (f" and {more} more" if more > 0 else ""))


def _advisory(code: str, refs: Sequence[str], message: str) -> dict[str, Any]:
    return {"code": code, "criteria": list(refs[:stage_policy.MUST_WARNING_REFS]),
            "omitted": max(0, len(refs) - stage_policy.MUST_WARNING_REFS), "message": message}


def advisories(
    verdict: str | None,
    judged: Sequence[dict[str, Any]],
    must_refs: Sequence[str],
    *,
    connected: bool,
    effort: str | None,
    delivers_story: bool,
    in_feature: bool,
    waived: Collection[str] = (),
) -> list[dict[str, Any]]:
    """What canopy says of a review on a task with must criteria: a pass or concerns that judges
    a must other than met, must criteria with no verdict (connected, for a feature's task, with
    that the suite's feature will not count the review), and (connected, a task that delivers a
    story, the claim's review effort heavy) that the learning suite counts only its own review.
    A criterion in `waived` (its reference) is not named as unmet, as a person has dropped it,
    but still needs its verdict. Pure."""
    if not must_refs:
        return []
    given = {str(j["criterion_ref"]): j["verdict"] for j in judged}
    unmet = [r for r in must_refs if r not in waived and given.get(r, MET) != MET]
    missing = [r for r in must_refs if r not in given]
    out: list[dict[str, Any]] = []
    if unmet and verdict in ("pass", "concerns"):
        # "partly" and "cannot_tell" count too, so: not marked met, never "not met".
        out.append(_advisory(
            "review_criteria_unmet", unmet,
            f"The review says {verdict}, but {len(unmet)} must "
            f"{'criterion is' if len(unmet) == 1 else 'criteria are'} not marked met: "
            f"{_named(unmet)}."))
    if missing:
        counted = _COUNTED_SENTENCE if connected and in_feature else ""
        out.append(_advisory(
            "review_criteria_missing", missing,
            f"No verdict for {_named(missing)}.{counted}"))
    if connected and delivers_story and effort == "heavy":
        out.append(_advisory("review_heavy_suite_only", [], HEAVY_SENTENCE))
    return out


def review_effort(profile: dict[str, Any] | None) -> str | None:
    """The review stage's effort under a claim's `profile`. A team's own role on a review column
    works no lifecycle stage of its own (the record's `effort` is then the general one), and `qa`
    works verify's, so their records are read at the review stage. Pure."""
    if not profile:
        return None
    level = profile.get("effort")
    if profile.get("stage") != "review":
        effective = profile.get("effective") or {}
        level = ((effective.get("stages") or {}).get("review")
                 or effective.get("effort") or level)
    return str(level) if level else None


async def advisories_for(
    session: AsyncSession,
    task: Task,
    verdict: str | None,
    judged: Sequence[dict[str, Any]],
    profile: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """`advisories` for a review just submitted: the task's must criteria, whether the learning
    suite is connected, the review effort of the profile its claim was made under, whether the
    task delivers a story, and whether it is a feature's (`feature_for_profile`, so never with
    the feature's gate off)."""
    from app.services import lifecycle_service

    must = await must_criteria_of(session, task)
    if not must:
        return []
    connected = await learning_suite.is_connected(session)
    return advisories(
        verdict, judged, [_ref(c) for c in must],
        waived={_ref(c) for c in must if c.status == CriterionStatus.waived},
        connected=connected, effort=review_effort(profile),
        delivers_story=connected and await specs.story_of_task(session, task) is not None,
        in_feature=connected
        and await lifecycle_service.feature_for_profile(session, task) is not None)


def rework_lines(
    data: dict[str, Any], waived: Collection[int] = frozenset()
) -> list[dict[str, Any]]:
    """A review's criteria that are not `met`, for the rework brief: at most twenty, each its
    reference, verdict and note (sanitised, cut to 300). A criterion in `waived` (its id) is
    left out, as a person has dropped it; the review itself keeps the reviewer's words."""
    from app.services.work_brief import cut

    out: list[dict[str, Any]] = []
    for item in data.get("criteria") or []:
        if not isinstance(item, dict) or item.get("verdict") == MET:
            continue
        if item.get("criterion_id") in waived:
            continue
        line = {"criterion_ref": item.get("criterion_ref"), "verdict": item.get("verdict")}
        if item.get("note"):
            line["note"] = cut(str(item["note"]), NOTE_LIMIT)[0]
        out.append(line)
    return out[:REWORK_LIMIT]


# --------------------------------------------------------------------------- #
# Names
# --------------------------------------------------------------------------- #


def display_name(user_id: int, *candidates: str | None) -> str:
    """A person as a record's author, holder or decider is shown: the first of `candidates`
    that is a name (never an email address), on one line and at most 80 characters, else
    `user <id>` (D16). Pure."""
    found = work_queue.person_name(*candidates)
    return work_queue.one_line(found, NAME_LIMIT) if found else f"user {user_id}"


async def names_of(session: AsyncSession, user_ids: set[int]) -> dict[int, str]:
    """`display_name` for each of `user_ids`: the account's name, else its engineer record's."""
    if not user_ids:
        return {}
    accounts = {
        u.id: u.full_name for u in (
            await session.execute(select(User).where(col(User.id).in_(sorted(user_ids))))
        ).scalars().all()
    }
    records: dict[int, list[str]] = {}
    for engineer in (
        await session.execute(
            select(Engineer).where(col(Engineer.user_id).in_(sorted(user_ids)))
            .order_by(col(Engineer.id))
        )
    ).scalars().all():
        if engineer.user_id is not None:
            records.setdefault(engineer.user_id, []).append(engineer.name)
    return {uid: display_name(uid, accounts.get(uid), *records.get(uid, [])) for uid in user_ids}
