"""Where a component lives in code — its code bindings (USER_FLOWS §N, docs/LEARNING_SUITE.md
§7). One path for every new binding: `POST /architecture/code-bindings` and a person applying a
`code_binding` proposal item both end in `add_binding`, which checks the binding and returns
the one already there for the same component, repository, connection and glob instead of a
copy.

Bindings are compared in Python, never by the database's collation, so every dialect answers
alike: the repository by `repo_key` (`owner/name` case-folded, or a bare name as bindings
named repositories before C5), the glob as `clean_glob` leaves it, whatever case or `./` an
older row was stored with. The same binding with another module prefix is a 409
`binding_exists` naming the row there, never a prefix silently dropped. A binding's connection
is a code connection (GitHub): the readers take the repository from it."""

from __future__ import annotations

import re
from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import ArchitectureComponent, ComponentCodeBinding
from app.models.base import Provider
from app.models.integration import Connection
from app.services.repositories import normalize_repo

GLOB_LIMIT = 300
PREFIX_LIMIT = 200
# The connections a binding may name: those the readers take a repository from.
CODE_PROVIDERS = frozenset({Provider.github.value})
_BARE_REPO = re.compile(r"^[a-z0-9_.-]{1,100}$")


class CodeBindingError(ValueError):
    """A binding canopy will not record, with an HTTP status and a code."""

    def __init__(
        self, message: str, status_code: int = 422, code: str = "invalid_binding",
        existing: ComponentCodeBinding | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.existing = existing


def repo_key(value: str | None) -> str | None:
    """A binding's repository as canopy compares it: `owner/name` case-folded, from any form
    `repositories.normalize_repo` reads, or a bare name case-folded (as before C5). None when
    it is empty or names no repository."""
    name = normalize_repo(value)
    if name is not None:
        return name
    bare = (value or "").strip().casefold()
    return bare if _BARE_REPO.match(bare) else None


def _stored_repo(value: str | None) -> str | None:
    """An older row's repository, compared as a new one would be."""
    return repo_key(value) or ((value or "").strip().casefold() or None)


def _stored_glob(value: str) -> str:
    try:
        return clean_glob(value)
    except CodeBindingError:
        return value


def binding_key(fields: Mapping[str, object]) -> tuple[object, ...]:
    """What makes two bindings the same one: component, repository, connection and glob."""
    return (fields["component_id"], fields.get("repo"), fields.get("connection_id"),
            fields["path_glob"])


def clean_glob(value: str) -> str:
    """A path glob relative to the repository's root, without `..`."""
    glob = (value or "").strip().replace("\\", "/")
    while glob.startswith("./"):
        glob = glob[2:]
    glob = re.sub(r"/{2,}", "/", glob).lstrip("/")
    if not glob:
        raise CodeBindingError("a binding needs a path glob, e.g. services/refunds/**")
    if len(glob) > GLOB_LIMIT or any(c in glob for c in "\n\r\t\0"):
        raise CodeBindingError(f"not a path glob: {value[:60]!r}")
    if any(part == ".." for part in glob.split("/")):
        raise CodeBindingError(f"a path glob may not climb out of the repository: {value!r}")
    return glob


async def checked(
    session: AsyncSession,
    *,
    component_id: int,
    path_glob: str,
    repo: str | None = None,
    connection_id: int | None = None,
    module_prefix: str | None = None,
) -> tuple[ArchitectureComponent, dict[str, object]]:
    """The binding's component and its cleaned fields, or a refusal."""
    component = await session.get(ArchitectureComponent, component_id)
    if component is None:
        raise CodeBindingError(f"component {component_id} not found", 404, "not_found")
    fields: dict[str, object] = {"component_id": component_id, "path_glob": clean_glob(path_glob)}
    if repo is not None and repo.strip():
        name = repo_key(repo)
        if name is None:
            raise CodeBindingError(f"name the repository as owner/name: {repo[:80]!r}")
        fields["repo"] = name
    else:
        fields["repo"] = None
    if connection_id is not None:
        connection = await session.get(Connection, connection_id)
        if connection is None:
            raise CodeBindingError(f"connection {connection_id} not found")
        provider = str(getattr(connection.provider, "value", connection.provider))
        if provider not in CODE_PROVIDERS:
            raise CodeBindingError(
                f"connection {connection_id} is a {provider} connection: a binding names code, "
                "through a GitHub connection or a repository (owner/name)",
                code="not_a_code_connection")
    fields["connection_id"] = connection_id
    prefix = (module_prefix or "").strip() or None
    if prefix is not None and len(prefix) > PREFIX_LIMIT:
        raise CodeBindingError(f"a module prefix is at most {PREFIX_LIMIT} characters")
    fields["module_prefix"] = prefix
    return component, fields


async def find(session: AsyncSession, fields: dict[str, object]) -> ComponentCodeBinding | None:
    """The binding already there for the same component, repository, connection and glob,
    compared in Python (`binding_key`), so the database's collation has no say."""
    wanted = binding_key(fields)
    rows = (await session.execute(
        select(ComponentCodeBinding)
        .where(ComponentCodeBinding.component_id == fields["component_id"])
        .order_by(col(ComponentCodeBinding.id))
    )).scalars().all()
    for row in rows:
        stored = {"component_id": row.component_id, "repo": _stored_repo(row.repo),
                  "connection_id": row.connection_id, "path_glob": _stored_glob(row.path_glob)}
        if binding_key(stored) == wanted:
            return row
    return None


async def add_binding(
    session: AsyncSession,
    *,
    component_id: int,
    path_glob: str,
    repo: str | None = None,
    connection_id: int | None = None,
    module_prefix: str | None = None,
) -> tuple[ComponentCodeBinding, bool]:
    """Record a binding (flushed, not committed); `(binding, existing)`."""
    _, fields = await checked(session, component_id=component_id, path_glob=path_glob,
                              repo=repo, connection_id=connection_id,
                              module_prefix=module_prefix)
    found = await find(session, fields)
    if found is not None:
        prefix = fields["module_prefix"]
        if prefix is not None and prefix != found.module_prefix:
            raise CodeBindingError(
                f"the component is bound to {found.path_glob} already, with module prefix "
                f"{found.module_prefix or 'none'}: remove that binding first to change it",
                409, "binding_exists", existing=found)
        return found, True
    binding = ComponentCodeBinding(
        component_id=component_id, path_glob=str(fields["path_glob"]),
        repo=fields["repo"] if isinstance(fields["repo"], str) else None,
        connection_id=connection_id,
        module_prefix=fields["module_prefix"] if isinstance(fields["module_prefix"], str)
        else None,
    )
    session.add(binding)
    await session.flush()
    return binding, False
