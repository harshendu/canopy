"""The knowledge index (docs/LEARNING_SUITE.md §7, C5): pushing by reference, a complete push
retiring what it does not list, stale entries, visibility that follows the home document (a
personal rulebook's entries are its pusher's alone: not an admin's, not under impersonation),
who may push what (§15), the reads (a project's Knowledge tab, a component, a decision), and
`knowledge_index.apply_push` as the only writer of the index (§10.2)."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.architecture import ArchitectureComponent, ArchitectureDecision
from app.models.base import DocProvider, UserRole
from app.models.doc import DocReference
from app.models.learning import KnowledgeComponentLink, KnowledgeEntry, ProjectRepository
from app.models.project import Project
from app.models.team import Engineer
from app.models.user import User

API = "/api/v1"
APP = Path(__file__).resolve().parent.parent / "app"


async def _world(client, session) -> dict[str, Any]:
    users = {
        name: User(email=f"{name}@e.com", hashed_password=hash_password("secret123"), role=role)
        for name, role in {"admin": UserRole.admin, "arch": UserRole.architect,
                           "other": UserRole.architect, "eng": UserRole.engineer}.items()
    }
    session.add_all(users.values())
    await session.flush()
    owner = Engineer(name="Arch", user_id=users["arch"].id)
    session.add(owner)
    await session.flush()
    pay = Project(key="PAY", name="Payments", owner_engineer_id=owner.id)
    ops = Project(key="OPS", name="Operations", owner_engineer_id=owner.id)
    session.add_all([pay, ops])
    await session.flush()
    refunds = ArchitectureComponent(project_id=pay.id, name="Refunds")
    ledger = ArchitectureComponent(project_id=pay.id, name="Ledger")
    elsewhere = ArchitectureComponent(project_id=ops.id, name="Pager")
    adr = ArchitectureDecision(project_id=pay.id, number=12, title="Integer minor units")
    other_adr = ArchitectureDecision(project_id=ops.id, number=1, title="On-call")
    shared = DocReference(url="https://docs.example.com/rulebook/register", kind="other",
                          title="Rulebook register")
    personal = DocReference(url="https://docs.example.com/my/register", kind="other",
                            title="My register", private_to_user_id=users["eng"].id)
    private_in_claude = DocReference(url="https://claude.ai/artifact/Kn0PrivateRegister01",
                                     kind="other", title="Unshared register",
                                     provider=DocProvider.claude.value, visibility="owner")
    session.add_all([refunds, ledger, elsewhere, adr, other_adr, shared, personal,
                     private_in_claude,
                     ProjectRepository(project_id=pay.id or 0, repo="acme/pay")])
    await session.commit()
    headers: dict[str, dict[str, str]] = {}
    for name in users:
        resp = await client.post(f"{API}/auth/login",
                                 data={"username": f"{name}@e.com", "password": "secret123"})
        headers[name] = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    linked = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                              headers=headers["admin"])
    assert linked.status_code == 200, linked.text
    return {
        "h": headers, "users": {k: v.id for k, v in users.items()}, "pay": pay.id,
        "ops": ops.id, "refunds": refunds.id, "ledger": ledger.id, "pager": elsewhere.id,
        "adr": adr.id, "other_adr": other_adr.id, "shared": shared.id, "personal": personal.id,
        "unshared": private_in_claude.id,
    }


def _rule(ref: str, title: str = "Refund amounts are integers in minor units",
          **over: Any) -> dict[str, Any]:
    return {"ref": ref, "kind": "house_rule", "title": title, "level": "must-fix", **over}


async def _push(client, w: dict[str, Any], who: str, entries: list[dict[str, Any]],
                **over: Any) -> Any:
    body = {"project_id": w["pay"], "entries": entries, "scope_label": "acme/pay", **over}
    return await client.post(f"{API}/knowledge/push", json=body, headers=w["h"][who])


async def _list(client, w: dict[str, Any], who: str, **params: Any) -> dict[str, Any]:
    resp = await client.get(f"{API}/knowledge", params={"project_id": w["pay"], **params},
                            headers=w["h"][who])
    assert resp.status_code == 200, resp.text
    return resp.json()


def _refs(listing: dict[str, Any]) -> list[str]:
    return sorted(e["ref"] for e in listing["entries"])


@pytest.mark.asyncio
async def test_a_shared_push_upserts_by_reference_and_a_resend_changes_nothing(
    client, db_session
) -> None:
    w = await _world(client, db_session)
    entries = [
        _rule("[ORG:a1b2]", components=["refunds"], adr="ADR-0012", counts={"citations": 4},
              home_url="https://docs.example.com/rulebook/register#a1b2"),
        {"ref": "DC:ADR-0012", "kind": "decision_check", "title": "ADR-0012: amounts as integers",
         "adr_id": w["adr"], "component_ids": [w["refunds"], w["ledger"]]},
        {"ref": "CP:refunds", "kind": "component_profile", "title": "Refunds",
         "components": ["Refunds", "Notifications"], "counts": {"facts": 14}},
    ]
    first = await _push(client, w, "arch", entries, home_doc_id=w["shared"],
                        source_version="r7")
    assert first.status_code == 200, first.text
    result = first.json()
    assert (result["added"], result["updated"], result["unchanged"]) == (3, 0, 0)
    assert result["visibility"] == "shared"
    assert result["unmatched"] == {"components": ["Notifications"], "adrs": []}
    assert result["scope"] == {"level": "project", "id": w["pay"], "label": "acme/pay",
                               "version": "r7", "complete": False}

    again = await _push(client, w, "arch", entries, home_doc_id=w["shared"],
                        source_version="r7")
    assert (again.json()["added"], again.json()["updated"], again.json()["unchanged"]) == (
        0, 0, 3)

    listing = await _list(client, w, "eng")  # shared: anyone who may see the register
    by_ref = {e["ref"]: e for e in listing["entries"]}
    rule = by_ref["[ORG:a1b2]"]
    assert rule["adr_id"] == w["adr"] and rule["component_ids"] == [w["refunds"]]
    assert rule["personal"] is False and rule["shown_state"] == "active"
    assert rule["home_provider"] == "web" and rule["counts"] == {"citations": 4}
    assert by_ref["DC:ADR-0012"]["component_ids"] == sorted([w["refunds"], w["ledger"]])

    # A changed title updates the one row; its components follow the push.
    changed = await _push(client, w, "arch", [_rule("[ORG:a1b2]", "Amounts are integers")],
                          home_doc_id=w["shared"], source_version="r7")
    assert changed.json()["updated"] == 1
    rows = (await db_session.execute(select(KnowledgeEntry).where(
        KnowledgeEntry.ref == "[ORG:a1b2]"))).scalars().all()
    assert [r.title for r in rows] == ["Amounts are integers"]
    links = (await db_session.execute(select(KnowledgeComponentLink).where(
        KnowledgeComponentLink.entry_id == rows[0].id))).scalars().all()
    assert links == []


@pytest.mark.asyncio
async def test_a_complete_push_retires_what_it_does_not_list(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]"), _rule("[ORG:a2]"), _rule("[ORG:a3]")],
                home_doc_id=w["shared"], source_version="r1")
    # Another scope's entries are not this push's to retire.
    await _push(client, w, "arch", [_rule("[ORG:g1]")], home_doc_id=w["shared"],
                scope_level="workspace", scope_label=None, source_version="g1")
    done = await _push(client, w, "arch", [_rule("[ORG:a1]")], home_doc_id=w["shared"],
                       source_version="r2", complete=True)
    assert done.status_code == 200, done.text
    assert done.json()["retired"] == 2
    assert _refs(await _list(client, w, "arch")) == ["[ORG:a1]", "[ORG:g1]"]
    every = await _list(client, w, "arch", include_retired=True)
    states = {e["ref"]: e["state"] for e in every["entries"]}
    assert states == {"[ORG:a1]": "active", "[ORG:a2]": "retired", "[ORG:a3]": "retired",
                      "[ORG:g1]": "active"}
    # The summary reads the live set even when the list shows the retired too.
    assert every["summary"]["by_kind"]["house_rule"] == 2

    # `retired` retires by reference; one the index lacks is reported.
    named = await _push(client, w, "arch", [], home_doc_id=w["shared"], source_version="r3",
                        retired=["[ORG:a1]", "[ORG:zz]"])
    assert named.json()["retired"] == 1 and named.json()["not_found"] == ["[ORG:zz]"]
    both = await _push(client, w, "arch", [], home_doc_id=w["shared"], complete=True,
                       retired=["[ORG:a1]"])
    assert both.status_code == 422


@pytest.mark.asyncio
async def test_an_entry_is_stale_while_its_scope_has_a_newer_version(
    client, db_session
) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:a1]"), _rule("[ORG:a2]")],
                home_doc_id=w["shared"], source_version="r1")
    await _push(client, w, "arch", [_rule("[ORG:a1]")], home_doc_id=w["shared"],
                source_version="r2")
    listing = await _list(client, w, "arch")
    shown = {e["ref"]: (e["state"], e["shown_state"]) for e in listing["entries"]}
    assert shown == {"[ORG:a1]": ("active", "active"), "[ORG:a2]": ("active", "stale")}
    assert listing["summary"]["stale"] == 1
    # Pushed again at the scope's version, it is current again.
    await _push(client, w, "arch", [_rule("[ORG:a2]")], home_doc_id=w["shared"],
                source_version="r2")
    listing = await _list(client, w, "arch")
    assert {e["shown_state"] for e in listing["entries"]} == {"active"}


@pytest.mark.asyncio
async def test_a_personal_rulebook_is_its_pusher_alone(client, db_session) -> None:
    w = await _world(client, db_session)
    # No home document, a personal one, or a Claude one not shared in Claude: all personal.
    for home in (None, w["personal"], w["unshared"]):
        over = {} if home is None else {"home_doc_id": home}
        resp = await _push(client, w, "eng", [_rule(f"[ORG:p{home}]")], **over)
        assert resp.status_code == 200, resp.text
        assert resp.json()["visibility"] == "personal"
    mine = _refs(await _list(client, w, "eng"))
    assert len(mine) == 3
    for who in ("arch", "admin"):
        assert _refs(await _list(client, w, who)) == []
    # Not under impersonation either: neither read nor written.
    imp = await client.post(f"{API}/auth/impersonate/{w['users']['eng']}",
                            headers=w["h"]["admin"])
    as_eng = {"Authorization": f"Bearer {imp.json()['access_token']}"}
    seen = await client.get(f"{API}/knowledge", params={"project_id": w["pay"]},
                            headers=as_eng)
    assert seen.json()["entries"] == []
    pushed = await client.post(f"{API}/knowledge/push", headers=as_eng, json={
        "project_id": w["pay"], "entries": [_rule("[ORG:imp]")]})
    assert pushed.status_code == 403 and pushed.json()["detail"]["code"] == "impersonating"
    # Someone else's personal document is no home: 404, as it does not exist for them.
    theirs = await _push(client, w, "arch", [_rule("[ORG:x]")], home_doc_id=w["personal"])
    assert theirs.status_code == 404
    assert theirs.json()["detail"]["code"] == "home_doc_not_found"


@pytest.mark.asyncio
async def test_who_may_push_what(client, db_session) -> None:
    w = await _world(client, db_session)
    # A shared project push needs a planner of the project.
    for who, code in (("eng", 403), ("other", 403), ("arch", 200), ("admin", 200)):
        resp = await _push(client, w, who, [_rule(f"[ORG:{who}]")], home_doc_id=w["shared"])
        assert resp.status_code == code, (who, resp.text)
        if code == 403:
            assert resp.json()["detail"]["code"] == "not_planner"
    # The workspace's scope: a planner or an admin.
    for who, code in (("eng", 403), ("other", 200)):
        resp = await _push(client, w, who, [_rule(f"[ORG:g-{who}]")], home_doc_id=w["shared"],
                           scope_level="workspace", scope_label=None)
        assert resp.status_code == code, (who, resp.text)
    listed = await _list(client, w, "eng", kind="house_rule")
    workspace = [e for e in listed["entries"] if e["scope_level"] == "workspace"]
    assert [(e["ref"], e["scope_label"]) for e in workspace] == [("[ORG:g-other]", "Global")]
    # An agent token pushes as its issuer.
    full = w["h"]["arch"]
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=full)).json()
    agent = {"Authorization": f"Bearer {token['access_token']}"}
    by_agent = await client.post(f"{API}/knowledge/push", headers=agent, json={
        "project_id": w["pay"], "entries": [_rule("[ORG:agent]")], "home_doc_id": w["shared"]})
    assert by_agent.status_code == 200, by_agent.text


@pytest.mark.asyncio
async def test_a_reference_held_elsewhere_is_not_taken(client, db_session) -> None:
    w = await _world(client, db_session)
    assert (await _push(client, w, "eng", [_rule("[ORG:mine]")])).status_code == 200
    assert (await _push(client, w, "arch", [_rule("[ORG:ours]")],
                        home_doc_id=w["shared"])).status_code == 200
    # Someone else's personal entry, by a shared push or theirs.
    for who, over in (("arch", {"home_doc_id": w["shared"]}), ("arch", {})):
        resp = await _push(client, w, who, [_rule("[ORG:mine]")], **over)
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"]["code"] == "knowledge_ref_taken"
    # A shared entry is never made personal by a personal push, even its pusher's.
    for who in ("eng", "arch"):
        resp = await _push(client, w, who, [_rule("[ORG:ours]")])
        assert resp.status_code == 409, resp.text
        resp = await _push(client, w, who, [], retired=["[ORG:ours]"])
        assert resp.status_code == 409, resp.text
    # Nothing of a refused push is written.
    mixed = await _push(client, w, "eng", [_rule("[ORG:new]"), _rule("[ORG:ours]")])
    assert mixed.status_code == 409
    rows = (await db_session.execute(select(KnowledgeEntry.ref))).scalars().all()
    assert sorted(rows) == ["[ORG:mine]", "[ORG:ours]"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("entry", "over"), [
    (_rule("[ORG:t]", "x" * 301), {}),
    (_rule("[ORG:t]", home_url="http://docs.example.com/register"), {}),
    (_rule("[ORG:t]", home_url="https://docs.example.com/" + "a" * 2050), {}),
    (_rule("[ORG:t]", body="the rule's text"), {}),  # titles and links, never content
    (_rule("[ORG:t]", level="urgent"), {}),
    (_rule("has space"), {}),
    ({"ref": "[ORG:t]", "kind": "fact", "title": "A fact"}, {}),
    (_rule("[ORG:t]", counts={"citations": -1}), {}),
    (_rule("[ORG:t]", counts={f"k{i}": 1 for i in range(21)}), {}),
    (_rule("[ORG:t]", component_ids=[-1]), {}),
    (_rule("[ORG:t]", adr_id=-1), {}),
    (_rule("[ORG:t]"), {"scope_level": "team"}),
    (_rule("[ORG:t]"), {"extra": True}),
])
async def test_a_push_is_checked_whole(client, db_session, entry: dict[str, Any],
                                       over: dict[str, Any]) -> None:
    w = await _world(client, db_session)
    if entry.get("component_ids") == [-1]:
        entry = {**entry, "component_ids": [w["pager"]]}  # another project's component
    if entry.get("adr_id") == -1:
        entry = {**entry, "adr_id": w["other_adr"]}  # another project's decision
    resp = await _push(client, w, "arch", [_rule("[ORG:ok]"), entry], **over)
    assert resp.status_code == 422, resp.text
    assert (await db_session.execute(select(KnowledgeEntry))).scalars().all() == []


@pytest.mark.asyncio
async def test_a_push_is_at_most_five_hundred_entries_each_listed_once(
    client, db_session
) -> None:
    w = await _world(client, db_session)
    many = [_rule(f"[ORG:{i}]") for i in range(501)]
    assert (await _push(client, w, "arch", many)).status_code == 422
    assert (await _push(client, w, "arch", many[:500])).status_code == 200
    twice = await _push(client, w, "arch", [_rule("[ORG:d]"), _rule("[ORG:d]")])
    assert twice.status_code == 422 and twice.json()["detail"]["code"] == "duplicate_ref"


@pytest.mark.asyncio
async def test_the_knowledge_tab_a_component_and_a_decision(client, db_session) -> None:
    w = await _world(client, db_session)
    entries = [
        _rule("[ORG:cited]", components=["Refunds"], counts={"citations": 3, "waivers": 0}),
        _rule("[ORG:never]", components=["Refunds"], counts={"citations": 0}),
        _rule("[ORG:waived]", counts={"citations": 9, "waivers": 4}),
        {"ref": "DC:12", "kind": "decision_check", "title": "Amounts stay integers",
         "adr": "ADR-12", "components": ["Refunds"]},
        {"ref": "CP:refunds", "kind": "component_profile", "title": "Refunds",
         "components": ["Refunds"], "counts": {"facts": 14}},
        {"ref": "L:1", "kind": "lesson", "title": "Retry refunds idempotently",
         "components": ["Refunds"]},
        {"ref": "RR:acme/pay", "kind": "run_recipe",
         "title": "workstation (compose), or anywhere (processes)"},
    ]
    assert (await _push(client, w, "arch", entries, home_doc_id=w["shared"])).status_code == 200
    tab = await _list(client, w, "eng")
    summary = tab["summary"]
    assert summary["by_kind"] == {"house_rule": 3, "decision_check": 1, "component_profile": 1,
                                  "lesson": 1, "run_recipe": 1}
    assert summary["components_without_profile"] == [{"id": w["ledger"], "name": "Ledger"}]
    assert [r["ref"] for r in summary["rules_never_cited"]] == ["[ORG:never]"]
    assert [r["ref"] for r in summary["rules_often_waived"]] == ["[ORG:waived]"]
    assert [(r["repo"], r["mapped"]) for r in summary["run_recipes"]] == [("acme/pay", True)]

    panel = await client.get(f"{API}/architecture/components/{w['refunds']}/knowledge",
                             headers=w["h"]["eng"])
    assert panel.status_code == 200, panel.text
    body = panel.json()
    # By title, then reference; a rule linked to no component is not the component's.
    assert [e["ref"] for e in body["house_rules"]] == ["[ORG:cited]", "[ORG:never]"]
    assert [e["ref"] for e in body["decision_checks"]] == ["DC:12"]
    assert [e["counts"] for e in body["profiles"]] == [{"facts": 14}]
    assert [e["ref"] for e in body["lessons"]] == ["L:1"]
    empty = await client.get(f"{API}/architecture/components/{w['ledger']}/knowledge",
                             headers=w["h"]["eng"])
    assert empty.json()["house_rules"] == [] and empty.json()["profiles"] == []
    missing = await client.get(f"{API}/architecture/components/999999/knowledge",
                               headers=w["h"]["eng"])
    assert missing.status_code == 404

    checked = await _list(client, w, "eng", adr_id=w["adr"])
    assert _refs(checked) == ["DC:12"]
    assert checked["summary"]["by_kind"]["house_rule"] == 3  # the summary is the project's


@pytest.mark.asyncio
async def test_routes_need_the_gate_and_the_link(client, db_session) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:kept]")], home_doc_id=w["shared"])
    calls = [
        ("post", "/knowledge/push", {"project_id": w["pay"], "entries": []}),
        ("get", f"/knowledge?project_id={w['pay']}", None),
        ("get", f"/architecture/components/{w['refunds']}/knowledge", None),
    ]

    async def answers(code: int, detail: str) -> None:
        for method, path, body in calls:
            kwargs: dict[str, Any] = {"headers": w["h"]["admin"]}
            if body is not None:
                kwargs["json"] = body
            resp = await getattr(client, method)(f"{API}{path}", **kwargs)
            assert resp.status_code == code, (path, resp.text)
            assert resp.json()["detail"]["code"] == detail

    await client.put(f"{API}/admin/learning-suite", json={"mode": "standalone"},
                     headers=w["h"]["admin"])
    await answers(409, "learning_suite_off")
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=w["h"]["admin"])
    await client.patch(f"{API}/admin/features/governance.docs", json={"enabled": False},
                       headers=w["h"]["admin"])
    await answers(403, "feature_disabled")
    await client.patch(f"{API}/admin/features/governance.docs", json={"enabled": True},
                       headers=w["h"]["admin"])
    # Kept, hidden while off, and shown again.
    assert _refs(await _list(client, w, "arch")) == ["[ORG:kept]"]


@pytest.mark.asyncio
async def test_deleting_a_project_takes_its_index_and_frees_its_decisions(
    client, db_session
) -> None:
    w = await _world(client, db_session)
    await _push(client, w, "arch", [_rule("[ORG:p]", components=["Refunds"])],
                home_doc_id=w["shared"])
    await _push(client, w, "arch", [_rule("[ORG:g]", adr="ADR-0012", components=["Ledger"])],
                home_doc_id=w["shared"], scope_level="workspace", scope_label=None)
    resp = await client.delete(f"{API}/projects/{w['pay']}", headers=w["h"]["admin"])
    assert resp.status_code in (200, 204), resp.text
    db_session.expire_all()
    rows = (await db_session.execute(select(KnowledgeEntry))).scalars().all()
    assert [(r.ref, r.adr_id) for r in rows] == [("[ORG:g]", None)]
    assert (await db_session.execute(select(KnowledgeComponentLink))).scalars().all() == []


# --------------------------------------------------------------------------- #
# The only writer (§10.2)
# --------------------------------------------------------------------------- #

_INDEX = {"KnowledgeEntry", "KnowledgeComponentLink"}
_HOME = {APP / "services" / "knowledge_index.py", APP / "models" / "learning.py",
         APP / "models" / "__init__.py"}


def test_only_the_index_service_touches_the_index_tables() -> None:
    """Every write — and every read — of the index goes through `knowledge_index`, so its
    visibility and its one writer hold on every path."""
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno}"
        for path in APP.rglob("*.py") if path not in _HOME
        for node in ast.walk(ast.parse(path.read_text()))
        if (isinstance(node, ast.Name) and node.id in _INDEX)
        or (isinstance(node, ast.alias) and node.name in _INDEX)
        or (isinstance(node, ast.Attribute) and node.attr in _INDEX)
    ]
    assert offenders == [], f"the knowledge index touched outside knowledge_index: {offenders}"


def test_the_index_is_written_only_by_apply_push_and_the_cascade() -> None:
    tree = ast.parse((APP / "services" / "knowledge_index.py").read_text())
    writers: set[str] = set()
    for func in ast.walk(tree):
        if not isinstance(func, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        for node in ast.walk(func):
            builds = isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and (
                node.func.id in _INDEX or node.func.id in {"delete", "update"})
            assigns = isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                and t.value.id == "row" for t in node.targets)
            if builds or assigns:
                writers.add(func.name)
    assert writers == {"apply_push", "_set_links", "drop_for_project"}, writers

