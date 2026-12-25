"""Every tool answers canopy's refusal in the plugin's form (G-20), through a real FastMCP
client and the real registered server: canopy itself is an httpx transport, no network."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastmcp import Client

import server
import tools.work as work

ADDRESS = "canopy-api.internal"
# How the learning suite's hub reads a failed call (its canopy_feature.py): these words, then a
# status or none. None: canopy did not answer, so a write may have been made.
HUB_CALL_ERROR = re.compile(
    r"^\s*Error (?:calling|executing) tool '?(?P<call>[\w-]+)'?:?\s*(?P<detail>.*)$", re.DOTALL)
HUB_STATUS = re.compile(r"\b(?:Client|Server) error '(?P<status>\d{3})\b")
# A hook must never fail the session it runs in: these read "no claims" when canopy says no.
NEVER_REFUSED = {"heartbeat", "session_context", "handoff_check"}


@pytest.fixture
def canopy(monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable], list[str]]:
    """Puts `handler` in canopy's place; returns the paths called."""
    real = httpx.AsyncClient
    monkeypatch.setattr(server.client, "base_url", f"http://{ADDRESS}:8000/api/v1")
    monkeypatch.setattr(server.client, "token", "t")

    def put(handler: Callable[[httpx.Request], httpx.Response]) -> list[str]:
        asked: list[str] = []

        def answer(request: httpx.Request) -> httpx.Response:
            asked.append(request.url.path)
            return handler(request)

        monkeypatch.setattr("client.httpx.AsyncClient", lambda **kw: real(
            **kw, transport=httpx.MockTransport(answer)))
        return asked
    return put


def _value(name: str, schema: dict) -> Any:
    for option in schema.get("anyOf", []):
        if option.get("type") != "null":
            return _value(name, option)
    if "enum" in schema:
        return schema["enum"][0]
    if name == "scope":
        return "project"
    return {"integer": 1, "number": 1.0, "boolean": True, "array": [], "object": {},
            }.get(schema.get("type", ""), "x")


def _call_all(asked: list[str]) -> dict[str, tuple[Any, bool]]:
    """Each tool's answer, and whether it called canopy: with what it requires, then, where it
    turned that away itself, with everything it takes."""
    async def go() -> dict[str, tuple[Any, bool]]:
        async with Client(server.mcp) as session:
            out = {}
            for tool in await session.list_tools():
                takes = tool.input_schema["properties"]
                required = tool.input_schema.get("required", [])
                for names in (required, takes, ["project_id", "effort"]):
                    asked.clear()
                    work._claims_seen.clear()  # the hook tools ask canopy once a minute
                    result = await session.call_tool(
                        tool.name, {n: _value(n, takes[n]) for n in names},
                        raise_on_error=False)
                    if asked:
                        break
                out[tool.name] = (result, bool(asked))
            return out
    return asyncio.run(go())


def _call(name: str, args: dict[str, Any]) -> Any:
    async def go() -> Any:
        async with Client(server.mcp) as session:
            return await session.call_tool(name, args, raise_on_error=False)
    return asyncio.run(go())


def _said(result: Any) -> str:
    return " ".join(getattr(block, "text", "") for block in result.content)


def _answer(result: Any) -> Any:
    held = result.structured_content
    return held["result"] if isinstance(held, dict) and set(held) == {"result"} else held


@pytest.mark.parametrize("status", [401, 403, 404, 422, 500])
def test_no_tool_lets_a_bare_http_error_out(canopy: Callable, status: int) -> None:
    detail = {"code": "some_code", "message": "The reason canopy gives."}
    asked = canopy(lambda request: httpx.Response(status, json={"detail": detail}))
    results = _call_all(asked)
    assert len(results) >= 200
    others, silent = set(), set()
    for name, (result, called) in results.items():
        if not called:
            silent.add(name)
            continue
        text = _said(result)
        assert not result.is_error, (name, text)
        assert ADDRESS not in text and "Client error" not in text, name
        answer = _answer(result)
        if isinstance(answer, dict) and answer.get("ok") is False:
            assert (answer["status_code"], answer["error"]) == (status, detail), name
            assert answer["what_to_do"], name
        else:
            others.add(name)
    assert silent == set()
    assert others == NEVER_REFUSED | ({"connect_learning_suite"} if status == 404 else set())


def test_the_reason_and_the_way_on_reach_the_session(canopy: Callable) -> None:
    detail = {"code": "human_only", "message": "Accepting a one-way decision is a person's.",
              "what_to_do": "Ask the user to accept it in canopy."}
    canopy(lambda request: httpx.Response(403, json={"detail": detail}))
    result = _call("transition_adr", {"adr_id": 30, "status": "accepted"})
    assert not result.is_error
    assert _answer(result) == {"ok": False, "status_code": 403, "error": detail,
                               "what_to_do": "Ask the user to accept it in canopy."}


def test_a_list_tools_refusal_passes_its_output_schema(canopy: Callable) -> None:
    canopy(lambda request: httpx.Response(403, json={"detail": {
        "code": "feature_disabled", "feature": "tracking.board", "message": "off"}}))
    result = _call("list_projects", {})
    assert result.structured_content["result"]["ok"] is False
    assert "tracking.board" in result.structured_content["result"]["what_to_do"]
    canopy(lambda request: httpx.Response(200, json=[{"id": 1}]))
    assert _call("list_projects", {}).structured_content == {"result": [{"id": 1}]}


def test_every_status_says_what_to_do_and_a_proxys_page_is_left_out(canopy: Callable) -> None:
    for status in (400, 401, 403, 404, 409, 418, 422, 429, 500, 502, 503, 504):
        canopy(lambda request, s=status: httpx.Response(
            s, text=f"<html>nginx at {ADDRESS}</html>"))
        answer = _answer(_call("list_projects", {}))
        assert answer["status_code"] == status and answer["what_to_do"]
        assert answer["error"] == f"canopy answered {status} and gave no reason."


@pytest.mark.parametrize(("error", "words"), [
    (httpx.ConnectError("All connection attempts failed"), "could not be reached"),
    (httpx.ConnectTimeout(""), "could not be reached"),
    (httpx.ReadTimeout(""), "timed out"),
    (httpx.RemoteProtocolError(f"Server disconnected {ADDRESS}"), "connection was lost"),
])
def test_no_answer_is_a_plain_error_and_never_a_refusal(
    canopy: Callable, error: httpx.RequestError, words: str
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise error
    canopy(fail)
    for name, args in (("list_projects", {}), ("propose_changes", {
            "scope_level": "project", "scope_id": 1, "title": "t", "items": []})):
        result = _call(name, args)
        assert result.is_error  # a write may have been made: the hub must not read "refused"
        text = _said(result)
        assert words in text and ADDRESS not in text
        read = HUB_CALL_ERROR.match(text)
        assert read and read["call"] == name and not HUB_STATUS.search(read["detail"])


def test_an_answer_that_is_not_canopys_is_said_plainly(canopy: Callable) -> None:
    canopy(lambda request: httpx.Response(200, text="<html>welcome</html>"))
    result = _call("list_projects", {})
    assert result.is_error and "not one of canopy's" in _said(result)
