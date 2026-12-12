"""The review of C4 (docs/LEARNING_SUITE.md §16.9), D1: the session reference the plugin sends
is its own environment's — a tool call (the SessionStart hook's `session_context` included,
which the model can call too) never changes it, and every claim-bound call names it. A fake
canopy; no network."""

from __future__ import annotations

import pytest
from test_lifecycle_tools import FakeClient, _tools, run

import tools.work as work


@pytest.fixture(autouse=True)
def the_build_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(work, "_hook_session_id", None)
    monkeypatch.setattr(work, "_hook_session_ids", set())
    for name in ("CANOPY_SESSION_REF", "CANOPY_AGENT_LABEL", "CANOPY_AGENT_RUNNER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-build")


def test_a_tool_call_never_restamps_the_sessions_claims() -> None:
    client = FakeClient()
    tools = _tools(client, work)
    run(tools["claim_work"](role="implementer", task_id=5))
    run(tools["session_context"](session_id="sess-a-fresh-pair-of-eyes"))
    run(tools["claim_work"](role="reviewer", task_id=5))
    refs = [body["agent"]["session_ref"] for method, path, body in client.calls
            if (method, path) == ("POST", "/work/claims")]
    assert refs == ["sess-build", "sess-build"], refs
    # The hook's id still tells this session's own claims apart.
    assert work.own_session_refs(client) == {"sess-build", "sess-a-fresh-pair-of-eyes"}


def test_every_claim_bound_call_names_the_session() -> None:
    client = FakeClient()
    tools = _tools(client, work)
    run(tools["report_progress"](claim_id=3, note="half way"))
    run(tools["submit_plan"](claim_id=3, approach="Do it"))
    run(tools["submit_work"](claim_id=3, summary="Done"))
    run(tools["submit_review"](claim_id=3, verdict="pass"))
    run(tools["ask_human"](claim_id=3, title="Which?", prompt="Which one?"))
    run(tools["release_work"](claim_id=3, reason="out of time"))
    sent = [(path, body.get("session_ref")) for method, path, body in client.calls
            if method == "POST" and path.startswith("/work/claims/3/")]
    assert len(sent) == 6 and {ref for _, ref in sent} == {"sess-build"}, sent
