"""Where a component lives in code — its code bindings (USER_FLOWS §N, docs/LEARNING_SUITE.md
§7). One path for every new binding: `POST /architecture/code-bindings` and a person applying a
`code_binding` proposal item both end in `add_binding`, which checks the binding and returns
the one already there for the same component, repository, connection and glob instead of a
copy."""

from __future__ import annotations

import re

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import ArchitectureComponent, ComponentCodeBinding
from app.models.integration import Connection
from app.services.repositories import normalize_repo

GLOB_LIMIT = 300
PREFIX_LIMIT = 200


class CodeBindingError(ValueError):
    """A binding canopy will not record, with an HTTP status and a code."""

    def __init__(
        self, message: str, status_code: int = 422, code: str = "invalid_binding"
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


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
        name = normalize_repo(repo)
        if name is None:
            raise CodeBindingError(f"name the repository as owner/name: {repo[:80]!r}")
        fields["repo"] = name
    else:
        fields["repo"] = None
    if connection_id is not None and await session.get(Connection, connection_id) is None:
        raise CodeBindingError(f"connection {connection_id} not found")
    fields["connection_id"] = connection_id
    prefix = (module_prefix or "").strip() or None
    if prefix is not None and len(prefix) > PREFIX_LIMIT:
        raise CodeBindingError(f"a module prefix is at most {PREFIX_LIMIT} characters")
    fields["module_prefix"] = prefix
    return component, fields


async def find(session: AsyncSession, fields: dict[str, object]) -> ComponentCodeBinding | None:
    """The binding already there for the same component, repository, connection and glob."""
    repo, connection_id = fields.get("repo"), fields.get("connection_id")
    query = select(ComponentCodeBinding).where(
        ComponentCodeBinding.component_id == fields["component_id"],
        ComponentCodeBinding.path_glob == fields["path_glob"],
        col(ComponentCodeBinding.repo).is_(None) if repo is None
        else col(ComponentCodeBinding.repo) == repo,
        col(ComponentCodeBinding.connection_id).is_(None) if connection_id is None
        else col(ComponentCodeBinding.connection_id) == connection_id,
    )
    return (await session.execute(query)).scalars().first()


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
