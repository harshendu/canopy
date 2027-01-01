"""The walkthrough's acts, in the order they run against a live local canopy (see README.md beside this file).

Every act is one function: it says who acts (a person through canopy's REST API, as the dashboard does; or a Claude
Code session through canopy's MCP server with the learning suite's hooks on), makes the calls, and logs each step to
the run's `transcript.jsonl`. What a model would write in a real session is fixed content: the PRD, the design, the
code and what a review's reviewers find come from `fixture/`, a validation case's steps are written here. Everything
else is the products' own code running.

`ALL` is the walkthrough (docs/demo/README.md). `VARIATION` is the same feature with two changes near its end: a
second person reviews a story with canopy's own plugin (what the suite then says of its own records: GAPS.md G-03),
and a pull request merged with no approval meets a Done column that asks for one (G-07). `AFTER` is five checks made
once `ALL` has run, which the documents cite and the acts do not make.

Environment: DEMO_WORK is where a run's files go (default `canopy-demo` in the temp folder; outside every git
repository, see api.py), DEMO_RUN the run's folder in it (default `run`); DEMO_SHOTS=0 takes no screenshots.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from api import WORK
from live import SCRIPTS, Live, StepError
from runlog import AFTER as AFTER_LOG

HERE = Path(__file__).resolve().parent
PLACE = WORK / os.environ.get("DEMO_RUN", "run")
FIX = HERE / "fixture"
LEARN = json.loads((FIX / "learn.json").read_text())
L = LEARN["links"]

# The cast (canopy's demo dataset; every account's password is the seed's)
AMINA, YARA, OLIVER, MIRA = (f"{n}@shop.example.com" for n in ("amina", "yara", "oliver", "mira"))
HANA, CLAIRE, INGRID, JAKUB = (f"{n}@shop.example.com" for n in ("hana", "claire", "ingrid", "jakub"))
RAHUL, ARJUN, ELENA, DANA = (f"{n}@shop.example.com" for n in ("rahul", "arjun", "elena", "admin"))
PROJECT = 5  # INVENTORY, Real-Time Inventory: team Commerce Operations, native tracking, sprints
MIRRORED = 1  # ONEPAGE, One-Page Checkout: team Shopping Experience, mirrored from Jira
TEAM = 2
CARDS = ("INVENTORY-14", "INVENTORY-15", "INVENTORY-16")
PR1 = "https://github.com/example-shop/inventory/pull/101"
PR2 = "https://github.com/example-shop/inventory/pull/102"
T1 = "tests/test_ac_1_1_month_export.py"
T2 = "tests/test_ac_2_1_finance_only.py"


def code(story: str) -> dict[str, str]:
    """The story's files as the session writes them (fixture/code/<story>/…)."""
    root = FIX / "code" / story
    return {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file()}


CODE, CODE2 = code("s1"), code("s2")
# What the reviewers of a story's deep review would write, in the suite's own forms (its templates/): the holistic
# review, each kit's pass, the finding-verifier's verdicts, the comments' edit.
REVIEWS = FIX / "reviews"


def live() -> Live:
    """The lead's machine: a checkout of the repository and a plugin cache, made on the first run."""
    repo = PLACE / "inventory"
    if not repo.is_dir():
        repo.mkdir(parents=True)
        env = {**os.environ, "GIT_AUTHOR_NAME": "Amina Diallo", "GIT_AUTHOR_EMAIL": AMINA,
               "GIT_COMMITTER_NAME": "Amina Diallo", "GIT_COMMITTER_EMAIL": AMINA}
        (repo / "README.md").write_text("inventory\n")
        for argv in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "init"],
                     ["remote", "add", "origin", "git@example.com:example-shop/inventory.git"]):
            subprocess.run(["git", "-C", str(repo), *argv], check=True, env=env)
        (PLACE / "cache").mkdir(exist_ok=True)
        # the suite's connected mode, as `/deep-context:setup` keeps it for this install
        (PLACE / "cache" / "install-profile.json").write_text(json.dumps({"profile": {}, "connected_mode": "canopy"}))
    run = Live(PLACE, "inventory", "example-shop/inventory", PROJECT)
    run.key = str(run.state.get("key") or "")
    return run


def shoot(run: Live, name: str, email: str, route: str, *opts: str) -> None:
    """A screenshot of the dashboard as `email` sees it (<run>/shots/<name>.png)."""
    if os.environ.get("DEMO_SHOTS") == "0":
        return
    out = PLACE / "shots" / f"{name}.png"
    out.parent.mkdir(exist_ok=True)
    got = subprocess.run(["node", str(HERE / "shot.js"), email, route, str(out), "--scale=1", *opts],
                         capture_output=True, text=True, check=False, cwd=HERE)
    run.log("shot", f"{name}.png", got.stdout[-300:] or got.stderr[-300:], route=route)


def show(title: str, text: Any, cut: int = 1800) -> None:
    text = text if isinstance(text, str) else json.dumps(text, indent=1, ensure_ascii=False)
    print(f"\n--- {title}\n{text[:cut]}{' …' if len(text) > cut else ''}")


def fill(args: dict[str, Any], words: str) -> dict[str, Any]:
    return {k: v.replace("<the user's exact words>", words) if isinstance(v, str) else v for k, v in args.items()}


def move_on(run: Live, words: str | None = None, expect: str | None = None) -> str:
    """`next` prints the move; with the user's words where its note has a slot, made through the hooks."""
    out = run.next()
    moves = run.moves(out)
    if not moves:
        raise StepError(f"no move printed: {out[-1500:]}")
    said = []
    for name, args in moves:
        if "<the user's exact words>" in json.dumps(args):
            if not words:
                raise StepError(f"the move needs the user's words: {args}")
            run.said(words)
            args = fill(args, words)
        said.append(run.through(name, args))
    run.again()
    show("moved", "\n".join(said))
    if expect and expect not in "\n".join(said):
        raise StepError(f"expected {expect!r}: {said}")
    return "\n".join(said)


def docs_of(run: Live, kind: str | None = None) -> list[dict[str, Any]]:
    docs = run.person(AMINA, "GET", "/docs", params={"project_id": PROJECT, "limit": 200})
    docs = docs.get("items", docs) if isinstance(docs, dict) else docs
    return [d for d in docs if kind is None or d.get("kind") == kind]


def the_doc(run: Live, kind: str) -> dict[str, Any]:
    feature = run.person(AMINA, "GET", f"/lifecycle/features/{run.key}")
    for doc in feature.get("docs") or feature.get("documents") or []:
        if doc.get("kind") == kind:
            return doc
    found = [d for d in docs_of(run, kind) if run.key in str(d.get("title"))]
    if not found:
        raise StepError(f"no {kind} doc of {run.key}")
    return found[-1]


def adr_of(run: Live, title: str) -> dict[str, Any]:
    adrs = run.person(AMINA, "GET", "/architecture/adrs", params={"project_id": PROJECT})
    return next(a for a in adrs if a["title"] == title)


def plan_of(run: Live) -> dict[str, Any]:
    plans = run.person(AMINA, "GET", f"/projects/{PROJECT}/draft-plans")
    mine = [p for p in plans if p.get("feature_id") == run.state["feature_id"]]
    if not mine:
        raise StepError(f"no draft plan of {run.key}: {[p.get('name') for p in plans]}")
    return run.person(AMINA, "GET", f"/draft-plans/{mine[-1]['id']}")


def board(run: Live, only: tuple[str, ...] = ()) -> dict[str, list[str]]:
    data = run.person(AMINA, "GET", f"/projects/{PROJECT}/board")
    out = {}
    for lane in data.get("lanes", []):
        cards = []
        for c in lane.get("tasks", []):
            if only and c.get("key") not in only:
                continue
            marks = [m for m in ("agent" if c.get("delegation") == "agent" else "",
                                 f"claim: {(c.get('claim') or {}).get('role')}" if c.get("claim") else "",
                                 f"gate: {(c.get('gate') or {}).get('kind')}" if c.get("gate") else "") if m]
            cards.append(f"{c.get('key')} {c.get('name')}" + (f" [{', '.join(marks)}]" if marks else ""))
        out[str(lane.get("status"))] = cards
    return {k: v for k, v in out.items() if v or not only}


def work(run: Live, action: str, *argv: str, story: str = "S-1", stage: str = "build", ok: tuple[int, ...] = (0,)) -> str:
    return run.step(f"work {action} {story} {stage}",
                    run.cf("work", action, "--feature", run.key, "--story", story, "--stage", stage, *argv), ok)


def task_of(run: Live, story: str) -> int:
    return int(run.kept()["plan"]["stories"][story]["task_id"])


def claim(run: Live, story: str = "S-1", stage: str = "build", *argv: str) -> str:
    """`work start`: canopy's queue read first, then the claim it prints, made through the hooks."""
    out = work(run, "start", *argv, story=story, stage=stage, ok=(0, 1, 2))
    if [name for name, _ in run.printed(out)] != ["claim_work"]:
        if not run.printed(out):
            raise StepError(f"work start {story} {stage}: no call printed: {out[-1500:]}")
        run.go(out)
        out = work(run, "start", *argv, story=story, stage=stage, ok=(0, 1, 2))
    if [name for name, _ in run.printed(out)] != ["claim_work"]:
        raise StepError(f"work start {story} {stage}: no claim printed: {out[-1500:]}")
    (said,) = run.go(out)
    return said


def branch_of(run: Live, story: str) -> str:
    plan = json.loads((run.folder() / "plan.json").read_text())
    return str(plan["stories"][story]["branch"])


def tests_run(run: Live, worktree: Path, target: str, fail_ok: bool = False) -> str:
    """The story's tests as the session runs them (a Bash call): the hub's hook (status.py) records the run from
    the event Claude Code sends after it."""
    command = f"python3 -m pytest -v {target}"
    got = subprocess.run([sys.executable, "-B", "-m", "pytest", "-v", "-p", "no:cacheprovider", target], cwd=worktree,
                         capture_output=True, text=True, check=False, timeout=300,
                         env={**run.git_env(), "PYTHONDONTWRITEBYTECODE": "1"})
    event = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": command},
             "session_id": run.sid, "cwd": str(worktree),
             "tool_response": {"stdout": got.stdout, "stderr": "", "interrupted": False, "isImage": False}}
    run.hook(event, "status.py")
    run.log("bash", command, got.stdout[-1500:], cwd=str(worktree), code=got.returncode)
    if got.returncode != 0 and not fail_ok:
        raise StepError(f"tests failed: {got.stdout[-1200:]}")
    return got.stdout


def check_note(run: Live, story: str, subject: str, paths: list[str]) -> str:
    """The note the hub's check (protocol/check.md) leaves of a story's diff, in its `key: value` form. The check
    itself is the model's work with the kits; here its note is written as it would leave it, with no rule given."""
    place = run.place / "notes"
    place.mkdir(exist_ok=True)
    note = place / f"{story}-check.txt"
    note.write_text(f"mode: draft\nkit: pythonic\nsubject: {subject}\npaths: {', '.join(paths)}\n", encoding="utf-8")
    return str(note)


def gate_of(run: Live, story: str, stage: str) -> int:
    kept = ((run.kept().get("queue") or {}).get("stories") or {}).get(story, {}).get(stage) or {}
    gate = kept.get("gate") or {}
    if not gate.get("id"):
        raise StepError(f"no gate kept for {story} {stage}: {kept}")
    return int(gate["id"])


@contextlib.contextmanager
def environ(values: dict[str, str]) -> Iterator[None]:
    before = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def validate(run: Live, *argv: str) -> str:
    return run.step(f"validate.py {argv[0]}", run.run([sys.executable, "-B", str(SCRIPTS / "validate.py"), *argv], env=run.git_env()))


def export_proof(run: Live) -> str:
    """Evidence that is real: the story's own code, run on its branch."""
    code = ("from exports.stock_adjustments import export_csv;"
            "rows=[{'adjusted_at':'2026-03-02T09:00:00','sku':'SKU-1','warehouse':'LHR','delta':-2,'reason':'damaged'},"
            "{'adjusted_at':'2026-04-01T08:00:00','sku':'SKU-1','warehouse':'AMS','delta':1,'reason':'recount'}];"
            "print(export_csv(rows,'2026-03'))")
    got = subprocess.run([sys.executable, "-B", "-c", code], cwd=run.repo, capture_output=True, text=True, check=False)
    return f"$ export of 2026-03 (exit {got.returncode})\n{got.stdout}{got.stderr}"


def access_proof(run: Live) -> str:
    code = ("from exports.access import export_for, Forbidden\n"
            "rows=[{'adjusted_at':'2026-03-02T09:00:00','sku':'SKU-1','warehouse':'LHR','delta':-2,'reason':'damaged'}]\n"
            "try:\n    export_for({'name':'sam','roles':['warehouse']}, rows, '2026-03')\n"
            "except Forbidden as e:\n    print('warehouse role ->', e.status, e)\n"
            "print('finance role ->', len(export_for({'name':'fatima','roles':['finance']}, rows, '2026-03').splitlines()), 'lines')\n")
    got = subprocess.run([sys.executable, "-B", "-c", code], cwd=run.repo, capture_output=True, text=True, check=False)
    return f"$ export as two callers (exit {got.returncode})\n{got.stdout}{got.stderr}"


def task_state(run: Live, story: str) -> dict[str, Any]:
    t = run.person(AMINA, "GET", f"/tasks/{task_of(run, story)}")
    return {k: t.get(k) for k in ("key", "status", "status_category", "clearance_status", "active_claim_id")}


def checker_stopped(run: Live) -> None:
    """The house-checker subagent finished in this session (protocol/check.md: at heavy the check is its, never the
    session's own). Its work is the model's; here only the event Claude Code sends at its stop is given to the
    hub's hook, which notes the head it checked."""
    event = {"hook_event_name": "SubagentStop", "session_id": run.sid, "cwd": str(run.repo),
             "agent_type": "deep-context:house-checker", "stop_hook_active": False}
    run.hook(event, "status.py")
    run.log("subagent", "deep-context:house-checker stopped", "")


def machine(run: Live, name: str) -> Live:
    """Another person's machine: their own clone of the repository and their own plugin cache (connected mode on),
    with nothing of the feature's folder, which lives in the lead's cache."""
    place = PLACE / "machines" / name
    if not (place / "inventory").is_dir():
        place.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", str(run.repo), str(place / "inventory")], check=True)
        # the lead's checkout stands in for GitHub: there the default branch is main, whatever the lead has checked out
        subprocess.run(["git", "-C", str(place / "inventory"), "remote", "set-head", "origin", "main"], check=True)
        subprocess.run(["git", "-C", str(place / "inventory"), "switch", "-q", "-C", "main", "origin/main"], check=True)
        subprocess.run(["git", "-C", str(place / "inventory"), "remote", "set-url", "origin",
                        "git@example.com:example-shop/inventory.git"], check=True)
        (place / "cache").mkdir()
        (place / "cache" / "install-profile.json").write_text(json.dumps({"profile": {}, "connected_mode": "canopy"}))
    other = Live(place, "inventory", "example-shop/inventory", PROJECT, run.key)
    other.transcript = run.transcript  # one transcript for the walkthrough
    return other


def answer_json(text: str) -> dict[str, Any]:
    start = text.find("{")
    try:
        return json.loads(text[start:]) if start >= 0 else {}
    except json.JSONDecodeError:
        return {}


def sent(made: list[tuple[str, str, dict[str, Any], str]]) -> list[str]:
    return [f"[{rid}] {name} {json.dumps(args)[:260]} -> {answer.splitlines()[-1][:300] if answer else ''}" for rid, name, args, answer in made]


def feature_checks(run: Live) -> dict[str, Any]:
    f = run.person(AMINA, "GET", f"/lifecycle/features/{run.key}")
    return {"stage": f.get("stage"), "state": f.get("state"),
            "checks": [f"{c.get('status')}: {c.get('label')} ({c.get('cls')})" for c in f.get("checks") or []],
            "waiting": f.get("waiting")}


# ---------------------------------------------------------------------------------------------------------------
# Act 1: the workspace as it stands (reads)


def act1_org(run: Live) -> None:
    """What the workspace already holds: the teams and how each works, who owns what, what is switched on."""
    run.act = "1"
    teams = run.person(DANA, "GET", "/teams", ui="Team")
    show("teams", [{"team": t["name"], "method": t["delivery_method"], "sprint_days": t.get("sprint_length_days"),
                    "pods": [p.get("name") for p in t.get("pods") or []]} for t in teams], 1200)
    suite = run.person(DANA, "GET", "/integrations/learning-suite", ui="Admin → Integrations → Learning suite")
    show("the learning suite's link", {k: suite.get(k) for k in ("mode", "contract", "enabled_by", "suite", "kits_seen")}, 900)
    gates = run.person(DANA, "GET", "/features", ui="Admin → Feature gates")
    show("feature gates on", ", ".join(g for g in gates.get("features") or [] if "." in g), 1500)
    for project in (PROJECT, MIRRORED):
        access = run.person(DANA, "GET", f"/projects/{project}/access")
        show(f"who plans project {project}", {
            "team": access.get("team_name"), "pod": access.get("pod_name"), "owner": access.get("owner_name"),
            "initiative": access.get("initiative_name"),
            "leads": [f"{lead['lead_role']}: {lead['engineer_name']}" for lead in access.get("leads") or []]}, 900)
    shoot(run, "01-portfolio", ELENA, "/portfolio")
    shoot(run, "01-team", CLAIRE, f"/teams/{TEAM}")
    shoot(run, "01-features-of-a-project", ARJUN, f"/projects/{MIRRORED}?tab=lifecycle", "--full")
    shoot(run, "01-admin-features", DANA, "/admin/features")
    shoot(run, "01-admin-integrations", DANA, "/admin/integrations", "--full")


# ---------------------------------------------------------------------------------------------------------------
# Act 2: a planner sets the project up, once


def act2_project_setup(run: Live) -> None:
    """How carefully the project is built (its development profile, with a floor), how a story flows (the stage
    policy, from a template), and that agents may take delegated work (the intake). Each is a person's act in
    canopy; an agent token is refused."""
    run.act = "2"
    profile = {"effort": "medium", "kits": ["pythonic", "design"], "lead": "pythonic", "minimum": "medium",
               "required": ["security"], "note": "Stock numbers feed finance: never below medium, and security always runs."}
    out = run.person(AMINA, "PUT", f"/projects/{PROJECT}/dev-profile", profile,
                     ui="Project → Integrations → Repositories → Development profile → Edit the project's")
    show("the project's development profile", out.get("profile") or out, 900)
    preview = run.person(AMINA, "POST", f"/projects/{PROJECT}/workflow/apply-template", {"template": "feature-stories"},
                         ui="Project → Execution → Agents → Pipeline → Start from a template… → A feature's stories (the preview)")
    show("the template's preview", {"from": preview.get("current_columns"), "to": [c["name"] for c in preview["columns"]],
                                    "cards that move": preview.get("moves")}, 900)
    out = run.person(AMINA, "POST", f"/projects/{PROJECT}/workflow/apply-template",
                     {"template": "feature-stories", "dry_run": False,
                      "move_tasks_to": {m["from_status"]: m["to_status"] for m in preview.get("moves") or []}},
                     ui="… → apply it")
    show("applied", out.get("applied"))
    policy = run.person(AMINA, "GET", f"/projects/{PROJECT}/workflow/policy",
                        ui="Project → Execution → Agents → Pipeline")
    show("how a story flows", [
        f"{c['status']}: worked by {(c.get('policy') or {}).get('worked_by') or '-'}; to enter: "
        + (", ".join(k["check"] + ("(" + ", ".join(f"{a}={b}" for a, b in k["params"].items()) + ")" if k.get("params") else "")
                     for k in ((c.get("policy") or {}).get("enter") or {}).get("checks") or []) or "-")
        for c in policy["columns"]], 1800)
    out = run.person(AMINA, "POST", f"/projects/{PROJECT}/agent-intake", {"state": "on"},
                     ui="Project → Execution → Agents → Agent intake: On")
    show("intake", out.get("agent_intake") or out.get("state") or out, 300)
    # the same writes from a session's agent token: a project's profile and its policy are people's
    run.sid, run.email = "s-amina-0", AMINA
    text, _ = run.canopy("set_dev_profile", {"project_id": PROJECT, "effort": "light"})
    show("a session tries to lower the project's profile", text, 700)
    shoot(run, "02-stage-policy", AMINA, f"/projects/{PROJECT}?tab=agents", "--full")
    shoot(run, "02-agent-setup", AMINA, "/agent-setup")


# ---------------------------------------------------------------------------------------------------------------
# Act 3: the lead's machine meets canopy


def rights_kept(run: Live) -> dict[str, Any]:
    kept = json.loads(sorted(run.answers_dir.glob("*connect_learning_suite*"))[-1].read_text())
    return {"projects": [(p.get("key"), p.get("found_by")) for p in kept.get("projects") or []], "rights": kept.get("rights")}


def act3_handshake(run: Live) -> None:
    """Amina's first session in the inventory checkout: the handshake, the repository mapped to its project (the
    hub prints the call at the lead's word), then, as the hub asks from its 0.40.0, the handshake again, which brings
    what canopy lets the lead do in that project, and canopy's levels (GAPS.md G-11)."""
    run.act = "3.1"
    run.sid, run.email = "s-amina-1", AMINA
    run.sessions.setdefault("s-amina-1", AMINA)
    code, out = run.script("canopy.py", "request", "--mode", "canopy")
    show("canopy.py request", out, 400)
    out = run.step("record", run.script("canopy.py", "record", "--answer",
                                        run.saved("connect_learning_suite", json.loads(out))))
    show("canopy.py record", out)
    run.said("This repository is Real-Time Inventory's.")
    text, failed = run.canopy("link_repository", {"project_id": PROJECT, "repo": "example-shop/inventory"})
    show("link_repository", text, 500)
    show("canopy.py project --use", run.step("project", run.script("canopy.py", "project", "--use", str(PROJECT))))
    show("the handshake again", run.handshake())
    show("what the session keeps now", rights_kept(run))
    run.save()
    shoot(run, "03-repositories", AMINA, f"/projects/{PROJECT}?tab=repositories")


# ---------------------------------------------------------------------------------------------------------------
# Act 4: one feature, idea to plan


def act4_requirements(run: Live) -> None:
    """The session's work at requirements (the PRD and the stories: fixture files here), checked by the hub and
    sent to canopy as records."""
    run.act = "4.3"
    run.session("s-amina-1", AMINA)
    show("feature.py next (the stage's work here)", run.feature("next"), 2500)
    for name in ("stories.json", "prd.md"):
        shutil.copy(FIX / name, run.folder() / name)
    (run.folder() / "intake").mkdir(exist_ok=True)
    for path in sorted((FIX / "intake").iterdir()):
        shutil.copy(path, run.folder() / "intake" / path.name)
    show("feature.py prd check", run.script("feature.py", "prd", "check", "--feature", run.key)[1], 1500)
    run.feature("doc", "prd", L["prd"])
    show("next: the records due", run.next(), 5000)
    made = run.rounds()
    show("records sent", [f"[{rid}] {name} -> {answer.splitlines()[-1][:160] if answer else ''}" for rid, name, _, answer in made], 6000)
    show("next: after the records", run.next(), 3500)
    shoot(run, "04-feature-requirements", OLIVER, f"/projects/{PROJECT}/features/{run.key}", "--full")
    shoot(run, "04-my-work-product", OLIVER, "/me")


def act3_github(run: Live) -> None:
    """A planner connects the repository's GitHub (Connectors → Add connection), so a pull request's state reaches
    canopy: by the webhook in production, by the session's own ingest here (demo mode, no network)."""
    run.act = "3.2"
    have = run.person(AMINA, "GET", "/connectors/connections")
    found = [c for c in have if c["provider"] == "github" and c["config"].get("repo") == "inventory"]
    if not found:
        found = [run.person(AMINA, "POST", "/connectors/connections", {
            "provider": "github", "name": "GitHub — example-shop/inventory",
            "config": {"demo": True, "owner": "example-shop", "repo": "inventory"}}, ui="Connectors → Add connection → GitHub")]
    run.state["github_connection"] = found[0]["id"]
    run.save()
    show("github connection", {k: found[0].get(k) for k in ("id", "name", "config", "read_strategy")})


def act4_idea(run: Live) -> None:
    """Oliver (product) records the bet and the idea in canopy; nothing is in a session yet."""
    run.act = "4.1"
    o = LEARN["outcome"]
    outcome = run.person(OLIVER, "POST", "/outcomes", {
        "scope_level": "project", "scope_id": PROJECT, "statement": o["statement"], "metric": o["metric"],
        "unit": o["unit"], "baseline_value": o["baseline"], "target_value": o["target"], "target_date": "2027-03-31"},
        ui="Project → Overview → Outcomes → Add outcome")
    run.state["outcome_id"] = outcome["id"]
    feature = run.person(OLIVER, "POST", f"/projects/{PROJECT}/features", {
        "title": "Stock adjustment export", "idea": "Finance needs a month's stock adjustments as a file",
        "for_whom": "finance analysts closing the month", "why_now": "Month-end close runs two days late since the event stream went live",
        "size": "m", "outcome_id": outcome["id"]},
        ui="Project → Execution → Features → + Idea → Add the idea")
    run.key = feature["key"]
    run.state["feature_id"] = feature["id"]
    run.save()
    show("feature", {k: feature.get(k) for k in ("key", "title", "stage", "state", "size", "outcome_id", "owner_engineer_id")})


def act4_open(run: Live) -> None:
    """Amina's session opens canopy's feature from its key: /deep-context:feature INVENTORY-F1."""
    run.act = "4.2"
    run.session("s-amina-1", AMINA, hooks=False)
    run.said(f"/deep-context:feature {run.key}")
    out = run.step("start", run.cf("start", "--feature", run.key))
    show("canopy_feature.py start", out)
    (read,) = run.printed(out)
    out = run.step("start --answer", run.cf("start", "--feature", run.key, "--answer", run.saved(*read)))
    show("start --answer", out)
    show("next", run.next(), 3000)


def act4_take_on(run: Live) -> None:
    """The session's hooks are on (as in Claude Code with the plugin installed); the user says yes; canopy moves."""
    run.act = "4.2"
    run.session("s-amina-1", AMINA, hooks=True)
    # the gate holds the move while the slot is unfilled, or filled with words the user never said
    out = run.next()
    (name, args), = run.moves(out)
    show("gate, slot unfilled", run.denied(name, args))
    show("gate, words never said", run.denied(name, fill(args, "Sure, go ahead")))
    move_on(run, "Yes, take INVENTORY-F1 on")
    show("next", run.next(), 3500)


def act4_prd_approved(run: Live) -> None:
    """Oliver reads the PRD's version and approves it in canopy (My work → Design docs to approve)."""
    run.act = "4.3"
    doc = the_doc(run, "prd")
    # GAPS.md G-21: canopy knows which features wait on this person; only the plugin's session context reads it
    waits = run.person(OLIVER, "GET", "/lifecycle/summary", ui="no page: only the plugin's get_workspace_context reads it")
    show("features waiting for Oliver, as the API has them", waits.get("waiting_for_you"), 600)
    out = run.person(OLIVER, "POST", f"/docs/{doc['id']}/approve", {"version": doc.get("current_version") or doc.get("version")},
                     ui="My work → Design docs to approve → Approve <version>")
    show("PRD approved", {k: out.get(k) for k in ("id", "title", "review_status", "approved_version", "approved_by_user_id")})
    run.session("s-amina-1", AMINA)
    run.again()
    made = run.rounds()
    show("records sent after the approval", [f"[{rid}] {name}" for rid, name, _, _ in made])
    show("next", run.next(), 3000)
    move_on(run)  # every check met: no word asked
    show("next (design)", run.next(), 3500)


def act4_design(run: Live) -> None:
    """The session's design (fixture files), its records to canopy; the hub names the component canopy lacks."""
    run.act = "4.4"
    run.session("s-amina-1", AMINA)
    for name in ("design.md", "design.json"):
        shutil.copy(FIX / name, run.folder() / name)
    show("feature.py design check", run.script("feature.py", "design", "check", "--feature", run.key)[1], 1500)
    run.feature("doc", "design", L["design"])
    out = run.next()
    show("next: the design's records", out, 6000)
    made = run.rounds()
    show("records sent", [f"[{rid}] {name} -> {answer[-200:]}" for rid, name, _, answer in made], 6000)
    show("next: what waits", run.next(), 4500)
    shoot(run, "04-feature-design-waits", MIRA, f"/projects/{PROJECT}/features/{run.key}")


def act4_design_people(run: Live) -> None:
    """The people's acts at design: the component a person adds, the one-way decision a person accepts (the
    session's own try is refused, and so is a planner's who does not own the work), the design's approval."""
    run.act = "4.4"
    run.session("s-amina-1", AMINA)
    adr = adr_of(run, "Exports read the inventory replica")
    # 1. the session cannot accept a one-way door: canopy refuses its agent token
    text, failed = run.canopy("transition_adr", {"adr_id": adr["id"], "status": "accepted"})
    show("the session tries to accept the one-way decision", {"failed": failed, "answer": text[:600]})
    # 2. a planner outside the initiative's owners is refused too (ownership scopes planning writes)
    out = run.person(INGRID, "PATCH", f"/architecture/adrs/{adr['id']}", {"status": "accepted"}, expect=(403,),
                     ui="Decisions → ADR-0004 → Move to: Accepted → Apply")
    show("Ingrid (architect, not an owner of Delivery Promise) tries", out)
    # 3. Amina adds the component the design names, in the system map
    comp = run.person(AMINA, "POST", "/architecture/components", {
        "project_id": PROJECT, "name": "stock-exports", "kind": "service",
        "description": "Exports of stock adjustments for finance (INVENTORY-F1)"},
        ui="Project → Architecture → Architecture → Add component")
    show("component", {k: comp.get(k) for k in ("id", "name", "kind")})
    # 4. Amina, the initiative's technical owner, accepts the one-way decision in person, in the dashboard
    out = run.person(AMINA, "PATCH", f"/architecture/adrs/{adr['id']}", {"status": "accepted"},
                     ui="Decisions → ADR-0004 → Move to: Accepted → Apply")
    show("ADR-0004", {k: out.get(k) for k in ("number", "title", "status", "reversibility")})
    # 5. Claire, the team's director, approves the design
    doc = the_doc(run, "tech_design")
    out = run.person(CLAIRE, "POST", f"/docs/{doc['id']}/approve", {"version": doc.get("current_version") or doc.get("version")},
                     ui="My work → Design docs to approve → Approve <version>")
    show("design approved", {k: out.get(k) for k in ("id", "title", "review_status", "approved_version")})
    # the session reads canopy again: the component is there, the fitness rule goes, the move is printed
    run.again()
    out = run.next()
    show("next after the people's acts", out, 5000)
    made = run.rounds()
    show("records sent", [f"[{rid}] {name} {json.dumps(args)[:200]}" for rid, name, args, _ in made], 4000)
    show("next", run.next(), 3500)


def act4_to_plan(run: Live) -> None:
    run.act = "4.5"
    run.session("s-amina-1", AMINA)
    # the hub asks once whether the accepted decision should be proposed as a house rule: the user says no for now
    show("rule --no", run.step("rule", run.cf("rule", "--feature", run.key, "--adr", "ADR-0004", "--no")))
    move_on(run)
    show("next (plan)", run.next(), 4500)
    show("feature.py next (plan's work here)", run.feature("next"), 3000)


def act4_plan(run: Live) -> None:
    """The plan: each story's order, size and rigour, said with the user; it goes to canopy as a draft plan."""
    run.act = "4.5"
    run.session("s-amina-1", AMINA)
    for argv in (("story", "S-1", "--estimate", "3", "--unit", "points"),
                 ("story", "S-2", "--after", "S-1", "--estimate", "2", "--unit", "points"),
                 ("profile", "S-2", "--effort", "heavy"), ("plan", "draft")):
        show("feature.py " + " ".join(argv), run.feature(*argv), 1800)
    show("feature.py plan check", run.script("feature.py", "plan", "check", "--feature", run.key)[1], 1500)
    out = run.next()
    show("next: the plan's records", out, 6000)
    made = run.rounds()
    show("records sent", [f"[{rid}] {name} {json.dumps(args)[:260]}" for rid, name, args, _ in made], 6000)
    show("next: what waits", run.next(), 3500)
    plan = plan_of(run)
    show("the draft plan in canopy", {
        "id": plan["id"], "title": plan.get("title"), "status": plan.get("status"),
        "tasks": [{k: t.get(k) for k in ("name", "type", "story_ref", "story_points", "profile")} for t in plan.get("tasks", [])],
        "dependencies": [f"{d['predecessor_id']} → {d['successor_id']} ({d['type']})" for d in plan.get("dependencies") or []]}, 3500)
    shoot(run, "04-draft-plan", AMINA, f"/projects/{PROJECT}?tab=drafts", "--full", f"--click={plan['title']}")
    # GAPS.md G-27: on the project's other draft plan the story selector is as wide as its longest option
    shoot(run, "04-draft-plan-selector", AMINA, f"/projects/{PROJECT}?tab=drafts", "--full",
          "--click=Store inventory rollout")


def act4_finalise(run: Live) -> None:
    """A person finalises the draft plan in canopy (Integrations → Draft plans → Create tasks), delegating the
    stories' tasks to agents. The session's own try is refused: finalising is a person's act."""
    run.act = "4.6"
    run.session("s-amina-1", AMINA)
    plan = plan_of(run)
    text, failed = run.canopy("finalize_draft_plan", {"plan_id": plan["id"]})
    show("the session tries to finalise", {"failed": failed, "answer": text[:900]})
    out = run.person(AMINA, "POST", f"/draft-plans/{plan['id']}/finalize", {"delegate": True, "open_intake": True},
                     ui="Project → Integrations → Draft plans → the plan → Delegate the tasks to agents → Create tasks")
    show("finalised", out, 4000)
    run.again()
    made = run.rounds()
    show("records sent after the finalise", [f"[{rid}] {name} {json.dumps(args)[:200]}" for rid, name, args, _ in made], 3000)
    show("next", run.next(), 4000)


def act4_to_build(run: Live) -> None:
    run.act = "4.6"
    run.session("s-amina-1", AMINA)
    move_on(run, "Yes, start the build of INVENTORY-F1")
    show("next (build)", run.next(), 4500)
    show("the board (the feature's cards)", board(run, ("INVENTORY-14", "INVENTORY-15", "INVENTORY-16")))


def act4_build_start(run: Live) -> None:
    """S-1's build: what the hub says to do here, and what canopy's queue says of the story's card."""
    run.act = "4.6"
    run.session("s-amina-1", AMINA)
    show("feature.py next (build)", run.feature("next"), 5000)
    out = work(run, "start", ok=(0, 1, 2))
    show("work start (the card is in Backlog)", out, 3000)
    if run.printed(out):
        run.go(out)
        show("work start again", work(run, "start", ok=(0, 1, 2)), 3000)
    show("board", board(run, CARDS))


def act5_s1_plan(run: Live) -> None:
    """The check recorded, the pull request's link kept, then the plan to canopy (`submit_plan`): canopy keeps it,
    or asks a person to approve it first (a gate)."""
    run.act = "5.3"
    run.session("s-amina-1", AMINA)
    note = check_note(run, "S-1", "S-1 a month's stock adjustments as CSV", list(CODE)[1:])
    show("feature.py build checked", run.feature("build", "checked", "S-1", "--task", "T-1", "--result", "passed", "--note", note), 900)
    out = work(run, "plan", "--risk", "a month of adjustments is large: the export is bounded by its month",
               "--approach", "A pure function over the month's rows, written as CSV; no query outside the month")
    show("work plan", out, 4000)
    (said,) = run.go(out)
    show("canopy's answer to the plan", said, 2500)
    show("work show", work(run, "show"), 2500)
    show("board", board(run, CARDS))
    shoot(run, "05-decisions-inbox", CLAIRE, "/reviews?tab=decisions")


def act5_s1_handoff(run: Live) -> None:
    """The director approves the agent's plan in canopy (Reviews → the gate); the session waits for the decision,
    claims the build again, records the pull request's link and hands off."""
    run.act = "5.3"
    gate = gate_of(run, "S-1", "build")
    # the requester's own approval is refused: the person whose agent did the work cannot approve it
    out = run.person(AMINA, "POST", f"/gates/{gate}/decide", {"decision": "approve"}, expect=(403, 409),
                     ui="Reviews → Decisions → Approve the plan for INVENTORY-15")
    show("Amina tries to approve their own agent's plan", out)
    out = run.person(CLAIRE, "POST", f"/gates/{gate}/decide",
                     {"decision": "approve", "note": "Bounded by the month: good. Keep the replica read for S-2's check."},
                     ui="Reviews → Decisions → Approve the plan for INVENTORY-15 → Approve")
    show("Claire approves", {k: (out.get("gate") or out).get(k) for k in ("id", "status", "decision", "decided_by_label", "response_note")})
    run.session("s-amina-1", AMINA)
    out = work(run, "gate", "--wait")
    show("work gate --wait", out, 1500)
    if run.printed(out):
        show("the gate's answer", "\n".join(run.go(out)), 1500)
    show("claim again", claim(run), 2500)
    show("feature.py build pushed", run.feature("build", "pushed", "S-1", "--pr", PR1), 900)
    out = work(run, "done", "--attest", "tests-added=done:tests/test_ac_1_1_month_export.py", "--attest", "runbook=n/a:no operational change",
               "--summary", "S-1: a month's stock adjustments as CSV, bounded by the month")
    show("work done", out, 4500)
    (said,) = run.go(out)
    show("canopy's answer to the hand-off", said, 2500)
    show("feature.py build done", run.feature("build", "done", "S-1", ok=(0, 1, 2)), 1500)
    show("board", board(run, CARDS))


def act6_verify(run: Live) -> None:
    """The feature's own verify stage: the lead's session sends what the stories' queue reports did not carry
    (the feature-wide criterion's verdict, the validation report as a document)."""
    run.act = "6.1"
    run.session("s-amina-1", AMINA)
    run.again()
    show("next", run.next(), 3500)
    made = run.rounds()
    show("sent", sent(made), 6000)
    show("next, after", run.next(), 3500)
    show("the feature in canopy", feature_checks(run), 1500)


def act6_to_release(run: Live) -> None:
    """A person moves the feature on to release in canopy (the suite's calls of verify hold no move)."""
    run.act = "6.1"
    out = run.person(OLIVER, "POST", f"/lifecycle/features/{run.key}/advance", {},
                     ui="Feature → Advance to Release", expect=(200, 409, 422))
    show("Oliver: Advance to Release", {"stage": (out.get("feature") or {}).get("stage"), "event": (out.get("event") or {}).get("kind"),
                                        "recorded as not met": [c.get("label") for c in out.get("recorded") or []],
                                        "refusal": out.get("detail")}, 1500)
    show("the feature in canopy", feature_checks(run), 2500)


def act6_learn(run: Live) -> None:
    """Learn with the hub: the outcome's value as the user observed it, the trace, the lessons the user keeps, the
    feature's record; then what goes to canopy (`finish`), and the knowledge index (`index`)."""
    run.act = "6.3"
    run.session("s-amina-1", AMINA)
    item = LEARN["outcome"]
    run.said(item["words"])
    show("feature.py learn outcome", run.feature("learn", "outcome", "--value", str(item["value"]), "--check-at", item["check_at"], "--by", item["words"]), 1200)
    show("feature.py learn trace", run.feature("learn", "trace"), 1800)
    show("feature.py learn lessons (drafted)", run.feature("learn", "lessons"), 1500)
    for lesson in LEARN["lessons"]:
        run.feature("learn", "lessons", "--add", lesson["text"], "--about", lesson["about"])
        kept = json.loads((run.folder() / "lessons.json").read_text(encoding="utf-8"))["lessons"][-1]
        run.said(lesson["words"])
        show(f"feature.py learn lesson {kept['id']} --yes", run.feature(
            "learn", "lesson", kept["id"], "--yes", "--by", lesson["words"],
            *(["--component", lesson["component"]] if lesson.get("component") else [])), 700)
    show("feature.py learn handed", run.feature("learn", "handed"), 1200)
    show("knowledge.py learned", run.step("knowledge.py learned", run.script("knowledge.py", "learned", str(run.folder() / "learned.json"))), 1200)
    show("feature.py learn record", run.feature("learn", "record"), 1200)
    show("feature.py doc record", run.feature("doc", "record", L["record"]), 600)
    said: list[str] = []
    for _ in range(4):
        code, out = run.cf("finish", "--feature", run.key)
        if not run.batch(out):
            show(f"finish: nothing more (exit {code})", out, 900)
            break
        show("canopy_feature.py finish", out, 3500)
        said += run.go(out)
    show("canopy's answers", "\n".join(said), 4000)
    show("the feature in canopy", feature_checks(run), 1500)


def act6_index(run: Live) -> None:
    """The knowledge index: titles and links of what the suite knows, pushed to canopy (never a rule's text)."""
    run.act = "6.4"
    run.session("s-amina-1", AMINA)
    out = run.step("index", run.cf("index", "--feature", run.key), ok=(0, 1, 2))
    show("canopy_feature.py index", out, 3500)
    if run.printed(out):
        show("canopy's answers", "\n".join(run.go(out)), 2500)
        show("index again", run.step("index", run.cf("index", "--feature", run.key), ok=(0, 1, 2)), 900)
    for who in (AMINA, YARA):
        got = run.person(who, "GET", "/knowledge", params={"project_id": PROJECT}, expect=(200, 403, 404))
        rows = got.get("entries") or got.get("items") or []
        show(f"canopy's knowledge index for INVENTORY, as {who.split('@')[0]}", {"count": len(rows), "kinds": sorted({r.get('kind') for r in rows}),
             "titles": [r.get("title") for r in rows][:6], "summary": got.get("summary")}, 1500)


def act6_people(run: Live) -> None:
    """The people's acts at learn: the manager holds the retrospective, a planner accepts the lesson as a delivery
    rule, the outcome's owner gives no verdict yet (the check date is set)."""
    run.act = "6.4"
    retro = run.person(HANA, "POST", f"/projects/{PROJECT}/retrospectives",
                       {"kind": "project_retro", "title": "INVENTORY-F1 Stock adjustment export: retrospective"},
                       ui="Project → Governance → Retros → New retrospective", expect=(200, 201, 403, 422))
    show("Hana: a retrospective", {k: retro.get(k) for k in ("id", "kind", "title", "status", "code", "message", "detail")}, 900)
    if retro.get("body"):
        show("its seeded body (first lines)", "\n".join(str(retro["body"]).splitlines()[:28]), 2500)
    shoot(run, "06-retro", HANA, f"/projects/{PROJECT}?tab=retros", "--full", f"--click={retro.get('title')}")
    proposals = run.person(AMINA, "GET", "/proposals", params={"scope_level": "project", "scope_id": PROJECT, "status": "open"}, expect=(200, 422))
    rows = proposals if isinstance(proposals, list) else proposals.get("items") or []
    mine = [p for p in rows if p.get("origin") == "learning-suite"]
    show("open proposals from the suite", [(p.get("id"), p.get("title"), p.get("status")) for p in mine][:5])
    for p in mine:
        shoot(run, "06-rule-proposal", AMINA, f"/reviews/{p['id']}", "--full")
        done = run.person(AMINA, "POST", f"/proposals/{p['id']}/apply", None,
                          ui="Reviews → Changes → INVENTORY-F1: delivery rules from its lessons → Apply 1 change",
                          expect=(200, 403, 409, 422))
        show("Amina applies it", {"applied": done.get("applied"), "skipped": done.get("skipped"),
                                  "status": (done.get("proposal") or {}).get("status"), "refusal": done.get("detail")}, 700)
    rules = run.person(AMINA, "GET", "/rules", params={"scope_level": "project", "scope_id": PROJECT}, expect=(200, 422))
    rows = rules if isinstance(rules, list) else rules.get("items") or []
    show("INVENTORY's delivery rules", [(r.get("key"), r.get("kind"), r.get("title")) for r in rows][:8])


# ---------------------------------------------------------------------------------------------------------------
# Act 5: the stories, through canopy's queue


def try_claim(run: Live, story: str, stage: str) -> tuple[bool, str]:
    """`work start`: canopy's queue read, then the claim where canopy gives one (True), or why it gives none."""
    out = work(run, "start", story=story, stage=stage, ok=(0, 1, 2))
    if run.printed(out) and [name for name, _ in run.printed(out)] != ["claim_work"]:
        run.go(out)
        out = work(run, "start", story=story, stage=stage, ok=(0, 1, 2))
    if [name for name, _ in run.printed(out)] != ["claim_work"]:
        return False, out
    (said,) = run.go(out)
    return True, said


def act5_s1_ready(run: Live) -> None:
    """A person pulls the story into Ready. The session asks for the build's claim: canopy gives none, because the
    team runs sprints and the story is in none yet."""
    run.act = "5.1"
    out = run.person(AMINA, "POST", f"/tasks/{task_of(run, 'S-1')}/move", {"to_status": "Ready"},
                     ui="Project → Execution → Board → INVENTORY-15 → Move to… Ready")
    show("moved to Ready", {"changed": out.get("changed"), "status": out["task"]["status"]})
    run.session("s-amina-1", AMINA)
    # the hub read the queue a moment ago and keeps that read for ten minutes: the read is made again by hand
    run.through("get_task_execution", {"task_id": task_of(run, "S-1")})
    given, said = try_claim(run, "S-1", "build")
    show("work start --stage build" + ("" if not given else " (claimed)"), said, 1800)
    if given:
        raise StepError("the claim was given before the sprint: the sprint step is not needed any more")


def act5_s1_sprint(run: Live) -> None:
    """The team's manager adds the feature's stories to the active sprint; then the claim is given."""
    run.act = "5.1"
    sprints = run.person(HANA, "GET", f"/teams/{TEAM}/sprints")
    active = next(s for s in sprints if s["state"] == "active")
    out = run.person(HANA, "POST", f"/sprints/{active['id']}/tasks",
                     {"task_ids": [task_of(run, "S-1"), task_of(run, "S-2")]},
                     ui="Team → Sprints → Add, on each story in the backlog")
    show("added to the sprint", {"sprint": active["name"], "answer": {k: out.get(k) for k in list(out)[:6]} if isinstance(out, dict) else out}, 900)
    shoot(run, "05-sprint", HANA, f"/teams/{TEAM}?tab=sprints", "--full")
    run.session("s-amina-1", AMINA)
    run.through("get_task_execution", {"task_id": task_of(run, "S-1")})
    given, said = try_claim(run, "S-1", "build")
    show("claim", said, 3500)
    if not given:
        raise StepError(f"no claim: {said[-1200:]}")
    brief = run.folder() / "queue" / "S-1-build-brief.md"
    show("canopy's brief (start)", brief.read_text()[:3000] if brief.is_file() else "no brief file", 3100)
    shoot(run, "05-board-claimed", AMINA, f"/projects/{PROJECT}?tab=board")


def plan_task(run: Live, story: str, paths: list[str], tests: list[str]) -> None:
    """The story's task in plan.json as the session completes it at the plan: the paths it touches and the tests
    it adds, each a full node id named for its criterion (templates/feature-files.md)."""
    place = run.folder() / "plan.json"
    plan = json.loads(place.read_text())
    for task in plan["tasks"]:
        if task["story"] == story:
            task["paths"], task["tests"] = paths, tests
    place.write_text(json.dumps(plan, indent=1) + "\n")


def write_files(run: Live, files: dict[str, str]) -> None:
    for name, text in files.items():
        (run.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (run.repo / name).write_text(text, encoding="utf-8")


def act5_s1_code(run: Live) -> None:
    """The build itself, as the hub's steps say: pushes allowed by the user, the story's branch, the code and its
    tests named for their criterion, the tests run in the session (the hub's hook records each run), the check."""
    run.act = "5.2"
    run.session("s-amina-1", AMINA)
    run.said("Yes, you may push each story's branch and open it as a draft pull request")
    show("feature.py build allow-push", run.feature("build", "allow-push", "--by", "Amina Diallo"), 800)
    plan_task(run, "S-1", list(CODE), [f"{T1}::test_ac_1_1_one_row_per_adjustment_of_the_month",
                                       f"{T1}::test_ac_1_1_other_months_are_left_out",
                                       f"{T1}::test_ac_1_1_a_month_is_a_year_and_a_month"])
    show("feature.py build start S-1", run.feature("build", "start", "S-1"), 1200)
    run.git("switch", "-c", branch_of(run, "S-1"), "main")  # the command `build start` printed
    write_files(run, CODE)
    run.git("add", "-A")
    run.git("commit", "-q", "-m", "S-1 AC-1.1: a month's stock adjustments as CSV (INVENTORY-15)")
    show("the story's tests", tests_run(run, run.repo, T1)[-500:])


def pull_request_files(run: Live, folder: Path, story: str, number: int, title: str, body: str) -> None:
    """The pull request as GitHub would answer the reads `dossier.py start` prints, written from the story's own
    commits: there is no GitHub repository (README.md, what is stood in)."""
    branch = branch_of(run, story)
    base, head = run.git("merge-base", "main", branch).strip(), run.git("rev-parse", branch).strip()
    diff = run.git("diff", f"{base}..{head}") + "\n"
    files = []
    for block in (b for b in re.split(r"(?m)^(?=diff --git )", diff) if b.strip()):
        name = re.match(r"diff --git a/(.+?) b/(.+)", block)
        patch = block[block.index("@@"):] if "@@" in block else ""
        lines = patch.splitlines()
        files.append({"filename": name.group(2) if name else "", "patch": patch,
                      "status": "added" if "new file mode" in block else "modified",
                      "additions": sum(line.startswith("+") for line in lines),
                      "deletions": sum(line.startswith("-") for line in lines)})
    commits = [{"sha": sha, "author": {"login": "amina-diallo"}, "commit": {
        "message": run.git("show", "-s", "--format=%B", sha).strip(),
        "author": {"name": "Amina Diallo", "date": run.git("show", "-s", "--format=%cI", sha).strip()}}}
        for sha in run.git("rev-list", "--reverse", f"{base}..{head}").split()]
    pull = {"number": number, "title": title, "body": body, "state": "open", "draft": True,
            "html_url": f"https://github.com/{run.slug}/pull/{number}", "user": {"login": "amina-diallo"},
            "head": {"ref": branch, "sha": head}, "base": {"ref": "main", "sha": base, "repo": {"full_name": run.slug}},
            "changed_files": len(files), "additions": sum(f["additions"] for f in files),
            "deletions": sum(f["deletions"] for f in files),
            "created_at": commits[0]["commit"]["author"]["date"], "updated_at": commits[-1]["commit"]["author"]["date"]}
    for name, data in (("pr.json", pull), ("pr-files-1.json", files), ("pr-commits.json", commits),
                       ("pr-comments.json", []), ("pr-reviews.json", []), ("pr-issue-comments.json", [])):
        (folder / name).write_text(json.dumps(data), encoding="utf-8")
    (folder / "change.diff").write_text(diff, encoding="utf-8")


def hub_tool(run: Live, name: str, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    """One of the hub's scripts that takes its cache as an option and no --root-dir (dossier.py, plan.py, store.py)."""
    code, out = run.run([sys.executable, "-B", str(SCRIPTS / name), *args])
    run.log("hub", f"{name} {' '.join(args)}", out, exit=code)
    return run.step(f"{name} {' '.join(args[:3])}", (code, out), ok)


BLIND_SKIP = "no second model runs in this driver"
OFFLINE = {"known": "no knowledge store in this run", "rules": "no knowledge store in this run",
           "crawl": "no connected systems in this run", "research": "no connected systems in this run",
           "dossier": "no connected systems in this run"}


def deep_review(run: Live, story: str, number: int, key: str, about: str) -> str:
    """The story's deep review, made by the suite's own scripts from `dossier.py start` to `finish` (its
    protocol/review.md): the pull request read, its history and the code around it, the criteria's coverage from the
    tests' run, each kit's pass, the holistic review, the verifier's verdicts, the comments' edit, the page. The
    reviewers' own files are fixture/reviews/ (no model runs), and the phases that read Drive or a connector are
    skipped with their reason, which the page lists. Returns the review's id."""
    named = story.lower().replace("-", "")
    started = hub_tool(run, "store.py", "--cache", str(run.cache), "run", "start", "--kind", "review", "--target",
                       f"github:{run.slug}#{number}", "--title", f"Deep review of {story}", "--root-dir", str(run.repo))
    rid = str(json.loads(next(line for line in started.splitlines() if line.startswith("{")))["run"])
    out = hub_tool(run, "dossier.py", "start", f"https://github.com/{run.slug}/pull/{number}", "--root-dir",
                   str(run.repo), "--about", f"{run.key} {story}: {about}", "--feature", run.key, "--story", story,
                   "--run", rid)
    show("dossier.py start", out, 1200)
    review = re.search(r"(?m)^review (\S+):", out)
    if review is None:
        raise StepError(f"dossier.py start named no review: {out[:600]}")
    rev, folder = review.group(1), run.cache / "reviews" / review.group(1)
    pull_request_files(run, folder, story, number, f"{key}: {about}", f"Part of {run.key}, story {story}.")
    show("dossier.py change", hub_tool(run, "dossier.py", "change", rev), 700)

    def closed(phase: str) -> bool:
        kept = json.loads((folder / "review.json").read_text(encoding="utf-8"))["phases"]
        return (kept.get(phase) or {}).get("state") in ("done", "skipped")

    for phase in ("known", "rules", "history", "code", "crawl", "research", "dossier"):
        if closed(phase):
            continue
        if phase == "known":
            hub_tool(run, "dossier.py", "known", rev, "--none", OFFLINE[phase])
        elif phase in OFFLINE:
            hub_tool(run, "dossier.py", "skip", rev, phase, "--reason", OFFLINE[phase])
        else:
            hub_tool(run, "dossier.py", phase, rev)
    results = run.place / f"tests-{named}.txt"
    results.write_text(run.run([sys.executable, "-B", "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider"], cwd=run.repo)[1],
                       encoding="utf-8")
    show("feature.py coverage", run.feature("coverage", story, "--results", str(results)), 900)
    show("dossier.py route", hub_tool(run, "dossier.py", "route", rev), 900)
    for packet in sorted((folder / "packets").glob("*.json")):
        if packet.stem == "index":
            continue
        asked = json.loads(packet.read_text(encoding="utf-8"))
        mine = REVIEWS / f"{named}-{packet.stem}.json"
        said = json.loads(mine.read_text(encoding="utf-8")) if mine.exists() else {"findings": [], "sound": [], "not_checked": []}
        raised = {finding["check"] for finding in said["findings"]}
        saved = {"cards_run": asked["cards_run"], "items": [], **said, "checks": [
            {"card": check["card"], "id": check["id"], "rating": "finding" if check["id"] in raised else "ok"}
            for check in asked["checks"] if check in asked["key_checks"] or check["id"] in raised]}
        file = run.place / f"pass-{named}-{packet.stem}.json"
        file.write_text(json.dumps(saved), encoding="utf-8")
        code, told = run.run([sys.executable, "-B", str(SCRIPTS / "plan.py"), "save-pass", str(folder), packet.stem],
                             stdin=file.read_text(encoding="utf-8"))
        run.log("hub", f"plan.py save-pass {packet.stem}", told, exit=code)
        show(f"the {packet.stem} pass", run.step("save-pass", (code, told)), 500)
        hub_tool(run, "plan.py", "check-pass", str(folder), packet.stem)
    hub_tool(run, "dossier.py", "kits", rev)
    shutil.copy(REVIEWS / f"{named}-holistic.json", folder / "holistic.json")
    show("dossier.py check-review", hub_tool(run, "dossier.py", "check-review", rev), 700)
    if not closed("blind"):  # heavy asks for it, on another model; the page and canopy's provenance say it was skipped
        hub_tool(run, "dossier.py", "skip", rev, "blind", "--reason", BLIND_SKIP)
    for phase, command, check in (("edit", "edit", "check-edits"), ("verify", "verify", "check-verify")):
        if closed(phase):
            continue
        show(f"dossier.py {command}", hub_tool(run, "dossier.py", command, rev), 700)
        if closed(phase):
            continue
        shutil.copy(REVIEWS / f"{named}-{'edits' if phase == 'edit' else 'verify'}.json",
                    folder / ("edits.json" if phase == "edit" else "verify.json"))
        show(f"dossier.py {check}", hub_tool(run, "dossier.py", check, rev), 700)
    show("dossier.py finish", hub_tool(run, "dossier.py", "finish", rev), 1800)
    return rev


def review(run: Live, story: str, number: int, key: str, about: str) -> None:
    """A story's review: another claim, in a second session of the same person (the suite's one-person preset)."""
    run.session("s-amina-2", AMINA)
    show("claim (reviewer)", claim(run, story, "review"), 2500)
    show(f"feature.py review start {story}", run.feature("review", "start", story), 3500)
    deep_review(run, story, number, key, about)
    show(f"feature.py review done {story}", run.feature(
        "review", "done", story, "--page", L["page"].replace("s-1", story.lower())), 1800)
    out = work(run, "done", story=story, stage="review")
    show("work done --stage review", out, 4000)
    show("canopy's answers", "\n".join(run.go(out)), 2500)
    if "submit_review" not in out:  # the page first, the review after it
        more = work(run, "done", story=story, stage="review", ok=(0, 1, 2))
        if run.printed(more):
            show("work done --stage review (the review itself)", more, 3500)
            show("canopy's answers", "\n".join(run.go(more)), 2500)
    show("board", board(run, CARDS))


def act5_s1_review(run: Live) -> None:
    run.act = "5.4"
    review(run, "S-1", 101, "INVENTORY-15", "Export a month's stock adjustments as CSV")


def verify(run: Live, story: str, proof: str, reread_feature: bool = False) -> None:
    """A story's verify: QA's claim, in a third session; the hub's steps, then the QA report to canopy."""
    run.session("s-amina-3", AMINA)
    if not run.state.get("recipe"):
        run.said("Yes, that run recipe is right: confirm it")
        show("feature.py env confirm", run.feature("env", "confirm", "--by", "Amina Diallo", "--file", str(FIX / "recipe.json")), 900)
        run.state["recipe"] = True
        run.save()
    run.git("switch", "-q", branch_of(run, story))
    show("claim (qa)", claim(run, story, "verify"), 2500)
    verify_run(run, story, proof, reread_feature)
    out = work(run, "done", story=story, stage="verify")
    show("work done --stage verify", out, 3000)
    show("canopy's answers", "\n".join(run.go(out)), 2500)
    show("board", board(run, CARDS))


def act5_s1_verify(run: Live) -> None:
    run.act = "5.5"
    verify(run, "S-1", export_proof(run))
    shoot(run, "05-signoff-gate", OLIVER, f"/reviews/gates/{gate_of(run, 'S-1', 'verify')}", "--full")


def signoff(run: Live, story: str, key: str, note: str) -> None:
    gate = gate_of(run, story, "verify")
    may = {who.split("@")[0]: bool((run.person(who, "GET", f"/gates/{gate}").get("gate") or {}).get("may_decide"))
           for who in (AMINA, YARA, HANA, OLIVER, CLAIRE)}
    show("who may sign off", may)
    out = run.person(OLIVER, "POST", f"/gates/{gate}/decide", {"decision": "approve", "note": note},
                     ui=f"Reviews → Decisions → Sign-off: {key} → Approve")
    g = out.get("gate") or out
    show("Oliver signs off", {k: g.get(k) for k in ("id", "kind", "status", "decision", "waiting_for_evidence")})
    show("the story's card", task_state(run, story))


def pull_request(run: Live, story: str, number: int, url: str, title: str, approved: bool = True) -> str:
    """What GitHub tells canopy of the pull request once a person merges it (in production its webhook; here the
    session passes on what it read: ingest_github_pull_requests). Neither the suite nor canopy ever merges."""
    head = run.git("rev-parse", branch_of(run, story)).strip()
    text, failed = run.canopy("ingest_github_pull_requests", {"connection_id": run.state["github_connection"], "pull_requests": [{
        "number": number, "title": title, "state": "closed", "url": url, "author": "amina-diallo",
        "branch": branch_of(run, story), "head_sha": head, "merged": True,
        "merged_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "merged_by": "amina-diallo",
        "review_decision": "approved" if approved else None, "approved_by": ["jakub-novak"] if approved else [],
        "checks_state": "passing"}]})
    if failed:
        raise StepError(f"ingest: {text[:800]}")
    return text


def act5_s1_done(run: Live) -> None:
    """The product owner signs the story off; canopy moves it to Done once it sees the pull request merged (a
    second engineer approved it in GitHub, where branch protection asks for that)."""
    run.act = "5.6"
    signoff(run, "S-1", "INVENTORY-15", "Finance tried the March export: it reconciles.")
    shoot(run, "05-signoff-approved", OLIVER, f"/reviews/gates/{gate_of(run, 'S-1', 'verify')}")
    shoot(run, "05-board-signed-off", OLIVER, f"/projects/{PROJECT}?tab=board", "--right")
    run.session("s-amina-1", AMINA)
    run.git("switch", "-q", "main")
    run.git("merge", "-q", "--no-ff", "-m", "Merge pull request #101: INVENTORY-15 export a month's stock adjustments", branch_of(run, "S-1"))
    show("the merge reaches canopy", pull_request(run, "S-1", 101, PR1, "INVENTORY-15: Export a month's stock adjustments as CSV"), 500)
    show("the story's card", task_state(run, "S-1"))
    show("board", board(run, CARDS))


STUB = '''"""Who may export stock adjustments (INVENTORY-F1, S-2): not written yet."""


class Forbidden(Exception):
    status = 403


def export_for(user, adjustments, month):
    raise NotImplementedError
'''


def act5_s2_build(run: Live) -> None:
    """S-2 has its own profile (heavy: it guards who may export). At heavy the tests come first and are seen
    failing, and the check is the house-checker subagent's, never the session's own."""
    run.act = "5.7"
    out = run.person(AMINA, "POST", f"/tasks/{task_of(run, 'S-2')}/move", {"to_status": "Ready"},
                     ui="Project → Execution → Board → INVENTORY-16 → Move to… Ready")
    show("moved to Ready", {"changed": out.get("changed"), "status": out["task"]["status"]})
    run.session("s-amina-1", AMINA)
    show("claim", claim(run, "S-2", "build"), 2500)
    show("the levels canopy resolves for S-2's task", run.levels(task_of(run, "S-2")), 1200)
    plan_task(run, "S-2", list(CODE2), [f"{T2}::test_ac_2_1_outside_finance_gets_403_and_nothing", f"{T2}::test_ac_2_1_finance_may_export"])
    start = run.feature("build", "start", "S-2")
    show("feature.py build start S-2", start, 1500)
    base = re.search(r"switch -c \S+ (\S+)", start)
    run.git("switch", "-c", branch_of(run, "S-2"), base.group(1) if base else "main")
    write_files(run, {T2: CODE2[T2], "exports/access.py": STUB})
    show("the tests, before the code (they fail)", tests_run(run, run.repo, T2, fail_ok=True)[-600:])
    write_files(run, CODE2)
    run.git("add", "-A")
    run.git("commit", "-q", "-m", "S-2 AC-2.1: only finance may export (INVENTORY-16)")
    show("the tests, with the code (they pass)", tests_run(run, run.repo, T2)[-400:])
    out = work(run, "plan", "--change-class", "security_boundary", "--risk", "a role check in the export, not at the gateway",
               "--approach", "The export refuses a caller without the finance role before it reads a row", story="S-2")
    show("work plan", out, 2500)
    show("canopy's answer to the plan", "\n".join(run.go(out)), 2500)
    shoot(run, "05-plan-gate", CLAIRE, f"/reviews/gates/{gate_of(run, 'S-2', 'build')}", "--full")


def act5_s2_handoff(run: Live) -> None:
    """The director approves S-2's plan with a condition (a security boundary: canopy asks a person whatever the
    project's record); the session records the check, the pull request, and hands off."""
    run.act = "5.7"
    gate = gate_of(run, "S-2", "build")
    out = run.person(CLAIRE, "POST", f"/gates/{gate}/decide",
                     {"decision": "approve_with_conditions", "note": "Approve; log each refused export for audit."},
                     ui="Reviews → Decisions → Approve the plan for INVENTORY-16 → Approve with conditions")
    g = out.get("gate") or out
    show("Claire approves with a condition", {k: g.get(k) for k in ("id", "status", "decision", "response_note")})
    run.session("s-amina-1", AMINA)
    out = work(run, "gate", "--wait", story="S-2")
    if run.printed(out):
        show("the gate's answer", "\n".join(run.go(out)), 1800)
    show("claim again", claim(run, "S-2", "build"), 2500)
    checker_stopped(run)
    note = check_note(run, "S-2", "S-2 only finance may export", list(CODE2))
    show("feature.py build checked", run.feature("build", "checked", "S-2", "--task", "T-2", "--result", "passed", "--note", note), 1500)
    show("feature.py build pushed", run.feature("build", "pushed", "S-2", "--pr", PR2), 900)
    out = work(run, "done", "--attest", f"tests-added=done:{T2}", "--attest", "runbook=n/a:no operational change",
               "--summary", "S-2: the export refuses a caller outside finance with 403", story="S-2")
    show("work done", out, 3500)
    show("canopy's answer to the hand-off", "\n".join(run.go(out)), 2500)
    show("feature.py build done", run.feature("build", "done", "S-2", ok=(0, 1, 2)), 1500)
    show("board", board(run, CARDS))


def verify_run(run: Live, story: str, proof: str, reread_feature: bool = False) -> None:
    """The story's verify as the QA session makes it (protocol/feature.md section 8), each step in order: where it
    runs, the validation plan (its cases' steps and results are the session's own words, stood in here), the user's
    yes to starting the application, the run with a piece of evidence and a result per case, the report."""
    show("feature.py verify where", run.feature("verify", "where", story), 1500)
    place = run.folder() / "validation-plan.json"
    show("feature.py vplan draft", run.feature("vplan", "draft", story), 1500)
    plan = json.loads(place.read_text())
    for case in plan["cases"]:
        case["steps"] = case.get("steps") or [f"run the export as the {case.get('aim') or 'main'} case says"]
        case["expect"] = case.get("expect") or "the answer is as the criterion says"
    if not plan.get("regression"):
        plan["cases"].append({"id": f"V-{len(plan['cases']) + 1}", "criteria": [], "story": story, "aim": "regression",
                              "kind": "api", "how": "http", "given": "", "steps": ["GET /stock-adjustments"],
                              "expect": "the list answers 200 as before", "evidence": ["http"]})
        plan["regression"] = [plan["cases"][-1]["id"]]
    place.write_text(json.dumps(plan))
    show("feature.py vplan check", run.feature("vplan", "check", story), 1200)
    run.said("Yes, start the application locally for the verify run")
    run.feature("verify", "allow", story, "--by", "Amina Diallo")
    show("feature.py verify start", run.feature("verify", "start", story), 2500)
    here = sorted((run.folder() / "runs").glob("run-*"), key=lambda p: int(p.name.split("-")[1]))[-1]
    validate(run, "up", "--run", str(here), "--target", "local", "--kind", "processes", "--start", "true", "--health", "cmd:true")
    validate(run, "health", "--run", str(here), "--wait", "5")
    for case in json.loads((here / "plan.json").read_text())["cases"]:
        file = run.place / "notes" / f"{here.name}-{case['id']}.txt"
        file.parent.mkdir(exist_ok=True)
        file.write_text(proof, encoding="utf-8")
        validate(run, "evidence", "--run", str(here), "--case", case["id"], "--file", str(file), "--kind", "log")
        validate(run, "result", "--run", str(here), "--case", case["id"], "--status", "passed", "--note", "")
    validate(run, "index", "--run", str(here))
    show("feature.py verify result", run.feature("verify", "result"), 1500)
    code, out = run.script("feature.py", "verify", "report", "--feature", run.key)
    run.log("hub", "feature.py verify report", out, code=code)
    if code and reread_feature:  # GAPS.md G-13: the refusal names the other story; the feature read again lets it go
        show(f"feature.py verify report (exit {code})", out, 900)
        run.again()
        run.next()
        out = run.feature("verify", "report")
    elif code:
        raise StepError(f"verify report (exit {code}): {out[-1500:]}")
    show("feature.py verify report", out, 1200)
    run.feature("verify", "uploaded", "--report", L["report"], "--evidence", L["evidence"])
    validate(run, "down", "--run", str(here))


def act5_second_person(run: Live) -> None:
    """What a second person gets, on a machine of their own. Yara (the project's owner) opens the feature with the
    suite: it takes the story over from canopy's records and prints the review's claim, which is not made here.
    Jakub (an architect of the same team, no seat on the project) claims the review with canopy's plugin alone: the
    column's "Who may claim" lets a contributor, and Jakub gives it back. The story is where it was after both."""
    run.act = "5.8"
    yara = machine(run, "yara")
    yara.act = run.act
    try:
        yara.session("s-yara-1", YARA)
        show("Yara's handshake: canopy's rights for Yara", rights_kept(yara))
        yara.said(f"/deep-context:feature {run.key}")
        out = yara.step("start", yara.cf("start", "--feature", run.key))
        (read,) = yara.printed(out)
        show("Yara: start", yara.step("start --answer", yara.cf("start", "--feature", run.key, "--answer", yara.saved(*read)), ok=(0, 1, 2)), 2500)
        out = yara.next()
        for _ in range(3):  # the stories' own records are read first, then the stories are taken over
            if "get_task_execution" not in out:
                break
            yara.recorded(out)
            out = yara.next()
        show("Yara: next, once its reads are made", out, 2500)
        code, out = yara.cf("work", "start", "--feature", run.key, "--story", "S-2", "--stage", "review")
        yara.log("hub", "canopy_feature.py work start --story S-2 --stage review", out, code=code)
        for _ in range(2):  # canopy's queue is read first, then the claim is printed
            if code or "get_task_execution" not in out:
                break
            yara.recorded(out)
            code, out = yara.cf("work", "start", "--feature", run.key, "--story", "S-2", "--stage", "review")
            yara.log("hub", "canopy_feature.py work start --story S-2 --stage review", out, code=code)
        show(f"Yara: work start --story S-2 --stage review (exit {code})", out, 1500)
        show("Yara's folder of the feature", sorted(p.name for p in yara.folder().iterdir()))
    finally:
        yara.close()
    jakub = machine(run, "jakub")
    jakub.act = run.act
    try:
        jakub.session("s-jakub-1", JAKUB)
        show("Jakub's handshake: canopy's rights for Jakub", rights_kept(jakub))
        got = jakub.through("claim_work", {"task_id": task_of(run, "S-2"), "role": "reviewer"})
        show("Jakub: claim_work (reviewer), with canopy's plugin", got, 1200)
        claim_id = (answer_json(got).get("claim") or {}).get("id")
        if claim_id:
            back = jakub.through("release_work", {"claim_id": int(claim_id), "reason": "released",
                                                  "note": "Not started: the lead's second session takes the review"})
            show("Jakub gives it back", back, 700)
    finally:
        jakub.close()


def variation_planner_review(run: Live) -> None:
    """Not part of the main line: a planner of the project (Claire, the director) reviews S-2 from a second machine
    with canopy's plugin. canopy takes it ("a different person"); the suite's own record of the story then stays
    behind (GAPS.md G-03). It stands in for act5_s2_review."""
    run.act = "5.8"
    claire = machine(run, "claire")
    claire.act = run.act
    try:
        claire.session("s-claire-1", CLAIRE)
        got = answer_json(claire.through("claim_work", {"task_id": task_of(run, "S-2"), "role": "reviewer"}))
        show("Claire: claim_work (reviewer)", {k: (got.get("claim") or {}).get(k) for k in ("id", "role", "stage", "session_ref")})
        got = answer_json(claire.through("submit_review", {
            "claim_id": int(got["claim"]["id"]), "kind": "review", "verdict": "pass",
            "body": "S-2 reviewed by a second person: the role check runs before any row is read.",
            "checked": ["AC-2.1", "ADR-0004", "exports/access.py", T2],
            "findings": [{"path": "exports/access.py", "line": 18, "severity": "minor",
                          "note": "Log each refused export for audit, as the plan's approval asked"}]}))
        show("Claire: submit_review", {"claim": (got.get("claim") or {}).get("outcome"), "evaluation": (got.get("evaluation") or {}).get("target")})
    finally:
        claire.close()


def act5_s2_review(run: Live) -> None:
    run.act = "5.9"
    review(run, "S-2", 102, "INVENTORY-16", "Only finance may export")


def act5_s2_verify(run: Live) -> None:
    run.act = "5.9"
    verify(run, "S-2", access_proof(run), reread_feature=True)


def act5_s2_done(run: Live) -> None:
    run.act = "5.9"
    signoff(run, "S-2", "INVENTORY-16", "A warehouse account gets 403; finance gets the file.")
    run.session("s-amina-1", AMINA)
    run.git("switch", "-q", "main")
    run.git("merge", "-q", "--no-ff", "-m", "Merge pull request #102: INVENTORY-16 only finance may export", branch_of(run, "S-2"))
    show("the merge reaches canopy", pull_request(run, "S-2", 102, PR2, "INVENTORY-16: Only finance may export"), 500)
    show("the story's card", task_state(run, "S-2"))
    show("board", board(run, CARDS))
    show("the feature in canopy", feature_checks(run), 1500)
    shoot(run, "05-board-done", AMINA, f"/projects/{PROJECT}?tab=board", "--right")


def variation_unapproved_merge(run: Live) -> None:
    """Not part of the main line: a planner adds a blocking "the pull request is approved" check to Done, the
    product owner signs S-2 off, and the merge reaches canopy with no approval on the pull request. The card goes
    to Done all the same (GAPS.md G-07). It stands in for act5_s2_done."""
    run.act = "5.9"
    policy = run.person(AMINA, "GET", f"/projects/{PROJECT}/workflow/policy")
    document = {c["status"]: c["policy"] for c in policy["columns"] if c.get("policy")}
    document["Done"]["enter"]["checks"].append({"check": "pr_approved", "enforcement": "block"})
    run.person(AMINA, "PUT", f"/projects/{PROJECT}/workflow/policy", {"policies": document},
               ui="Project → Execution → Agents → Pipeline → Done → Edit")
    after = run.person(AMINA, "GET", f"/projects/{PROJECT}/workflow/policy")
    show("Done's entry checks now", next(c for c in after["columns"] if c["status"] == "Done")["policy"]["enter"]["checks"], 600)
    signoff(run, "S-2", "INVENTORY-16", "A warehouse account gets 403; finance gets the file.")
    run.session("s-amina-1", AMINA)
    run.git("switch", "-q", "main")
    run.git("merge", "-q", "--no-ff", "-m", "Merge pull request #102: INVENTORY-16 only finance may export", branch_of(run, "S-2"))
    show("the merge reaches canopy, with no approval on the pull request",
         pull_request(run, "S-2", 102, PR2, "INVENTORY-16: Only finance may export", approved=False), 500)
    show("the story's card", task_state(run, "S-2"))
    trail = run.person(AMINA, "GET", f"/tasks/{task_of(run, 'S-2')}/execution")
    show("what canopy recorded of it", [f"{e.get('kind')}: {json.dumps(e.get('data') or {}, sort_keys=True)}"
                                        for e in (trail.get("events") or [])][-4:], 900)
    alerts = run.person(AMINA, "GET", f"/projects/{PROJECT}/alerts",
                        ui="Project → Overview → the alerts")
    show("the project's alerts about it", [a.get("message") for a in (alerts.get("alerts") if isinstance(alerts, dict)
                                           else alerts) if a.get("kind") == "merged_ahead_of_stage"], 900)
    show("board", board(run, CARDS))
    show("the feature in canopy", feature_checks(run), 1500)


# ---------------------------------------------------------------------------------------------------------------
# Act 6: verify, release, learn


def act6_release(run: Live) -> None:
    """Release: the notes written from the records, the deploy recorded at the user's word, both sent to canopy;
    then the move to learn, which `next` prints once canopy's checks and the suite's own are met."""
    run.act = "6.2"
    run.session("s-amina-1", AMINA)
    # GAPS.md G-14: the session still holds S-2's level (heavy) for the feature's own stage, until it reads the
    # feature's levels again
    show("feature.py next, before the feature's levels are read again", run.feature("next").splitlines()[0], 400)
    run.levels()
    show("feature.py next, after", run.feature("next").splitlines()[0], 400)
    run.again()
    show("canopy_feature.py next", run.next(), 2600)
    deploy = LEARN["deploy"]
    show("feature.py release notes", run.feature("release", "notes", "--version", deploy["version"]), 1500)
    show("feature.py doc release", run.feature("doc", "release", L["notes"]), 700)
    run.said(deploy["words"])
    show("feature.py release deployed", run.feature("release", "deployed", "--environment", deploy["environment"], "--ref", deploy["ref"], "--by", deploy["words"]), 1200)
    code, out = run.cf("finish", "--feature", run.key)
    show(f"canopy_feature.py finish (exit {code})", out, 3500)
    show("canopy's answers", "\n".join(run.go(out)), 3000)
    show("the feature in canopy", feature_checks(run), 1500)
    move_on(run, words=LEARN.get("go_on_words"))
    show("the feature in canopy", feature_checks(run), 1500)


def act6_close(run: Live) -> None:
    """The close: `next` prints it once every check of learn is met (with a slot for the user's words where one of
    the suite's own is not); canopy closes the feature from learn."""
    run.act = "6.5"
    run.session("s-amina-1", AMINA)
    run.again()
    out = run.next()
    show("next", out, 2500)
    needs_word = "<the user's exact words>" in out
    show("the close needs the user's own words", needs_word)
    move_on(run, words=LEARN["close_words"] if needs_word else None)
    show("next, after", run.next(), 900)
    f = run.person(AMINA, "GET", f"/lifecycle/features/{run.key}")
    show("the feature in canopy", {k: f.get(k) for k in ("key", "stage", "state", "closed_at")})
    shoot(run, "06-feature-closed", OLIVER, f"/projects/{PROJECT}/features/{run.key}", "--full")
    shoot(run, "06-knowledge-lead", AMINA, f"/projects/{PROJECT}?tab=knowledge", "--full")
    shoot(run, "06-knowledge-owner", YARA, f"/projects/{PROJECT}?tab=knowledge", "--full")


def act6_verdict(run: Live) -> None:
    """The outcome's verdict is a person's: the session is refused, its owner says it."""
    run.act = "6.6"
    run.session("s-amina-1", AMINA)
    outcome = int(run.state["outcome_id"])
    text, failed = run.canopy("update_outcome", {"outcome_id": outcome, "status": "on_track"})
    show("the session tries the verdict (update_outcome status)", text, 900)
    out = run.person(OLIVER, "PATCH", f"/outcomes/{outcome}", {"status": "on_track"},
                     ui="Project → Overview → Outcomes → the outcome's verdict → on_track")
    show("Oliver: on track", {k: out.get(k) for k in ("id", "status", "current_value", "target_value", "check_at", "progress_ratio")})


# ---------------------------------------------------------------------------------------------------------------
# Act 7: a second team, on Jira, with canopy's plugin alone


def act7_mirrored(run: Live) -> None:
    """Shopping Experience tracks One-Page Checkout in Jira. canopy mirrors it: a reviewed plan becomes tickets
    there (content only), a card's status is Jira's, and the agent queue clears a move for the tracker to make."""
    run.act = "7"
    policy = run.person(RAHUL, "GET", f"/projects/{MIRRORED}/workflow/policy", ui="Project → Execution → Agents → Pipeline")
    show("how a card flows here (Jira's statuses)", {"scope": policy.get("scope"), "roles": policy.get("roles"),
                                                     "columns": [f"{c['status']}: {c.get('worked_by') or '-'}" for c in policy["columns"]]}, 600)
    found = run.person(RAHUL, "POST", f"/projects/{MIRRORED}/workflow/apply-template", {"template": "feature-stories"},
                       ui="… → Start from a template… (the preview; it is not applied here)")
    match = found.get("tracker") or {}
    show("the story template matched to Jira's statuses", {
        "applied": found.get("applied"), "stages": [(m.get("stage") or m.get("slot"), m.get("status")) for m in match.get("stages") or []],
        "problems": [p.get("message") for p in match.get("problems") or []], "notes": match.get("notes")}, 1500)
    plans = run.person(RAHUL, "GET", f"/projects/{MIRRORED}/draft-plans")
    plan = next(p for p in plans if p["status"] == "draft")
    out = run.person(RAHUL, "POST", f"/draft-plans/{plan['id']}/finalize", {"delegate": True, "open_intake": True},
                     ui="Project → Integrations → Draft plans → the plan → Create Jira tickets")
    show("Rahul finalises the plan", {"mode": out.get("mode"), "provider": out.get("provider"), "created": out.get("created"),
                                     "tickets": [r.get("external_key") for r in out.get("results") or []],
                                     "canopy tasks made": [r.get("task_id") for r in out.get("results") or []],
                                     "delegate_on_link": out.get("delegate_on_link")}, 900)
    sync = run.person(RAHUL, "POST", f"/projects/{MIRRORED}/tracking/sync", None, expect=(200, 202),
                      ui="Project → Integrations → Tracking → Sync now")
    show("the sync", sync, 500)
    after = run.person(RAHUL, "GET", f"/draft-plans/{plan['id']}")
    show("the plan after the sync", {"status": after.get("status"), "linked": [(t.get("external_key"), t.get("task_id")) for t in after.get("tasks") or []]}, 700)
    tasks = run.person(RAHUL, "GET", "/tasks", params={"project_id": MIRRORED})
    tasks = tasks if isinstance(tasks, list) else tasks.get("items") or []
    card = next(t for t in tasks if t.get("key") == "SHOP-203")
    refused = run.person(RAHUL, "POST", f"/tasks/{card['id']}/move", {"to_status": "In Progress"}, expect=(409,),
                         ui="Project → Execution → Board → SHOP-203 (a locked card)")
    show("a person's move of a Jira-owned card", refused.get("detail") or refused, 500)
    run.person(RAHUL, "POST", f"/tasks/{card['id']}/delegation", {"delegation": "agent"},
               ui="the task's panel → Delegate to agents")
    run.sid, run.email = "s-rahul-1", RAHUL  # a session with canopy's plugin, no learning suite
    got = answer_json(run.canopy("claim_work", {"task_id": card["id"], "role": "implementer"})[0])
    claim_id = int(got["claim"]["id"])
    state = run.person(RAHUL, "GET", f"/tasks/{card['id']}/execution")
    show("the claim: canopy clears the pull, Jira makes it", {"canopy's status": state.get("stage"), "tracker_transition": state.get("tracker_transition")}, 600)
    got = answer_json(run.canopy("submit_work", {
        "claim_id": claim_id, "summary": "SLO alert on the checkout error rate, wired to the pager",
        "pr_url": "https://github.com/example-shop/checkout/pull/431", "branch": "SHOP-203-checkout-slo-alert",
        "verification": [{"command": "pytest tests/test_slo_alert.py", "result": "passed"}]})[0])
    show("the hand-off", {"allowed": (got.get("evaluation") or {}).get("allowed"), "target": (got.get("evaluation") or {}).get("target"),
                          "tracker_transition": got.get("tracker_transition")}, 600)
    now = run.person(RAHUL, "GET", f"/tasks/{card['id']}")
    show("the card in canopy", {k: now.get(k) for k in ("key", "status", "status_owner", "clearance_status")})
    shoot(run, "07-mirrored-board", RAHUL, f"/projects/{MIRRORED}?tab=board")
    shoot(run, "07-tracking", RAHUL, f"/projects/{MIRRORED}?tab=tracking", "--full")


# ---------------------------------------------------------------------------------------------------------------
# Act 8: running many at once (reads)


def act8_operate(run: Live) -> None:
    """What each person opens to run several projects across teams: what waits for them, the exceptions, the
    measures. Reads only; every number is canopy's, computed per read."""
    run.act = "8"
    for who in (OLIVER, CLAIRE, AMINA):
        mine = run.person(who, "GET", "/me/workspace", ui="My work")
        show(f"My work: {who.split('@')[0]}", {k: (len(v) if isinstance(v, list) else v) for k, v in mine.items() if isinstance(v, (list, int, str))}, 900)
        # GAPS.md G-33: the closed feature's validation report still waits for an approval
        show("  design docs to approve", [f"{d.get('title')} ({d.get('review_status')})" for d in mine.get("docs_to_review") or []], 600)
    gates = run.person(CLAIRE, "GET", "/gates", params={"status": "open"}, ui="Reviews → Decisions")
    show("open gates, every project", [f"{g['kind']}: {g['title']} (project {g['project_id']})" for g in gates], 900)
    proposals = run.person(CLAIRE, "GET", "/proposals", params={"status": "open"}, ui="Reviews → Changes")
    show("open proposals, every project", [f"{p['title']} [{p['origin']}]" for p in proposals], 900)
    digest = run.person(CLAIRE, "GET", "/initiatives/3/digest", ui="Initiatives → Delivery Promise (the attention list; Copy digest)")
    show("the initiative's digest", {k: digest.get(k) for k in ("name", "headline", "on_track", "risk_level", "p85_date", "attention", "outcomes",
                                                               "features_waiting", "features_stalled", "outcome_checks_due")}, 1800)
    path = run.person(CLAIRE, "GET", "/initiatives/3/critical-path", ui="Initiatives → Delivery Promise → Cross-project critical path")
    show("the cross-project critical path", {"working_days": path.get("total_working_days"), "spans_projects": path.get("spans_projects"),
                                           "handoffs": [f"{h['from_project_key']} → {h['to_project_key']}" for h in path.get("handoffs") or []]}, 900)
    velocity = run.person(HANA, "GET", f"/teams/{TEAM}/velocity", ui="Team → Sprint report → Velocity")
    show("the team's velocity", {k: velocity.get(k) for k in ("unit", "mean", "low", "high", "mean_reliability", "forecast")}, 900)
    flow = run.person(CLAIRE, "GET", f"/projects/{PROJECT}/agent-flow", ui="Project → Execution → Agents → Agent flow")
    show("agent flow (team-level, never a person)", {k: flow.get(k) for k in ("sufficient", "human_wait", "first_pass", "rework", "claims", "gate_load", "agent_tasks_done")}, 2200)
    measures = run.person(CLAIRE, "GET", f"/projects/{PROJECT}/lifecycle/metrics", ui="Project → Execution → Delivery → Feature lifecycle")
    show("lifecycle measures", {k: measures.get(k) for k in ("features", "waits", "rework", "waivers", "sufficient", "reason")}, 1800)
    trace = run.person(CLAIRE, "GET", f"/lifecycle/features/{run.key}/traceability", ui="Feature → Traceability")
    show("the feature's trace", trace.get("summary") or {k: (len(v) if isinstance(v, list) else v) for k, v in trace.items()}, 1500)
    autonomy = run.person(CLAIRE, "GET", f"/projects/{PROJECT}/autonomy", ui="Project → Execution → Agents → Graduated autonomy")
    show("autonomy (what a plan may skip a person for)", {k: autonomy.get(k) for k in ("stage", "checkpoints", "pre_approved", "floor", "suggestions")}, 900)
    review = run.person(ELENA, "GET", "/leadership/review", ui="Business review")
    show("the business review", {"open_notes": review.get("open_note_count"), "attention": review.get("attention")}, 1200)
    status, pdf = 0, b""
    with contextlib.suppress(Exception):
        import urllib.request
        from api import BASE, login  # the REST client beside this file
        req = urllib.request.Request(f"{BASE}/api/v1/projects/{PROJECT}/export?fmt=pdf", headers={"Authorization": f"Bearer {login(CLAIRE)}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            status, pdf = resp.status, resp.read()
    show("the project's snapshot as PDF", {"status": status, "bytes": len(pdf), "pdf": pdf[:5].decode("latin-1")})
    run.log("person", f"GET /projects/{PROJECT}/export?fmt=pdf", json.dumps({"status": status, "bytes": len(pdf)}),
            ui="the project's header → Export → PDF", status=status, **{"as": CLAIRE})
    shoot(run, "08-reviews", CLAIRE, "/reviews", "--full")
    shoot(run, "08-decisions-director", ARJUN, "/reviews?tab=decisions")
    shoot(run, "08-my-work", CLAIRE, "/me")
    shoot(run, "08-initiative", CLAIRE, "/initiatives/3", "--full")
    shoot(run, "08-business-review", ELENA, "/review")
    shoot(run, "08-team-feature-flow", CLAIRE, "/teams/1?tab=features", "--full")
    shoot(run, "08-agents", CLAIRE, f"/projects/{PROJECT}?tab=agents", "--full")


# ---------------------------------------------------------------------------------------------------------------
# After the run: five things the walkthrough and the gap register cite that the acts did not ask. Three of them
# change something to see what follows (a task's decision, a task's tags and a rule's selector, the outcome's check
# date) and put it back at their end, so they can be made again. They go into a transcript of their own, which
# go.py starts afresh each time and runlog.py renders as RUN-LOG-after.md.

DECISION = "Exports read the inventory replica"
PUT_BACK = "put back as the run left it"


def aside(run: Live, act: str) -> None:
    run.act = act
    run.transcript = run.place / AFTER_LOG
    run.session("s-amina-1", AMINA)


def some(*keys: str) -> Callable[[Any], Any]:
    """What a step's log shows of an answer: these fields of it."""
    return lambda found: {key: found.get(key) for key in keys}


@contextlib.contextmanager
def cache_copy(run: Live) -> Iterator[Path]:
    """The session's plugin cache, copied for something the hub is to record that the run did not: the run's own
    cache stays as the run left it. Gives the folder that holds the copy, which is removed at the end."""
    kept, folder = run.cache, run.place / "after-copy"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(kept, folder / "cache", symlinks=True)
    run.cache, run.env["RULEBOOK_CACHE"] = folder / "cache", str(folder / "cache")
    try:
        yield folder
    finally:
        run.cache, run.env["RULEBOOK_CACHE"] = kept, str(kept)
        shutil.rmtree(folder, ignore_errors=True)


def after_hook(run: Live) -> None:
    """The suite's hook, asked about the four calls the acts send straight to canopy to show its refusals (acts 2,
    4.4, 4.6 and 6.6): does a session with both plugins meet canopy's refusal there, or the suite's own first?"""
    aside(run, "9.1")
    adr, plan = adr_of(run, DECISION), plan_of(run)
    for name, args in (("set_dev_profile", {"project_id": PROJECT, "effort": "light"}),
                       ("transition_adr", {"adr_id": adr["id"], "status": "accepted"}),
                       ("finalize_draft_plan", {"plan_id": plan["id"]}),
                       ("update_outcome", {"outcome_id": int(run.state["outcome_id"]), "status": "on_track"})):
        event = run.event("PreToolUse", name, args)
        if not run.routed(event):
            said = "the suite routes no hook to this call (its hooks.json): the call goes to canopy"
        else:
            found = run.hook(event, quiet=True).get("hookSpecificOutput") or {}
            said = (f"[deny] {found.get('permissionDecisionReason')}" if found.get("permissionDecision") == "deny"
                    else "the hook printed nothing: the call passes")
        run.log("asked", f"{name} {json.dumps(args)}", said, limit=900)
        show(f"the hub's hook on {name}", said, 900)


def after_decision_link(run: Live) -> None:
    """GAPS.md G-10's way around: a planner links a story's task to the decision it implements. Before and after:
    the brief a session reads for the task, and the feature's trace. The link is taken off again at the end."""
    aside(run, "9.2")
    adr = adr_of(run, DECISION)
    first, second = task_of(run, "S-1"), task_of(run, "S-2")

    def governing(brief: dict[str, Any]) -> dict[str, Any]:
        found = brief.get("decisions") or {}
        return {"decisions": {kind: [{**some("adr", "title", "status", "reversibility", "why")(d),
                                      "fitness": [rule.get("description") for rule in d.get("fitness") or []]}
                                     for d in found.get(kind) or []] for kind in ("binding", "unsettled")}}

    def honored(trace: dict[str, Any]) -> dict[str, Any]:
        mine = next((d for d in trace.get("decisions") or [] if d.get("adr_id") == adr["id"]), {})
        return {"totals": some("decisions", "decisions_honored")(trace.get("totals") or {}),
                f"ADR-{int(mine.get('number') or 0):04d}": some("status", "verdict", "reason", "tasks", "done", "merged",
                                                                "reviews_checked")(mine)}

    trace = f"/lifecycle/features/{run.key}/traceability"
    run.person(AMINA, "GET", f"/tasks/{first}/brief", ui="the brief a session reads for S-1's task", pick=governing)
    run.person(AMINA, "GET", trace, ui="Feature → Traceability", pick=honored)
    try:
        run.person(AMINA, "PATCH", f"/tasks/{first}", {"implements_adr_id": adr["id"]}, pick=some("key", "status", "implements_adr_id"),
                   ui="Project → Architecture → Decisions → the decision → Link a task that implements it… → Link")
        run.person(AMINA, "GET", f"/tasks/{first}/brief", ui="the brief for S-1's task, now linked", pick=governing)
        run.person(AMINA, "GET", f"/tasks/{second}/brief", ui="the brief for S-2's task, which is not linked", pick=governing)
        show("the trace, with one task linked", honored(run.person(AMINA, "GET", trace, ui="Feature → Traceability", pick=honored)))
    finally:
        run.person(AMINA, "PATCH", f"/tasks/{first}", {"implements_adr_id": None}, ui=PUT_BACK, pick=some("key", "implements_adr_id"))


def after_rule_reach(run: Live) -> None:
    """GAPS.md G-36, closed since the published run: the rule a planner applied from the suite's lesson proposal
    (act 6.4), and whom it reaches. The suite sends it with no tag, so canopy puts it in the brief of every task of
    the project, and the suite keeps it at its next read of the project's rules."""
    aside(run, "9.3")
    first, second = task_of(run, "S-1"), task_of(run, "S-2")

    def reach(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [some("key", "title", "kind", "selector")(row) for row in rows]

    def guidance(brief: dict[str, Any]) -> dict[str, Any]:
        return {"rules": {"guidance": [rule.get("title") for rule in (brief.get("rules") or {}).get("guidance") or []]}}

    rules = run.person(AMINA, "GET", "/rules", params={"scope_level": "project", "scope_id": PROJECT},
                       ui="Project → Governance → Rules", pick=reach)
    rule = next((r for r in rules if str(r.get("key") or "").startswith(f"{run.key.lower()}-")), None)
    if rule is None:
        raise StepError(f"no rule of the project comes from {run.key}'s lessons, as act 6.4 leaves one: {reach(rules)}")
    show("the lesson's rule", reach([rule]), 600)
    # what the planner was shown of it: the card of the proposal act 6.4 applied
    applied = next((p for p in run.person(AMINA, "GET", "/proposals") if p.get("status") == "applied"
                    and str(p.get("title") or "").startswith(f"{run.key}: delivery rules")), None)
    if applied:
        shoot(run, "06-rule-proposal-card", AMINA, f"/reviews/{applied['id']}", "--h=620")
    # The suite reads the project's rules itself too (list_rules, when a feature opens and again after a day). The
    # run read them before this rule existed, so here the hub's own recorder is given canopy's answer as it is now,
    # on a copy of the plugin cache.
    with cache_copy(run) as folder:
        (folder / "list_rules.json").write_text(run.canopy("list_rules", {"project_id": PROJECT})[0], encoding="utf-8")
        show("the suite's recorder on canopy's rules as they are now", run.step("record list_rules", run.cf(
            "record", "--feature", run.key, "--answer", str(folder / "list_rules.json"))))
    for story, task in (("S-1", first), ("S-2", second)):
        found = guidance(run.person(AMINA, "GET", f"/tasks/{task}/brief", ui=f"the brief a session reads for {story}'s task", pick=guidance))
        show(f"the guidance in the brief of {story}'s task", found)
        if rule["title"] not in found["rules"]["guidance"]:
            raise StepError(f"{story}'s brief does not carry the lesson's rule: {found}")


def after_outcome_check(run: Live) -> None:
    """Act 6.6's last step: once the outcome's check date has come with the verdict unsettled, the project's alerts
    and the initiative's digest say so. The run set 2027-03-01; here it is moved to yesterday, and then back."""
    aside(run, "9.4")
    outcome = int(run.state["outcome_id"])
    check_at = run.person(OLIVER, "GET", f"/outcomes/{outcome}").get("check_at")
    initiative = run.person(AMINA, "GET", f"/projects/{PROJECT}")["initiative_id"]

    def due(found: dict[str, Any]) -> dict[str, Any]:
        alerts = found.get("alerts") or []
        return {"kinds": [a.get("kind") for a in alerts],
                "outcome_check_due": [a for a in alerts if a.get("kind") == "outcome_check_due"]}

    run.person(AMINA, "GET", f"/projects/{PROJECT}/alerts", ui="Project → Overview → Needs attention", pick=due)
    yesterday = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    try:
        run.person(OLIVER, "PATCH", f"/outcomes/{outcome}", {"check_at": yesterday}, pick=some("id", "status", "check_at"),
                   ui="Project → Overview → Outcomes → the outcome's \"check by\" date")
        run.person(AMINA, "GET", f"/projects/{PROJECT}/alerts", ui="Project → Overview → Needs attention", pick=due)
        show("the initiative's digest", some("attention", "outcome_checks_due")(run.person(
            CLAIRE, "GET", f"/initiatives/{initiative}/digest", ui="Initiatives → Delivery Promise: what needs attention",
            pick=some("attention", "outcome_checks_due"))))
    finally:
        run.person(OLIVER, "PATCH", f"/outcomes/{outcome}", {"check_at": check_at}, ui=PUT_BACK, pick=some("id", "status", "check_at"))


def after_access(run: Live) -> None:
    """GAPS.md G-06: who may plan Real-Time Inventory, asked of canopy as each person."""
    aside(run, "9.5")
    for who, seat in ((YARA, "the project's owner; an engineer by role"), (HANA, "the team's manager; an engineering manager by role"),
                      (JAKUB, "an architect with no seat on the project"), (AMINA, "the initiative's technical owner"),
                      (OLIVER, "the initiative's product owner"), (MIRA, "the initiative's design owner"),
                      (CLAIRE, "the team's director; an engineering manager by role")):
        show(who, run.person(who, "GET", f"/projects/{PROJECT}/access", ui=seat, pick=some("can_edit", "owner_name")).get("can_edit"))


ALL = (
    "act1_org", "act2_project_setup", "act3_handshake", "act3_github",
    "act4_idea", "act4_open", "act4_take_on", "act4_requirements", "act4_prd_approved", "act4_design",
    "act4_design_people", "act4_to_plan", "act4_plan", "act4_finalise", "act4_to_build", "act4_build_start",
    "act5_s1_ready", "act5_s1_sprint", "act5_s1_code", "act5_s1_plan", "act5_s1_handoff", "act5_s1_review",
    "act5_s1_verify", "act5_s1_done", "act5_s2_build", "act5_s2_handoff", "act5_second_person", "act5_s2_review",
    "act5_s2_verify", "act5_s2_done",
    "act6_verify", "act6_to_release", "act6_release", "act6_learn", "act6_index", "act6_people", "act6_close",
    "act6_verdict", "act7_mirrored", "act8_operate",
)
VARIATION = (
    "act2_project_setup", "act3_handshake", "act3_github",
    "act4_idea", "act4_open", "act4_take_on", "act4_requirements", "act4_prd_approved", "act4_design",
    "act4_design_people", "act4_to_plan", "act4_plan", "act4_finalise", "act4_to_build", "act4_build_start",
    "act5_s1_ready", "act5_s1_sprint", "act5_s1_code", "act5_s1_plan", "act5_s1_handoff", "act5_s1_review",
    "act5_s1_verify", "act5_s1_done", "act5_s2_build", "act5_s2_handoff",
    "variation_planner_review", "act5_s2_verify", "variation_unapproved_merge",
    "act6_verify", "act6_to_release", "act6_release", "act6_learn", "act6_people", "act6_close",
)
AFTER = ("after_hook", "after_decision_link", "after_rule_reach", "after_outcome_check", "after_access")
