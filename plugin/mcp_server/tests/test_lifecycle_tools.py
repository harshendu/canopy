"""The feature lifecycle's tools (docs/LEARNING_SUITE.md §12.1): what each sends canopy, the
refusal form with its hints, a feature named by its key on specs, plans and decisions, a
feature's profile, and the workspace context's lifecycle block. A fake canopy; no network."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

import tools.architecture as architecture
import tools.drafts as drafts
import tools.learning_suite as learning_suite
import tools.lifecycle as lifecycle
import tools.proposals as proposals
import tools.specs as specs

TOOLS = {"create_feature", "list_features", "get_feature", "update_feature", "advance_feature",
         "reopen_feature", "set_feature_state", "get_lifecycle_metrics",
         "get_feature_traceability"}


class FakeMCP:
    def __init__(self) -> None:
        self.tools: dict = {}

    def tool(self, fn):
        self.tools[fn.__name__] = fn
        return fn


def _status(code: int, detail: Any) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://canopy.test/api/v1/x")
    response = httpx.Response(code, json={"detail": detail}, request=request)
    return httpx.HTTPStatusError("refused", request=request, response=response)


class FakeClient:
    """canopy: records each call and answers from `answers` (a callable or a value), keyed by
    (method, path)."""

    def __init__(self, answers: dict | None = None) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.answers = answers or {}

    async def _answer(self, method: str, path: str, body: Any) -> Any:
        self.calls.append((method, path, body))
        answer = self.answers.get((method, path), {"ok": True})
        if isinstance(answer, httpx.HTTPStatusError):
            raise answer
        return answer

    async def get(self, path: str, params: dict | None = None) -> Any:
        return await self._answer("GET", path, params)

    async def post(self, path: str, json: dict | None = None) -> Any:
        return await self._answer("POST", path, json)

    async def patch(self, path: str, json: dict | None = None) -> Any:
        return await self._answer("PATCH", path, json)

    async def put(self, path: str, json: dict | None = None) -> Any:
        return await self._answer("PUT", path, json)

    async def delete(self, path: str) -> Any:
        return await self._answer("DELETE", path, None)


def _tools(client: FakeClient, *modules: Any) -> dict:
    mcp = FakeMCP()
    for module in modules or (lifecycle,):
        module.register(mcp, client)
    return mcp.tools


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_the_lifecycle_verbs_register() -> None:
    assert set(_tools(FakeClient())) == TOOLS


def test_create_sends_only_what_was_given() -> None:
    client = FakeClient()
    run(_tools(client)["create_feature"](project_id=3, title="Faster refunds", size="s",
                                         no_outcome=True))
    assert client.calls == [("POST", "/projects/3/features",
                             {"title": "Faster refunds", "size": "s", "no_outcome": True})]


def test_advance_sends_waivers_and_go_on() -> None:
    client = FakeClient()
    run(_tools(client)["advance_feature"](feature="PAY-F3", waive={"prd_registered": "In the wiki"},
                                          go_on=True, note="The PM said go on"))
    assert client.calls == [("POST", "/lifecycle/features/PAY-F3/advance", {
        "waive": [{"check": "prd_registered", "reason": "In the wiki"}], "go_on": True,
        "note": "The PM said go on"})]


def test_a_refusal_says_what_to_do() -> None:
    for code in ("exit_checks_failing", "human_only"):
        client = FakeClient({("POST", "/lifecycle/features/PAY-F3/state"):
                             _status(409 if code == "exit_checks_failing" else 403,
                                     {"code": code, "message": "No"})})
        out = run(_tools(client)["set_feature_state"](feature="PAY-F3", action="abandon",
                                                       reason="Dropped"))
        assert out["ok"] is False and out["error"]["code"] == code
        assert out["what_to_do"] == lifecycle.HINTS[code]
    assert "person" in lifecycle.HINTS["human_only"]


def test_update_clears_known_fields_only() -> None:
    client = FakeClient()
    tools = _tools(client)
    bad = run(tools["update_feature"](feature="PAY-F3", clear=["stage"]))
    assert bad["ok"] is False and "stage" in bad["error"] and client.calls == []
    assert run(tools["update_feature"](feature="PAY-F3"))["ok"] is False
    run(tools["update_feature"](feature="PAY-F3", size="m", clear=["outcome_id"]))
    assert client.calls == [("PATCH", "/lifecycle/features/PAY-F3",
                             {"size": "m", "outcome_id": None})]


def test_get_feature_adds_the_history() -> None:
    client = FakeClient({("GET", "/lifecycle/features/PAY-F3"): {"id": 7, "key": "PAY-F3"},
                         ("GET", "/lifecycle/features/PAY-F3/history"): [{"move": "created"}]})
    out = run(_tools(client)["get_feature"](feature="PAY-F3", history=True))
    assert out["history"] == [{"move": "created"}]


def test_specs_plans_and_decisions_name_a_feature_by_its_key() -> None:
    client = FakeClient({("GET", "/lifecycle/features/PAY-F3"): {"id": 7, "key": "PAY-F3"}})
    tools = _tools(client, specs, drafts, architecture)
    run(tools["create_spec"](project_id=3, title="Refunds", problem="Slow", feature="PAY-F3"))
    run(tools["create_draft_plan"](project_id=3, title="Plan", feature="7"))
    run(tools["propose_adr"](project_id=3, title="Ledger", proposed_by_id=1, feature="PAY-F3"))
    posts = [(path, body["feature_id"]) for method, path, body in client.calls if method == "POST"]
    assert posts == [("/specs", 7), ("/projects/3/draft-plans", 7), ("/architecture/adrs", 7)]
    missing = FakeClient({("GET", "/lifecycle/features/PAY-F9"):
                          _status(404, {"code": "not_found", "message": "No feature PAY-F9"})})
    out = run(_tools(missing, specs)["create_spec"](project_id=3, title="R", problem="S",
                                                    feature="PAY-F9"))
    assert out["ok"] is False and out["error"]["code"] == "not_found"
    assert [c for c in missing.calls if c[0] == "POST"] == []


def test_a_features_profile() -> None:
    client = FakeClient()
    tools = _tools(client, learning_suite)
    run(tools["get_dev_profile"](feature="PAY-F3"))
    run(tools["set_dev_profile"](feature="PAY-F3", stages={"design": "heavy"}))
    assert client.calls == [
        ("GET", "/lifecycle/features/PAY-F3/dev-profile", None),
        ("PUT", "/lifecycle/features/PAY-F3/dev-profile", {"stages": {"design": "heavy"}}),
    ]
    both = run(tools["set_dev_profile"](feature="PAY-F3", task_id=4, effort="light"))
    assert both["ok"] is False


def test_the_workspace_context_lifecycle_block() -> None:
    client = FakeClient({("GET", "/lifecycle/summary"): {
        "projects": [{"project_id": 3, "project_key": "PAY", "by_stage": {"idea": 2},
                      "waiting_on_person": 0}],
        "waiting_for_you": ["PAY-F3: the requirements wait for a person's approval in canopy"]}})
    block = run(proposals._features(client, {"features": {"planning.lifecycle": True}}))
    assert block["projects"][0]["by_stage"] == {"idea": 2}
    assert block["waiting_for_you"][0].startswith("PAY-F3")
    assert run(proposals._features(client, {"features": {"planning.lifecycle": False}})) is None
    off = FakeClient({("GET", "/lifecycle/summary"):
                      _status(403, {"code": "feature_disabled"})})
    assert run(proposals._features(off, {"features": {}})) is None


def test_each_tool_answers_its_object_unwrapped() -> None:
    """The local run (§16.4): list_features came back as {"result": <the board>}, because a
    `dict | list` return makes FastMCP wrap its answer; every other lifecycle tool answered
    the object. Each lifecycle tool now declares an object, so a session reads the board
    itself."""
    fastmcp = pytest.importorskip("fastmcp")
    board = {"project_id": 1, "columns": [], "features": []}
    client = FakeClient({("GET", "/projects/1/features"): board,
                         ("GET", "/initiatives/2/features"): {"initiative_id": 2,
                                                               "projects": []}})
    mcp = fastmcp.FastMCP("lifecycle-test")
    lifecycle.register(mcp, client)

    async def check() -> None:
        async with fastmcp.Client(mcp) as session:
            listed = {t.name: t for t in await session.list_tools()}
            for name in TOOLS:
                tool = listed[name]
                schema = (getattr(tool, "output_schema", None)
                          or getattr(tool, "outputSchema", None) or {})
                assert schema.get("type") == "object", (name, schema)
                assert not schema.get("x-fastmcp-wrap-result"), (name, schema)
            answer = await session.call_tool("list_features", {"project_id": 1})
            assert answer.structured_content == board
            strip = await session.call_tool("list_features", {"initiative_id": 2})
            assert strip.structured_content == {"initiative_id": 2, "projects": []}
            neither = await session.call_tool("list_features", {})
            assert neither.structured_content["ok"] is False

    asyncio.run(check())


def test_every_answer_about_a_feature_links_its_page_on_the_dashboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """People decide about a feature on its page in canopy, so each answer that carries one
    names that page (`feature_url`): a session gives the user the link in place of a path to
    click through, and the learning suite's own page of a feature canopy keeps can link there
    (its session pages design, 6.8, which found none)."""
    monkeypatch.setenv("CANOPY_DASHBOARD_URL", "https://canopy.example.com/")
    card = {"id": 7, "key": "PAY-F3", "project_id": 3, "stage": "design"}
    page = "https://canopy.example.com/projects/3/features/PAY-F3"
    moved = {"feature": dict(card), "event": {"id": 1}, "followed": []}
    client = FakeClient({
        ("POST", "/projects/3/features"): dict(card),
        ("GET", "/lifecycle/features/PAY-F3"): dict(card),
        ("PATCH", "/lifecycle/features/PAY-F3"): dict(card),
        ("POST", "/lifecycle/features/PAY-F3/advance"): {**moved, "feature": dict(card)},
        ("POST", "/lifecycle/features/PAY-F3/reopen"): {**moved, "feature": dict(card)},
        ("POST", "/lifecycle/features/PAY-F3/state"): {**moved, "feature": dict(card)},
        ("GET", "/projects/3/features"): {"project_id": 3, "features": [dict(card)]},
        ("GET", "/initiatives/2/features"): {"initiative_id": 2, "features": [dict(card)]},
        ("GET", "/lifecycle/features/PAY-F3/traceability"): {**card, "feature_id": 7, "stories": []},
    })
    tools = _tools(client)
    for name, args in (("create_feature", {"project_id": 3, "title": "Faster refunds"}),
                       ("get_feature", {"feature": "PAY-F3"}),
                       ("get_feature_traceability", {"feature": "PAY-F3"}),
                       ("update_feature", {"feature": "PAY-F3", "size": "s"})):
        assert run(tools[name](**args))["feature_url"] == page, name
    for name, args in (("advance_feature", {}), ("reopen_feature", {"target": "idea", "reason": "x"}),
                       ("set_feature_state", {"action": "pause"})):
        assert run(tools[name](feature="PAY-F3", **args))["feature"]["feature_url"] == page, name
    for args in ({"project_id": 3}, {"initiative_id": 2}):
        [listed] = run(tools["list_features"](**args))["features"]
        assert listed["feature_url"] == page, args
    # A refusal names no feature and gets no link.
    refused = FakeClient({("GET", "/lifecycle/features/PAY-F9"): _status(404, "Feature not found")})
    out = run(_tools(refused)["get_feature"](feature="PAY-F9"))
    assert out["ok"] is False and "feature_url" not in out


def test_the_hosted_server_links_to_the_dashboard_people_open() -> None:
    """The production `mcp` service reaches the API at its address inside the compose network,
    where nobody's browser goes: it is told the public one, as the API is for its own links
    (`FRONTEND_BASE_URL`), so the links a session gives (a feature, a gate, a proposal) open."""
    compose = (Path(__file__).resolve().parents[3] / "compose.prod.yml").read_text()
    services = dict(re.findall(r"(?ms)^  (\w+):\n(.*?)(?=^  \w+:\n|^\w|\Z)", compose))
    [public] = re.findall(r"(?m)^ +FRONTEND_BASE_URL: (.+)$", services["backend"])
    assert "CANOPY_API_BASE_URL: http://backend:8000" in services["mcp"]
    assert re.findall(r"(?m)^ +CANOPY_DASHBOARD_URL: (.+)$", services["mcp"]) == [public]
