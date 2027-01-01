"""Rule suggestions — docs/AGENT_EXECUTION.md §21 Phase 4 (pure).

When the same request-changes note or review finding keeps coming back, the team is teaching
the same lesson by hand. This module groups recurring notes (people's request-changes notes on
gates, reviewers' findings on failed or concerned reviews) by the words they share and offers
each recurring theme as a candidate rule. A session can stage one as a `rule` proposal; a person
accepts it in Reviews (rules stay human-written — §10).

The notes are content (people's and agents' words): they are shown as evidence and never
treated as instructions.

**Connected to the learning suite** (docs/LEARNING_SUITE.md §7, C5), the suite already holds the
lessons a review teaches about code. A note or finding whose text cites a rule with `[ORG:…]`
is left out: the rule is already held, whether it is a house rule of the suite's
(`[ORG:pay.web.clickable-roles]`) or canopy's own rule as the suite cites it
(`[ORG:canopy.<project>.<slug>]`). Only the text counts: a suite finding is left out when its
note carries the reference. A theme is made of what the findings say, never of what the suite
writes around it in a note: its verifier's word, and for a finding that depends on an answer
(suite 0.46) the question with what its answer changes (`lesson`); the evidence keeps each note
as it was written. Each theme is classed `code` — at least half its notes name one of the
suite's kits or lenses in the suite's own form (`pythonic.security`, `kit:ux`, `lens:copy`,
`ux-first-principles`, or a kit's finding id `pythonic.F-3` / `frontend.P-2`) — or `process`.
A path, a date or a list of environments never makes a theme code (`dev/staging/prod`,
`12/03/2026`, a finding's file): a lesson about process is often told about a file. When
unsure a theme is `process`, which is the safe side — a person sees a process theme as a
delivery rule to draft, while a code theme leaves canopy: the suite offers it at a connected
feature's learn step as a proposal for one of its knowledge packs, curated in the suite
(docs/LEARNING_SUITE.md §16.12). Standalone, nothing changes and no theme has a class.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

MIN_OCCURRENCES = 3
MIN_TASKS = 2
SIMILARITY = 0.4  # Jaccard over content words, to join a theme
THEME_PATHS = 10  # the files a theme names (RuleSuggestionRead.paths)
PATH_MAX = 500  # a finding's path, as the route keeps it

_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could", "did", "do",
    "does", "for", "from", "had", "has", "have", "how", "if", "in", "into", "is", "it", "its",
    "just", "more", "most", "must", "need", "needs", "no", "not", "of", "on", "or", "our",
    "please", "should", "so", "some", "still", "such", "than", "that", "the", "their", "them",
    "then", "there", "these", "they", "this", "those", "to", "too", "use", "used", "using",
    "very", "was", "we", "were", "what", "when", "where", "which", "while", "who", "why",
    "will", "with", "without", "would", "you", "your", "also", "again", "here", "like", "make",
    "makes", "made", "add", "added", "adds", "get", "got", "one", "two", "all", "any", "each",
    "other", "only", "same", "see", "seen",
})
_WORD = re.compile(r"[a-z][a-z0-9_-]{2,}")


_HOUSE_RULE = "[org:"
_SUITE_NAME = re.compile(r"(?:kit|lens):\s*([a-z0-9_-]+)|\b([a-z0-9_-]+)\.([a-z0-9_-]+)\b|"
                         r"\b([a-z0-9_-]+)-first-principles\b")
# A kit's finding id in a review across kits, case-folded: `<kit>.f-<n>` (a kit's own review)
# or `<kit>.p-<n>` (a kit's pass).
_FINDING_ID = re.compile(r"[fp]-\d+")
# Reviewers whose findings carry an id like a kit's, but which are not kits.
_NOT_KITS = frozenset({"context", "holistic", "blind"})
# What the suite writes around a finding's lesson in its note, `<id> [ORG:<rule>]: <title> <tail>`
# (its hub's `finding_note` and `note_tail`): the verifier's word, or how an earlier review's
# finding stands; and for a finding that depends on an answer, its question at the note's end.
_SUITE_MARK = re.compile(r"\((?:confirmed|unsure|unverified|from the last review, [a-z ]+)\)")
_QUESTION_START, _QUESTION_UNSAID = "Depends on: ", "Depends on an answer."
# What the answer changes, in the suite's whole form or as it cuts a long one: without it, a
# sentence that starts alike is a person's own.
_QUESTION_CHANGES = re.compile(r" Needed if (?:.*\. Otherwise: |.*…$)", re.S)


@dataclass(frozen=True)
class SuiteNames:
    """The suite's kits and lenses, from the stored vocabulary — every kit a handshake carried in
    the last 30 days (`learning_suite.vocabulary`; connected only)."""

    kits: frozenset[str] = frozenset()
    lenses: frozenset[str] = frozenset()  # plain names and `<kit>.<lens>`

    @classmethod
    def from_vocabulary(cls, vocabulary: dict[str, object] | None) -> SuiteNames:
        kits_raw = (vocabulary or {}).get("kits")
        kits: set[str] = set()
        lenses: set[str] = set()
        if isinstance(kits_raw, dict):
            for kit, entry in kits_raw.items():
                kits.add(str(kit).lower())
                for lens in (entry or {}).get("lenses", []) if isinstance(entry, dict) else []:
                    lenses.add(str(lens).lower())
                    lenses.add(f"{str(kit).lower()}.{str(lens).lower()}")
        return cls(frozenset(kits), frozenset(lenses))


@dataclass
class NoteRow:
    source: str  # gate | review
    source_id: int
    task_id: int
    task_key: str | None
    text: str
    at: datetime
    path: str | None = None  # a review finding's path


@dataclass
class Theme:
    key: str
    words: list[str]
    notes: list[NoteRow] = field(default_factory=list)
    kind: str | None = None  # code | process, connected only

    @property
    def tasks(self) -> list[str]:
        out: list[str] = []
        for note in self.notes:
            label = note.task_key or f"#{note.task_id}"
            if label not in out:
                out.append(label)
        return out

    @property
    def paths(self) -> list[str]:
        """The files its notes name (a review finding's path), each once, the most common first
        (a tie in the order the notes came), at most THEME_PATHS of at most PATH_MAX characters:
        where the lesson is about, so the learning suite files a code theme in the knowledge pack
        of its most common file (docs/LEARNING_SUITE.md §18, ask 12)."""
        counts = Counter(note.path[:PATH_MAX] for note in self.notes if note.path)
        return [path for path, _ in counts.most_common(THEME_PATHS)]


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def words(text: str) -> frozenset[str]:
    """The content words of a note (lowercase, stop words out, crude stemming). A finding's id
    (`f-3`, `p-2`) is no word: two findings that share only their id share no lesson."""
    return frozenset(_stem(w) for w in _WORD.findall(text.lower())
                     if w not in _STOP and not _FINDING_ID.fullmatch(w))


def lesson(text: str) -> str:
    """A suite finding's own words: its note without the suite's mark and without the question it
    depends on. The suite asks one question about many findings and many about one lesson, so the
    question's words would join what is apart and part what is alike."""
    text = text.rstrip()
    start = text.rfind(_QUESTION_START)
    if start >= 0 and _QUESTION_CHANGES.search(text, start):
        text = text[:start].rstrip()
    return _SUITE_MARK.sub(" ", text.removesuffix(_QUESTION_UNSAID))


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def slug(parts: Iterable[str]) -> str:
    return "-".join(parts)[:60].strip("-") or "recurring-note"


def themes(notes: Sequence[NoteRow], *, connected: bool = False) -> list[Theme]:
    """Group notes whose content words overlap (greedy, oldest first, against each theme's
    first note) — small, explainable, deterministic. Connected, a note's words are its lesson's
    (`lesson`)."""
    groups: list[tuple[frozenset[str], list[tuple[NoteRow, frozenset[str]]]]] = []
    for note in sorted(notes, key=lambda n: (n.at, n.source_id)):
        bag = words(lesson(note.text) if connected else note.text)
        if len(bag) < 2:
            continue
        for anchor, members in groups:
            if _jaccard(anchor, bag) >= SIMILARITY:
                members.append((note, bag))
                break
        else:
            groups.append((bag, [(note, bag)]))
    out: list[Theme] = []
    for anchor, members in groups:
        counts = Counter(w for _, bag in members for w in bag)
        common = [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
                  if w in anchor][:3]
        out.append(Theme(key=slug(common), words=common, notes=[note for note, _ in members]))
    return out


def cites_house_rule(note: NoteRow) -> bool:
    """The note or finding cites a rule with `[ORG:…]`, so the lesson is already a rule: a
    house rule the suite holds, or canopy's own rule as the suite cites it
    (`[ORG:canopy.<project>.<slug>]`). Only the note's text is read."""
    return _HOUSE_RULE in note.text.lower()


def names_code(note: NoteRow, suite: SuiteNames) -> bool:
    """The note names one of the suite's kits or lenses as the suite writes them — the suite's
    own words for its code conventions — or carries a kit's finding id (`pythonic.F-3`,
    `frontend.P-2`; `context.`, `holistic.` and `blind.` are reviewers, not kits). A path (the
    finding's, or one in the note), a date or a list of environments does not count."""
    text = note.text.lower()
    for found in _SUITE_NAME.finditer(text):
        named, kit, lens, plugin = found.groups()
        if named and (named in suite.kits or named in suite.lenses):
            return True
        if kit and lens and f"{kit}.{lens}" in suite.lenses:
            return True
        if (kit and lens and kit in suite.kits and kit not in _NOT_KITS
                and _FINDING_ID.fullmatch(lens)):
            return True
        if plugin and plugin in suite.kits:
            return True
    return False


def classify(theme: Theme, suite: SuiteNames) -> str:
    """`code` when at least half the theme's notes name the suite's kits or lenses
    (`names_code`), else `process`."""
    coded = sum(1 for note in theme.notes if names_code(note, suite))
    return "code" if theme.notes and coded * 2 >= len(theme.notes) else "process"


def suggest(
    notes: Sequence[NoteRow],
    existing_rules: Sequence[tuple[str, str, str]] = (),
    *,
    suite: SuiteNames | None = None,
) -> list[Theme]:
    """Recurring themes — at least MIN_OCCURRENCES notes across MIN_TASKS tasks — that no
    existing rule (key, title, body) already covers, most frequent first. With `suite`
    (connected), notes citing a house rule are left out and each theme is classed."""
    covered = [(key, words(f"{key.replace('-', ' ')} {title} {body}"))
               for key, title, body in existing_rules]
    if suite is not None:
        notes = [note for note in notes if not cites_house_rule(note)]
    out: list[Theme] = []
    for theme in themes(notes, connected=suite is not None):
        if len(theme.notes) < MIN_OCCURRENCES or len(theme.tasks) < MIN_TASKS:
            continue
        top = set(theme.words)
        # Covered: a rule with the same key, or one that says the theme's main words already.
        if any(key == theme.key or len(top & rule) >= max(1, len(top) - 1)
               for key, rule in covered):
            continue
        if suite is not None:
            theme.kind = classify(theme, suite)
        out.append(theme)
    return sorted(out, key=lambda t: (-len(t.notes), t.key))
