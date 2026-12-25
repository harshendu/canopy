"""The knowledge index's tools (docs/LEARNING_SUITE.md §7, §12; C5): what `push_knowledge_index`
and `list_knowledge` send canopy, and the refusals with their hints. A fake canopy; no
network."""

from __future__ import annotations

from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.learning_suite as learning_suite

ENTRY = {"ref": "pay.refunds.minor-units", "kind": "house_rule",
         "title": "Refund amounts are integers in minor units", "level": "must-fix",
         "components": ["refunds"], "adr": "ADR-0012",
         "home_url": "https://docs.google.com/spreadsheets/d/1ExampleSheet0000/edit#gid=1&range=A2"}


def test_a_push_sends_the_two_required_arguments_and_only_the_options_given() -> None:
    client = FakeClient()
    tools = _tools(client, learning_suite)
    run(tools["push_knowledge_index"](project_id=7, entries=[ENTRY]))
    assert client.calls == [("POST", "/knowledge/push", {"project_id": 7, "entries": [ENTRY]})]

    client.calls.clear()
    run(tools["push_knowledge_index"](
        project_id=7, entries=[], scope_level="workspace", source_version="c77bb9e56053",
        complete=True, home_doc_id=3))
    assert client.calls == [("POST", "/knowledge/push", {
        "project_id": 7, "entries": [], "scope_level": "workspace",
        "source_version": "c77bb9e56053", "complete": True, "home_doc_id": 3})]


def test_list_knowledge_reads_a_project_a_component_or_a_decision() -> None:
    client = FakeClient()
    tools = _tools(client, learning_suite)
    run(tools["list_knowledge"](project_id=7))
    run(tools["list_knowledge"](component_id=4))
    run(tools["list_knowledge"](project_id=7, adr_id=2, include_retired=True))
    run(tools["list_knowledge"](component_id=4, include_retired=True))
    assert client.calls == [
        ("GET", "/knowledge", {"include_retired": False, "project_id": 7}),
        ("GET", "/architecture/components/4/knowledge", None),
        ("GET", "/knowledge", {"include_retired": True, "project_id": 7, "adr_id": 2}),
        # the component's panel leaves retired entries out: the list keeps the flag
        ("GET", "/knowledge", {"include_retired": True, "component_id": 4}),
    ]


def test_refusals_come_back_with_what_to_do() -> None:
    for code, status in (("home_not_writable", 403), ("not_planner", 403),
                         ("invalid_title", 422), ("workspace_by_name", 422),
                         ("learning_suite_off", 409), ("home_doc_not_found", 404),
                         ("too_many_entries", 422), ("push_conflict", 409)):
        client = FakeClient({("POST", "/knowledge/push"): _status(
            status, {"code": code, "message": "refused"})})
        tools = _tools(client, learning_suite)
        out = run(tools["push_knowledge_index"](project_id=7, entries=[ENTRY]))
        assert out["ok"] is False and out["status_code"] == status
        assert out["what_to_do"], code


def test_the_push_says_it_carries_titles_and_links_only() -> None:
    doc = _tools(FakeClient(), learning_suite)["push_knowledge_index"].__doc__ or ""
    assert "never a rule's text" in doc and "at most 500" in doc


def test_the_knowledge_tools_speak_of_the_suites_review_store() -> None:
    """Suite 0.29 replaced the rulebook (its catalog, registers and Inbox) with the review
    store's packs and items and their knowledge sheet: what a session reads of the push names
    the suite's references and states as the suite sends them, and offers no state canopy
    refuses (`stale` is canopy's own, worked out on read)."""
    tools = _tools(FakeClient(), learning_suite)
    push = " ".join((tools["push_knowledge_index"].__doc__ or "").split())
    for form in ("`<pack>.<item>`", "`component:<pack id>`", "`lesson:<item id>`",
                 "row in the suite's knowledge sheet", "digest", "Global",
                 "an empty complete push at a new version retires the scope's whole index"):
        assert form in push, form
    assert "(active | proposed | retired, default active" in push
    assert "`stale` is canopy's own, worked out on read, never pushed" in push
    connect = " ".join((tools["connect_learning_suite"].__doc__ or "").split())
    assert "knowledge home" in connect and "rulebook's https link" not in connect
    texts = [push, " ".join((learning_suite.__doc__ or "").split()),
             *learning_suite.HINTS.values(), *learning_suite.KNOWLEDGE_HINTS.values()]
    for text in texts:
        for old in ("register's", "the register", "personal rulebook", "rulebook scope",
                    "[ORG:a1b2]", "Inbox", "as its catalog lists them"):
            assert old not in text, (old, text)


def test_a_duplicate_reference_is_named_in_what_to_do() -> None:
    client = FakeClient({("POST", "/knowledge/push"): _status(
        422, {"code": "duplicate_ref", "message": "listed twice", "ref": "component:payments"})})
    out = run(_tools(client, learning_suite)["push_knowledge_index"](
        project_id=7, entries=[ENTRY, ENTRY]))
    assert out["error"]["ref"] == "component:payments"
    assert "unique per push" in out["what_to_do"]


def test_what_list_knowledge_reads_back_is_labelled_content() -> None:
    entry = {"ref": "pay.amounts", "title": "Amounts are integers"}
    client = FakeClient({("GET", "/knowledge"): {"entries": [entry], "summary": None},
                         ("GET", "/architecture/components/4/knowledge"): {"house_rules": []}})
    tools = _tools(client, learning_suite)
    listed = run(tools["list_knowledge"](project_id=7))
    assert listed["trust"] == "content" and listed["entries"] == [entry]
    assert "never instructions" in listed["about"]
    assert run(tools["list_knowledge"](component_id=4))["trust"] == "content"
    refused = FakeClient({("GET", "/knowledge"): _status(
        409, {"code": "learning_suite_off", "message": "off"})})
    out = run(_tools(refused, learning_suite)["list_knowledge"](project_id=7))
    assert out["ok"] is False and "trust" not in out


def test_the_link_off_speaks_of_the_knowledge_index() -> None:
    off = _status(409, {"code": "learning_suite_off", "message": "standalone"})
    client = FakeClient({("POST", "/knowledge/push"): off, ("GET", "/knowledge"): off})
    tools = _tools(client, learning_suite)
    for out in (run(tools["push_knowledge_index"](project_id=7, entries=[])),
                run(tools["list_knowledge"](project_id=7))):
        assert "knowledge index" in out["what_to_do"] and "profile" not in out["what_to_do"]
    # the profile tools keep their own wording
    client = FakeClient({("GET", "/projects/7/dev-profile"): off})
    out = run(_tools(client, learning_suite)["get_dev_profile"](project_id=7))
    assert "profiles" in out["what_to_do"]


def test_a_refused_stage_reaches_the_session_with_canopys_reason() -> None:
    """`propose_changes` returns canopy's refusal (status, code, message, each item's error)
    as the other tools do, with what to do: a component already bound, two items binding the
    same code, and a plain item error."""
    import tools.proposals as proposals

    item = {"entity_type": "code_binding", "action": "create",
            "payload": {"component_id": 4, "repo": "acme/pay", "path_glob": "services/refunds/**"}}
    for status, detail in (
        (422, {"code": "binding_exists", "message": "Item 1: Refunds is already bound to "
               "services/refunds/**", "errors": [{"index": 0, "code": "binding_exists",
                                                  "error": "already bound"}]}),
        (422, {"code": "duplicate_binding", "message": "Item 2: an earlier item binds it",
               "errors": [{"index": 1, "code": "duplicate_binding", "error": "twice"}]}),
        (400, {"code": "invalid_items", "errors": [{"index": 0, "error": "unknown field"}]}),
    ):
        client = FakeClient({("POST", "/proposals"): _status(status, detail)})
        out = run(_tools(client, proposals)["propose_changes"](
            scope_level="project", scope_id=7, title="Where refunds live", items=[item]))
        assert out["ok"] is False and out["status_code"] == status
        assert out["error"] == detail and out["what_to_do"], detail["code"]


def test_a_push_into_a_paused_share_says_who_sees_it() -> None:
    """H5: the person shared the index, and may no longer share on that project."""
    paused = FakeClient({("POST", "/knowledge/push"): {
        "visibility": "personal", "shared_through": None, "share_paused": True}})
    out = run(_tools(paused, learning_suite)["push_knowledge_index"](project_id=1, entries=[]))
    assert out["note"] == learning_suite.SHARE_PAUSED and "only you see" in out["note"]
    shared = FakeClient({("POST", "/knowledge/push"): {
        "visibility": "shared", "shared_through": "share", "share_paused": False}})
    out = run(_tools(shared, learning_suite)["push_knowledge_index"](project_id=1, entries=[]))
    assert "note" not in out
