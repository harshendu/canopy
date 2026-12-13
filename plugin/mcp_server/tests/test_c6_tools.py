"""C6's tools (docs/LEARNING_SUITE.md §8, §12): the lifecycle measures, a feature's
traceability, an outcome's check date, and the refusals the remaining tools answer in the
plugin's form. A fake canopy; no network."""

from __future__ import annotations

from typing import Any

from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.lifecycle as lifecycle


def test_the_measures_name_their_scope() -> None:
    client = FakeClient()
    tools = _tools(client, lifecycle)
    run(tools["get_lifecycle_metrics"](project_id=3))
    run(tools["get_lifecycle_metrics"](initiative_id=4, weeks=26))
    run(tools["get_lifecycle_metrics"](team_id=5, weeks=4))
    assert client.calls == [
        ("GET", "/projects/3/lifecycle/metrics", {"weeks": 12}),
        ("GET", "/initiatives/4/lifecycle/metrics", {"weeks": 26}),
        ("GET", "/teams/5/lifecycle/metrics", {"weeks": 4}),
    ]
    none: Any = run(tools["get_lifecycle_metrics"]())
    assert none["ok"] is False and client.calls[3:] == []
    off = FakeClient({("GET", "/projects/3/lifecycle/metrics"):
                      _status(403, {"code": "feature_disabled",
                                    "feature": "planning.lifecycle"})})
    refused: Any = run(_tools(off, lifecycle)["get_lifecycle_metrics"](project_id=3))
    assert refused["ok"] is False and refused["status_code"] == 403
    assert "planning.lifecycle" in refused["what_to_do"]


def test_a_features_trace_by_its_key() -> None:
    trace = {"key": "PAY-F3", "stories": [], "totals": {"stories": 0}}
    client = FakeClient({("GET", "/lifecycle/features/PAY-F3/traceability"): trace})
    tools = _tools(client, lifecycle)
    assert run(tools["get_feature_traceability"](feature="PAY-F3")) == trace
    missing = FakeClient({("GET", "/lifecycle/features/PAY-F9/traceability"):
                          _status(404, {"code": "not_found", "message": "No such feature"})})
    refused: Any = run(_tools(missing, lifecycle)["get_feature_traceability"](feature="PAY-F9"))
    assert refused["ok"] is False and "list_features" in refused["what_to_do"]
