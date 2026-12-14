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
    # An unknown scope is a project, initiative or team, never a feature (§16.15's run).
    missing = FakeClient({("GET", "/teams/99/lifecycle/metrics"):
                          _status(404, {"code": "not_found", "message": "Team not found"})})
    lost: Any = run(_tools(missing, lifecycle)["get_lifecycle_metrics"](team_id=99))
    assert lost["ok"] is False and lost["status_code"] == 404
    assert "feature" not in lost["what_to_do"]
    assert "list_projects" in lost["what_to_do"] and "team_id" in lost["what_to_do"]
    wide = FakeClient({("GET", "/projects/3/lifecycle/metrics"):
                       _status(422, [{"loc": ["query", "weeks"], "msg": "≤ 52"}])})
    too_wide: Any = run(_tools(wide, lifecycle)["get_lifecycle_metrics"](project_id=3, weeks=99))
    assert too_wide["status_code"] == 422 and "1 to 52" in too_wide["what_to_do"]


def test_a_features_trace_by_its_key() -> None:
    trace = {"key": "PAY-F3", "stories": [], "totals": {"stories": 0}}
    client = FakeClient({("GET", "/lifecycle/features/PAY-F3/traceability"): trace})
    tools = _tools(client, lifecycle)
    assert run(tools["get_feature_traceability"](feature="PAY-F3")) == trace
    missing = FakeClient({("GET", "/lifecycle/features/PAY-F9/traceability"):
                          _status(404, {"code": "not_found", "message": "No such feature"})})
    refused: Any = run(_tools(missing, lifecycle)["get_feature_traceability"](feature="PAY-F9"))
    assert refused["ok"] is False and "list_features" in refused["what_to_do"]


def test_an_outcomes_check_date() -> None:
    import tools.outcomes as outcomes

    client = FakeClient()
    tools = _tools(client, outcomes)
    run(tools["add_outcome"](scope_level="project", scope_id=3, statement="Refunds in a day",
                             check_at="2026-09-01"))
    run(tools["add_outcome"](scope_level="project", scope_id=3, statement="No date"))
    run(tools["update_outcome"](outcome_id=5, check_at="2026-10-01"))
    run(tools["update_outcome"](outcome_id=5, check_at="none"))
    run(tools["update_outcome"](outcome_id=5, current_value=2.0))
    assert client.calls[0][2]["check_at"] == "2026-09-01"
    assert "check_at" not in client.calls[1][2]
    assert [c[2] for c in client.calls[2:]] == [
        {"check_at": "2026-10-01"}, {"check_at": None}, {"current_value": 2.0}]


def test_the_last_raising_tools_answer_a_refusal() -> None:
    import tools.architecture as architecture
    import tools.connectors as connectors
    import tools.planning as planning

    client = FakeClient({
        ("POST", "/tasks/9/blockers"): _status(404, "Task not found"),
        ("PATCH", "/tasks/9"): _status(422, {"code": "adr_not_in_project",
                                             "message": "Another project's decision"}),
        ("PATCH", "/tasks/8"): _status(403, "Not your task"),
        ("POST", "/projects/9/activity"): _status(403, "Insufficient role"),
    })
    tools = _tools(client, planning, architecture, connectors)
    blocker: Any = run(tools["raise_blocker"](task_id=9, reason="Waiting on payments"))
    assert blocker == {"ok": False, "status_code": 404, "error": "Task not found",
                       "what_to_do": planning.BLOCKER_FALLBACK}
    linked: Any = run(tools["link_task_to_decision"](task_id=9, adr_id=4))
    assert linked["status_code"] == 422
    assert linked["what_to_do"] == architecture.LINK_HINTS["adr_not_in_project"]
    other: Any = run(tools["link_task_to_decision"](task_id=8, adr_id=4))
    assert other["what_to_do"] == architecture.LINK_FALLBACK
    activity: Any = run(tools["record_activity"](project_id=9, kind="deploy", summary="v2"))
    assert activity["ok"] is False and activity["what_to_do"] == connectors.ACTIVITY_FALLBACK


def test_list_rules_names_a_missing_project() -> None:
    import tools.work as work

    client = FakeClient({("GET", "/rules/effective"):
                         _status(404, {"code": "not_found", "message": "Project not found"})})
    refused: Any = run(_tools(client, work)["list_rules"](project_id=99))
    assert refused["ok"] is False and refused["status_code"] == 404
    assert refused["what_to_do"] == work.HINTS["not_found"]
