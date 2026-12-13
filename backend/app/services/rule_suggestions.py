"""Rule suggestions — docs/AGENT_EXECUTION.md §21 Phase 4 (pure).

When the same request-changes note or review finding keeps coming back, the team is teaching
the same lesson by hand. This module groups recurring notes (people's request-changes notes on
gates, reviewers' findings on failed or concerned reviews) by the words they share and offers
each recurring theme as a candidate rule. A session can stage one as a `rule` proposal; a person
accepts it in Reviews (rules stay human-written — §10).

The notes are content (people's and agents' words): they are shown as evidence and never
treated as instructions.

**Connected to the learning suite** (docs/LEARNING_SUITE.md §7, C5), the suite already holds the
lessons a review teaches about code: a note or finding that cites one of its house rules
(`[ORG:…]`) is left out, and each theme is classed `code` — at least half its notes name a path
(a finding's own, or one written in the note) or one of the suite's kits or lenses in the
suite's own form (`pythonic.security`, `kit:ux`, `lens:copy`, `ux-first-principles`) — or
`process`. A code theme goes to the suite's Inbox; only a process theme becomes a delivery rule.
Standalone, nothing changes and no theme has a class.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

MIN_OCCURRENCES = 3
MIN_TASKS = 2
SIMILARITY = 0.4  # Jaccard over content words, to join a theme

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
_CODE_FILE = re.compile(
    r"(?<![\w:/])(?:[\w.-]+/)*[\w-]+\.(?:py|pyi|ts|tsx|js|jsx|mjs|cjs|go|rs|java|kt|kts|rb|php|"
    r"cs|swift|scala|sql|sh|ya?ml|json|toml|css|scss|html|vue|svelte|tf|proto|c|h|cpp|hpp)\b",
    re.IGNORECASE)
# A directory written as one: two segments or more ending in a slash, or three or more.
_CODE_DIR = re.compile(r"(?<![\w:/.])[\w-]+/(?:[\w-]+/)+|(?<![\w:/.])[\w-]+(?:/[\w-]+){2,}")
_SUITE_NAME = re.compile(r"(?:kit|lens):\s*([a-z0-9_-]+)|\b([a-z0-9_-]+)\.([a-z0-9_-]+)\b|"
                         r"\b([a-z0-9_-]+)-first-principles\b")


@dataclass(frozen=True)
class SuiteNames:
    """The suite's kits and lenses, from the last handshake's vocabulary (connected only)."""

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


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def words(text: str) -> frozenset[str]:
    """The content words of a note (lowercase, stop words out, crude stemming)."""
    return frozenset(_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def slug(parts: Iterable[str]) -> str:
    return "-".join(parts)[:60].strip("-") or "recurring-note"


def themes(notes: Sequence[NoteRow]) -> list[Theme]:
    """Group notes whose content words overlap (greedy, oldest first, against each theme's
    first note) — small, explainable, deterministic."""
    groups: list[tuple[frozenset[str], list[NoteRow]]] = []
    for note in sorted(notes, key=lambda n: (n.at, n.source_id)):
        bag = words(note.text)
        if len(bag) < 2:
            continue
        for anchor, members in groups:
            if _jaccard(anchor, bag) >= SIMILARITY:
                members.append(note)
                break
        else:
            groups.append((bag, [note]))
    out: list[Theme] = []
    for anchor, members in groups:
        counts: dict[str, int] = {}
        for note in members:
            for w in words(note.text):
                counts[w] = counts.get(w, 0) + 1
        common = [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
                  if w in anchor][:3]
        out.append(Theme(key=slug(common), words=common, notes=members))
    return out


def cites_house_rule(note: NoteRow) -> bool:
    """The note or finding cites one of the suite's house rules, which it already holds."""
    return _HOUSE_RULE in note.text.lower()


def names_code(note: NoteRow, suite: SuiteNames) -> bool:
    """The note names a path (its finding's, or one written in it) or one of the suite's kits
    or lenses as the suite writes them."""
    if note.path and note.path.strip():
        return True
    text = note.text.lower()
    if _CODE_FILE.search(text) or _CODE_DIR.search(text):
        return True
    for found in _SUITE_NAME.finditer(text):
        named, kit, lens, plugin = found.groups()
        if named and (named in suite.kits or named in suite.lenses):
            return True
        if kit and lens and f"{kit}.{lens}" in suite.lenses:
            return True
        if plugin and plugin in suite.kits:
            return True
    return False


def classify(theme: Theme, suite: SuiteNames) -> str:
    """`code` when at least half the theme's notes name code (`names_code`), else `process`."""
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
    for theme in themes(notes):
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
