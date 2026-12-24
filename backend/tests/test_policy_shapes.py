"""A malformed stage policy document is a 422 and never a 500, an unknown key is refused rather
than dropped, and every document canopy itself hands out is still accepted when sent back."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.org import Team
from app.models.policy import StagePolicy
from app.models.project import Project
from app.models.team import Engineer
from app.models.user import User
from app.services import seed, stage_policy

API = "/api/v1"
COLUMNS = [("To Do", "todo"), ("In Progress", "in_progress"), ("In Review", "in_progress"),
           ("Done", "done"), ("Cancelled", "cancelled")]


async def _login(client: Any, email: str, password: str = "secret123") -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _architect(client: Any, db: Any) -> tuple[dict[str, str], int, str]:
    """An architect with an engineer record, a project with its own columns and its policy URL."""
    user = User(email="ada@e.com", full_name="Ada", role=UserRole.architect,
                hashed_password=hash_password("secret123"))
    db.add(user)
    await db.flush()
    engineer = Engineer(name="Ada", email="ada@e.com", user_id=user.id)
    project = Project(key="PAY", name="Payments")
    db.add_all([engineer, project])
    await db.commit()
    assert project.id is not None and engineer.id is not None
    headers = await _login(client, "ada@e.com")
    put = await client.put(f"{API}/projects/{project.id}/workflow", headers=headers,
                           json={"columns": [{"name": n, "category": c} for n, c in COLUMNS]})
    assert put.status_code == 200, put.text
    return headers, engineer.id, f"{API}/projects/{project.id}/workflow/policy"


def _implementer(engineer: int) -> dict[str, Any]:
    """A column document with every field a column an agent works can take."""
    decision = {
        "kind": "plan", "when": ["always"], "approvers": "engineers",
        "approver_engineer_ids": [engineer], "exclude_requester": True,
        "satisfied_by": ["canopy"], "remind_after_hours": 4, "escalate_after_hours": 24,
        "on_approve": "Done", "on_changes": "To Do", "on_reject": "Cancelled",
    }
    return {
        "worked_by": "implementer", "artifact": "handoff", "instructions": "Do it",
        "pulls_from": ["To Do"],
        "enter": {"checks": [
            {"check": "verdict", "enforcement": "warn", "applies_to": "everyone",
             "params": {"kind": "review", "in": ["pass"]}},
            {"check": "pr_size", "params": {"max_changed_lines": 400}},
            {"check": "pr_linked", "params": {"state": "open"}},
            {"check": "distinct_actor", "params": {"role": "implementer", "by": "token"}},
        ]},
        "on_changes": "To Do",
        "checkpoints": {"plan": {
            "required": True, "approval_when": ["one_way_door"], "pre_approved": ["tag:docs"],
            "decision": decision,
        }},
        "lease_minutes": 30, "max_attempts": 3, "max_rework": 3,
    }


def _reviewer(engineer: int) -> dict[str, Any]:
    return {"worked_by": "reviewer",
            "claimants": {"also": "engineers", "engineer_ids": [engineer]}}


# A value of each kind a field takes; null or absent is every field's default.
KINDS: dict[str, Callable[[Any], bool]] = {
    "text": lambda v: isinstance(v, str),
    "flag": lambda v: isinstance(v, bool),
    "whole": lambda v: type(v) is int,
    "object": lambda v: isinstance(v, dict),
    "list": lambda v: isinstance(v, list),
    "texts": lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v),
    "ids": lambda v: isinstance(v, list) and all(type(i) is int for i in v),
    "conditions": lambda v: isinstance(v, str) or (
        isinstance(v, list) and all(isinstance(i, str) for i in v)),
}
_CHECK = ("enter", "checks", 0)
_PLAN = ("checkpoints", "plan")
_DECISION = (*_PLAN, "decision")
IMPLEMENTER_FIELDS: list[tuple[tuple[str | int, ...], str]] = [
    (("worked_by",), "text"), (("artifact",), "text"), (("instructions",), "text"),
    (("pulls_from",), "texts"), (("enter",), "object"), (("enter", "checks"), "list"),
    (_CHECK, "object"), ((*_CHECK, "check"), "text"), ((*_CHECK, "enforcement"), "text"),
    ((*_CHECK, "applies_to"), "text"), ((*_CHECK, "params"), "object"),
    ((*_CHECK, "params", "kind"), "text"), ((*_CHECK, "params", "in"), "texts"),
    (("enter", "checks", 1, "params", "max_changed_lines"), "whole"),
    (("enter", "checks", 2, "params", "state"), "text"),
    (("enter", "checks", 3, "params", "role"), "text"),
    (("enter", "checks", 3, "params", "by"), "text"),
    (("on_changes",), "text"), (("checkpoints",), "object"), (_PLAN, "object"),
    ((*_PLAN, "required"), "flag"), ((*_PLAN, "approval_when"), "conditions"),
    ((*_PLAN, "pre_approved"), "texts"), (_DECISION, "object"), ((*_DECISION, "kind"), "text"),
    ((*_DECISION, "when"), "conditions"), ((*_DECISION, "approvers"), "text"),
    ((*_DECISION, "approver_engineer_ids"), "ids"),
    ((*_DECISION, "exclude_requester"), "flag"), ((*_DECISION, "satisfied_by"), "texts"),
    ((*_DECISION, "remind_after_hours"), "whole"),
    ((*_DECISION, "escalate_after_hours"), "whole"), ((*_DECISION, "on_approve"), "text"),
    ((*_DECISION, "on_changes"), "text"), ((*_DECISION, "on_reject"), "text"),
    (("lease_minutes",), "whole"), (("max_attempts",), "whole"), (("max_rework",), "whole"),
]
REVIEWER_FIELDS: list[tuple[tuple[str | int, ...], str]] = [
    (("claimants",), "object"), (("claimants", "also"), "text"),
    (("claimants", "engineer_ids"), "ids"),
]
_NESTED: dict[str, Any] = {"a": {"b": [{"c": []}]}}
JUNK: list[Any] = [
    None, True, False, 0, -1, 7, 10**30, 1.5, float("inf"), float("nan"), "", "x", "²", "30",
    "\ud800", "a\x00b", "x" * 10_000, [], ["x"], [1], [None], [True], [["x"]], [{}], [10**30],
    ["\ud800"], ["probation:²"], ["probation:" + "9" * 5000], {}, {"x": 1}, {"also": []},
    _NESTED, [1] * 40_000,
]


def _set(doc: dict[str, Any], path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    node: Any = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


async def _put(client: Any, url: str, headers: dict[str, str], body: Any) -> Any:
    # As text: a client that sends `Infinity` or a lone surrogate doesn't get to be refused
    # by its own JSON library.
    return await client.put(url, content=json.dumps(body),
                            headers={**headers, "Content-Type": "application/json"})


@pytest.mark.asyncio
async def test_every_field_of_the_wrong_kind_is_refused_and_nothing_is_a_500(
    client: Any, db_session: Any
) -> None:
    headers, engineer, url = await _architect(client, db_session)
    documents = {"In Progress": (_implementer(engineer), IMPLEMENTER_FIELDS),
                 "In Review": (_reviewer(engineer), REVIEWER_FIELDS)}
    for column, (doc, _) in documents.items():
        saved = await _put(client, url, headers, {"policies": {column: doc}})
        assert saved.status_code == 200, saved.text
    wrong: list[str] = []
    for column, (doc, fields) in documents.items():
        for path, kind in fields:
            for junk in JUNK:
                resp = await _put(client, url, headers,
                                  {"policies": {column: _set(doc, path, junk)}})
                label = f"{'.'.join(map(str, path))} = {junk!r:.60}"
                if resp.status_code == 200:
                    # A list's item has no default, so null is a wrong value there too.
                    fits = KINDS[kind](junk) or (junk is None and not isinstance(path[-1], int))
                    if not fits:
                        wrong.append(f"accepted: {label}")
                    read = await client.get(url, headers=headers)
                    if read.status_code != 200:
                        wrong.append(f"unreadable after: {label}")
                elif resp.status_code != 422 or resp.json()["detail"]["code"] != "policy_invalid":
                    wrong.append(f"{resp.status_code}: {label}")
    assert wrong == [], f"{len(wrong)} of them: {wrong[:25]}"


@pytest.mark.asyncio
async def test_a_column_or_a_body_of_the_wrong_kind_is_refused(
    client: Any, db_session: Any
) -> None:
    headers, _, url = await _architect(client, db_session)
    for junk in (True, 0, 1.5, "x", [], ["x"], [{}], 10**30, float("inf")):
        resp = await _put(client, url, headers, {"policies": {"In Progress": junk}})
        assert resp.status_code == 422, (junk, resp.text)
        assert resp.json()["detail"]["code"] == "policy_invalid", junk
        assert resp.json()["detail"]["column"] == "In Progress"
    for name in ("\ud800", "a\x00b", "x" * 10_000, ""):
        resp = await _put(client, url, headers, {"policies": {name: {}}})
        assert resp.status_code == 422, (name[:10], resp.text[:200])
        assert resp.json()["detail"]["code"] == "policy_invalid"
    deep = "[" * 100_000 + "]" * 100_000
    resp = await client.put(url, headers={**headers, "Content-Type": "application/json"},
                            content='{"policies": {"In Progress": {"enter": ' + deep + "}}}")
    assert resp.status_code in (400, 422), resp.status_code


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "route", "content"), [
    # Values that pass through the JSON parser but can't be written back into an answer.
    ("PUT", "workflow/policy", '{"policies": 1e400}'),
    ("PUT", "workflow/policy", '{"policies": NaN}'),
    ("PUT", "workflow/policy", '{"policies": "\\ud800"}'),
    ("PUT", "workflow/policy", '{"\\ud800": 1, "policies": [1e400]}'),
    ("POST", "autonomy",
     '{"checkpoint": "plan", "change_class": "tag:\\ud800", "action": "add"}'),
    ("POST", "autonomy", '{"checkpoint": NaN, "change_class": "tag:docs", "action": "add"}'),
])
async def test_a_body_that_cannot_be_echoed_is_a_422(
    client: Any, db_session: Any, method: str, route: str, content: str
) -> None:
    headers, _, url = await _architect(client, db_session)
    base = url.removesuffix("workflow/policy")
    resp = await client.request(method, base + route, content=content,
                                headers={**headers, "Content-Type": "application/json"})
    assert resp.status_code == 422, resp.text
    errors = resp.json()["detail"]
    assert errors and all(e["msg"] and e["loc"][0] == "body" for e in errors), errors


_DEEP = "[" * 1500 + "]" * 1500


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [
    '{"policies": ' + _DEEP + "}",  # refused by the request's own validation
    '{"policies": {"In Progress": {"worked_by": "implementer",'  # and by canopy's
    ' "checkpoints": {"plan": {"approval_when": ' + _DEEP + "}}}}}",
])
async def test_a_body_nested_too_deep_is_a_422(
    client: Any, db_session: Any, content: str
) -> None:
    headers, _, url = await _architect(client, db_session)
    resp = await client.put(url, content=content,
                            headers={**headers, "Content-Type": "application/json"})
    # Python 3.11 can't parse this deep, so FastAPI answers 400 before anything reads it.
    assert resp.status_code in (400, 422), resp.text[:300]


@pytest.mark.asyncio
async def test_an_ordinary_validation_error_still_echoes_the_input(
    client: Any, db_session: Any
) -> None:
    headers, _, url = await _architect(client, db_session)
    resp = await _put(client, url, headers, {"policies": "x"})
    assert resp.status_code == 422, resp.text
    [error] = resp.json()["detail"]
    assert (error["type"], error["input"]) == ("dict_type", "x")


@pytest.mark.asyncio
async def test_a_misspelt_key_of_a_column_is_refused_not_dropped(
    client: Any, db_session: Any
) -> None:
    headers, _, url = await _architect(client, db_session)
    entry = {"checks": [{"check": "artifact", "params": {"kind": "handoff"}}]}
    good = await _put(client, url, headers, {"policies": {"In Review": {"enter": entry}}})
    assert good.status_code == 200, good.text
    for key in ("entry", "worked_By", "claimant", "\ud800"):
        resp = await _put(client, url, headers,
                          {"policies": {"In Review": {"worked_by": "reviewer", key: entry}}})
        assert resp.status_code == 422, (key, resp.text)
        detail = resp.json()["detail"]
        assert (detail["code"], detail["column"]) == ("policy_invalid", "In Review"), key
    message = (await _put(client, url, headers,
                          {"policies": {"In Review": {"entry": entry}}})).json()
    assert message["detail"]["message"].startswith("Unknown key 'entry': a column's policy takes ")
    # Refused means nothing changed.
    columns = (await client.get(url, headers=headers)).json()["columns"]
    review = next(c for c in columns if c["status"] == "In Review")
    assert review["policy"]["enter"]["checks"][0]["check"] == "artifact"


@pytest.mark.asyncio
async def test_a_stored_id_no_column_holds_can_be_asked_to_decide(
    client: Any, db_session: Any
) -> None:
    """An id an older canopy stored unchecked names nobody: the viewer lookup skips it."""
    headers, _, url = await _architect(client, db_session)
    made = await _put(client, url, headers, {"policies": {
        "In Review": {"worked_by": "human", "decision": {"approvers": "project_planners"}}}})
    assert made.status_code == 200, made.text
    decision = made.json()["columns"][2]["policy"]["decision"]
    await _rewrite_row(db_session, "In Review",
                       decision={**decision, "approver_engineer_ids": [2**70]})
    sent = _sent_back((await client.get(url, headers=headers)).json())
    sent["In Review"]["decision"]["approvers"] = "engineers"
    resp = await _put(client, url, headers, {"policies": sent})
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_a_misspelt_key_inside_a_column_is_refused_too(
    client: Any, db_session: Any
) -> None:
    headers, engineer, url = await _architect(client, db_session)
    decision = {"worked_by": "human", "decision": {"kind": "signoff"}}
    documents = {"In Progress": _implementer(engineer), "In Review": _reviewer(engineer)}
    assert (await _put(client, url, headers, {"policies": documents})).status_code == 200
    before = (await client.get(url, headers=headers)).json()["columns"]
    for column, document, path, key in (
        ("In Progress", documents["In Progress"], ("enter",), "chekcs"),
        ("In Progress", documents["In Progress"], ("enter", "checks", 0), "enforce"),
        ("In Progress", documents["In Progress"], _PLAN, "approval_whne"),
        ("In Progress", documents["In Progress"], _DECISION, "exclude_requestor"),
        ("In Review", documents["In Review"], ("claimants",), "alsoo"),
        ("In Review", decision, ("decision",), "exclude_requestor"),
    ):
        wrong = copy.deepcopy(document)
        node: Any = wrong
        for step in path:
            node = node[step]
        node[key] = False
        resp = await _put(client, url, headers, {"policies": {**documents, column: wrong}})
        assert resp.status_code == 422, (path, key, resp.text)
        detail = resp.json()["detail"]
        assert (detail["code"], detail["column"]) == ("policy_invalid", column), (path, key)
        assert detail["message"].startswith(f"Unknown key '{key}' in "), detail["message"]
    assert (await client.get(url, headers=headers)).json()["columns"] == before


def test_what_canopy_writes_itself_is_known() -> None:
    """Every field the parsed forms serialise is one a write takes."""
    decision = stage_policy.DecisionSpec(approvers="engineers", approver_engineer_ids=[1])
    stages = (
        stage_policy.StageDef(status_name="X", category="in_progress", position=1,
                              worked_by="human", decision=decision),
        stage_policy.StageDef(
            status_name="Y", category="in_progress", position=2, worked_by="reviewer",
            enter_checks=[stage_policy.CheckSpec("artifact", {"kind": "plan"}, "warn",
                                                 "everyone")],
            checkpoints={"plan": stage_policy.CheckpointSpec(decision=decision,
                                                             pre_approved=["tag:docs"])},
            claimants=stage_policy.Claimants("engineers", (1,))),
    )
    for stage in stages:
        stage_policy.check_shape(stage.policy_doc(), stage.status_name)


@pytest.mark.asyncio
async def test_no_value_keeps_the_separation_and_the_plan_on(
    client: Any, db_session: Any
) -> None:
    headers, engineer, url = await _architect(client, db_session)
    doc = _set(_implementer(engineer), (*_DECISION, "exclude_requester"), None)
    doc = _set(doc, (*_PLAN, "required"), None)
    saved = await _put(client, url, headers, {"policies": {"In Progress": doc}})
    assert saved.status_code == 200, saved.text
    column = next(c for c in saved.json()["columns"] if c["status"] == "In Progress")
    plan = column["policy"]["checkpoints"]["plan"]
    assert (plan["required"], plan["decision"]["exclude_requester"]) == (True, True)


def _plan_when(condition: str) -> dict[str, Any]:
    return {"worked_by": "implementer",
            "checkpoints": {"plan": {"approval_when": [condition]}}}


def test_a_probation_condition_is_written_in_ascii_digits() -> None:
    stage_policy.check_shape(_plan_when("probation:5"), "c")
    for bad in ("probation:²", "probation:\u0661", "probation:" + "9" * 10):
        with pytest.raises(stage_policy.PolicyError):
            stage_policy.check_shape(_plan_when(bad), "c")
        # What a canopy without the bound stored still loads.
        assert stage_policy.validate_conditions([bad], "c") == [bad]
    with pytest.raises(stage_policy.PolicyError):
        stage_policy.validate_conditions(["probation:"], "c")


async def _rewrite_row(db: Any, column: str, **values: Any) -> None:
    """A stored column as a canopy without today's limits left it (new objects: JSON is not
    tracked in place)."""
    row = (await db.execute(
        select(StagePolicy).where(StagePolicy.status_name == column))).scalar_one()
    for name, value in values.items():
        setattr(row, name, value)
    await db.commit()


_LONG_KIND = "k" * 65
_OLD_PLAN_WHEN = ["probation:1000000000", "probation:²"]
_OLD_DECISION_WHEN = ["tag:a\x00b", "probation:" + "9" * 12]


async def _stored_over_the_limits(client: Any, db: Any) -> tuple[dict[str, str], str]:
    headers, _, url = await _architect(client, db)
    made = await client.put(url, headers=headers, json={"policies": {
        "In Progress": {
            "worked_by": "implementer",
            "enter": {"checks": [{"check": "artifact", "enforcement": "warn",
                                  "params": {"kind": "plan"}}]},
            "checkpoints": {"plan": {"approval_when": ["one_way_door"],
                                     "decision": {"approvers": "project_planners"}}},
        },
        "In Review": {"worked_by": "human", "decision": {"approvers": "project_planners"}},
    }})
    assert made.status_code == 200, made.text
    columns = {c["status"]: c["policy"] for c in made.json()["columns"] if c["policy"]}
    plan = columns["In Progress"]["checkpoints"]["plan"]
    await _rewrite_row(db, "In Progress", enter={"checks": [
        {"check": "artifact", "enforcement": "warn", "params": {"kind": 7}}]}, checkpoints={
        "plan": {**plan, "approval_when": _OLD_PLAN_WHEN,
                 "decision": {**plan["decision"], "when": _OLD_DECISION_WHEN}}})
    await _rewrite_row(db, "In Review", decision={
        **columns["In Review"]["decision"], "kind": _LONG_KIND,
        "approver_engineer_ids": list(range(1, 52))})
    return headers, url


@pytest.mark.asyncio
async def test_what_was_stored_before_a_limit_is_still_loaded_and_taken_back(
    client: Any, db_session: Any
) -> None:
    headers, url = await _stored_over_the_limits(client, db_session)

    async def read() -> dict[str, Any]:
        resp = await client.get(url, headers=headers)
        assert resp.status_code == 200, resp.text
        return _sent_back(resp.json())

    async def save(policies: dict[str, Any], what: str) -> None:
        resp = await _put(client, url, headers, {"policies": policies})
        assert resp.status_code == 200, (what, resp.text)

    sent = await read()
    # A count too long to write no longer drops the column's policy when it is read.
    assert set(sent) == {"In Progress", "In Review"}
    plan = sent["In Progress"]["checkpoints"]["plan"]
    assert (plan["approval_when"], plan["decision"]["when"]) == (
        _OLD_PLAN_WHEN, _OLD_DECISION_WHEN)
    await save(sent, "as read")
    # The drawer sends every column back: editing one must not trip over another, nor over
    # what stands elsewhere in the same column.
    sent["In Progress"]["lease_minutes"] = 45
    await save(sent, "another column edited")
    sent["In Review"]["decision"]["exclude_requester"] = False
    await save(sent, "another field of the same column edited")
    relaxed = await client.post(
        url.removesuffix("/workflow/policy") + "/autonomy", headers=headers,
        json={"checkpoint": "plan", "change_class": "tag:docs", "action": "add"})
    assert relaxed.status_code == 200, relaxed.text
    after = await read()
    assert after["In Review"]["decision"]["kind"] == _LONG_KIND
    assert after["In Review"]["decision"]["approver_engineer_ids"] == list(range(1, 52))
    assert after["In Progress"]["checkpoints"]["plan"]["approval_when"] == _OLD_PLAN_WHEN
    assert after["In Progress"]["enter"]["checks"][0]["params"] == {"kind": 7}


@pytest.mark.asyncio
@pytest.mark.parametrize(("column", "path", "value"), [
    # The same limits for anything a write adds or changes.
    ("In Review", ("decision", "kind"), "k" * 66),
    ("In Review", ("decision", "approver_engineer_ids"), list(range(1, 53))),
    ("In Review", ("decision", "approver_engineer_ids"), list(range(2, 53))),
    ("In Progress", ("checkpoints", "plan", "approval_when"),
     [*_OLD_PLAN_WHEN, "probation:1000000001"]),
    ("In Progress", ("checkpoints", "plan", "decision", "when"), ["probation:9999999999"]),
    ("In Progress", ("enter", "checks", 0, "params", "kind"), 8),
    ("In Progress", ("instructions",), "a\x00b"),
    ("In Progress", ("instructions",), _OLD_DECISION_WHEN[0]),
    # A stored value is excused where it stands, not wherever it is copied.
    ("In Progress", ("checkpoints", "plan", "decision", "kind"), _LONG_KIND),
    ("In Progress", ("checkpoints", "plan", "decision", "approver_engineer_ids"),
     list(range(1, 52))),
    ("In Progress", ("checkpoints", "plan", "decision", "when"), ["probation:1000000000"]),
])
async def test_a_write_may_not_add_what_a_stored_policy_was_excused(
    client: Any, db_session: Any, column: str, path: tuple[str | int, ...], value: Any
) -> None:
    headers, url = await _stored_over_the_limits(client, db_session)
    before = (await client.get(url, headers=headers)).json()["columns"]
    sent = _sent_back({"columns": before})
    refused = await _put(client, url, headers,
                         {"policies": {**sent, column: _set(sent[column], path, value)}})
    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    assert (detail["code"], detail["column"]) == ("policy_invalid", column)
    assert (await client.get(url, headers=headers)).json()["columns"] == before


def _sent_back(pipeline: dict[str, Any]) -> dict[str, Any]:
    """What the drawer sends: every column's document, as it was read (a template's preview
    calls the column `name`)."""
    return {c.get("status") or c["name"]: c["policy"] for c in pipeline["columns"]
            if c["policy"]}


@pytest.mark.asyncio
async def test_what_the_templates_give_is_accepted_when_sent_back(
    client: Any, db_session: Any
) -> None:
    headers, _, url = await _architect(client, db_session)
    base = url.removesuffix("/policy")
    for template in stage_policy.TEMPLATES:
        preview = await client.post(f"{base}/apply-template", headers=headers,
                                    json={"template": template, "dry_run": True})
        assert preview.status_code == 200, preview.text
        applied = await client.post(f"{base}/apply-template", headers=headers,
                                    json={"template": template, "dry_run": False})
        assert applied.status_code == 200, applied.text
        for read in (_sent_back(preview.json()), _sent_back(applied.json()["pipeline"]),
                     _sent_back((await client.get(url, headers=headers)).json())):
            assert read
            again = await client.put(url, headers=headers, json={"policies": read})
            assert again.status_code == 200, (template, again.text)


@pytest.mark.asyncio
async def test_what_the_demo_seeds_is_accepted_when_sent_back(
    client: Any, db_session: Any
) -> None:
    root = User(email="admin@example.com", full_name="Op Admin", role=UserRole.admin,
                hashed_password=hash_password("secret123"))
    db_session.add(root)
    await db_session.commit()
    await seed.load_seed_data(db_session, {root.id})
    admin = await _login(client, "admin@example.com")
    urls = [f"{API}/workflows/template/policy"]
    urls += [f"{API}/projects/{p.id}/workflow/policy"
             for p in (await db_session.execute(select(Project))).scalars().all()]
    urls += [f"{API}/teams/{t.id}/workflow/policy"
             for t in (await db_session.execute(select(Team))).scalars().all()]
    stored = 0
    for url in urls:
        read = (await client.get(url, headers=admin)).json()
        if not read["configured"] or read["inherited"]:
            continue
        stored += 1
        again = await client.put(url, headers=admin, json={"policies": _sent_back(read)})
        assert again.status_code == 200, (url, again.text)
    assert stored > 0
