"""Render a run's transcript as a Markdown log (who did what, and what answered), and publish a run into docs/.

    python runlog.py <run folder> <out.md> "<title>" [--from <act>]
    python go.py publish        # docs/demo/RUN-LOG.md, RUN-LOG-variation.md and docs/images/demo/*.png

One line per step, with the answer cut short. A session's reads of canopy are named without their answers, and
the look-ups this driver makes for itself are left out; the whole of every answer stays in the run's
`transcript.jsonl`. Paths of this machine are shortened: $HUB is the learning suite's hub scripts, $RUN the run's
folder (the lead's checkout and her plugin cache).
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from api import REPO, WORK

HERE = Path(__file__).resolve().parent
DOCS = REPO / "docs" / "demo"
IMAGES = REPO / "docs" / "images" / "demo"
ACTS = {
    "1": "Act 1: the workspace as it stands", "2": "Act 2: a planner sets the project up",
    "3.1": "Act 3.1: the lead's machine meets canopy", "3.2": "Act 3.2: the repository's GitHub connection",
    "4.1": "Act 4.1: the idea", "4.2": "Act 4.2: the session opens the feature and takes it on",
    "4.3": "Act 4.3: requirements", "4.4": "Act 4.4: design", "4.5": "Act 4.5: plan",
    "4.6": "Act 4.6: the plan becomes work",
    "5.1": "Act 5.1: Ready, the sprint, the claim", "5.2": "Act 5.2: the build",
    "5.3": "Act 5.3: the plan's approval and the hand-off", "5.4": "Act 5.4: the review, a second session",
    "5.5": "Act 5.5: verify, a third session", "5.6": "Act 5.6: sign-off and the merge",
    "5.7": "Act 5.7: the second story, at heavy", "5.8": "Act 5.8: a second person",
    "5.9": "Act 5.9: the second story's review, verify and sign-off",
    "6.1": "Act 6.1: the feature's verify", "6.2": "Act 6.2: release", "6.3": "Act 6.3: learn",
    "6.4": "Act 6.4: the index, the retrospective, the rule", "6.5": "Act 6.5: the close",
    "6.6": "Act 6.6: the outcome's verdict", "7": "Act 7: a second team, on Jira", "8": "Act 8: running many at once",
}
WHO = {"hub": "hub", "bash": "shell", "subagent": "subagent", "held": "held by the hub's hook"}
READS = ("get_", "list_", "find_")
CUT = 300


def short(text: str, run: Path, limit: int = CUT) -> str:
    text = text.replace(str(run), "$RUN").replace(str(WORK), "$WORK").replace(str(HERE), "$DRIVER")
    text = re.sub(r"/\S*/skills/deep-context/scripts/", "$HUB/", text)
    text = re.sub(r"/\S*/plugins/deep-context/hooks/", "$HOOKS/", text)
    text = re.sub(r"python3 (\$HUB/)", r"\1", text)
    text = " ".join(text.split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# What says what happened, in an answer or a refusal; the rest of a JSON answer is in the transcript.
KEEP = ("ok", "status_code", "code", "message", "what_to_do", "id", "key", "number", "kind", "role", "stage", "status",
        "state", "outcome", "end_reason", "attempt", "effort", "decision", "decided_by_label", "target", "allowed",
        "moved", "changed", "warnings", "reasons", "visibility", "review_status", "approved_version", "mode",
        "provider", "created", "updated", "applied", "existing", "is_primary", "from_status", "to_status",
        "clearance_status", "status_owner", "title", "name", "waiting_for_evidence", "current_value", "check_at",
        "waiting_for_you", "bytes")
# Lists of records shown as their titles
TITLES = ("docs_to_review",)
INNER = ("error", "detail", "claim", "artifact", "gate", "task", "profile", "provenance", "evaluation",
         "tracker_transition", "feature", "readiness", "links", "summary")


def digest(value: object, depth: int = 0) -> str:
    """A JSON object in short: the fields of KEEP, then the same of the objects it holds (two levels)."""
    if not isinstance(value, dict):
        return ""
    parts = [f"{key}: {value[key] if isinstance(value[key], str) else json.dumps(value[key], ensure_ascii=False)}"
             for key in KEEP if value.get(key) not in (None, "", [], {})]
    for key in TITLES:
        if isinstance(value.get(key), list):
            parts.append(f"{key}: {json.dumps([str(item.get('title')) for item in value[key] if isinstance(item, dict)], ensure_ascii=False)}")
    if depth < 2:
        for key in INNER:
            inner = digest(value.get(key), depth + 1)
            if inner:
                parts.append(f"{key} {{{inner}}}")
    return ", ".join(parts)


def answer(out: str, run: Path) -> str:
    """An answer for the log: a JSON object as its digest, anything else as it came, cut short."""
    try:
        got = json.loads(out)
    except ValueError:
        return short(out, run)
    return short(digest(got) or out, run)


def hook_text(out: str) -> str:
    """What a hook told the session: its decision and reason, or the tool output it rewrote."""
    try:
        got = json.loads(out)
    except ValueError:
        return out
    spec = got.get("hookSpecificOutput") or {}
    said = (spec.get("permissionDecisionReason") or spec.get("updatedToolOutput") or spec.get("additionalContext")
            or got.get("reason") or "")
    verdict = spec.get("permissionDecision") or got.get("decision") or ""
    return (f"[{verdict}] " if verdict else "") + str(said or out)


def later(act: str, start: str) -> bool:
    def key(value: str) -> tuple[int, ...]:
        return tuple(int(part) for part in value.split("."))
    return key(act) >= key(start)


def render(run: Path, title: str, start: str = "") -> str:
    rows = [json.loads(line) for line in (run / "transcript.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    if start:
        rows = [row for row in rows if later(str(row.get("act") or "0"), start)]
    lines = [f"# {title}", "",
             "Generated by `driver/runlog.py` from the run's transcript: the calls the walkthrough made, in order, "
             "each answer cut short.", "",
             "- **A person** row is a call of canopy's REST API with that person's login: the call the dashboard "
             "makes at the place named in brackets.",
             "- **A session → canopy** row is a call of canopy's MCP server with that person's agent token; a "
             "session's *reads* are named without their answers.",
             "- **hub** is one of the learning suite's own scripts, run as the session runs it (`$HUB` is "
             "`plugins/deep-context/skills/deep-context/scripts/`, `$RUN` the run's folder); **the hub's hook** is "
             "what the suite's hook answered before or after a tool call.", ""]
    act, reads, quiet = None, [], False

    def flush() -> None:
        if reads:
            lines.append(f"- session `{reads[0][0]}` reads canopy: " + ", ".join(f"`{name}`" for _, name in reads))
            reads.clear()

    for row in rows:
        if row.get("act") != act:
            flush()
            act = row.get("act")
            lines += ["", f"## {ACTS.get(str(act), 'Act ' + str(act))}", ""]
        kind, who = row["kind"], (row.get("as") or "").split("@")[0]
        what, out = str(row.get("what") or ""), str(row.get("out") or "")
        if kind == "person" and what.startswith("GET") and not row.get("ui"):
            continue  # the driver's own look-ups
        if kind == "canopy" and what.startswith(READS) and not row.get("failed"):
            reads.append((str(row.get("session")), what))
            quiet = True
            continue
        if kind == "hook":
            said = hook_text(out)
            if not out.strip() or out.strip() in ("{}", "null") or (quiet and not said.startswith("[deny]")):
                continue  # nothing said, or the capture of a read
            flush()
            lines.append(f"  - the hub's hook: {short(said, run)}")
            continue
        flush()
        quiet = False
        if kind == "person":
            place = f" *({row['ui']})*" if row.get("ui") else ""
            body = f" `{short(json.dumps(row['body'], ensure_ascii=False), run, 160)}`" if row.get("body") else ""
            head = f"**{who}**{place}: `{what}`{body} → {row.get('status')}"
        elif kind == "canopy":
            given = row.get("args") or {}
            args = short(json.dumps(given, ensure_ascii=False), run, 200)
            head = f"session `{row.get('session')}` ({who}) → canopy: `{what}` `{args}`"
            if isinstance(given.get("provenance"), dict):
                head += f" · its provenance: `{json.dumps(given['provenance'], sort_keys=True)}`"
        elif kind == "user":
            lines.append(f"- **{who} says** in session `{row.get('session')}`: \"{what}\"")
            continue
        elif kind == "shot":
            lines.append(f"- screenshot `{what}` of `{row.get('route')}`")
            continue
        else:
            head = f"{WHO.get(kind, kind)} (`{row.get('session')}`): `{short(what, run, 220)}`"
            code = row.get("exit", row.get("code"))
            head += f" → exit {code}" if code else ""
        lines.append(f"- {head}")
        if out.strip():
            lines.append(f"  - {answer(out, run) if kind in ('person', 'canopy') else short(out, run)}")
    flush()
    return "\n".join(lines) + "\n"


def images(run: Path) -> int:
    """The run's screenshots into docs/images/demo, with a 128-colour palette where Pillow is at hand (a third of
    the size, nothing a reader sees)."""
    IMAGES.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
    except ImportError:
        Image = None  # noqa: N806
    count = 0
    for shot in sorted((run / "shots").glob("*.png")):
        if Image is None:
            shutil.copy(shot, IMAGES / shot.name)
        else:
            picture = Image.open(shot).convert("RGB")
            picture.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(
                IMAGES / shot.name, optimize=True)
        count += 1
    return count


def publish() -> int:
    main_run, second = WORK / "run", WORK / "run-variation"
    done = False
    if (main_run / "transcript.jsonl").exists():
        (DOCS / "RUN-LOG.md").write_text(render(main_run, "Run log: the walkthrough, call by call"), encoding="utf-8")
        print(f"docs/demo/RUN-LOG.md; {images(main_run)} screenshots in docs/images/demo")
        done = True
    if (second / "transcript.jsonl").exists():
        (DOCS / "RUN-LOG-variation.md").write_text(render(
            second, "Run log: the variation (a second person reviews; a merge with no approval)", "5.8"), encoding="utf-8")
        print("docs/demo/RUN-LOG-variation.md")
        done = True
    if not done:
        print(f"no run in {WORK}: `python go.py all` first")
    return 0 if done else 1


def main(argv: list[str]) -> int:
    start = ""
    if "--from" in argv:
        at = argv.index("--from")
        start = argv[at + 1]
        argv = argv[:at] + argv[at + 2:]
    if len(argv) < 2:
        print(__doc__)
        return 1
    out = Path(argv[1])
    out.write_text(render(Path(argv[0]).resolve(), argv[2] if len(argv) > 2 else "Run log", start), encoding="utf-8")
    print(f"{out}: {len(out.read_text().splitlines())} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
