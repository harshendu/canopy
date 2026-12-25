"""What a session reads when canopy says no, or does not answer — once, for every tool.

canopy's refusals carry a reason and a way on, which httpx's own error hides behind the API's
address. `Answering` stands in for the server while the tools register: each tool it registers
answers a refusal the tool did not handle itself in the plugin's form — `{ok: false,
status_code, error, what_to_do}` — and a refusal the tool did read, but gave no way on for,
gets the general one. The client still raises `httpx.HTTPStatusError`, so a tool
that reads its own refusals (its own hints, a part it can do without) is unchanged.

canopy not answering is not a refusal: a write may have reached it. That stays a tool *error*,
in plain words, and never the refusal form. The learning suite's hub tells the two apart by
exactly this, and reads the error by its opening words (`tests/test_refusals.py` holds them).
"""

from __future__ import annotations

import functools
import inspect
import json
import types
import typing
from collections.abc import Callable

import httpx
from fastmcp.exceptions import ToolError

from tools.lifecycle import gate_hint

# A refusal canopy gave no way on for, by its status: what to do in general.
BY_STATUS: dict[int, str] = {
    400: "Fix what `error` names and call again.",
    401: "canopy did not accept this session's token: it is missing, expired or revoked. Tell "
    "the user to mint a new one in canopy (Agent Setup) and to set it for this plugin.",
    403: "This account, or its token, may not do that. Tell the user what you wanted to do and "
    "why: a person with the right does it in canopy, or, for a plan's content, stage it with "
    "propose_changes for them to apply.",
    404: "canopy has no such record, or shows it only to others: check the id with the list or "
    "search tool of its kind.",
    409: "It does not fit what canopy holds now: read the record again, then decide whether to "
    "call again.",
    422: "Fix the fields `error` names and call again.",
    429: "canopy is limiting requests: wait a minute, then call again.",
}
FAILED = ("canopy failed on this call; it is not something to fix in the call. If it was a "
          "write, read the record first: it may have been made. Try once more, then tell the "
          "user.")


def way_on(status: int, detail: object) -> str:
    """What to do about a refusal: canopy's own words where it gave some, else in general."""
    known = detail if isinstance(detail, dict) else {}
    if known.get("what_to_do"):
        return str(known["what_to_do"])
    if known.get("code") == "feature_disabled" and known.get("feature"):
        return gate_hint(str(known["feature"]))
    return BY_STATUS.get(status, FAILED if status >= 500 else BY_STATUS[400])


def completed(answer: object) -> object:
    """A tool's answer; a refusal it read itself and gave no way on for gets the general one."""
    if (isinstance(answer, dict) and answer.get("ok") is False
            and isinstance(answer.get("status_code"), int) and not answer.get("what_to_do")):
        return {**answer, "what_to_do": way_on(answer["status_code"], answer.get("error"))}
    return answer


def refusal(exc: httpx.HTTPStatusError) -> dict:
    """canopy's refusal in the plugin's form. A body that is not canopy's (a proxy's page) is
    left out: it says nothing useful, and may name an address."""
    status = exc.response.status_code
    try:
        body = exc.response.json()
    except ValueError:
        body = None
    detail = body.get("detail") if isinstance(body, dict) else None
    out: dict = {"ok": False, "status_code": status,
                 "error": detail or f"canopy answered {status} and gave no reason."}
    out["what_to_do"] = way_on(status, detail)
    return out


def no_answer(name: str, exc: httpx.RequestError | json.JSONDecodeError) -> ToolError:
    """canopy gave no answer: said plainly, without the address."""
    if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout):
        why = ("canopy could not be reached. Tell the user: it may be down, or this plugin's API "
               "address wrong.")
    elif isinstance(exc, json.JSONDecodeError):
        why = ("the answer is not one of canopy's. Tell the user: this plugin's API address may "
               "not be canopy's.")
    else:
        said = "the call timed out" if isinstance(exc, httpx.TimeoutException) else (
            "the connection was lost")
        why = (f"canopy did not answer ({said}). If this was a write, it may have been made: "
               "read the record before calling again.")
    return ToolError(f"Error calling tool '{name}': {why}")


def _returns(hint: object) -> object:
    """A tool's declared answer, widened to hold a refusal: a list tool's schema would
    otherwise make the client reject the refusal as malformed."""
    either = typing.get_origin(hint) in (typing.Union, types.UnionType)
    options = typing.get_args(hint) if either else (hint,)
    if any(option is dict or typing.get_origin(option) is dict for option in options):
        return hint
    return hint | dict  # type: ignore[operator]


def answering(fn: Callable) -> Callable:
    """The tool, answering what it did not handle itself: a refusal in the plugin's form, no
    answer as a plain error."""
    @functools.wraps(fn)
    async def tool(*args: object, **kwargs: object) -> object:
        try:
            return completed(await fn(*args, **kwargs))
        except httpx.HTTPStatusError as exc:
            return refusal(exc)
        except (httpx.RequestError, json.JSONDecodeError) as exc:
            raise no_answer(fn.__name__, exc) from exc

    hints = typing.get_type_hints(fn, include_extras=True)
    hints["return"] = _returns(hints["return"])
    signature = inspect.signature(fn)
    tool.__annotations__ = hints
    tool.__signature__ = signature.replace(  # type: ignore[attr-defined]
        parameters=[p.replace(annotation=hints[n]) for n, p in signature.parameters.items()],
        return_annotation=hints["return"])
    return tool


class Answering:
    """The server as the tool modules see it while they register."""

    def __init__(self, mcp: object) -> None:
        self._mcp = mcp

    def tool(self, fn: Callable) -> Callable:
        self._mcp.tool(answering(fn))  # type: ignore[attr-defined]
        return fn  # a tool another one calls keeps its own way of failing
