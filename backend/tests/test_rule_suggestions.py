"""Rule suggestions hand code themes to the learning suite (docs/LEARNING_SUITE.md §7, C5).
Connected, a note or finding citing a rule with `[ORG:…]` is left out — a house rule the suite
holds, or canopy's own rule as the suite cites it (`[ORG:canopy.<project>.<slug>]`) — and each
theme is classed `code` (its notes name the suite's kits or lenses, or carry a kit's finding id:
a proposal for one of the suite's knowledge packs, curated in the suite) or `process` (a
delivery rule), process when unsure: a path, a date or a list of environments never makes a
theme code (review A7). Standalone nothing changes and no theme has a class. The Phase 4
behaviour itself is pinned in test_work_policy.py and test_stage_policy.py."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.project import Project, Task
from app.models.user import User
from app.models.work import TaskArtifact
from app.services import rule_suggestions as rs

API = "/api/v1"
T0 = datetime(2026, 10, 1)
SUITE = rs.SuiteNames.from_vocabulary({"kits": {
    "pythonic": {"lenses": ["correctness", "security", "testing"]},
    "ux": {"lenses": ["copy", "flows"]}}})


def _note(i: int, task: int, text: str, path: str | None = None) -> rs.NoteRow:
    return rs.NoteRow("review", i, task, f"PAY-{task}", text, T0 + timedelta(hours=i),
                      path=path)


@pytest.mark.parametrize(("text", "path", "code"), [
    ("pythonic.security flagged the token handling", None, True),
    ("lens: copy asks for plain words on the button", None, True),
    ("Run ux-first-principles on the new flow", None, True),
    ("kit:pythonic wants the amounts as integers", None, True),
    # A kit's finding id, as the suite's notes start: `<kit>.F-<n>` (a kit's review) or
    # `<kit>.P-<n>` (a kit's pass), case-folded (FEAT-6).
    ("pythonic.F-3: refund amounts rounded wrong in the export", None, True),
    ("ux.P-2: the button label says Submit", "web/src/checkout/Pay.tsx", True),
    # A reviewer that is not a kit, a kit the suite does not know, an item's check id.
    ("holistic.F-1: the export has no retry", None, False),
    ("context.F-2: the plan skips the ledger", None, False),
    ("blind.F-4: refunds are not idempotent", None, False),
    ("billing.F-3: refunds are not idempotent", None, False),
    ("pythonic.ERR-12 asks for a narrower except", None, False),
    # A path, a date or a list of environments is not the suite's word for a convention.
    ("Refund amounts must be integers", "services/refunds/export.py", False),
    ("Refund amounts in services/refunds/export.py must be integers", None, False),
    ("The handler in refunds.py rounds amounts", None, False),
    ("Everything under web/src/checkout/ needs a story", None, False),
    ("Release needs QA sign-off before deploy, missed again on 12/03/2026", None, False),
    ("Release needs QA sign-off before deploy to dev/staging/prod", None, False),
    ("Add tests for services/refunds/export.py before merging", None, False),
    ("The security review should happen before the plan is approved", None, False),
    ("Ask the product owner and/or the designer before merging", None, False),
    ("See https://docs.example.com/guide/refunds/policy for the policy", None, False),
    ("kit:unknown is not one of the suite's", None, False),
    ("Release notes go out with every deploy", None, False),
])
def test_a_note_names_code_only_by_the_suites_own_names(
    text: str, path: str | None, code: bool
) -> None:
    assert rs.names_code(_note(1, 1, text, path), SUITE) is code


def _three(text: str, *, path: str | None = None, start: int = 0) -> list[rs.NoteRow]:
    return [_note(start + i, start + i, text, path) for i in range(1, 4)]


def test_connected_a_theme_has_a_class_and_house_rule_notes_are_left_out() -> None:
    code = _three("pythonic.correctness: refund amounts rounded wrong in export")
    process = _three("Ask the product owner before merging the release branch", start=10)
    cited = _three("Refund amounts [ORG:a1b2] must be integer minor units", start=20)
    themes = rs.suggest(code + process + cited, suite=SUITE)
    assert sorted((t.kind, len(t.notes)) for t in themes) == [("code", 3), ("process", 3)]
    assert all("[ORG:" not in n.text for t in themes for n in t.notes)

    # Half the notes naming the suite's words makes it a code theme; fewer leaves it process.
    half = _three("Refund amounts rounded wrong in the export again", start=30)
    half[0].text = "lens: correctness says refund amounts rounded wrong in the export"
    half.append(_note(34, 34, "pythonic.correctness refund amounts rounded wrong in export"))
    [theme] = rs.suggest(half, suite=SUITE)
    assert theme.kind == "code"
    half[3].text = "Refund amounts rounded wrong in export"
    [theme] = rs.suggest(half, suite=SUITE)
    assert theme.kind == "process"


def test_reviewers_are_never_kits() -> None:
    """`context.`, `holistic.` and `blind.` name the suite's reviewers, not kits: even a
    vocabulary carrying one of those names as a kit does not make their findings code."""
    odd = rs.SuiteNames(kits=frozenset({"context", "holistic", "blind"}))
    for reviewer in ("context", "holistic", "blind"):
        assert not rs.names_code(_note(1, 1, f"{reviewer}.F-1: refunds are not idempotent"), odd)
    assert rs.names_code(_note(1, 1, "kit:context asks for the plan"), odd)


def test_a_suite_finding_citing_a_rule_already_held_is_left_out() -> None:
    """From suite 0.34.2 a finding's note names the house rules it cites, `<finding id>
    [ORG:a] [ORG:b]: <title> (<verified>)` (at most five, never as `DR:`; PV-2, ask 11); a
    0.34.1 note was `<finding id>: <title>` and named none. A finding raised from a house rule
    of the suite's, or from canopy's own rule as the suite cites it (FEAT-4), is left out when
    its note carries the `[ORG:…]` reference: either way the lesson is already a rule. The same
    finding without the reference is a code theme, by its kit's finding id."""
    house = _three("frontend.P-3 [ORG:pay.web.clickable-roles]: a div with a click handler "
                   "has no role")
    canopy = _three("pythonic.F-2 [ORG:canopy.pay.no-raw-sql]: raw SQL built by hand in the "
                    "refunds export query", start=10)
    # 0.34.2's note as the suite writes it: two rules, then the title and its verification.
    both = _three("pythonic.F-2 [ORG:pay.web.clickable-roles] [ORG:canopy.pay.no-raw-sql-7ea925]: "
                  "raw SQL built by hand in the refunds export query (confirmed)", start=30)
    bare = _three("pythonic.F-2: raw SQL built by hand in the refunds export query", start=20)
    [theme] = rs.suggest(house + canopy + both + bare, suite=SUITE)
    assert theme.kind == "code" and len(theme.notes) == 3
    assert all("[ORG:" not in n.text for n in theme.notes)
    # Standalone nothing is left out.
    assert sum(len(t.notes) for t in rs.suggest(house + canopy + both + bare)) == 12


def test_findings_sharing_only_their_id_are_no_theme() -> None:
    """A finding's id (`pythonic.F-1`) is no word of its lesson: findings of different reviews
    that share their kit's id and nothing else of note do not cluster into a (code) theme."""
    notes = [
        _note(1, 1, "pythonic.F-1: naming"),
        _note(2, 2, "pythonic.F-1: docstring"),
        _note(3, 3, "pythonic.F-1: logging"),
    ]
    assert "f-1" not in rs.words(notes[0].text)
    assert rs.suggest(notes, suite=SUITE) == []


def test_a_findings_question_is_no_word_of_its_lesson() -> None:
    """From suite 0.46 a review may raise a finding that depends on an answer nobody has given,
    and its note ends with the question and what the answer changes (`Depends on: <question>
    Needed if <...>. Otherwise: <...>.`), as canopy has no field for them. The suite asks the
    same question about different code, and different questions about the same slip: a theme is
    made of what the findings say, never of what they ask. The notes are the suite's own
    (its hub's `finding_note` with `note_tail`), and the evidence keeps them whole."""
    question = ("Depends on: Will more than one person open this list at the same time? Needed "
                "if two people can edit it at once. Otherwise: leave it as it is.")
    # Three lessons with one question between them are no theme.
    apart = [
        _note(1, 1, f"pythonic.F-1: The cache key leaves out the currency (confirmed) {question}"),
        _note(2, 2, "ux.F-2: The save button stays enabled during a request (confirmed) "
              f"{question}"),
        _note(3, 3, f"ux.F-4: An empty result shows no next step (confirmed) {question}"),
    ]
    assert rs.suggest(apart, suite=SUITE) == []
    # One lesson is a theme whatever its findings ask, and is named by its own words.
    slip = "Money is added up as a float in the exporter"
    asked = ("Depends on: Is the total shown to a customer or only to staff? Needed if a "
             "customer or an auditor reads the total. Otherwise: a comment that says it is "
             f"approximate is enough. Also depends on: {question.removeprefix('Depends on: ')}")
    same = [
        _note(11, 11, f"pythonic.F-1: {slip} (confirmed)"),
        _note(12, 12, f"pythonic.F-3: {slip} (unsure) {question}"),
        _note(13, 13, f"pythonic.F-2: {slip} (from the last review, open) {asked}"),
        _note(14, 14, f"pythonic.F-5: {slip} Depends on an answer."),
    ]
    [theme] = rs.suggest(same, suite=SUITE)
    assert len(theme.notes) == 4 and theme.kind == "code"
    assert theme.words == ["exporter", "float", "money"], theme.words
    assert [n.text for n in theme.notes] == [n.text for n in same]
    # A person's own sentence stays whole: only the suite's form, at a note's end, is a question.
    for own in ("Depends on the ledger team: ask them before a release touches refunds",
                "Depends on: the ledger team's answer (see the runbook)",
                "Depends on: who owns the export? Needed if finance reads it. Also, the retry loop "
                "never stops on a 500: cap it at five attempts."):
        assert rs.lesson(own) == own
    # The suite cuts a long question's end.
    assert rs.lesson(f"{slip} Depends on: Who reads it? Needed if an auditor…").strip() == slip
    # Standalone a note is read as it stands.
    assert {len(t.notes) for t in rs.suggest(apart)} == {3}


def test_a_process_lesson_told_about_files_and_dates_stays_process() -> None:
    """Review A7: dates, environments and paths made a process theme `code`, which would hand
    it to the suite as a proposal for one of its knowledge packs and hide it from the person
    who drafts delivery rules."""
    notes = [
        _note(1, 1, "Release needs QA sign-off before deploy, missed again on 12/03/2026"),
        _note(2, 2, "Release needs QA sign-off before deploy", "deploy/release.yml"),
        _note(3, 3, "Release needs QA sign-off before deploy to dev/staging/prod"),
    ]
    [theme] = rs.suggest(notes, suite=SUITE)
    assert theme.kind == "process"
    tests = [_note(10 + i, 10 + i, f"Add tests for services/refunds/export_{i}.py before "
                   "merging the change", f"services/refunds/export_{i}.py") for i in range(3)]
    [theme] = rs.suggest(tests, suite=SUITE)
    assert theme.kind == "process"


def test_standalone_nothing_changes() -> None:
    cited = _three("Refund amounts [ORG:a1b2] must be integer minor units")
    [theme] = rs.suggest(cited)
    assert theme.kind is None and len(theme.notes) == 3


def test_a_theme_names_the_files_its_findings_name_most_common_first() -> None:
    """The learning suite's ask 12 (docs/LEARNING_SUITE.md §18): a theme carries the files its
    notes name, each once, the most common first and a tie in the order the notes came, at most
    ten of at most 500 characters, so the suite files a code theme in the knowledge pack of its
    most common file. A note naming no file adds none."""
    text = "Refund amounts rounded wrong in the export"
    notes = [_note(1, 1, text, "web/a.tsx"), _note(2, 2, text, "services/refunds/x.py"),
             _note(3, 3, text), _note(4, 4, text, "services/refunds/x.py"),
             _note(5, 5, text, "web/b.tsx"), _note(6, 6, text, "")]
    [theme] = rs.suggest(notes)
    assert theme.paths == ["services/refunds/x.py", "web/a.tsx", "web/b.tsx"]
    many = [_note(10 + i, 10 + i, text, f"src/f{i}.py") for i in range(12)]
    long = _note(30, 30, text, "x" * 600)
    assert rs.Theme("k", ["w"], [*many, long, long]).paths == ["x" * 500] + [
        f"src/f{i}.py" for i in range(9)]
    assert rs.Theme("k", ["w"], _three(text)).paths == []


def test_the_suites_names_come_from_its_vocabulary() -> None:
    assert SUITE.kits == {"pythonic", "ux"}
    assert {"security", "pythonic.security", "ux.copy"} <= SUITE.lenses
    assert rs.SuiteNames.from_vocabulary(None) == rs.SuiteNames()
    assert rs.SuiteNames.from_vocabulary({"kits": ["not", "a", "map"]}) == rs.SuiteNames()


async def _world(client: Any, session: Any) -> dict[str, Any]:
    admin = User(email="admin@e.com", hashed_password=hash_password("secret123"),
                 role=UserRole.admin)
    project = Project(key="PAY", name="Payments")
    session.add_all([admin, project])
    await session.flush()
    tasks = [Task(project_id=project.id or 0, name=f"Change {i}") for i in range(6)]
    session.add_all(tasks)
    await session.flush()
    findings = [
        ({"note": "pythonic.correctness: refund amounts rounded wrong in export",
          "path": "services/refunds/x.py"}),
        ({"note": "Ask the product owner before merging the release branch"}),
        ({"note": "Refund amounts [ORG:a1b2] must be integer minor units"}),
    ]
    for i, task in enumerate(tasks[:3]):
        session.add(TaskArtifact(task_id=task.id or 0, kind="review", verdict="fail",
                                 data={"findings": findings}, body=f"review {i}"))
    await session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": "admin@e.com", "password": "secret123"})
    return {"h": {"Authorization": f"Bearer {resp.json()['access_token']}"},
            "pid": project.id}


@pytest.mark.asyncio
async def test_suggest_rules_returns_the_class_only_while_connected(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    url = f"{API}/projects/{w['pid']}/rule-suggestions"
    standalone = (await client.get(url, headers=w["h"])).json()
    assert len(standalone) == 3 and {s["kind"] for s in standalone} == {None}

    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=w["h"])
    # The suite's kits and lenses come from its handshake's vocabulary.
    shook = await client.post(f"{API}/integrations/learning-suite/handshake", headers=w["h"],
                              json={"suite": {"name": "review-context", "version": "0.25.0"},
                                    "contract": "2.1",
                                    "vocabulary": {"kits": {"pythonic": {
                                        "lenses": ["correctness"], "modes": ["review"]}}}})
    assert shook.status_code == 200, shook.text
    connected = (await client.get(url, headers=w["h"])).json()
    assert sorted(s["kind"] for s in connected) == ["code", "process"]
    assert all("[ORG:" not in e["text"] for s in connected for e in s["examples"])


@pytest.mark.asyncio
async def test_suggest_rules_answers_the_files_a_theme_names(client: Any, db_session: Any) -> None:
    """The route gives each theme its findings' files (`paths`, the most common first), standalone
    and connected alike: a gate's note and a finding with no path name none."""
    w = await _world(client, db_session)
    url = f"{API}/projects/{w['pid']}/rule-suggestions"
    themes = (await client.get(url, headers=w["h"])).json()
    assert sorted((s["examples"][0]["text"][:8], s["paths"]) for s in themes) == [
        ("Ask the ", []), ("Refund a", []), ("pythonic", ["services/refunds/x.py"])]

    project = await db_session.get(Project, w["pid"])
    tasks = [Task(project_id=project.id or 0, name=f"Export {i}") for i in range(4)]
    db_session.add_all(tasks)
    await db_session.flush()
    note = "Retry the ledger webhook with an idempotency key on every call"
    for task, path in zip(tasks, ["web/ledger.ts", "services/ledger/hook.py",
                                  "services/ledger/hook.py", "y" * 700], strict=True):
        db_session.add(TaskArtifact(task_id=task.id or 0, kind="review", verdict="concerns",
                                    data={"findings": [{"note": note, "path": path}]},
                                    body="review"))
    await db_session.commit()
    [ledger] = [s for s in (await client.get(url, headers=w["h"])).json()
                if s["examples"][0]["text"] == note]
    assert ledger["paths"] == ["services/ledger/hook.py", "web/ledger.ts", "y" * 500]
