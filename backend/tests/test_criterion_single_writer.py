"""`specs.set_criterion_status` is the only writer of a criterion's verdict (docs/LEARNING_SUITE.md
§5.2): every change of verdict, or of the evidence behind it, appends a `CriterionEvent` that
says who, when, from what and on what evidence. The static checks fail when new code writes
`SpecCriterion.status` some other way; the stored ones pin the history it keeps."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from sqlmodel import select

from app.models.base import ActorKind, CriterionSource, CriterionStatus
from app.models.project import Project
from app.models.spec import CriterionEvent, Spec, SpecCriterion
from app.schemas.entities import SpecCriterionCreate
from app.services import specs
from app.services.specs import Verdictor

APP = Path(__file__).resolve().parent.parent / "app"
WRITER = APP / "services" / "specs.py"
# Names that hold a SpecCriterion in this codebase (a task, a spec, a sprint or a claim has a
# `status` of its own and is never named so).
_CRITERION_NAMES = {"criterion", "crit", "c", "ac", "spec_criterion", "row_criterion"}
_VERDICT = {"status", "verified_at", "verified_by_kind", "verified_by_user_id"}
# Only a criterion carries these, so any assignment of them is a criterion's.
_CRITERION_ONLY = {"verified_by_kind", "verified_by_user_id"}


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


def test_the_verdict_is_only_assigned_in_the_writer() -> None:
    offenders: list[str] = []
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text())):
            for target in _assigned(node):
                if not isinstance(target, ast.Attribute):
                    continue
                named = isinstance(target.value, ast.Name) and target.value.id in _CRITERION_NAMES
                if target.attr in _CRITERION_ONLY or (named and target.attr in _VERDICT):
                    offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
            # `SpecCriterion(..., status=...)` makes a verdict with no event.
            if _called(node, "SpecCriterion") and any(
                k.arg in _VERDICT or k.arg is None  # type: ignore[attr-defined]
                for k in node.keywords  # type: ignore[attr-defined]
            ):
                offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert offenders == [], f"a criterion's verdict written outside specs: {offenders}"


def test_criterion_events_are_only_built_by_the_writer() -> None:
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno}"
        for path in _modules()
        for node in ast.walk(ast.parse(path.read_text()))
        if _called(node, "CriterionEvent")
    ]
    assert offenders == [], f"CriterionEvent built outside specs: {offenders}"


def test_no_bulk_update_sets_a_verdict() -> None:
    offenders: list[str] = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "values"):
                continue
            if "SpecCriterion" not in ast.dump(node.func.value):
                continue
            keys = {k.arg for k in node.keywords}
            for arg in node.args:
                if isinstance(arg, ast.Dict):
                    keys |= {k.value for k in arg.keys if isinstance(k, ast.Constant)}
            if keys & _VERDICT:
                offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert offenders == [], f"a bulk update sets a verdict: {offenders}"


def test_a_create_carries_no_verdict() -> None:
    """A criterion is born open: its verdict comes later, through the writer."""
    assert not _VERDICT & set(SpecCriterionCreate.model_fields)


async def _criterion(session: Any) -> SpecCriterion:
    project = Project(key="PAY", name="Payments")
    session.add(project)
    await session.flush()
    spec = Spec(project_id=project.id or 0, title="Refund export", problem="p")
    session.add(spec)
    await session.flush()
    return await specs.add_criterion(session, spec, text="Exports every refund")


async def test_each_change_of_verdict_or_evidence_is_kept(db_session: Any) -> None:
    criterion = await _criterion(db_session)
    agent = Verdictor(kind=ActorKind.agent.value, user_id=7, agent_token_id=3, claim_id=11)
    event = await specs.set_criterion_status(
        db_session, criterion, CriterionStatus.met, by=agent, source=CriterionSource.evidence,
        evidence_url="https://ci.example.com/run/9", evidence_note="12 cases pass",
        case_refs=["V-1", "V-2"],
    )
    assert event is not None
    assert (event.from_status, event.to_status, event.claim_id, event.source) == (
        "open", "met", 11, "evidence")
    assert (criterion.verified_by_kind, criterion.verified_by_user_id) == ("agent", 7)
    assert criterion.verified_at is not None
    assert criterion.case_refs == ["V-1", "V-2"]
    # The same verdict and evidence again: nothing changes, nothing is appended.
    again = await specs.set_criterion_status(
        db_session, criterion, "met", by=agent, evidence_url="https://ci.example.com/run/9",
        evidence_note="12 cases pass", case_refs=["V-1", "V-2"])
    assert again is None
    # New evidence for the same verdict is kept too.
    newer = await specs.set_criterion_status(
        db_session, criterion, None, by=agent, evidence_url="https://ci.example.com/run/10")
    assert newer is not None and (newer.from_status, newer.to_status) == ("met", "met")
    # Back to open: nobody has verified it.
    person = Verdictor(user_id=5)
    reopened = await specs.set_criterion_status(db_session, criterion, "open", by=person)
    assert reopened is not None
    assert (criterion.verified_at, criterion.verified_by_kind) == (None, None)
    history = await specs.history(db_session, criterion.id or 0)
    assert [(e.from_status, e.to_status) for e in history] == [
        ("open", "met"), ("met", "met"), ("met", "open")]
    assert len((await db_session.execute(select(CriterionEvent))).scalars().all()) == 3


async def test_an_unknown_verdict_is_refused(db_session: Any) -> None:
    criterion = await _criterion(db_session)
    try:
        await specs.set_criterion_status(db_session, criterion, "done", by=Verdictor())
    except specs.SpecError as exc:
        assert exc.code == "invalid_field"
    else:  # pragma: no cover - the assertion above is the test
        raise AssertionError("an unknown verdict was accepted")
    assert criterion.status == CriterionStatus.open
