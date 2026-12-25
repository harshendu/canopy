"""MCP-orchestrated ingest: Claude reads an external system with its own connectors and pushes
**normalized** data into canopy here, idempotently — the path used when a provider's reads are
set to `mcp`/`file` (so canopy itself doesn't call the provider API). The upsert core is shared
with the direct Jira sync (`app/connectors/jira.py`) so the two paths can't drift.

Ingest never advances a connection's incremental watermark (Claude decides what to send) and is
upsert-only (never deletes), so a partial push can't shrink canopy's state.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.connectors.base import SyncResult
from app.models.base import Provider, StatusSource, TaskType, WorkEventKind, utcnow
from app.models.integration import Connection, EngineerIdentity, ExternalRef, PullRequest
from app.models.project import Task
from app.models.team import Engineer
from app.schemas.entities import IngestIssue, IngestPullRequest
from app.services import lifecycle, mapping, pr_signals, wbs, workflow
from app.services.stage_policy import LINK_KEYS, LINK_NAMED

if TYPE_CHECKING:
    from app.services.tracker_types import WorkItem

logger = logging.getLogger(__name__)

_EPIC_TYPES = {"Epic"}


def epic_type_names(config: dict) -> set[str]:
    """Issue-type names treated as epics — the configured `epic_issue_type` plus `Epic`
    (mirrors `JiraConnector._epic_type_names`)."""
    names = set(_EPIC_TYPES)
    configured = config.get("epic_issue_type")
    if configured:
        names.add(str(configured))
    return names


async def resolve_assignee_engineer(
    session: AsyncSession,
    account_id: str | None,
    display_name: str | None,
    provider: Provider = Provider.jira,
    email: str | None = None,
) -> int | None:
    """Map a tracker assignee onto an Engineer, creating one when unknown.

    Match order: the provider's `EngineerIdentity`, then email, then exact display name
    (case-insensitive) — a match records the identity — else a new active Engineer: the
    assignee is a real team member in the tracker, so ownership lands on a real row here too.
    """
    if not account_id and not display_name and not email:
        return None
    engineer: Engineer | None = None
    if account_id:
        identity = (
            await session.execute(
                select(EngineerIdentity).where(
                    EngineerIdentity.provider == provider,
                    EngineerIdentity.external_account_id == account_id,
                )
            )
        ).scalars().first()
        if identity is not None:
            engineer = await session.get(Engineer, identity.engineer_id)
    if engineer is None and email:
        engineer = (
            await session.execute(
                select(Engineer).where(func.lower(Engineer.email) == email.lower())
            )
        ).scalars().first()
    if engineer is None and display_name:
        engineer = (
            await session.execute(
                select(Engineer).where(func.lower(Engineer.name) == display_name.lower())
            )
        ).scalars().first()
    if engineer is None:
        engineer = Engineer(
            name=display_name or email or f"{provider.value}:{account_id}", email=email
        )
        session.add(engineer)
        await session.flush()
    assert engineer.id is not None  # guaranteed after flush
    if account_id:
        await _remember_identity(session, engineer.id, provider, account_id, display_name)
    return engineer.id


async def _remember_identity(
    session: AsyncSession,
    engineer_id: int,
    provider: Provider,
    account_id: str,
    display_name: str | None,
) -> None:
    existing = (
        await session.execute(
            select(EngineerIdentity).where(
                EngineerIdentity.provider == provider,
                EngineerIdentity.external_account_id == account_id,
            )
        )
    ).scalars().first()
    if existing is None:
        session.add(
            EngineerIdentity(
                engineer_id=engineer_id,
                provider=provider,
                external_account_id=account_id,
                display_name=display_name,
            )
        )
        await session.flush()


async def _has_children(session: AsyncSession, task_id: int | None) -> bool:
    if task_id is None:
        return False
    return (
        await session.execute(select(Task.id).where(Task.parent_id == task_id).limit(1))
    ).first() is not None


async def upsert_task_from_external(
    session: AsyncSession,
    *,
    project_id: int,
    provider: Provider,
    external_id: str,
    external_key: str | None,
    summary: str,
    status: str | None,
    is_epic: bool,
    updated: str | None,
    force_leaf: bool = False,
    assignee_account_id: str | None = None,
    assignee_name: str | None = None,
    status_category: str | None = None,
    assignee_email: str | None = None,
    connection_id: int | None = None,
    estimate: float | None = None,
) -> tuple[str, int]:
    """Idempotently upsert one external item as a canopy Task (via `ExternalRef`). Returns
    `(action, task_id)` where action is created|updated|skipped. Shared by the direct Jira sync
    and MCP ingest so both stay consistent.

    The task is mirrored: `status_owner` becomes the provider and its key the external key. Its
    status goes through `workflow.record_transition`, so a changed status appends a history row
    (source `sync`, dated by the item's `updated`) and completion reconciles progress — the
    burndown/forecast/aging views get data from the very first sync."""
    ref = await mapping.get_ref(session, provider, external_id, "task", connection_id)
    if ref is not None and not mapping.is_stale(ref, updated):
        return "skipped", ref.entity_id

    task_type = TaskType.summary if is_epic and not force_leaf else TaskType.task
    task: Task | None = None
    if ref is not None:
        task = await session.get(Task, ref.entity_id)
    if task is None:  # new item, or dangling ref — create
        task = Task(project_id=project_id, name=summary, type=task_type)
        session.add(task)
        await session.flush()
        action = "created" if ref is None else "updated"
    else:
        action = "updated"
        if (
            task.type == TaskType.summary
            and task_type == TaskType.task
            and not force_leaf
            and await _has_children(session, task.id)
        ):
            # A phase with children stays a phase: an event that can't tell (a tracker webhook
            # without the item's children) must not demote it and orphan the WBS.
            task_type = TaskType.summary
    task.name = summary
    task.type = task_type
    task.status_owner = provider.value
    if external_key:
        task.key = external_key
    if estimate is not None:
        task.story_points = estimate
    # The one status write path: stamps the category, appends history when the status changed,
    # and mirrors completion into progress (a done status ⇒ 100%; leaving done drops a 100% back
    # to 0; other manual partial progress is kept) so every view agrees on one "done".
    category = workflow.resolve_category(status, explicit=status_category)
    previous_status = task.status
    moved = workflow.record_transition(
        session,
        task,
        status,
        category=category,
        source=StatusSource.sync,
        at=workflow.parse_remote_time(updated),
    )
    if moved is not None and (task.delegation or task.clearance_status):
        # Agent work on a mirrored ticket: the move canopy cleared, or one it didn't (§17).
        from app.services import work_service

        await work_service.on_tracker_move(session, task, previous_status, status)
    # Ownership mirrors the upstream assignee when one is set; an unassigned upstream issue
    # leaves any locally-set owner alone (assignment stays usable for canopy-only workflows).
    engineer_id = await resolve_assignee_engineer(
        session, assignee_account_id, assignee_name, provider, assignee_email
    )
    if engineer_id is not None:
        task.assignee_engineer_id = engineer_id
    await session.flush()
    assert task.id is not None  # guaranteed after flush

    await mapping.upsert_ref(
        session,
        provider=provider,
        external_id=external_id,
        entity_type="task",
        entity_id=task.id,
        external_key=external_key,
        remote_updated=updated,
        connection_id=connection_id,
    )
    return action, task.id


async def wire_parents(
    session: AsyncSession,
    provider: Provider,
    parent_links: list[tuple[str, str]],
    connection_id: int | None = None,
    carried: Collection[int] = (),
) -> None:
    """Second pass: set `Task.parent_id` once every parent has an `ExternalRef` (shared by the
    tracker sync engine and ingest).

    No loop is stored, and a sync never fails for one. Where these links would close one —
    with each other (the tracker's own parents loop), or with a parent stored before (the
    tracker has since turned the branch upside down) — it is cut: first at the stored link of
    a task this sync carried (`carried`, task ids) without that parent, then at any stored
    link it did not repeat (an item the sync left out keeps its link while another can go),
    else at one of the tracker's. The task cut has no parent."""
    links: dict[int, int] = {}
    for child_ext_id, parent_ext_id in parent_links:
        child_ref = await mapping.get_ref(session, provider, child_ext_id, "task", connection_id)
        parent_ref = await mapping.get_ref(session, provider, parent_ext_id, "task", connection_id)
        if (child_ref and parent_ref
                and await session.get(Task, child_ref.entity_id) is not None
                and await session.get(Task, parent_ref.entity_id) is not None):
            links[child_ref.entity_id] = parent_ref.entity_id
    stored = await wbs.parents_above(session, links)
    forest = wbs.without_loops(stored, asserted=links, unsaid=set(carried) - set(links))
    for child_id, told in links.items():
        if forest[child_id] != told:
            logger.warning("Task %s under %s would loop; it is left without a parent",
                           child_id, told)
    for task_id, parent_id in forest.items():
        # Only what a link names, or what a cut loop changes, is written.
        if task_id not in links and parent_id == stored[task_id]:
            continue
        task = await session.get(Task, task_id)
        if task is None or task.parent_id == parent_id:
            continue
        task.parent_id = parent_id
        # Under a feature's epic now (or no longer): its feature may move.
        lifecycle.queue_story_event(session.info, task.id)
    # The end of a sync's pass: the features whose stories moved follow them (§4.4).
    from app.services import lifecycle_service

    await lifecycle_service.follow_stories(session)


def item_from_ingest(issue: IngestIssue, epic_types: set[str]) -> WorkItem:
    """A normalized ingest row as the engine's `WorkItem` (an explicit `kind` wins; else the
    issue type decides whether it is an epic)."""
    from app.services.tracker_types import KIND_EPIC, KIND_ITEM, Assignee, WorkItem

    kind = issue.kind or (KIND_EPIC if (issue.issue_type or "") in epic_types else KIND_ITEM)
    has_assignee = issue.assignee_account_id or issue.assignee_name or issue.assignee_email
    return WorkItem(
        external_id=issue.external_id,
        key=issue.external_key,
        title=issue.summary,
        status_name=issue.status,
        status_category=issue.status_category,
        kind=kind,
        parent_external_id=issue.parent_external_id,
        assignee=Assignee(
            account_id=issue.assignee_account_id,
            name=issue.assignee_name,
            email=issue.assignee_email,
        )
        if has_assignee
        else None,
        estimate=issue.estimate,
        updated=issue.updated,
        url=issue.url,
        raw_type=issue.issue_type,
    )


async def ingest_issues(
    session: AsyncSession,
    connection: Connection,
    issues: list[IngestIssue],
    *,
    project_id: int | None = None,
) -> SyncResult:
    """Upsert a batch of normalized items into the connection's bound project as tasks — the
    MCP/file twin of a direct sync, for any tracker. Idempotent; epics become summary tasks."""
    from app.services.tracker_sync import ingest_items, ingest_target

    binding = await ingest_target(session, connection, project_id)
    epic_types = epic_type_names(connection.config or {}) | {
        str(t) for t in binding.scope.mapping.get("epic_types") or []
    }
    items = [item_from_ingest(issue, epic_types) for issue in issues]
    return await ingest_items(session, connection, items, binding=binding)


# An issue key as trackers and canopy write them: PROJ-123 (Jira), ENG-42 (Linear), SHOP-7
# (a native canopy key). Matched case-insensitively in a PR title or branch name.
_ISSUE_KEY_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]{0,19}-\d{1,9})(?![A-Za-z0-9])")


def issue_keys(*texts: str | None) -> list[str]:
    """Issue keys mentioned in the given texts (upper-cased, first occurrence first)."""
    seen: list[str] = []
    for text in texts:
        for match in _ISSUE_KEY_RE.finditer(text or ""):
            key = match.group(1).upper()
            if key not in seen:
                seen.append(key)
    return seen


async def task_for_keys(session: AsyncSession, keys: list[str]) -> int | None:
    """The task a PR implements, by the first key that names one: a native canopy key
    (`Task.key`) or the key of a tracker item canopy mirrors (any tracker)."""
    for key in keys:
        native = (
            await session.execute(select(Task.id).where(Task.key == key))
        ).scalars().first()
        if native is not None:
            return int(native)
        ref = (
            await session.execute(
                select(ExternalRef.entity_id)
                .where(
                    ExternalRef.entity_type == "task",
                    ExternalRef.external_key == key,
                    col(ExternalRef.detached_at).is_(None),
                )
                .order_by(col(ExternalRef.id).desc())
            )
        ).scalars().first()
        if ref is not None:
            return int(ref)
    return None


async def upsert_pull_request(
    session: AsyncSession,
    *,
    repo: str,
    number: int,
    title: str,
    state: str,
    url: str | None = None,
    author: str | None = None,
    updated: str | None = None,
    branch: str | None = None,
    signals: PullRequestSignals | None = None,
) -> str:
    """Idempotently upsert one PR cache row (keyed on repo+number); returns created|updated.
    Shared by the GitHub webhook and MCP/file ingest so the cache write can't drift. A PR is
    matched to a task by the issue key in its title or branch (any tracker's key, or a native
    canopy key), and the keys win over a hand-off's word (`settle_link`). `signals` carries the
    review/check fields a source knows (§11.3); a field left None keeps what the cache already
    holds."""
    existing = await find_pull_request(session, repo, number)
    action = "updated"
    if existing is None:
        existing = PullRequest(repo=repo, number=number, title=title, state=state)
        session.add(existing)
        action = "created"
    # The source's spelling of the repository wins over a hand-off's (§6.4).
    existing.repo = repo
    existing.title = title
    existing.state = state
    if url:  # a source that names no address (an ingest) leaves the one the cache holds
        existing.url = url
    existing.author = author
    existing.remote_updated = updated
    if branch:
        existing.head_branch = branch
    if signals is not None:
        apply_signals(existing, signals)
    await settle_link(session, existing, await task_for_keys(session, issue_keys(title, branch)))
    return action


async def settle_link(session: AsyncSession, row: PullRequest, keys_task: int | None) -> None:
    """The sync's own match decides (§6.4; the review of C4, §16.9): a row no task holds takes
    the task its keys name; a row a hand-off named is upgraded to `keys` when its keys name the
    same task, and moves to the task they name when they name another — with a WorkEvent on
    both tasks, so the one that lost it says so. A row the keys linked keeps its task (the first
    match stays), and so does a named row whose keys name no task."""
    if row.task_id is None:
        if keys_task is not None:
            row.task_id, row.link_basis = keys_task, LINK_KEYS
        return
    if row.link_basis != LINK_NAMED or keys_task is None:
        return
    if keys_task == row.task_id:
        row.link_basis = LINK_KEYS
        return
    old = await session.get(Task, row.task_id)
    new = await session.get(Task, keys_task)
    if new is None or new.id is None:
        return
    from app.services.work_service import record_event  # work_service imports this module

    data = {"repo": row.repo, "number": row.number, "url": row.url,
            "from_task_id": row.task_id, "from_key": old.key if old is not None else None,
            "to_task_id": new.id, "to_key": new.key}
    row.task_id, row.link_basis = new.id, LINK_KEYS
    if old is not None and old.id is not None:
        record_event(session, kind=WorkEventKind.pull_request_moved, project_id=old.project_id,
                     task_id=old.id, data={**data, "lost": True})
    record_event(session, kind=WorkEventKind.pull_request_moved, project_id=new.project_id,
                 task_id=new.id, data={**data, "lost": False})


async def pull_request_effects(session: AsyncSession, rows: list[PullRequest]) -> int:
    """After PR cache rows changed: let agent work react — a GitHub approval or a merge may
    satisfy a gate, an approved gate waiting for evidence may now route, a merge ahead of the
    queue moves its task to done (docs/AGENT_EXECUTION.md §9.4). A no-op with `ai.work_queue`
    off or when no row is tied to a task. Returns how many gates were satisfied or routed."""
    linked = [r for r in rows if r.task_id is not None]
    if not linked:
        return 0
    from app.services import gates, lifecycle_service
    from app.services.features import feature_enabled

    await session.flush()
    # A linked or merged pull request is half of a story being built (§4.4).
    for row in linked:
        lifecycle.queue_story_event(session.info, row.task_id)
    count = 0
    if await feature_enabled(session, "ai.work_queue"):
        for row in linked:
            effects = await gates.on_pull_request(session, row)
            count += effects.satisfied + effects.routed
    await lifecycle_service.follow_stories(session)
    return count


async def find_pull_request(
    session: AsyncSession, repo: str, number: int, *, latest: bool = False
) -> PullRequest | None:
    """The cached row for a pull request: its repository spelled as given, else in another case.
    GitHub's names are case-insensitive, and a hand-off's address (docs/LEARNING_SUITE.md §6.4)
    spells the repository as its author typed it. `latest` reads the row as committed now, past
    the transaction's snapshot (a locking read: MySQL's repeatable read would otherwise answer
    from the transaction's first read)."""
    exact_stmt = select(PullRequest).where(PullRequest.repo == repo, PullRequest.number == number)
    other_stmt = (
        select(PullRequest)
        .where(func.lower(col(PullRequest.repo)) == repo.lower(), PullRequest.number == number)
        .order_by(col(PullRequest.id))
    )
    if latest:
        exact_stmt = exact_stmt.with_for_update(read=True)
        other_stmt = other_stmt.with_for_update(read=True)
    exact = (await session.execute(exact_stmt)).scalars().first()
    if exact is not None:
        return exact
    return (await session.execute(other_stmt)).scalars().first()


@dataclass
class PullRequestSignals:
    """Review / check / merge facts about a PR, as far as one source knows them (None = unknown,
    keep the cached value). `checks_state`, `review_decision` and `approved_by` are accepted
    as-is from ingest, where canopy sees no individual reviews or checks; the webhook path
    derives them from `reviews` and `checks` instead (`app/services/pr_signals.py`)."""

    draft: bool | None = None
    merged: bool | None = None
    merged_at: datetime | None = None
    merged_by: str | None = None
    head_sha: str | None = None
    additions: int | None = None
    deletions: int | None = None
    changed_files: int | None = None
    review_decision: str | None = None
    approved_by: list[str] | None = None
    checks_state: str | None = None


def apply_signals(pr: PullRequest, signals: PullRequestSignals) -> None:
    """Merge known signals into the cached row. A new head resets the checks and re-derives the
    approvals, so nothing seen on an earlier commit vouches for the new one."""
    if signals.head_sha and signals.head_sha != pr.head_sha:
        pr.head_sha = signals.head_sha
        pr.checks = {}
        pr.checks_state = None
        pr.approved_by = pr_signals.approvals_at_head(pr.reviews or [], pr.head_sha)
        pr.review_decision = pr_signals.review_decision(pr.reviews or [], pr.head_sha)
    for name in ("draft", "merged", "merged_at", "merged_by", "additions", "deletions",
                 "changed_files"):
        value = getattr(signals, name)
        if value is not None:
            setattr(pr, name, value)
    if signals.review_decision is not None:
        pr.review_decision = signals.review_decision
    if signals.approved_by is not None:
        pr.approved_by = list(signals.approved_by)
    if signals.checks_state is not None:
        pr.checks_state = signals.checks_state


async def ingest_pull_requests(
    session: AsyncSession, connection: Connection, prs: list[IngestPullRequest]
) -> SyncResult:
    """Upsert a batch of normalized pull requests into the PR cache (the MCP twin of the GitHub
    webhook upsert). Keyed on (repo, number); repo comes from the connection config."""
    owner = connection.config.get("owner")
    repo = connection.config.get("repo")
    if not owner or not repo:
        raise ValueError("connection has no configured owner/repo to ingest into")
    full_name = f"{owner}/{repo}"

    result = SyncResult(provider="github")
    touched: list[PullRequest] = []
    for pr in prs:
        action = await upsert_pull_request(
            session,
            repo=full_name,
            number=pr.number,
            title=pr.title,
            state=pr.state,
            url=pr.url,
            author=pr.author,
            updated=pr.updated,
            branch=pr.branch,
            signals=PullRequestSignals(
                draft=pr.draft,
                merged=pr.merged,
                merged_at=workflow.parse_remote_time(pr.merged_at),
                merged_by=pr.merged_by,
                head_sha=pr.head_sha,
                additions=pr.additions,
                deletions=pr.deletions,
                changed_files=pr.changed_files,
                review_decision=pr.review_decision,
                approved_by=pr.approved_by,
                checks_state=pr.checks_state,
            ),
        )
        setattr(result, action, getattr(result, action) + 1)
        row = await find_pull_request(session, full_name, pr.number)
        if row is not None:
            touched.append(row)
    await pull_request_effects(session, touched)
    await session.commit()
    return result


# --------------------------------------------------------------------------- #
# A hand-off's pull request (docs/LEARNING_SUITE.md §6.4)
# --------------------------------------------------------------------------- #

# A pull request's address as GitHub (or a GitHub Enterprise host) prints it, maybe with more
# after the number (`/files`, a query, an anchor).
_PR_URL = re.compile(
    r"^(?P<scheme>https?)://(?P<host>[A-Za-z0-9.-]+(?::[0-9]{1,5})?)/"
    r"(?P<owner>[A-Za-z0-9_.-]{1,100})/(?P<name>[A-Za-z0-9_.-]{1,100})/pull/"
    r"(?P<number>[0-9]{1,9})(?:[/?#].*)?$"
)
# `PullRequest.url` is a plain string: VARCHAR(255) on MySQL.
PR_URL_LIMIT = 255
# What `_PR_URL` takes, said to a session whose address it refused (the M3 trials' finding 18,
# its words corrected by the review's C23-5). It asks for the repository's own host, which is
# stricter than the matcher: that matches a repository by owner and name alone (a follow-up).
NOT_A_PULL_REQUEST = (
    "Not a pull request's address, so nothing is linked. canopy links the pull request's "
    "address on the repository's own host: https://<host>/<owner>/<repo>/pull/<number> (http "
    "too), the host in letters, digits, dots and hyphens (a port allowed), the owner and the "
    "repository each up to 100 letters, digits, '.', '_' or '-', and a number from 1, up to "
    "nine digits. A path, query or fragment after the number is ignored (/pull/7/files), but a "
    f"suffix on the number is not (/pull/7.diff is refused). Up to the number, at most "
    f"{PR_URL_LIMIT} characters. For example https://github.com/acme/payments/pull/42."
)
# The state of a row a hand-off made from its address, until the sync sees the pull request.
UNKNOWN_STATE = "unknown"


@dataclass(frozen=True)
class PullRequestAddress:
    repo: str  # owner/name, as the address spells it
    number: int
    url: str  # the address up to the number


def parse_pull_request_url(url: str | None) -> PullRequestAddress | None:
    """The repository and number a pull request's address names, or None for any other
    address. Pure."""
    found = _PR_URL.match((url or "").strip())
    if found is None or int(found["number"]) < 1:
        return None
    repo = f"{found['owner']}/{found['name']}"
    number = int(found["number"])
    address = f"{found['scheme'].lower()}://{found['host'].lower()}/{repo}/pull/{number}"
    if len(address) > PR_URL_LIMIT:
        return None
    return PullRequestAddress(repo=repo, number=number, url=address)


@dataclass
class PullRequestLink:
    """What linking a hand-off's address does: the answer, the row it links (a cached one, or a
    new one not yet added) — None when it links nothing — and why the row would be the task's."""

    answer: dict[str, Any]
    row: PullRequest | None = None
    created: bool = False
    basis: str = LINK_NAMED


def _linked_message(
    repo: str, number: int, state: str | None, *, kept: bool, basis: str, key: str | None
) -> str:
    message = f"{repo}#{number} {'is' if kept else 'would be'} linked to the task"
    if basis != LINK_NAMED:
        return f"{message}."
    seen = ("its state is unknown until the GitHub sync sees it" if state == UNKNOWN_STATE
            else "the GitHub sync has not matched it to the task")
    which = key or "the task's key"
    return (f"{message} on the hand-off's word; {seen}. Its state counts once the sync finds "
            f"{which} in its title or branch.")


def link_not_kept(answer: dict[str, Any]) -> dict[str, Any]:
    """A link's answer once it is undone (a refused hand-off undoes everything it wrote): what
    a hand-off that passes would link. Pure."""
    if not answer.get("linked"):
        return {**answer, "kept": False}
    message = str(answer.get("message") or "").replace(
        " is linked to the task", " would be linked to the task", 1)
    return {**answer, "kept": False, "message": message}


def _not_linked(address: PullRequestAddress, reason: str, message: str,
                row: PullRequest | None = None) -> PullRequestLink:
    return PullRequestLink({
        "url": address.url, "linked": False, "reason": reason,
        "repo": row.repo if row is not None else address.repo,
        "number": row.number if row is not None else address.number,
        "pull_request_id": row.id if row is not None else None, "kept": False,
        "message": message,
    })


async def plan_pull_request_link(
    session: AsyncSession, task: Task, url: str, *, latest: bool = False
) -> PullRequestLink:
    """What `link_pull_request` would do, without writing: the dry run of a hand-off reads it
    too, so the two answer alike — `kept` false, and a message that says what would be linked.

    The address must name a pull request in one of the project's repositories (the repository
    map, else its components' GitHub code bindings); a pull request another task holds, or one
    whose keys the sync matched to another task, stays where it is. A row the sync has seen
    with this task's key is linked by `keys`; anything else only on the hand-off's word
    (`named`), which satisfies a bare `pr_linked` and nothing that reads the pull request's
    state (§6.4; the review of C4, §16.9)."""
    from app.services import repositories

    address = parse_pull_request_url(url)
    if address is None:
        return PullRequestLink({
            "url": url.strip()[:PR_URL_LIMIT], "linked": False, "reason": "not_a_pull_request",
            "kept": False,
            "message": NOT_A_PULL_REQUEST,
        })
    projects = {f.project_id for f in await repositories.find_projects(session, address.repo)}
    if task.project_id not in projects:
        return _not_linked(
            address, "repository_not_in_project",
            f"{address.repo} isn't one of this project's repositories, so nothing is linked: "
            "a person maps it to the project first (link_repository).")
    row = await find_pull_request(session, address.repo, address.number, latest=latest)
    basis = LINK_NAMED
    if row is not None:
        if row.task_id is not None and row.task_id != task.id:
            return _not_linked(
                address, "linked_elsewhere",
                f"{row.repo}#{row.number} is linked to another task, and canopy leaves it "
                "there: name this task's own pull request.", row)
        if row.task_id == task.id:
            basis = row.link_basis or LINK_KEYS
        else:
            # A row no task holds: the sync's own match by key, when its title or branch (as the
            # sync saw them) names a task.
            keys_task = await task_for_keys(session, issue_keys(row.title, row.head_branch))
            if keys_task is not None and keys_task != task.id:
                return _not_linked(
                    address, "linked_elsewhere",
                    f"{row.repo}#{row.number} names another task's key in its title or branch, "
                    "and the key wins: name this task's own pull request.", row)
            if keys_task == task.id:
                basis = LINK_KEYS
    created = row is None
    if row is None:
        # Only the address: the title and branch stay the sync's to fill (a hand-off's branch
        # is the session's text, never the pull request's).
        row = PullRequest(repo=address.repo, number=address.number,
                          title=f"Pull request #{address.number}", state=UNKNOWN_STATE,
                          url=address.url, task_id=task.id, link_basis=LINK_NAMED)
    state = "merged" if row.merged else row.state
    return PullRequestLink({
        "url": address.url, "linked": True, "repo": row.repo, "number": row.number,
        "pull_request_id": row.id, "state": state, "link_basis": basis, "created": created,
        "kept": False,
        "message": _linked_message(row.repo, row.number, state, kept=False, basis=basis,
                                   key=task.key),
    }, row, created, basis)


async def link_pull_request(session: AsyncSession, task: Task, url: str) -> dict[str, Any]:
    """Link the pull request a hand-off names to its task (§6.4): the cached row for its address
    gets the task, or a row made from the address does, its state `unknown` until the sync sees
    it. canopy takes the session's word for which pull request it is, never for its state, and
    never takes a pull request another task has, or one in a repository not the project's.
    Answers what happened: `linked` with its `link_basis`, or a `reason` (not_a_pull_request |
    repository_not_in_project | linked_elsewhere). Two hand-offs naming one new pull request at
    once: the second reads the first's row and answers for it, never a 500."""
    link = await plan_pull_request_link(session, task, url)
    row = link.row
    if row is None:
        return link.answer
    if link.created:
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:
            # Someone made the row first (another hand-off, or the sync): read it as it stands
            # now, and answer for it.
            link = await plan_pull_request_link(session, task, url, latest=True)
            row = link.row
            if row is None:
                return link.answer
            if link.created:
                return {**link.answer, "linked": False, "reason": "linked_elsewhere",
                        "state": None, "link_basis": None, "created": False,
                        "message": f"{row.repo}#{row.number} was linked at the same moment by "
                                   "another hand-off: name this task's own pull request."}
    if not link.created:
        row.task_id = task.id
        row.link_basis = link.basis
        row.url = row.url or link.answer["url"]
    # The task's latest pull request now (`policy_service.linked_pull_requests`).
    row.updated_at = utcnow()
    await session.flush()
    return {**link.answer, "pull_request_id": row.id, "kept": True,
            "message": _linked_message(row.repo, row.number, link.answer["state"], kept=True,
                                       basis=link.basis, key=task.key)}
