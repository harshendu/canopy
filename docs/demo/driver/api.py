"""A small REST client for the local canopy the walkthrough runs against.

A person's act in the walkthrough is the call the dashboard makes for it, with that person's own login. The demo
dataset's accounts are `<first name>@shop.example.com`, all with the seed's password.

    python api.py --as=amina@shop.example.com GET /projects/5/access
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
# Everything a run writes (tokens, the lead's checkout, the hub's cache, the transcript) stays out of the tree.
# The run's files (logins, each person's checkout and plugin cache, the transcript, the screenshots). It must be
# outside every git repository: the learning suite's hub keeps a feature's files out of code repositories, and
# falls back to a temp folder of its own where its cache is inside one.
WORK = Path(os.environ.get("DEMO_WORK") or Path(tempfile.gettempdir()) / "canopy-demo")
BASE = os.environ.get("CANOPY_API_BASE_URL", "http://127.0.0.1:8000")
DASHBOARD = os.environ.get("CANOPY_DASHBOARD_URL", "http://127.0.0.1:5173")
TOKENS = WORK / "tokens.json"
AGENT_TOKENS = WORK / "agent-tokens.json"
ADMIN = "admin@shop.example.com"
DEMO_PASSWORD = "canopy-demo"


def first_superuser() -> tuple[str, str]:
    """The account canopy made at its first start (the repository's .env), the only one before the dataset loads."""
    found: dict[str, str] = {}
    for line in (REPO / ".env").read_text().splitlines():
        key, _, value = line.partition("=")
        if key in ("FIRST_SUPERUSER_EMAIL", "FIRST_SUPERUSER_PASSWORD"):
            found[key] = value.strip()
    if len(found) != 2:
        raise SystemExit(f"no first superuser in {REPO / '.env'}")
    return found["FIRST_SUPERUSER_EMAIL"], found["FIRST_SUPERUSER_PASSWORD"]


def lasts(token: str) -> bool:
    """Whether a kept login still has a minute to run: its `exp` claim, read without checking the signature."""
    try:
        claims = token.split(".")[1]
        return float(json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["exp"]) > time.time() + 60
    except (IndexError, KeyError, TypeError, ValueError):
        return False


def login(email: str, password: str | None = None) -> str:
    """A person's login, kept in the work folder until it lapses (canopy's default is eight hours)."""
    WORK.mkdir(parents=True, exist_ok=True)
    cache = json.loads(TOKENS.read_text()) if TOKENS.exists() else {}
    if email in cache and lasts(str(cache[email])):
        return str(cache[email])
    body = urllib.parse.urlencode({"username": email, "password": password or DEMO_PASSWORD}).encode()
    req = urllib.request.Request(BASE + "/api/v1/auth/login", data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req) as resp:
        token = str(json.load(resp)["access_token"])
    cache[email] = token
    TOKENS.write_text(json.dumps(cache))
    return token


def call(method: str, path: str, body: Any = None, *, as_: str = ADMIN, token: str | None = None,
         params: dict[str, Any] | None = None) -> tuple[int, Any]:
    url = BASE + "/api/v1" + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    headers = {"Authorization": "Bearer " + (token or login(as_))}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, raw.decode(errors="replace")


def forget_tokens() -> None:
    for kept in (TOKENS, AGENT_TOKENS):
        kept.unlink(missing_ok=True)


def reseed() -> tuple[int, Any]:
    """Load or reset the demo dataset (POST /admin/demo/reseed, which canopy offers only with DEMO_MODE=true): as
    the dataset's admin once it is loaded, before that as the first superuser. It wipes canopy's data, and every
    token minted before it dies with the accounts."""
    forget_tokens()
    try:
        token = login(ADMIN)
    except urllib.error.HTTPError:
        email, password = first_superuser()
        token = login(email, password)
    answer = call("POST", "/admin/demo/reseed", token=token)
    forget_tokens()
    return answer


if __name__ == "__main__":
    args = sys.argv[1:]
    who = ADMIN
    if args and args[0].startswith("--as="):
        who = args.pop(0).split("=", 1)[1]
    status, out = call(args[0], args[1], json.loads(args[2]) if len(args) > 2 else None, as_=who)
    print(status)
    print(json.dumps(out, indent=1)[:6000])
