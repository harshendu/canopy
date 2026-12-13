"""The work queue's tools, connected (docs/LEARNING_SUITE.md §6, C4): the session ref find_work
sends, the suite's provenance and citations on a plan, a hand-off and a review, the pull request
a hand-off names and the dry run that counts it, QA cases with their references, and the hints
for the new refusals. These are the optional arguments contract 2.2 adds for the suite; canopy
speaks 2.2 since the suite's L-8, and test_contract_pin.py pins every call of it.
A fake canopy; no network."""

from __future__ import annotations

import inspect

import pytest
from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.work as work

# The arguments C4 adds to each call (contract 2.2's list for the suite, docs/LEARNING_SUITE.md
# §16.7). All optional: a suite at 2.1 sends none and nothing changes.
C4_ARGS = {
    "submit_plan": {"provenance", "citations"},
    "submit_work": {"provenance", "citations", "pr_url"},
    "submit_review": {"provenance", "citations", "cases"},
    "check_advance": {"pr_url"},
}
PROVENANCE = {"suite": "0.25.0", "contract": "2.2",
              "profile": {"effort": "heavy", "kits": ["backend"]},
              "cross_validation": {"verified": 3, "refuted": 1}}


@pytest.fixture(autouse=True)
def a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(work, "_hook_session_id", None)
    monkeypatch.delenv("CANOPY_SESSION_REF", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-two")


def test_each_tool_takes_c4s_arguments_and_none_is_required() -> None:
    tools = _tools(FakeClient(), work)
    for name, args in C4_ARGS.items():
        params = inspect.signature(tools[name]).parameters
        assert args <= set(params), (name, sorted(args - set(params)))
        for arg in args:
            assert params[arg].default is None, (name, arg)


def test_find_work_names_the_session_asking() -> None:
    client = FakeClient()
    run(_tools(client, work)["find_work"](role="reviewer", project_id=4))
    assert client.calls == [("GET", "/work/queue",
                             {"role": "reviewer", "project_id": 4, "session_ref": "session-two"})]


def test_a_per_caller_server_names_no_session() -> None:
    client = FakeClient()
    client.per_caller = True  # type: ignore[attr-defined]
    run(_tools(client, work)["find_work"](role="reviewer"))
    assert client.calls[0][2] == {"role": "reviewer"}


def test_the_execution_read_names_the_session_asking() -> None:
    """A column that tells sessions apart (`distinct_actor` by session) answers a task's
    readiness for the session asking: get_task_execution sends this session's ref as
    find_work does, and a per-caller server, which serves many sessions, sends none."""
    client = FakeClient()
    run(_tools(client, work)["get_task_execution"](12))
    assert client.calls == [("GET", "/tasks/12/execution", {"session_ref": "session-two"})]
    shared = FakeClient()
    shared.per_caller = True  # type: ignore[attr-defined]
    run(_tools(shared, work)["get_task_execution"](12))
    assert shared.calls == [("GET", "/tasks/12/execution", None)]


def test_a_plan_carries_the_suites_provenance_and_citations_only_when_given() -> None:
    client = FakeClient()
    tools = _tools(client, work)
    run(tools["submit_plan"](7, "Add the challenge frame", provenance=PROVENANCE,
                             citations=["ADR-12", "services/payments/threeds.py"]))
    run(tools["submit_plan"](7, "Add the challenge frame"))
    with_suite, without = (call[2] for call in client.calls)
    assert with_suite["kind"] == "plan"
    assert with_suite["data"]["provenance"] == PROVENANCE
    assert with_suite["data"]["citations"] == ["ADR-12", "services/payments/threeds.py"]
    assert "provenance" not in without["data"] and "citations" not in without["data"]


def test_a_hand_off_names_its_pull_request_and_carries_the_suites_record() -> None:
    client = FakeClient(answers={("POST", "/work/claims/7/submit"): {
        "pr_link": {"url": "https://github.com/acme/shop/pull/421", "linked": True}}})
    result = run(_tools(client, work)["submit_work"](
        7, "Challenge frame built", pr_url="https://github.com/acme/shop/pull/421",
        provenance=PROVENANCE, citations=["ADR-12"],
    ))
    handoff = client.calls[0][2]["handoff"]
    assert handoff["pr_url"] == "https://github.com/acme/shop/pull/421"
    assert handoff["provenance"] == PROVENANCE and handoff["citations"] == ["ADR-12"]
    assert result["pr_link"]["linked"] is True


def test_qa_cases_go_with_their_references() -> None:
    client = FakeClient(answers={("POST", "/work/claims/9/submit"): {
        "criteria": {"updated": [{"criterion_id": 31, "ref": "AC-2", "from_status": "open",
                                  "to_status": "met", "changed": True}], "skipped": []}}})
    cases = [{"criterion_id": 31, "ref": "QA-3DS-1", "steps": "pay with a 3-D Secure card",
              "expected": "the challenge frame", "actual": "the challenge frame",
              "result": "pass"}]
    result = run(_tools(client, work)["submit_review"](
        9, "pass", kind="qa_report", cases=cases, citations=["QA-3DS-1"],
    ))
    review = client.calls[0][2]["review"]
    assert review["kind"] == "qa_report" and review["cases"] == cases
    assert review["citations"] == ["QA-3DS-1"] and "provenance" not in review
    assert result["criteria"]["updated"][0]["to_status"] == "met"


def test_the_dry_run_counts_the_pull_request_a_hand_off_would_name() -> None:
    client = FakeClient()
    tools = _tools(client, work)
    run(tools["check_advance"](5, pr_url=" https://github.com/acme/shop/pull/421 "))
    run(tools["check_advance"](5))
    assert client.calls[0][2] == {"with_handoff": "true",
                                  "pr_url": "https://github.com/acme/shop/pull/421"}
    assert client.calls[1][2] == {"with_handoff": "true"}


@pytest.mark.parametrize(("code", "words"), [
    ("invalid_criterion", "criteria the brief lists"),
    ("invalid_provenance", "tokens and numbers only"),
    ("claim_limit", "another session's"),
    ("invalid_branch", "git ref name"),
])
def test_the_new_refusals_say_what_to_do(code: str, words: str) -> None:
    client = FakeClient(answers={("POST", "/work/claims/9/submit"): _status(
        422 if code != "claim_limit" else 409, {"code": code, "message": "refused"})})
    result = run(_tools(client, work)["submit_review"](9, "pass", kind="qa_report"))
    assert result["ok"] is False and result["error"]["code"] == code
    assert words in result["what_to_do"]
