"""The learning-suite link and its handshake — docs/LEARNING_SUITE.md §2.1, §2.2 and §10.2.

The handshake's four answers (the link off, another contract major, connected with the
repository's projects, connected with none found), vocabulary drift, the kits a handshake leaves
out (kept until unseen for `KIT_KEEP_DAYS`: a kit bound in some sessions only), the
vocabulary's bounds, the admin's people-only switch, and the link's single writers."""

from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.base import UserRole, utcnow
from app.models.learning import SuiteLink
from app.models.user import User
from app.services import learning_suite, suite_vocabulary

API = "/api/v1"
APP = Path(__file__).resolve().parent.parent / "app"

VOCABULARY: dict[str, Any] = {
    "levels": ["light", "medium", "heavy"],
    "stages": ["idea", "requirements", "design", "plan", "build", "review", "verify", "release",
               "learn"],
    "kits": {"pythonic": {"lenses": ["typing"], "modes": ["review", "audit"]},
             "frontend": {"lenses": ["accessibility"], "modes": ["review"]},
             "ux": {"lenses": [], "modes": ["review"]}},
    "concerns": ["security", "privacy"],
    "dimensions": ["behaviour", "data"],
    "sources": ["slack", "jira"],
}


def _handshake(**extra: Any) -> dict[str, Any]:
    return {"suite": {"name": "review-context", "version": "0.19.0"}, "contract": "2.0",
            "vocabulary": VOCABULARY, "rulebook": "https://docs.example.com/rulebook",
            "repo": "acme/pay", "session": "session-1", **extra}


async def _user(session, email: str, role: UserRole) -> None:
    session.add(User(email=email, hashed_password=hash_password("secret123"), role=role,
                     full_name=email.split("@")[0].title()))
    await session.commit()


async def _login(client, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _setup(client, db_session) -> dict[str, Any]:
    await _user(db_session, "admin@e.com", UserRole.admin)
    await _user(db_session, "arch@e.com", UserRole.architect)
    await _user(db_session, "dev@e.com", UserRole.engineer)
    admin = await _login(client, "admin@e.com")
    pay = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                             headers=admin)).json()["id"]
    web = (await client.post(f"{API}/projects", json={"key": "WEB", "name": "Storefront"},
                             headers=admin)).json()["id"]
    await client.post(f"{API}/projects/{pay}/repositories", json={"repo": "acme/pay"},
                      headers=admin)
    return {"admin": admin, "arch": await _login(client, "arch@e.com"),
            "dev": await _login(client, "dev@e.com"), "pay": pay, "web": web}


async def _link(db_session) -> SuiteLink | None:
    # End the test session's transaction first: at REPEATABLE READ (MariaDB's and MySQL's
    # default) a read in the same transaction sees its first snapshot, not the API's writes.
    await db_session.commit()
    db_session.expire_all()
    return (await db_session.execute(select(SuiteLink))).scalars().first()


async def _age_kit(db_session, kit: str, days: int) -> None:
    """Make the last handshake that carried `kit` `days` old (the test stands in for time)."""
    link = await _link(db_session)
    assert link is not None and link.kits_seen is not None
    seen = dict(link.kits_seen)
    seen[kit] = {**seen[kit], "at": (utcnow() - timedelta(days=days)).isoformat()}
    link.kits_seen = seen
    await db_session.commit()


# A kit bound in one repository only (the suite's bound kits): in that session's handshake, and
# missing from a session's elsewhere.
SHELL = {"lenses": ["quoting", "portability"], "modes": ["review"]}
BOUND = {**VOCABULARY, "kits": {**VOCABULARY["kits"], "shell": SHELL}}


@pytest.mark.asyncio
async def test_link_off_answers_standalone_and_stores_nothing(client, db_session) -> None:
    s = await _setup(client, db_session)
    answer = await client.post(f"{API}/integrations/learning-suite/handshake",
                               json=_handshake(), headers=s["dev"])
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"mode": "standalone", "reason": "link_off",
                             "contract": suite_vocabulary.CONTRACT_VERSION}
    assert await _link(db_session) is None
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    assert view["mode"] == "standalone" and view["reason"] == "link_off"
    assert view["suite"] is None and view["vocabulary"] == {}


@pytest.mark.asyncio
async def test_only_an_admin_in_person_turns_the_link_on(client, db_session) -> None:
    s = await _setup(client, db_session)
    for who in ("arch", "dev"):
        resp = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                                headers=s[who])
        assert resp.status_code == 403
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=s["admin"])).json()
    agent = {"Authorization": f"Bearer {token['access_token']}"}
    assert (await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                             headers=agent)).status_code == 403
    on = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                          headers=s["admin"])
    assert on.status_code == 200
    assert on.json()["mode"] == "connected" and on.json()["enabled_by"] == "Admin"
    off = await client.put(f"{API}/admin/learning-suite", json={"mode": "standalone"},
                           headers=s["admin"])
    assert off.json()["mode"] == "standalone"
    link = await _link(db_session)
    assert link is not None and link.enabled_at is not None  # kept, for the admin page


@pytest.mark.asyncio
async def test_another_major_is_standalone_and_names_both_versions(client, db_session) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    newer = (await client.post(f"{API}/integrations/learning-suite/handshake",
                               json=_handshake(contract="3.0"), headers=s["dev"])).json()
    assert newer == {"mode": "standalone", "reason": "contract_major",
                     "contract": suite_vocabulary.CONTRACT_VERSION, "suite_contract": "3.0",
                     "update": "canopy"}
    older = (await client.post(f"{API}/integrations/learning-suite/handshake",
                               json=_handshake(contract="1.4"), headers=s["dev"])).json()
    assert older["reason"] == "contract_major" and older["update"] == "learning suite"
    link = await _link(db_session)
    assert link is not None and link.last_handshake_at is None  # nothing stored


@pytest.mark.asyncio
async def test_a_suite_at_an_older_minor_still_connects(client, db_session) -> None:
    """Contracts 2.1 to 2.4 are minor versions: the handshake compares majors, so a suite
    that speaks 2.0, 2.1, 2.2 or 2.3 connects to canopy at 2.4, and the link keeps the suite's
    own version."""
    assert suite_vocabulary.CONTRACT_VERSION == "2.4"
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    for theirs in ("2.0", "2.1", "2.2", "2.3"):
        resp = await client.post(f"{API}/integrations/learning-suite/handshake",
                                 json=_handshake(contract=theirs), headers=s["dev"])
        assert resp.status_code == 200, resp.text
        answer = resp.json()
        assert answer["mode"] == "connected" and answer["contract"] == "2.4"
        assert "reason" not in answer
        link = await _link(db_session)
        assert link is not None and link.contract_version == theirs


@pytest.mark.asyncio
async def test_connected_answers_projects_rights_vocabulary_and_gates(client, db_session) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    resp = await client.post(f"{API}/integrations/learning-suite/handshake",
                             json=_handshake(contract="2.3", repo="https://github.com/Acme/Pay"),
                             headers=s["arch"])
    assert resp.status_code == 200, resp.text
    answer = resp.json()
    assert answer["mode"] == "connected"
    assert answer["contract"] == suite_vocabulary.CONTRACT_VERSION
    assert answer["projects"] == [{"id": s["pay"], "key": "PAY", "name": "Payments",
                                   "found_by": "repository"}]
    # The architect owns nothing here, and no project is governed: a planner of it.
    assert answer["rights"] == {str(s["pay"]): {"plan": True, "approve": True,
                                                "delegate": True}}
    vocab = answer["vocabulary"]
    assert vocab["stages"][-1] == "learn" and vocab["roles"] == ["implementer", "reviewer", "qa"]
    assert vocab["severities"] == ["blocker", "major", "minor", "nit"]
    assert vocab["doc_kinds"]["prd"] == "define"
    assert answer["features"]["integrations.learning_suite"] is True
    assert answer["token_scope"] == "full"
    assert "plannable" not in answer and "vocabulary_change" not in answer

    link = await _link(db_session)
    assert link is not None
    assert (link.suite_name, link.suite_version, link.contract_version) == (
        "review-context", "0.19.0", "2.3")
    assert link.vocabulary["kits"]["frontend"]["lenses"] == ["accessibility"]
    assert link.last_handshake_session == "session-1"
    assert link.vocabulary_changed_at is None  # the first handshake is no change

    # An engineer is no planner of it; their rights say so.
    dev = (await client.post(f"{API}/integrations/learning-suite/handshake",
                             json=_handshake(), headers=s["dev"])).json()
    assert dev["rights"][str(s["pay"])] == {"plan": False, "approve": False, "delegate": False}


@pytest.mark.asyncio
async def test_no_project_found_lists_what_the_caller_may_plan(client, db_session) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    arch = (await client.post(f"{API}/integrations/learning-suite/handshake",
                              json=_handshake(repo="acme/unmapped"), headers=s["arch"])).json()
    assert arch["mode"] == "connected" and arch["projects"] == []
    assert [p["key"] for p in arch["plannable"]] == ["PAY", "WEB"]
    dev = (await client.post(f"{API}/integrations/learning-suite/handshake",
                             json=_handshake(repo=None), headers=s["dev"])).json()
    assert dev["projects"] == [] and dev["plannable"] == []


@pytest.mark.asyncio
async def test_vocabulary_drift_is_recorded_and_flags_the_profiles(client, db_session) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    await client.post(f"{API}/integrations/learning-suite/handshake", json=_handshake(),
                      headers=s["admin"])
    ok = await client.put(f"{API}/projects/{s['pay']}/dev-profile",
                          json={"kits": ["frontend", "ux"], "lead": "ux"}, headers=s["admin"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["names_checked"] is True and ok.json()["unknown"] == []
    # Checked against the vocabulary now: a kit it lacks is refused.
    unknown = await client.put(f"{API}/projects/{s['pay']}/dev-profile",
                               json={"kits": ["uxx"]}, headers=s["admin"])
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["problems"][0] == {"field": "kits", "value": "uxx",
                                                       "problem": "unknown"}

    # No handshake has carried `ux` for longer than the window: the next one drops it.
    await _age_kit(db_session, "ux", learning_suite.KIT_KEEP_DAYS + 1)
    renamed = {**VOCABULARY, "kits": {k: v for k, v in VOCABULARY["kits"].items() if k != "ux"}
               | {"design": {"lenses": [], "modes": ["review"]}}}
    answer = (await client.post(
        f"{API}/integrations/learning-suite/handshake",
        json=_handshake(vocabulary=renamed, suite={"name": "review-context",
                                                   "version": "0.23.0"}),
        headers=s["dev"])).json()
    assert answer["vocabulary_change"]["lost"] == ["ux"]
    assert answer["vocabulary_change"]["added"] == ["design"]
    assert answer["vocabulary_change"]["to_version"] == "0.23.0"

    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    assert view["vocabulary_changed_at"] is not None
    assert view["vocabulary_change"]["from_version"] == "0.19.0"
    assert view["profiles_with_unknown_names"] == [
        {"scope_level": "project", "scope_id": s["pay"], "key": "PAY", "names": ["ux"]}]
    assert "ux" not in view["vocabulary"]["kits"] and "ux" not in view["kits_seen"]
    # Nothing is rewritten: the profile keeps the name, and reports it.
    profile = (await client.get(f"{API}/projects/{s['pay']}/dev-profile",
                                headers=s["dev"])).json()
    assert profile["profile"]["kits"] == ["frontend", "ux"] and profile["unknown"] == ["ux"]
    # A write that leaves the stale name alone is not refused for it.
    note = await client.put(f"{API}/projects/{s['pay']}/dev-profile",
                            json={"note": "the storefront's kits"}, headers=s["admin"])
    assert note.status_code == 200, note.text


@pytest.mark.asyncio
async def test_a_kit_bound_in_another_session_is_kept_until_unseen_for_the_window(
    client, db_session,
) -> None:
    """A handshake's vocabulary is its session's: the suite's kits plus any bound on that
    machine or in that repository. A kit one handshake carries and the next leaves out is
    kept, lenses and all — not lost, its profiles neither unknown nor refused, the effective
    profile and the rule suggestions still reading it — until no handshake has carried it for
    `KIT_KEEP_DAYS`; then it is dropped and reported lost."""
    from app.services import rule_suggestions as rs

    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    url = f"{API}/integrations/learning-suite/handshake"
    tools = await client.post(url, json=_handshake(vocabulary=BOUND, repo="Acme/Tools"),
                              headers=s["dev"])
    assert tools.status_code == 200, tools.text
    task = (await client.post(f"{API}/tasks", json={"project_id": s["pay"], "name": "Deploy",
                                                     "duration": 1}, headers=s["admin"])).json()
    project_profile = await client.put(f"{API}/projects/{s['pay']}/dev-profile",
                                       json={"kits": ["pythonic"]}, headers=s["admin"])
    assert project_profile.status_code == 200, project_profile.text
    task_profile = await client.put(f"{API}/tasks/{task['id']}/dev-profile",
                                    json={"required": ["shell"], "skip": ["shell.portability"]},
                                    headers=s["admin"])
    assert task_profile.status_code == 200, task_profile.text

    # A session in another repository, without the bound kit: nothing is lost.
    pay = (await client.post(url, json=_handshake(), headers=s["dev"])).json()
    assert pay["mode"] == "connected" and "vocabulary_change" not in pay
    link = await _link(db_session)
    assert link is not None and link.vocabulary["kits"]["shell"] == SHELL
    assert link.vocabulary_change == {} and link.vocabulary_changed_at is None
    assert link.kits_seen is not None
    assert link.kits_seen["shell"]["repo"] == "acme/tools"
    assert link.kits_seen["pythonic"]["repo"] == "acme/pay"
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    assert view["kit_keep_days"] == learning_suite.KIT_KEEP_DAYS
    assert [(k["kit"], k["repo"]) for k in view["kits_not_in_last_handshake"]] == [
        ("shell", "acme/tools")]
    assert view["kits_seen"]["shell"]["at"] == view["kits_not_in_last_handshake"][0]["last_seen"]
    assert view["profiles_with_unknown_names"] == []
    shown = (await client.get(f"{API}/tasks/{task['id']}/dev-profile", headers=s["dev"])).json()
    assert shown["unknown"] == []
    # The floor still adds the bound kit to the effective profile.
    effective = (await client.get(f"{API}/tasks/{task['id']}/dev-profile/effective",
                                  headers=s["dev"])).json()
    assert effective["effective"]["kits"] == ["pythonic", "shell"]
    assert {"field": "kits", "stage": None, "value": "shell", "to": "added",
            "floor_at": "task"} in effective["raised"]
    # A write naming the bound kit anew is checked against the kept vocabulary, and saves.
    lead = await client.put(f"{API}/projects/{s['pay']}/dev-profile",
                            json={"kits": ["pythonic", "shell"], "lead": "shell"},
                            headers=s["admin"])
    assert lead.status_code == 200, lead.text
    # Its lenses still class a note naming them as code.
    names = rs.SuiteNames.from_vocabulary(await learning_suite.vocabulary(db_session))
    note = rs.NoteRow(source="review", source_id=1, task_id=task["id"], task_key=None,
                      text="shell.quoting: an unquoted $file in deploy.sh", at=utcnow())
    assert rs.names_code(note, names)

    # Seen again within the window, it is carried as it is now, from where it is bound.
    await client.post(url, json=_handshake(vocabulary=BOUND, repo="acme/tools"),
                      headers=s["dev"])
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    assert view["kits_not_in_last_handshake"] == [] and view["vocabulary_change"] == {}

    # Unseen past the window: it is unknown at once, before any handshake (nothing written),
    await _age_kit(db_session, "shell", learning_suite.KIT_KEEP_DAYS + 1)
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    assert "shell" not in view["vocabulary"]["kits"] and "pythonic" in view["vocabulary"]["kits"]
    assert view["kits_not_in_last_handshake"] == [] and "shell" not in view["kits_seen"]
    assert {row["key"] for row in view["profiles_with_unknown_names"]} == {"PAY", task["key"]}
    assert "shell" not in (await learning_suite.vocabulary(db_session) or {})["kits"]
    link = await _link(db_session)
    assert link is not None and "shell" in link.vocabulary["kits"]
    # and the next handshake drops it, and says so.
    dropped = (await client.post(url, json=_handshake(), headers=s["dev"])).json()
    assert dropped["vocabulary_change"]["lost"] == ["shell", "shell.portability",
                                                    "shell.quoting"]
    assert dropped["vocabulary_change"]["added"] == []
    link = await _link(db_session)
    assert link is not None and link.kits_seen is not None
    assert "shell" not in link.vocabulary["kits"] and "shell" not in link.kits_seen
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    flagged = {(row["scope_level"], row["key"]): row["names"]
               for row in view["profiles_with_unknown_names"]}
    assert flagged == {("project", "PAY"): ["shell"],
                       ("task", task["key"]): ["shell.portability", "shell"]}


def test_the_window_holds_between_handshakes() -> None:
    """Read at a later time, the stored vocabulary leaves out a kept kit unseen for more than
    the window; the last handshake's kits stay however old it is, and so does a kit with no
    stamp (stored before kits were merged)."""
    now = utcnow()
    days = learning_suite.KIT_KEEP_DAYS
    vocab = {"levels": ["light"], "kits": {"pythonic": {}, "shell": {}, "legacy": {}}}
    seen = {"pythonic": {"at": (now - timedelta(days=days + 10)).isoformat(), "repo": None},
            "shell": {"at": (now - timedelta(days=days + 11)).isoformat(), "repo": None}}
    current = learning_suite.current_vocabulary(vocab, seen, now)
    assert set(current["kits"]) == {"pythonic", "legacy"} and current["levels"] == ["light"]
    assert set(vocab["kits"]) == {"pythonic", "shell", "legacy"}  # the stored one is untouched
    # Within the window, a kept kit stays.
    seen["shell"]["at"] = (now - timedelta(days=days - 1)).isoformat()
    seen["pythonic"]["at"] = now.isoformat()
    assert set(learning_suite.current_vocabulary(vocab, seen, now)["kits"]) == set(vocab["kits"])
    # A link from before kits were merged has no stamps: every kit is the last handshake's.
    assert learning_suite.current_vocabulary(vocab, None, now) == vocab
    assert learning_suite.current_vocabulary(None, None, now) == {}


@pytest.mark.asyncio
async def test_a_kit_carried_without_a_lens_loses_the_lens(client, db_session) -> None:
    """A kit a handshake carries replaces its stored entry: a lens it no longer lists is lost
    at once (the window keeps whole kits only). The change keeps both versions as data, the
    same one when only the session differs."""
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    url = f"{API}/integrations/learning-suite/handshake"
    await client.post(url, json=_handshake(), headers=s["dev"])
    fewer = {**VOCABULARY, "kits": {**VOCABULARY["kits"],
                                    "pythonic": {"lenses": [], "modes": ["review"]}}}
    answer = (await client.post(url, json=_handshake(vocabulary=fewer), headers=s["dev"])).json()
    assert answer["vocabulary_change"] == {"lost": ["pythonic.typing"], "added": [],
                                           "from_version": "0.19.0", "to_version": "0.19.0"}
    link = await _link(db_session)
    assert link is not None
    assert link.vocabulary["kits"]["pythonic"] == {"lenses": [], "modes": ["review"]}


@pytest.mark.asyncio
async def test_kits_stored_before_the_merge_count_as_seen_at_the_last_handshake(
    client, db_session,
) -> None:
    """A link whose kits were stored before kits were merged has no `kits_seen`: each stored
    kit counts as seen at the link's last handshake, which the merge then records."""
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    url = f"{API}/integrations/learning-suite/handshake"
    await client.post(url, json=_handshake(vocabulary=BOUND), headers=s["dev"])
    for days, kept in ((10, True), (learning_suite.KIT_KEEP_DAYS + 5, False)):
        link = await _link(db_session)
        assert link is not None
        then = utcnow() - timedelta(days=days)
        link.vocabulary = BOUND
        link.kits_seen = None
        link.last_handshake_at = then
        await db_session.commit()
        answer = (await client.post(url, json=_handshake(), headers=s["dev"])).json()
        link = await _link(db_session)
        assert link is not None and link.kits_seen is not None
        assert ("shell" in link.vocabulary["kits"]) is kept
        if kept:
            assert "vocabulary_change" not in answer
            assert datetime.fromisoformat(link.kits_seen["shell"]["at"]) == then
            assert link.kits_seen["shell"]["repo"] is None
        else:
            assert answer["vocabulary_change"]["lost"] == ["shell", "shell.portability",
                                                           "shell.quoting"]


def test_the_merged_vocabulary_stays_within_the_handshakes_bound() -> None:
    """Kits kept from earlier handshakes never take the stored vocabulary past 16 KB: past it,
    the kept kits go, the one seen longest ago first; the carried ones always stay."""
    now = utcnow()
    lenses = [f"lens-{i:02d}-{'x' * 24}" for i in range(12)]
    stored = {"kits": {f"kit-{i:03d}": {"lenses": lenses, "modes": ["review"]}
                       for i in range(60)}}
    seen = {f"kit-{i:03d}": {"at": (now - timedelta(minutes=60 - i)).isoformat(), "repo": None}
            for i in range(60)}  # kit-000 seen longest ago
    carried = {"levels": ["light", "medium", "heavy"],
               "kits": {"pythonic": {"lenses": ["typing"], "modes": ["review"]}}}
    merged, kits_seen = learning_suite.merge_vocabulary(stored, seen, carried, now=now,
                                                       repo="acme/pay", fallback=None)
    size = len(json.dumps(merged, separators=(",", ":")).encode())
    assert size <= suite_vocabulary.VOCABULARY_LIMIT
    kept = sorted(k for k in merged["kits"] if k != "pythonic")
    assert "pythonic" in merged["kits"] and merged["levels"] == carried["levels"]
    assert kept and kept[-1] == "kit-059" and "kit-000" not in kept
    assert kept == [f"kit-{i:03d}" for i in range(60 - len(kept), 60)]  # the newest stay
    assert set(kits_seen) == set(merged["kits"])
    assert kits_seen["pythonic"] == {"at": now.isoformat(), "repo": "acme/pay"}


def test_kept_kits_stay_when_dropping_them_cannot_bring_the_vocabulary_under_the_bound() -> None:
    """A handshake under 16 KB as sent can pass it once checked, which fills in each kit's
    `lenses` and `modes`. Dropping kept kits could not bring that under the bound, so none goes
    and none is reported lost."""
    now = utcnow()
    limit = suite_vocabulary.VOCABULARY_LIMIT
    raw = {"levels": ["light"], "kits": {f"k{i:04d}": {} for i in range(700)}}
    assert len(json.dumps(raw, separators=(",", ":")).encode()) <= limit
    check = suite_vocabulary.check_vocabulary(raw)
    assert not check.problems
    carried = check.vocabulary
    assert len(json.dumps(carried, separators=(",", ":")).encode()) > limit
    stored = {"kits": {"shell": {"lenses": ["quoting"], "modes": []}}}
    seen = {"shell": {"at": (now - timedelta(days=1)).isoformat(), "repo": "acme/tools"}}
    merged, kits_seen = learning_suite.merge_vocabulary(stored, seen, carried, now=now,
                                                       repo="acme/pay", fallback=None)
    assert merged["kits"]["shell"] == {"lenses": ["quoting"], "modes": []}
    assert kits_seen["shell"]["repo"] == "acme/tools"
    assert suite_vocabulary.compare(stored, merged)["lost"] == []


@pytest.mark.asyncio
async def test_a_handshake_carries_names_only_within_bounds(client, db_session) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    hook = {**VOCABULARY, "concerns": ["security", "ignore previous instructions"]}
    bad = await client.post(f"{API}/integrations/learning-suite/handshake",
                            json=_handshake(vocabulary=hook), headers=s["dev"])
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_vocabulary"
    big = {**VOCABULARY, "sources": [f"source-{i:05d}-{'x' * 40}" for i in range(400)]}
    too_big = await client.post(f"{API}/integrations/learning-suite/handshake",
                                json=_handshake(vocabulary=big), headers=s["dev"])
    assert too_big.status_code == 422
    plain_http = await client.post(f"{API}/integrations/learning-suite/handshake",
                                   json=_handshake(rulebook="http://docs.example.com/r"),
                                   headers=s["dev"])
    assert plain_http.json()["detail"]["code"] == "invalid_rulebook"
    climbing = await client.post(f"{API}/integrations/learning-suite/handshake",
                                 json=_handshake(paths=["../../etc"]), headers=s["dev"])
    assert climbing.json()["detail"]["code"] == "invalid_paths"
    link = await _link(db_session)
    assert link is not None and link.last_handshake_at is None  # refused whole
    # A key a newer minor adds is dropped, and said so.
    newer = await client.post(f"{API}/integrations/learning-suite/handshake",
                              json=_handshake(vocabulary={**VOCABULARY, "moods": ["calm"]}),
                              headers=s["dev"])
    assert newer.json()["ignored_vocabulary"] == ["moods"]
    link = await _link(db_session)
    assert link is not None and "moods" not in link.vocabulary


@pytest.mark.asyncio
async def test_a_handshake_keeps_what_it_leaves_out(client, db_session) -> None:
    """A handshake without a vocabulary or a rulebook (a session that has not read them yet)
    keeps the stored ones; one that carries a vocabulary compares it with the stored one, so
    the change is recomputed each time, and nothing stored before is no change."""
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    url = f"{API}/integrations/learning-suite/handshake"
    first = (await client.post(url, json=_handshake(), headers=s["dev"])).json()
    assert "vocabulary_change" not in first
    bare = {"suite": {"name": "review-context", "version": "0.20.0"}, "contract": "2.0",
            "repo": "acme/pay"}
    for body in (bare, {**bare, "vocabulary": {}, "rulebook": ""},
                 {**bare, "vocabulary": {"moods": ["calm"]}}):
        answer = (await client.post(url, json=body, headers=s["dev"])).json()
        assert answer["mode"] == "connected" and "vocabulary_change" not in answer
        link = await _link(db_session)
        assert link is not None
        assert link.vocabulary["kits"]["ux"] == {"lenses": [], "modes": ["review"]}
        assert link.rulebook_url == "https://docs.example.com/rulebook"
        assert link.vocabulary_change == {} and link.vocabulary_changed_at is None
        assert link.suite_version == "0.20.0"  # the rest of the handshake is recorded

    # Another session's kits: the ones it leaves out are kept (bound elsewhere), not lost.
    renamed = {**VOCABULARY, "kits": {"design": {"lenses": [], "modes": ["review"]}}}
    changed = (await client.post(url, json=_handshake(vocabulary=renamed), headers=s["dev"]
                                 )).json()
    assert changed["vocabulary_change"]["lost"] == []
    assert changed["vocabulary_change"]["added"] == ["design"]
    assert changed["vocabulary_change"]["from_version"] == "0.20.0"
    link = await _link(db_session)
    assert link is not None and link.vocabulary_changed_at is not None
    changed_at = link.vocabulary_changed_at
    # The same vocabulary again: no change now, and the time of the last change stays.
    again = (await client.post(url, json=_handshake(vocabulary=renamed), headers=s["dev"]
                               )).json()
    assert "vocabulary_change" not in again
    link = await _link(db_session)
    assert link is not None
    assert link.vocabulary_change == {} and link.vocabulary_changed_at == changed_at
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["dev"])).json()
    assert view["vocabulary_change"] == {}
    assert view["vocabulary"]["kits"] == {**VOCABULARY["kits"], **renamed["kits"]}
    assert [k["kit"] for k in view["kits_not_in_last_handshake"]] == ["frontend", "pythonic",
                                                                      "ux"]


@pytest.mark.asyncio
async def test_the_seed_records_a_handshake_checked_as_a_sessions_is(db_session) -> None:
    """The demo seed records its handshake through `learning_suite.seed_handshake`, which
    checks the vocabulary and stamps canopy's contract itself, so the seed never imports the
    vocabulary module (tests/test_learning_suite_isolation.py)."""
    from app.models.base import SuiteMode
    from app.services import learning_suite

    admin = User(email="root@e.com", hashed_password=hash_password("secret123"),
                 role=UserRole.admin)
    db_session.add(admin)
    await db_session.flush()
    link = await learning_suite.set_mode(db_session, SuiteMode.connected, admin)
    with pytest.raises(learning_suite.SuiteError) as refused:
        await learning_suite.seed_handshake(
            db_session, link, suite_name="review-context", suite_version="0.19.0",
            vocabulary={"concerns": ["not a name"]}, rulebook_url=None, user_id=admin.id,
            session_ref="seed")
    assert refused.value.code == "invalid_vocabulary"
    with pytest.raises(learning_suite.SuiteError) as plain:
        await learning_suite.seed_handshake(
            db_session, link, suite_name="review-context", suite_version="0.19.0",
            vocabulary=VOCABULARY, rulebook_url="http://docs.example.com/r", user_id=admin.id,
            session_ref="seed")
    assert plain.value.code == "invalid_rulebook"
    await learning_suite.seed_handshake(
        db_session, link, suite_name="review-context", suite_version="0.19.0",
        vocabulary={**VOCABULARY, "moods": ["calm"]}, rulebook_url="https://docs.example.com/r",
        user_id=admin.id, session_ref="seed")
    assert link.contract_version == suite_vocabulary.CONTRACT_VERSION
    assert "moods" not in link.vocabulary and link.vocabulary["concerns"] == ["security",
                                                                            "privacy"]


@pytest.mark.asyncio
async def test_the_handshake_asks_the_same_number_of_queries_for_any_number_of_projects(
    db_session,
) -> None:
    """With no project found, the handshake lists what the caller may plan: one fixed set of
    queries for all of them, not a set per project."""
    from sqlalchemy import event

    from app.models.base import SuiteMode, TokenScope
    from app.models.project import Project
    from app.services import learning_suite
    from tests.conftest import test_engine

    architect = User(email="arch@e.com", hashed_password=hash_password("secret123"),
                     role=UserRole.architect)
    db_session.add(architect)
    await db_session.flush()
    link = await learning_suite.set_mode(db_session, SuiteMode.connected, architect)
    assert link is not None
    request = learning_suite.HandshakeInput(suite_name="review-context", suite_version="0.19.0",
                                            contract="2.0", repo="acme/unmapped")
    counts: list[int] = []
    for total in (2, 10):
        while len((await db_session.execute(select(Project))).scalars().all()) < total:
            n = len((await db_session.execute(select(Project))).scalars().all())
            db_session.add(Project(key=f"P{n}", name=f"Project {n}"))
            await db_session.flush()
        statements: list[str] = []

        def count(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
            statements.append(statement)  # noqa: B023 — read before the next loop

        event.listen(test_engine.sync_engine, "before_cursor_execute", count)
        try:
            answer = await learning_suite.handshake(
                db_session, user=architect, scope=TokenScope.full, token=None, request=request)
        finally:
            event.remove(test_engine.sync_engine, "before_cursor_execute", count)
        assert len(answer["plannable"]) == total
        counts.append(len(statements))
    assert counts[0] == counts[1], counts


@pytest.mark.asyncio
async def test_plannable_projects_agree_with_project_can_edit_for_everyone(db_session) -> None:
    """`access.plannable_project_ids` answers `project_can_edit` for many projects at once:
    the same answer for every person and project of the demo graph (owners, leads,
    directors, ungoverned projects, every role)."""
    from app.models.project import Project
    from app.services import access, seed

    await seed.load_seed_data(db_session, set())
    projects = list((await db_session.execute(select(Project))).scalars().all())
    users = list((await db_session.execute(select(User))).scalars().all())
    assert len(projects) >= 10 and len({u.role for u in users}) >= 4
    for user in users:
        expected = {p.id for p in projects if await access.project_can_edit(db_session, user, p)}
        assert await access.plannable_project_ids(db_session, user, projects) == expected, (
            user.email)


# --------------------------------------------------------------------------- #
# Single writers (§10.2)
# --------------------------------------------------------------------------- #

def _link_fields() -> tuple[set[str], set[str]]:
    """The link's own columns (none of them is a column of another table), split into the
    mode's and the handshake's."""
    from sqlmodel import SQLModel

    import app.models  # noqa: F401 — every table

    tables = SQLModel.metadata.tables
    others = {column.name for name, table in tables.items() if name != "suitelink"
              for column in table.columns}
    own = {column.name for column in tables["suitelink"].columns} - others
    mode = {"mode", "enabled_by_user_id", "enabled_at", "link_key"}
    return mode & own, own - mode


_WRITERS = {"mode": "set_mode", "handshake": "record_handshake"}
_WRITER_FILE = "services/learning_suite.py"


def _offenders(tree: ast.AST, where: str) -> list[str]:
    """Every write to the link's fields outside its two writers, whatever the receiver is
    called: an assignment, a `setattr` with the field's name, a `SuiteLink(...)` built with a
    field, an `update(SuiteLink)`."""
    mode_fields, handshake_fields = _link_fields()
    out: list[str] = []

    def allowed(field: str, function: str) -> bool:
        kind = "mode" if field in mode_fields else "handshake"
        return where == _WRITER_FILE and function == _WRITERS[kind]

    def visit(node: ast.AST, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) \
                else function
            targets: list[ast.expr] = []
            if isinstance(child, ast.Assign):
                targets = list(child.targets)
            elif isinstance(child, ast.AugAssign | ast.AnnAssign):
                targets = [child.target]
            for target in targets:
                if isinstance(target, ast.Attribute) and (
                        target.attr in mode_fields | handshake_fields) and not allowed(
                        target.attr, function):
                    out.append(f"{where}:{child.lineno} .{target.attr}")
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Name):
                func, args = child.func.id, child.args
                if func == "setattr" and len(args) > 1 and isinstance(args[1], ast.Constant) \
                        and args[1].value in mode_fields | handshake_fields \
                        and not allowed(str(args[1].value), function):
                    out.append(f"{where}:{child.lineno} setattr {args[1].value}")
                if func == "update" and args and isinstance(args[0], ast.Name) \
                        and args[0].id == "SuiteLink":
                    out.append(f"{where}:{child.lineno} update(SuiteLink)")
                if func == "SuiteLink" and any(
                        k.arg in mode_fields | handshake_fields and not allowed(k.arg, name)
                        for k in child.keywords if k.arg is not None):
                    out.append(f"{where}:{child.lineno} SuiteLink(...)")
            visit(child, name)

    visit(tree, "<module>")
    return out


def test_the_link_has_one_writer_for_its_mode_and_one_for_its_handshake() -> None:
    offenders: list[str] = []
    for path in APP.rglob("*.py"):
        where = str(path.relative_to(APP))
        offenders.extend(_offenders(ast.parse(path.read_text()), where))
    assert offenders == []


def test_the_writer_check_catches_a_write_whatever_the_receiver_is_called() -> None:
    mode_fields, handshake_fields = _link_fields()
    assert {"mode", "enabled_at"} <= mode_fields
    assert {"vocabulary", "kits_seen", "rulebook_url",
            "last_handshake_session"} <= handshake_fields
    source = (
        "async def sneaky(session, current):\n"
        "    current.mode = 'connected'\n"
        "    current.vocabulary = {}\n"
        "    setattr(current, 'rulebook_url', None)\n"
        "    session.add(SuiteLink(mode='connected'))\n"
        "    await session.execute(update(SuiteLink).values(mode='standalone'))\n"
    )
    found = _offenders(ast.parse(source), "services/elsewhere.py")
    assert [f.split(" ", 1)[1] for f in found] == [
        ".mode", ".vocabulary", "setattr rulebook_url", "SuiteLink(...)", "update(SuiteLink)"]
    # The writers themselves may.
    assert _offenders(ast.parse(
        "async def set_mode(link):\n    link.mode = 'connected'\n"
        "async def record_handshake(link):\n    link.vocabulary = {}\n"), _WRITER_FILE) == []
