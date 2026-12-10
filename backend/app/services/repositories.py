"""The repository map — docs/LEARNING_SUITE.md §2.3.

A project lists the repositories its code lives in (`ProjectRepository`), with path prefixes
for a monorepo. Core and ungated: the work queue's `find_work(repo=…)` reads it in either mode
of the learning-suite link, before the code bindings it read alone before.

* `normalize_repo` / `normalize_prefixes` / `under` are pure.
* `find_projects(repo, paths)` answers which projects a repository's change belongs to: the
  map's rows first (with paths given, the rows whose prefixes cover every path win; otherwise
  the whole-repository rows and the rows covering some of the paths), primary first; then the
  projects whose components' code bindings name the repository, as `projects_for_repo` did.
* `add` / `remove` write the map; the route checks that the caller plans the project.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import ArchitectureComponent, ComponentCodeBinding
from app.models.integration import Connection
from app.models.learning import ProjectRepository
from app.models.project import Project

FOUND_BY_REPOSITORY = "repository"
FOUND_BY_CODE_BINDING = "code_binding"
MAX_PATHS = 50
_REPO = re.compile(r"^[a-z0-9_.-]+(/[a-z0-9_.-]+)+$")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)


class RepositoryError(ValueError):
    """A repository or a path canopy cannot use."""


def normalize_repo(value: str | None) -> str | None:
    """`owner/name`, case-folded, from what a session has at hand: `owner/name`, an https or
    ssh URL, `git@host:owner/name.git`, or `host/owner/name`. None when it names no
    repository."""
    text = (value or "").strip()
    if not text:
        return None
    if _SCHEME.match(text):  # https://host/owner/name, ssh://git@host/owner/name
        text = _SCHEME.sub("", text, count=1)
        text = text.split("/", 1)[1] if "/" in text else ""
    elif re.match(r"^[^/@\s]+@[^:/\s]+:", text):  # git@host:owner/name
        text = text.split(":", 1)[1]
    text = text.strip("/")
    if text.endswith(".git"):
        text = text[: -len(".git")]
    parts = [p for p in text.split("/") if p]
    if len(parts) >= 3 and "." in parts[0]:  # host/owner/name
        parts = parts[1:]
    repo = "/".join(parts).casefold()
    return repo if _REPO.match(repo) and len(repo) <= 200 else None


def _clean_path(value: str) -> str:
    path = value.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    path = re.sub(r"/{2,}", "/", path).lstrip("/")
    if any(part == ".." for part in path.split("/")):
        raise RepositoryError(f"a path may not climb out of the repository: {value!r}")
    if len(path) > 300 or any(c in path for c in "\n\r\t\0"):
        raise RepositoryError(f"not a path: {value[:60]!r}")
    return path


def normalize_prefixes(paths: list[str] | None) -> list[str]:
    """Path prefixes for the map: relative, each ending with "/", each once, in order."""
    out: list[str] = []
    for value in paths or []:
        path = _clean_path(value)
        if not path:
            continue  # the repository's root: no prefix
        if not path.endswith("/"):
            path += "/"
        if path not in out:
            out.append(path)
    if len(out) > MAX_PATHS:
        raise RepositoryError(f"at most {MAX_PATHS} paths")
    return out


def normalize_paths(paths: list[str] | None) -> list[str]:
    """The paths of a change (files or folders), relative, each once."""
    out: list[str] = []
    for value in paths or []:
        path = _clean_path(value)
        if path and path not in out:
            out.append(path)
    return out[:MAX_PATHS]


def under(path: str, prefix: str) -> bool:
    """Whether a change's path falls under a prefix (which ends with "/")."""
    return path.startswith(prefix) or f"{path}/".startswith(prefix)


def covers(prefixes: list[str], paths: list[str]) -> bool:
    return bool(prefixes) and all(any(under(p, q) for q in prefixes) for p in paths)


def touches(prefixes: list[str], paths: list[str]) -> bool:
    return any(under(p, q) for p in paths for q in prefixes)


@dataclass
class Found:
    project_id: int
    found_by: str
    is_primary: bool = False
    paths: list[str] | None = None


def pick_rows(rows: list[ProjectRepository], paths: list[str]) -> list[ProjectRepository]:
    """The map's rows for one repository that a change's `paths` belong to (pure)."""
    ordered = sorted(rows, key=lambda r: (not r.is_primary, r.id or 0))
    if not paths:
        return ordered
    covering = [r for r in ordered if covers(list(r.paths or []), paths)]
    if covering:
        return covering
    return [r for r in ordered if not r.paths or touches(list(r.paths), paths)]


async def code_bound_projects(session: AsyncSession, repo: str) -> list[int]:
    """Projects with a component whose code binding names `repo`, directly or through its
    connection's configured repository (the queue's rule before the map)."""
    wanted = normalize_repo(repo)
    if wanted is None:
        return []
    out: list[int] = []
    bindings = (
        await session.execute(select(ComponentCodeBinding).order_by(col(ComponentCodeBinding.id)))
    ).scalars().all()
    connections = {
        c.id: c for c in (await session.execute(select(Connection))).scalars().all()
    }
    for binding in bindings:
        name = binding.repo
        if not name and binding.connection_id in connections:
            config = connections[binding.connection_id].config or {}
            if config.get("owner") and config.get("repo"):
                name = f"{config['owner']}/{config['repo']}"
        if name and normalize_repo(name) == wanted:
            component = await session.get(ArchitectureComponent, binding.component_id)
            if component is not None and component.project_id not in out:
                out.append(component.project_id)
    return out


async def rows_for_repo(session: AsyncSession, repo: str) -> list[ProjectRepository]:
    return list(
        (
            await session.execute(
                select(ProjectRepository).where(col(ProjectRepository.repo) == repo)
            )
        ).scalars().all()
    )


async def find_projects(
    session: AsyncSession, repo: str | None, paths: list[str] | None = None
) -> list[Found]:
    """Which projects a change in `repo` (at `paths`, in a monorepo) belongs to: the map first,
    then the code bindings. Archived projects are left out."""
    wanted = normalize_repo(repo)
    if wanted is None:
        return []
    change = normalize_paths(paths)
    found: list[Found] = []
    seen: set[int] = set()
    for row in pick_rows(await rows_for_repo(session, wanted), change):
        if row.project_id not in seen:
            seen.add(row.project_id)
            found.append(Found(row.project_id, FOUND_BY_REPOSITORY, row.is_primary,
                               list(row.paths or [])))
    for project_id in await code_bound_projects(session, wanted):
        if project_id not in seen:
            seen.add(project_id)
            found.append(Found(project_id, FOUND_BY_CODE_BINDING))
    if not found:
        return []
    archived = set(
        (
            await session.execute(
                select(col(Project.id)).where(
                    col(Project.id).in_([f.project_id for f in found]),
                    col(Project.archived).is_(True),
                )
            )
        ).scalars().all()
    )
    return [f for f in found if f.project_id not in archived]


async def list_for_project(session: AsyncSession, project_id: int) -> list[ProjectRepository]:
    return list(
        (
            await session.execute(
                select(ProjectRepository)
                .where(col(ProjectRepository.project_id) == project_id)
                .order_by(col(ProjectRepository.is_primary).desc(), col(ProjectRepository.id))
            )
        ).scalars().all()
    )


async def add(
    session: AsyncSession,
    project_id: int,
    repo: str,
    *,
    paths: list[str] | None = None,
    is_primary: bool | None = None,
    user_id: int | None = None,
) -> tuple[ProjectRepository, bool]:
    """Map a repository to a project; mapping it again adds its new path prefixes (and sets
    whether it is primary, when asked). A primary repository is the project's only one.
    Returns the row and whether it is new. The caller commits."""
    wanted = normalize_repo(repo)
    if wanted is None:
        raise RepositoryError(f"not a repository: {repo[:80]!r} (owner/name)")
    prefixes = normalize_prefixes(paths)
    row = (
        await session.execute(
            select(ProjectRepository).where(
                col(ProjectRepository.project_id) == project_id,
                col(ProjectRepository.repo) == wanted,
            )
        )
    ).scalars().first()
    created = row is None
    if row is None:
        row = ProjectRepository(project_id=project_id, repo=wanted, paths=prefixes,
                                is_primary=bool(is_primary), added_by_user_id=user_id)
        session.add(row)
    else:
        # Mapped again: new prefixes are added; none keeps the row's (remove the row and add
        # it again to widen it to the whole repository).
        merged = list(row.paths or [])
        merged += [p for p in prefixes if p not in merged]
        if len(merged) > MAX_PATHS:
            raise RepositoryError(f"at most {MAX_PATHS} paths")
        row.paths = merged
        if is_primary is not None:
            row.is_primary = is_primary
    if row.is_primary:
        others = (
            await session.execute(
                select(ProjectRepository).where(
                    col(ProjectRepository.project_id) == project_id,
                    col(ProjectRepository.repo) != wanted,
                    col(ProjectRepository.is_primary).is_(True),
                )
            )
        ).scalars().all()
        for other in others:
            other.is_primary = False
    await session.flush()
    return row, created


async def remove(session: AsyncSession, project_id: int, row_id: int) -> bool:
    row = await session.get(ProjectRepository, row_id)
    if row is None or row.project_id != project_id:
        return False
    await session.delete(row)
    await session.flush()
    return True
