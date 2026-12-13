"""The review of C5 (docs/LEARNING_SUITE.md §16.12), the plugin's side: review B's repros for
the knowledge tools and the code_binding path (B7 to B9), with a fake canopy and no network."""

from __future__ import annotations

from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.learning_suite as learning_suite
import tools.proposals as proposals


def test_list_knowledge_for_a_component_keeps_include_retired() -> None:
    """B7: `list_knowledge`'s docstring says "Retired entries only with include_retired". With
    a component alone and the flag, the tool reads the index's own route, which shows retired
    entries, instead of the component's route, which never does."""
    client = FakeClient()
    run(_tools(client, learning_suite)["list_knowledge"](component_id=4, include_retired=True))
    method, path, params = client.calls[0]
    assert (method, path) == ("GET", "/knowledge"), client.calls
    assert params == {"include_retired": True, "component_id": 4}


def test_a_knowledge_push_refused_because_the_link_is_off_speaks_of_the_index() -> None:
    """B8: a refused knowledge push or read while the link is off is not about development
    profiles, so its hint never speaks of them."""
    client = FakeClient({("POST", "/knowledge/push"): _status(
        409, {"code": "learning_suite_off", "message": "standalone"})})
    out = run(_tools(client, learning_suite)["push_knowledge_index"](project_id=7, entries=[]))
    assert out["ok"] is False
    assert "profile" not in out["what_to_do"], out["what_to_do"]


def test_a_refused_code_binding_item_reaches_the_session_with_its_reason() -> None:
    """B9: the skill sends a session to stage `code_binding` items; canopy refuses one already
    bound with the reason, which `propose_changes` hands back instead of raising."""
    detail = {"code": "invalid_items", "message": "refunds-service is already bound to "
              "services/refunds/**"}
    client = FakeClient({("POST", "/proposals"): _status(400, detail)})
    item = {"entity_type": "code_binding", "action": "create",
            "payload": {"component_id": 4, "repo": "acme/pay",
                        "path_glob": "services/refunds/**"}}
    out = run(_tools(client, proposals)["propose_changes"](
        scope_level="project", scope_id=7, title="Where refunds live", items=[item]))
    assert out["ok"] is False and "already bound" in str(out)
