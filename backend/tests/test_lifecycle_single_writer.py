"""`lifecycle_service.record_stage` is the only writer of a feature's stage and state
(docs/LEARNING_SUITE.md §4.2): every move appends a `FeatureStageEvent` that says who, when and
why. These static checks fail when new code writes `ProductFeature.stage` / `state` /
`stage_entered_at` / `closed_at`, or builds a stage event, some other way."""

from __future__ import annotations

import ast
from pathlib import Path

from app.models.base import ProposalAction, ProposalEntity
from app.schemas.lifecycle import FeatureCreate, FeatureUpdate
from app.services import lifecycle_service
from app.services.proposals import _ALLOWED_FIELDS, _FeaturePayload

APP = Path(__file__).resolve().parent.parent / "app"
WRITER = APP / "services" / "lifecycle_service.py"
# Names that hold a ProductFeature in this codebase. Sprints, claims, iterations and doc kinds
# have a `state` or `stage` of their own and are written as `sprint.state`, `row.stage`, ...
_FEATURE_NAMES = {"feature", "f", "pf", "feat", "product_feature", "live_feature"}
_MOVED = {"stage", "state", "stage_entered_at", "closed_at"}
# Only a feature carries these two, so any assignment of them is a feature's.
_FEATURE_ONLY = {"stage_entered_at"}


def _modules() -> list[Path]:
    return [p for p in APP.rglob("*.py") if p != WRITER]


def _assigned(node: ast.AST) -> list[ast.expr]:
    if isinstance(node, ast.Assign):
        return list(node.targets)
    if isinstance(node, ast.AugAssign | ast.AnnAssign):
        return [node.target]
    return []


def _called(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == name)
        or (isinstance(node.func, ast.Attribute) and node.func.attr == name)
    )


def test_stage_and_state_are_only_assigned_in_the_writer() -> None:
    offenders: list[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            for target in _assigned(node):
                if not isinstance(target, ast.Attribute):
                    continue
                feature_like = (
                    isinstance(target.value, ast.Name) and target.value.id in _FEATURE_NAMES
                )
                if target.attr in _FEATURE_ONLY or (feature_like and target.attr in _MOVED):
                    offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
            # `ProductFeature(..., stage=...)` makes a feature with no `created` event.
            if _called(node, "ProductFeature") and any(
                k.arg in _MOVED for k in node.keywords  # type: ignore[attr-defined]
            ):
                offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert offenders == [], f"a feature's stage written outside lifecycle_service: {offenders}"


def test_only_the_demo_seed_retimes() -> None:
    """`lifecycle_service.retime` re-dates moves the demo seed has just made through
    `record_stage`; nothing else may call it."""
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno}"
        for path in _modules()
        if "seed" not in path.relative_to(APP).parts
        for node in ast.walk(ast.parse(path.read_text()))
        if _called(node, "retime")
    ]
    assert offenders == [], f"retime called outside the demo seed: {offenders}"


def test_stage_events_are_only_built_by_the_writer() -> None:
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno}"
        for path in _modules()
        for node in ast.walk(ast.parse(path.read_text()))
        if _called(node, "FeatureStageEvent")
    ]
    assert offenders == [], f"FeatureStageEvent built outside lifecycle_service: {offenders}"


def test_no_bulk_update_moves_a_feature() -> None:
    """`update(ProductFeature).values(stage=...)` would skip the event as well."""
    offenders: list[str] = []
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "values"
            ):
                continue
            chain = ast.dump(node.func.value)
            if "ProductFeature" not in chain:
                continue
            keys = {k.arg for k in node.keywords}
            for arg in node.args:
                if isinstance(arg, ast.Dict):
                    keys |= {
                        k.value for k in arg.keys if isinstance(k, ast.Constant)
                    }
            if keys & _MOVED:
                offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert offenders == [], f"a bulk update moves a feature: {offenders}"


def test_edits_and_proposals_cannot_reach_the_stage() -> None:
    # The edit path is a setattr loop over EDITABLE behind the routes' schemas; a staged
    # feature item is validated by `_FeaturePayload` and the per-action whitelist. None of
    # them may carry a stage or state.
    assert not _MOVED & set(lifecycle_service.EDITABLE)
    assert not _MOVED & (set(FeatureCreate.model_fields) | set(FeatureUpdate.model_fields))
    assert not _MOVED & set(_FeaturePayload.model_fields)
    for action in (ProposalAction.create, ProposalAction.update):
        assert not _MOVED & _ALLOWED_FIELDS[(ProposalEntity.feature, action)]
