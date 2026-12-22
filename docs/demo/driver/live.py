"""Drive a connected feature against a LIVE local canopy, as a Claude Code session with both plugins would.

What plays which part:
- the learning suite's hub: its own scripts (canopy.py, canopy_feature.py, feature.py, …) run as printed, and its
  own hooks (hooks/connected.py, hooks/status.py) fed the JSON Claude Code sends, routed as its hooks.json routes;
- canopy's plugin: its own MCP server over stdio (plugin/mcp_server/server.py), one process per session, started
  with that person's agent token and the session's id in its environment, as plugin/.mcp.json starts it;
- a person: canopy's REST API with that person's own login (what the dashboard's buttons call).

No model runs: the documents a session would write (PRD, stories, design) come from fixture files, as in the
suite's own scripted evals (tools/deep-context/queue-eval, learn-eval), which this is modelled on.

Everything is logged to <place>/transcript.jsonl (runlog.py renders it).

The learning suite is read from a checkout beside this repository (../learning), or from LEARNING_SUITE; nothing is
ever written to it. Its context store here is a local folder (RULEBOOK_CACHE), never anyone's Google Drive.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from api import BASE, DASHBOARD, REPO, WORK, call as rest  # noqa: E402
from cmcp import PLUGIN as CANOPY_PLUGIN, PY, agent_token, shown  # noqa: E402

SUITE = Path(os.environ.get("LEARNING_SUITE") or REPO.parent / "learning")
HUB = SUITE / "plugins" / "deep-context"
SCRIPTS = HUB / "skills" / "deep-context" / "scripts"
SLOT = "<the user's exact words>"


class StepError(Exception):
    pass


class Mcp:
    """One stdio MCP server process per (person, session), kept open: a session's own canopy server."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.clients: dict[tuple[str, str], Any] = {}

    def _env(self, email: str, sid: str, label: str | None) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("CANOPY_", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PLUGIN_"))}
        env.update(CANOPY_API_BASE_URL=BASE, CANOPY_API_TOKEN=agent_token(email, label),
                   CANOPY_DASHBOARD_URL=DASHBOARD, CLAUDE_CODE_SESSION_ID=sid,
                   CANOPY_AGENT_LABEL=label or f"{email.split('@')[0]}-laptop", CANOPY_AGENT_RUNNER="interactive",
                   FASTMCP_SHOW_SERVER_BANNER="false", FASTMCP_LOG_LEVEL="ERROR")
        return env

    def client(self, email: str, sid: str, label: str | None = None) -> Any:
        key = (email, sid)
        if key not in self.clients:
            from fastmcp import Client
            from fastmcp.client.transports import StdioTransport
            log = open(WORK / "mcp-stderr.log", "a")  # noqa: SIM115
            transport = StdioTransport(command=str(PY), args=[str(CANOPY_PLUGIN / "mcp_server" / "server.py")],
                                       env=self._env(email, sid, label), keep_alive=True, log_file=log)
            client = Client(transport)
            self.loop.run_until_complete(client.__aenter__())
            self.clients[key] = client
        return self.clients[key]

    def call(self, email: str, sid: str, name: str, args: dict[str, Any], label: str | None = None) -> tuple[str, bool]:
        client = self.client(email, sid, label)
        result = self.loop.run_until_complete(client.call_tool(name, args, raise_on_error=False))
        return shown(result)

    def close(self) -> None:
        for client in self.clients.values():
            try:
                self.loop.run_until_complete(asyncio.wait_for(client.__aexit__(None, None, None), 5))
            except BaseException:  # noqa: BLE001 - shutting down: the processes die with us
                pass
        self.clients.clear()


class Live:
    """A feature in `place`: the repository checkout, the hub's cache, the sessions, and the transcript."""

    def __init__(self, place: Path, repo_dir: str, slug: str, project: int, key: str = "") -> None:
        self.place = place
        self.repo = place / repo_dir
        self.slug = slug  # owner/name
        self.project = project
        self.key = key
        self.cache = place / "cache"
        self.answers_dir = place / "answers"
        self.answers_dir.mkdir(parents=True, exist_ok=True)
        self.transcript = place / "transcript.jsonl"
        self.state_file = place / "driver-state.json"
        self.state: dict[str, Any] = json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
        self.routes = json.loads((HUB / "hooks" / "hooks.json").read_text(encoding="utf-8")).get("hooks") or {}
        self.contract = json.loads((SCRIPTS.parent / "canopy" / "contract.json").read_text(encoding="utf-8"))
        self.tool = str(self.contract["server"]["tool_prefix"])
        self.mcp = Mcp()
        self.sid = ""
        self.email = ""
        self.act = ""
        self.uses = int(self.state.get("uses", 0))
        self.answers = int(self.state.get("answers", 0))
        self.hooked: set[str] = set(self.state.get("hooked", []))
        self.sessions: dict[str, str] = dict(self.state.get("sessions", {}))
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("CLAUDE_PLUGIN_OPTION_", "GIT_", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR",
                                         "CANOPY_"))}
        self.env.update(RULEBOOK_CACHE=str(self.cache), PYTHONDONTWRITEBYTECODE="1")
        self.hubmod: Any = None

    # ------------------------------------------------------------------ bookkeeping

    def save(self) -> None:
        self.state.update(uses=self.uses, answers=self.answers, hooked=sorted(self.hooked), sessions=self.sessions,
                          key=self.key)
        self.state_file.write_text(json.dumps(self.state, indent=1))

    def log(self, kind: str, what: str, out: Any = "", **more: Any) -> None:
        entry = {"t": time.strftime("%H:%M:%S"), "act": self.act, "kind": kind, "session": self.sid,
                 "as": self.email, "what": what, "out": out if isinstance(out, str) else json.dumps(out), **more}
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def close(self) -> None:
        self.save()
        self.mcp.close()

    def git_env(self, name: str = "", email: str = "") -> dict[str, str]:
        who = name or self.email.split("@")[0].title() or "demo"
        mail = email or self.email or "demo@shop.example.com"
        return {**self.env, "GIT_AUTHOR_NAME": who, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_NAME": who,
                "GIT_COMMITTER_EMAIL": mail}

    # ------------------------------------------------------------------ the hub, as a session runs it

    def run(self, argv: list[str], env: dict[str, str] | None = None, stdin: str | None = None,
            cwd: Path | None = None) -> tuple[int, str]:
        done = subprocess.run(argv, cwd=cwd or (self.repo if self.repo.is_dir() else self.place), input=stdin,
                              env=env or {**self.git_env(), "CLAUDE_CODE_SESSION_ID": self.sid},
                              capture_output=True, text=True, timeout=600, check=False)
        return done.returncode, (done.stdout + done.stderr).strip()

    def script(self, name: str, *args: str, quiet: bool = False) -> tuple[int, str]:
        code, out = self.run([sys.executable, "-B", str(SCRIPTS / name), *args, "--root-dir", str(self.repo)])
        if not quiet:
            self.log("hub", f"{name} {' '.join(args)}", out, exit=code)
        return code, out

    def step(self, what: str, result: tuple[int, str], ok: tuple[int, ...] = (0,)) -> str:
        code, out = result
        if code not in ok:
            raise StepError(f"{what} (exit {code}): {out[-2500:]}")
        return out

    def feature(self, *args: str, ok: tuple[int, ...] = (0,)) -> str:
        argv = [*args] if "--feature" in args or not self.key else [*args, "--feature", self.key]
        return self.step(f"feature.py {' '.join(args[:4])}", self.script("feature.py", *argv), ok)

    def cf(self, *args: str) -> tuple[int, str]:
        return self.script("canopy_feature.py", *args)

    def git(self, *args: str, cwd: Path | None = None) -> str:
        code, out = self.run(["git", *args], env=self.git_env(), cwd=cwd)
        if code != 0:
            raise StepError(f"git {' '.join(args)}: {out[-800:]}")
        return out

    def folder(self) -> Path:
        return self.cache / "features" / self.slug.replace("/", "__") / self.key

    def kept(self) -> dict[str, Any]:
        path = self.folder() / "canopy.json"
        return dict(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else {}

    def hub(self) -> Any:
        """The hub's feature.py read in place (for the few things a model's work would leave, as the evals do)."""
        if self.hubmod is None:
            import importlib
            sys.path.insert(0, str(SCRIPTS))
            self.hubmod = importlib.import_module("feature")
        return self.hubmod

    # ------------------------------------------------------------------ canopy, through its plugin's MCP server

    def canopy(self, name: str, args: dict[str, Any], quiet: bool = False) -> tuple[str, bool]:
        text, failed = self.mcp.call(self.email, self.sid, name, args, self.state.get("labels", {}).get(self.sid))
        if not quiet:
            self.log("canopy", name, text, args=args, failed=failed)
        return text, failed

    def saved(self, name: str, args: dict[str, Any]) -> str:
        self.answers += 1
        path = self.answers_dir / f"answer-{self.answers:03d}-{name}.json"
        text, _ = self.canopy(name, args)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def person(self, email: str, method: str, path: str, body: Any = None, *, ui: str = "", expect: tuple[int, ...] = (200, 201, 204),
               params: dict[str, Any] | None = None, pick: Callable[[Any], Any] | None = None) -> Any:
        """A person's act in canopy: the dashboard's own call, with their login (never an agent token). `pick`
        chooses what the log shows of the answer, where the log's usual short form would miss the point."""
        status, out = rest(method, path, body, as_=email, params=params)
        row = {"t": time.strftime("%H:%M:%S"), "act": self.act, "kind": "person", "as": email,
               "what": f"{method} {path}", "ui": ui, "body": body, "status": status, "out": json.dumps(out)[:6000]}
        if pick is not None and status in expect:
            row["shown"] = json.dumps(pick(out), ensure_ascii=False)
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        if status not in expect:
            raise StepError(f"{email}: {method} {path} -> {status}: {json.dumps(out)[:1500]}")
        return out

    # ------------------------------------------------------------------ the calls a line printed

    def batch(self, out: str) -> list[tuple[str, str, dict[str, Any]]]:
        calls = []
        for line in out.splitlines():
            found = re.match(r"^\[([^\]]+)\] ", line)
            name, _, args = line[found.end() if found else 0:].partition(" ")
            if name in self.contract["calls"]:
                try:
                    calls.append((found.group(1) if found else "", name, json.loads(args)))
                except ValueError:
                    continue
        return calls

    def printed(self, out: str) -> list[tuple[str, dict[str, Any]]]:
        return [(name, args) for _, name, args in self.batch(out)]

    # ------------------------------------------------------------------ the hub's hooks, fed what Claude Code sends

    def event(self, kind: str, call: str = "", args: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
        event: dict[str, Any] = {"session_id": self.sid, "transcript_path": str(self.place / f"{self.sid}.jsonl"),
                                 "cwd": str(self.repo), "permission_mode": "default", "hook_event_name": kind}
        if call:
            self.uses += 1
            event.update(tool_name=self.tool + call, tool_input=args or {}, tool_use_id=f"toolu_d{self.uses:04d}",
                         mcp_server={"name": "plugin:canopy:canopy", "source": "plugin"})
        event.update(more)
        return event

    def routed(self, event: dict[str, Any], script: str = "/hooks/connected.py") -> bool:
        tool = event.get("tool_name")
        for group in self.routes.get(event["hook_event_name"]) or []:
            matcher = str(group.get("matcher") or "") if isinstance(group, dict) else ""
            if tool is not None and matcher not in ("", "*") and not re.fullmatch(matcher, str(tool)):
                continue
            if any(script in str(hook.get("command") or "") for hook in group.get("hooks") or []
                   if isinstance(hook, dict)):
                return True
        return False

    def hook(self, event: dict[str, Any], script: str = "connected.py", quiet: bool = False) -> dict[str, Any]:
        if not self.routed(event, f"/hooks/{script}"):
            return {}
        code, out = self.run([sys.executable, "-B", str(HUB / "hooks" / script)], stdin=json.dumps(event),
                             env={**self.git_env(), "CLAUDE_CODE_SESSION_ID": self.sid,
                                  "CLAUDE_PLUGIN_OPTION_CONNECTED_MODE": "canopy", "CLAUDE_PLUGIN_ROOT": str(HUB)})
        if code != 0:
            raise StepError(f"the hook {script} on {event['hook_event_name']} (exit {code}): {out[-800:]}")
        try:
            answer = json.loads(out) if out else {}
        except json.JSONDecodeError:
            answer = {"raw": out}
        if answer and not quiet:
            self.log("hook", f"{script} {event['hook_event_name']} {event.get('tool_name', '')}".strip(), answer)
        return answer if isinstance(answer, dict) else {}

    def denied(self, name: str, args: dict[str, Any], quiet: bool = False) -> str:
        out = self.hook(self.event("PreToolUse", name, args), quiet=quiet)
        found = out.get("hookSpecificOutput") or {}
        return str(found.get("permissionDecisionReason") or "") if found.get("permissionDecision") == "deny" else ""

    def through(self, name: str, args: dict[str, Any]) -> str:
        """A call as the session makes it with the hub's hooks on: the gate, canopy, the capture."""
        pre = self.event("PreToolUse", name, args)
        out = self.hook(pre)
        found = out.get("hookSpecificOutput") or {}
        if found.get("permissionDecision") == "deny":
            reason = str(found.get("permissionDecisionReason") or "")
            self.log("held", name, reason, args=args)
            return reason
        use = pre["tool_use_id"]
        text, failed = self.canopy(name, args)
        if failed:
            out = self.hook(self.event("PostToolUseFailure", name, args, tool_use_id=use, error=text))
            return str((out.get("hookSpecificOutput") or {}).get("additionalContext") or text)
        out = self.hook(self.event("PostToolUse", name, args, tool_use_id=use, tool_response=text))
        return str((out.get("hookSpecificOutput") or {}).get("updatedToolOutput") or text)

    def go(self, out: str) -> list[str]:
        calls = self.printed(out)
        if not calls:
            raise StepError(f"no call printed: {out[-1200:]}")
        return [self.through(name, args) for name, args in calls]

    def said(self, prompt: str) -> None:
        """The user typed a prompt in this session (UserPromptSubmit): the hub's hooks keep it."""
        self.log("user", prompt)
        self.hook(self.event("UserPromptSubmit", prompt=prompt))
        self.hook(self.event("UserPromptSubmit", prompt=prompt), "status.py")

    # ------------------------------------------------------------------ the connected loop

    def recorded(self, out: str) -> None:
        """Each read a line printed, made: through the hooks when this session's are on (they keep its answer),
        else by hand and recorded with `canopy_feature.py record`."""
        for name, args in self.printed(out):
            if self.sid in self.hooked:
                self.through(name, args)
            else:
                self.step(f"record {name}", self.cf("record", "--feature", self.key, "--answer", self.saved(name, args)))

    def again(self) -> None:
        self.recorded(self.step("read", self.cf("read", "--feature", self.key)))

    def next(self, *more: str) -> str:
        for _ in range(4):
            out = self.step("next", self.cf("next", "--feature", self.key, *more))
            first = out.splitlines()[0] if out else ""
            if "first (" not in first:
                return out
            self.recorded(out)
        raise StepError(f"next asks for its reads again and again: {out[-1200:]}")

    def rounds(self, limit: int = 10) -> list[tuple[str, str, dict[str, Any], str]]:
        """The records' writes `next` prints, made at canopy (through the hooks when on), until none is due."""
        made = []
        for _ in range(limit):
            writes = [(rid, name, args) for rid, name, args in self.batch(self.next()) if rid]
            if not writes:
                return made
            for rid, name, args in writes:
                answer = self.through(name, args) if self.sid in self.hooked else self.canopy(name, args)[0]
                made.append((rid, name, args, answer))
        raise StepError("the records' writes never end")

    def moves(self, out: str) -> list[tuple[str, dict[str, Any]]]:
        return [(name, args) for rid, name, args in self.batch(out) if not rid]

    # ------------------------------------------------------------------ sessions

    def session(self, sid: str, email: str, hooks: bool = True, label: str | None = None) -> None:
        """Switch to a session of `email`'s. Its first time: the handshake (protocol/connected/start.md steps 1-3),
        then its hooks on (SessionStart)."""
        self.sid, self.email = sid, email
        if label:
            self.state.setdefault("labels", {})[sid] = label
        if sid not in self.sessions:
            self.sessions[sid] = email
            self.handshake()
        if hooks and sid not in self.hooked:
            self.hook(self.event("SessionStart", source="startup"))
            self.hooked.add(sid)
        self.save()

    def handshake(self) -> str:
        request = self.step("canopy.py request", self.script("canopy.py", "request", "--mode", "canopy"))
        if request.startswith("kept:"):
            return request
        out = self.step("canopy.py record", self.script(
            "canopy.py", "record", "--answer", self.saved("connect_learning_suite", json.loads(request))))
        if "no canopy project maps" in out:
            return out
        self.levels()
        return out

    def levels(self, task_id: int | None = None) -> str:
        args: dict[str, Any] = {"task_id": task_id} if task_id else {"project_id": self.project}
        extra = ["--task-id", str(task_id)] if task_id else []
        return self.step("canopy.py profile", self.script(
            "canopy.py", "profile", "--answer", self.saved("get_dev_profile", args), *extra))
