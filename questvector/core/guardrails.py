"""Output check for AI-generated summaries (PRD R14, ADR-0032).

A summary is untrusted text. Before it is shown or exported, :func:`check_narrative`
does two separate things:

* **Strip** everything that isn't the one summary paragraph: a heading or "Here is
  ..." line before it, and a second paragraph, horizontal rule, italic or bracketed
  note, or "Note:" line after it. What was removed is reported, never dropped silently.
* **Flag** sentences the user should review: a number, a capitalized name or technology
  term, or a depth word ("hands-on", "expert") that isn't in the dossier text that was
  sent to the model, and third-person pronouns. Flags never block an export and never
  go into the exported file.

"Appears in the dossier text" means the sent text, not the job description. Terms are
compared the ADR-0027 way (:mod:`questvector.core.normalize`), so "K8s", "CI/CD" and
"SOC 2" meet their canonical forms. The false positives and misses this accepts are
listed in ADR-0032 and pinned by ``tests/test_guardrails.py``.

A fifth flag, ``combined_claim`` (backlog item 22, ADR-0036), catches a claim that joins
two true facts from different dossier lines ("ran a multi-region platform" and "led 12
database migrations" becoming "led multi-region migrations"), which none of the flags
above can see because every word is in the dossier. Each dossier line is one excerpt. A
sentence is cut into claims; a claim is flagged when the distinctive words it uses are
found in the dossier but no single line holds them all. Its false positives and misses
are listed in ADR-0036 and pinned by ``tests/test_combined_claim_check.py``.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from questvector.core.normalize import normalize_text, normalized_tokens

_RULE_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\S")
_WRAPPED_NOTE_RE = re.compile(r"^\s*(?:\*[^*].*\*|_[^_].*_|\[.*\]|\(.*\))\s*$")
_NOTE_RE = re.compile(r"^\s*(?:\*+|_+)?\s*(?:note|notes|disclaimer)\b\s*(?:\*+|_+)?\s*[:\-]", re.I)
_PREAMBLE_RE = re.compile(r"^\s*(?:here(?:'s| is| are)|sure|certainly|below is)\b.*:\s*$", re.I)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])\$?\d[\d,]*(?:\.\d+)?(?:%|[KkMmBb]\b|\+)?")
_TERM_RE = re.compile(
    r"[A-Z][A-Za-z0-9+#]*(?:[/.-][A-Za-z0-9+#]+)*(?:\s\d+(?:\.\d+)?)?(?![A-Za-z0-9+#])"
)
_THIRD_PERSON_RE = re.compile(
    r"\b(?:he|she|his|her|hers|him|himself|herself)\b|\bthe candidate\b", re.I
)
_THEY_RE = re.compile(r"\b(?:they|them|their|theirs|themselves)\b", re.I)
_FIRST_PERSON_RE = re.compile(r"\bI\b|(?i:\b(?:my|me|myself|mine)\b)")
_DEPTH_RE = re.compile(
    r"\b(?:hands[\s-]on|expert(?:ise|ly)?|deep(?:ly)?|extensive(?:ly)?|advanced|"
    r"mastery|seasoned|proficient|specialist)\b",
    re.I,
)
_SNIPPET_LEN = 120
_REASONS = {
    "unsupported_number": "number not in the dossier text sent to the model",
    "unsupported_term": "name or term not in the dossier text sent to the model",
    "third_person": "third-person wording (a summary is first person)",
    "depth_claim": "depth claim the dossier text doesn't make",
    "combined_claim": (
        "these parts come from different dossier lines but are joined in one claim; "
        "check the work really went together"
    ),
}


@dataclass(frozen=True, slots=True)
class NarrativeFlag:
    """One sentence of a summary the user should review.

    Attributes:
        kind: ``"unsupported_number"``, ``"unsupported_term"``, ``"third_person"``,
            ``"depth_claim"`` or ``"combined_claim"``.
        sentence: The sentence, verbatim.
        terms: The numbers, names or words that triggered the flag.
        parts: For ``combined_claim`` only: ``terms`` grouped by the dossier line each
            group comes from. Empty for every other kind.
    """

    kind: str
    sentence: str
    terms: tuple[str, ...] = field(default_factory=tuple)
    parts: tuple[tuple[str, ...], ...] = field(default_factory=tuple)

    def message(self) -> str:
        """Return a one-line, plain-text description of the flag."""
        snippet = self.sentence
        if len(snippet) > _SNIPPET_LEN:
            snippet = snippet[: _SNIPPET_LEN - 3] + "..."
        reason = _REASONS.get(self.kind, self.kind)
        named = (
            " | ".join(", ".join(part) for part in self.parts)
            if self.parts
            else ", ".join(self.terms)
        )
        return f'{named}: {reason} -- "{snippet}"'

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form (``parts`` only when there are any)."""
        data: dict[str, Any] = {
            "kind": self.kind,
            "sentence": self.sentence,
            "terms": list(self.terms),
        }
        if self.parts:
            data["parts"] = [list(part) for part in self.parts]
        return data


@dataclass(frozen=True, slots=True)
class NarrativeCheck:
    """The result of checking one generated summary.

    Attributes:
        text: The summary paragraph only, safe to show and export.
        removed: Text that was stripped (notes, extra paragraphs, headings), in order.
        flags: Sentences to review. Display only.
    """

    text: str
    removed: tuple[str, ...] = field(default_factory=tuple)
    flags: tuple[NarrativeFlag, ...] = field(default_factory=tuple)

    def report_lines(self) -> list[str]:
        """Return the plain-text lines shown to the user after a check."""
        lines = [f"Removed from the summary (not exported): {item}" for item in self.removed]
        lines += [f"Review: {flag.message()}" for flag in self.flags]
        return lines

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form used by ``--json`` and the desktop bridge."""
        return {
            "text": self.text,
            "removed": list(self.removed),
            "flags": [flag.to_dict() for flag in self.flags],
        }


def _is_extra(line: str) -> bool:
    return bool(
        _RULE_RE.match(line)
        or _WRAPPED_NOTE_RE.match(line)
        or _NOTE_RE.match(line)
        or _HEADING_RE.match(line)
    )


def strip_extras(raw: str) -> tuple[str, tuple[str, ...]]:
    """Keep the summary paragraph and report everything else.

    Args:
        raw: The model's output.

    Returns:
        ``(summary, removed)``. If nothing recognizable is left as a summary, the
        stripped input is returned unchanged with nothing removed.
    """
    lines = raw.strip().splitlines()
    removed: list[str] = []
    start = 0
    while start < len(lines):
        line = lines[start]
        if not line.strip():
            start += 1
        elif _HEADING_RE.match(line) or _PREAMBLE_RE.match(line):
            removed.append(line.strip())
            start += 1
        else:
            break

    summary_lines: list[str] = []
    end = start
    while end < len(lines):
        line = lines[end]
        if not line.strip():
            if summary_lines:
                break
        elif summary_lines and _is_extra(line):
            break
        else:
            summary_lines.append(line.strip())
        end += 1

    if not summary_lines:
        return raw.strip(), ()

    group: list[str] = []
    for line in [*lines[end:], ""]:
        if line.strip() and not _RULE_RE.match(line):
            group.append(line.strip())
        elif group:
            removed.append(" ".join(group))
            group = []
    return " ".join(summary_lines), tuple(removed)


def split_sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]


def _number_key(number: str) -> str:
    return number.replace(",", "").lower()


def _depth_key(word: str) -> str:
    return re.sub(r"[\s-]+", " ", word.lower())


def _term_is_checked(sentence: str, match: re.Match[str]) -> bool:
    term = match.group(0)
    if term == "I":
        return False
    leading = len(sentence) - len(sentence.lstrip("\"'([ "))
    if match.start() != leading:
        return True
    # A sentence's first word is capitalized anyway; check it only when it is
    # visibly a name (mixed case, an acronym, or has a digit).
    return any(ch.isupper() for ch in term[1:]) or any(ch.isdigit() for ch in term)


# --- combined claims (backlog item 22, ADR-0036) ------------------------------------------

#: A word found in more than this many dossier lines is too common to show that two facts
#: belong together ("AWS" named in six bullets, "supply" in a dozen), so it is ignored.
COMMON_WORD_EXCERPTS = 3

#: Words a summary swaps freely for one another ("led" for "managed", "cut" for
#: "reduced") or that say nothing about the work. They are ignored when deciding whether a
#: claim sits in one dossier line, so changing one of them is an accepted miss (ADR-0036).
LIGHT_WORDS = (
    "managed", "manage", "managing", "led", "lead", "leading", "ran", "run", "running",
    "built", "build", "building", "developed", "develop", "developing", "wrote", "write",
    "written", "authored", "author", "established", "establish", "implemented",
    "implement", "implementing", "introduced", "introduce", "introducing", "created",
    "create", "owned", "own", "oversaw", "oversee", "delivered", "deliver", "drove",
    "drive", "handled", "handle", "set", "reduced", "reduce", "reduction", "cut",
    "lowered", "lower", "decreased", "decrease", "improved", "improve", "improving",
    "raised", "raise", "increased", "increase", "used", "use", "worked", "responsible",
    "experience", "professional", "proven", "record", "participated", "maintained",
    "automated", "automating", "automate", "presented", "focused", "expertise", "skilled",
    "leadership", "strong",
)  # fmt: skip

_CLAIM_STOPWORDS = frozenset(
    {
        "i", "a", "an", "the", "of", "in", "on", "to", "for", "with", "by", "through",
        "using", "including", "that", "which", "where", "while", "and", "or", "as", "at",
        "from", "into", "across", "over", "all", "my", "me", "am", "have", "has", "had",
        "be", "been", "is", "are", "was", "were", "also", "additionally", "well", "such",
        "other", "more", "than", "it", "its", "this", "these", "those", "their", "his",
        "her", "via", "under", "within", "during", "so", "thereby", "enabling", "ensuring",
        "allowing", "resulting", "not", "no", "both", "each", "per",
    }
)  # fmt: skip
# A claim is never cut where one of these follows ("..., resulting in", "... to consolidate",
# "..., where I led"): the linking word ties the next part to the one before it.
_LINK_WORDS = frozenset(
    {
        "resulting", "including", "using", "through", "by", "to", "that", "which", "where",
        "with", "for", "thereby", "enabling", "ensuring", "allowing", "so", "from", "into",
        "across", "over", "via", "under", "within", "during", "in", "of", "on", "at", "as",
    }
)  # fmt: skip
# After one of these a following "and" or comma plus a noun phrase stays in the same claim
# ("resulting in $2.3M in savings and a 12% reduction in freight spend").
_CONTINUING_LINKS = frozenset(
    {"resulting", "including", "enabling", "ensuring", "thereby", "allowing", "which"}
)
# The em dash and en dash are written as escapes so no ambiguous character is in the source.
_CLAIM_SEPARATORS = frozenset({",", ";", "\u2014", "\u2013", "and", "while"})
_CLAIM_SKIPPED = frozenset({"i", "also", "additionally", "then"})
_IRREGULAR_VERBS = frozenset(
    {"led", "ran", "built", "wrote", "cut", "set", "kept", "grew", "drove", "made", "took"}
)
_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12", "twenty": "20", "thirty": "30",
}  # fmt: skip
_CLAIM_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.#/_'-]*|\$?\d+(?:,\d{3})*(?:\.\d+)?%?[KkMmBb]?")
_CLAIM_TOKEN_RE = re.compile(rf"{_CLAIM_WORD_RE.pattern}|[,;\u2014\u2013]")
_FOLD_SUFFIXES = (
    ("ations", "at"), ("ation", "at"), ("ings", ""), ("ing", ""), ("ied", "y"),
    ("ies", "y"), ("ed", ""), ("es", ""), ("s", ""),
)  # fmt: skip


def _fold(word: str) -> str:
    """Return a crude stem, so "consolidated", "consolidating" and "consolidation" meet.

    There is no real stemming (ADR-0027 has none); this only folds plurals, -ed, -ing and
    -ation endings and a final "e".
    """
    folded = word.lower().rstrip(".-/_")
    for suffix, replacement in _FOLD_SUFFIXES:
        if folded.endswith(suffix) and len(folded) - len(suffix) >= 3:
            folded = folded[: -len(suffix)] + replacement
            break
    if len(folded) > 4 and folded.endswith("e"):
        folded = folded[:-1]
    return folded


_LIGHT_KEYS = frozenset(_fold(word) for word in LIGHT_WORDS)


def _claim_words(text: str) -> list[tuple[str, str]]:
    """Return ``(key, shown)`` for each distinctive word and number of ``text``, in order.

    ``key`` is what words are compared by (the ADR-0027 normalization, then the fold; a
    spelled-out number becomes its digits). ``shown`` is the word as written, for the
    message. Stop words, linking words, :data:`LIGHT_WORDS` and words under 3 letters are left out.
    """
    shown_as = {m.group(0).lower(): m.group(0) for m in _CLAIM_WORD_RE.finditer(text)}
    words: list[tuple[str, str]] = []
    for match in _CLAIM_WORD_RE.finditer(normalize_text(text)):
        word = match.group(0)
        if word[0] == "$" or word[0].isdigit():
            words.append((word.replace(",", ""), shown_as.get(word, word).rstrip(",")))
            continue
        word = word.rstrip(".-/_")
        if word in _NUMBER_WORDS:
            words.append((_NUMBER_WORDS[word], word))
            continue
        key = _fold(word)
        if word in _CLAIM_STOPWORDS or key in _LIGHT_KEYS or len(word) < 3:
            continue
        words.append((key, shown_as.get(word, word)))
    return words


@dataclass(frozen=True, slots=True)
class _Excerpts:
    """The dossier lines a summary is compared with: one line is one excerpt."""

    key_sets: tuple[frozenset[str], ...]
    line_counts: Counter[str]
    opening_keys: frozenset[str]

    @classmethod
    def from_text(cls, sent_text: str) -> _Excerpts:
        lines = [line.strip() for line in sent_text.splitlines() if line.strip()]
        key_sets = tuple(frozenset(key for key, _ in _claim_words(line)) for line in lines)
        return cls(
            key_sets=key_sets,
            line_counts=Counter(key for keys in key_sets for key in keys),
            opening_keys=frozenset(_fold(line.split()[0]) for line in lines),
        )


def _starts_a_verb_phrase(word: str, excerpts: _Excerpts) -> bool:
    lowered = word.lower()
    return (
        lowered.endswith(("ed", "ing"))
        or lowered in _IRREGULAR_VERBS
        or _fold(lowered) in excerpts.opening_keys
    )


def _claim_spans(sentence: str, excerpts: _Excerpts) -> list[tuple[int, int]]:
    """Cut ``sentence`` into claims and return their ``(start, end)`` offsets.

    A claim ends at a semicolon, dash, comma, "and" or "while", unless the next word is a
    linking word ("resulting in", "to", "that", "by", "using", "including", "where"):
    cutting there would hide a cause or a "part of" claim from the check. After
    "resulting" or "including", an "and" or comma that starts a noun phrase keeps going; one
    that starts a verb phrase ("and managing ...") cuts.
    """
    tokens = [(m.group(0), m.start(), m.end()) for m in _CLAIM_TOKEN_RE.finditer(sentence)]
    cuts: list[tuple[int, int]] = []  # (separator index, index where the next claim starts)
    in_continuing_link = False
    skip = -1
    for index, (text, _, _) in enumerate(tokens):
        low = text.lower()
        if index == skip:
            continue
        if low in _CONTINUING_LINKS:
            in_continuing_link = True
        if low not in _CLAIM_SEPARATORS or index + 1 >= len(tokens):
            continue
        ahead = index + 1
        if low == "," and tokens[ahead][0].lower() in {"and", "while"}:
            skip = ahead
            ahead += 1
        resume = ahead
        while ahead < len(tokens) and tokens[ahead][0].lower() in _CLAIM_SKIPPED:
            ahead += 1
        if ahead >= len(tokens):
            continue
        following = tokens[ahead][0].lower()
        if following in _LINK_WORDS or following in {",", ";"}:
            continue
        starts_verb = _starts_a_verb_phrase(following, excerpts)
        if in_continuing_link and low in {"and", ","} and not starts_verb:
            continue
        cuts.append((index, resume))
        if low in {";", "while"} or starts_verb:
            in_continuing_link = False
    spans: list[tuple[int, int]] = []
    begin = 0
    for separator, resume in cuts:
        if separator > begin:
            spans.append((tokens[begin][1], tokens[separator - 1][2]))
        begin = resume
    if begin < len(tokens):
        spans.append((tokens[begin][1], tokens[-1][2]))
    return [(start, end) for start, end in spans if end > start]


def _group_by_excerpt(words: dict[str, str], excerpts: _Excerpts) -> tuple[tuple[str, ...], ...]:
    """Group a claim's words by the dossier line that holds the most of the ones left.

    Groups come in the order their first word appears in the claim.
    """
    remaining = list(words)
    groups: list[list[str]] = []
    while remaining:
        best = max(excerpts.key_sets, key=lambda keys: sum(key in keys for key in remaining))
        groups.append([key for key in remaining if key in best])
        remaining = [key for key in remaining if key not in best]
    groups.sort(key=lambda group: list(words).index(group[0]))
    return tuple(tuple(words[key] for key in group) for group in groups)


def _combined_claim_flags(sentence: str, excerpts: _Excerpts) -> list[NarrativeFlag]:
    """Flag each claim of ``sentence`` whose distinctive words no single dossier line holds."""
    flags: list[NarrativeFlag] = []
    for start, end in _claim_spans(sentence, excerpts):
        words: dict[str, str] = {}
        for key, shown in _claim_words(sentence[start:end]):
            # A word in no line is the other flags' job (for names and numbers); one in
            # many lines can't show that two facts belong together.
            if 1 <= excerpts.line_counts.get(key, 0) <= COMMON_WORD_EXCERPTS:
                words.setdefault(key, shown)
        if len(words) < 2 or any(set(words) <= keys for keys in excerpts.key_sets):
            continue
        flag = NarrativeFlag(
            "combined_claim",
            sentence,
            tuple(words.values()),
            _group_by_excerpt(words, excerpts),
        )
        if flag not in flags:
            flags.append(flag)
    return flags


def check_narrative(raw: str, sent_text: str) -> NarrativeCheck:
    """Strip a generated summary down to its paragraph and flag claims to review.

    Args:
        raw: The model's output.
        sent_text: The dossier text that was sent to the model (not the job description),
            one excerpt per line and without any labels the prompt added.

    Returns:
        The cleaned text, what was removed, and the flags.
    """
    text, removed = strip_extras(raw)
    excerpts = _Excerpts.from_text(sent_text)
    source_tokens = set(normalized_tokens(sent_text))
    source_numbers = {
        _number_key(m.group(0)) for m in _NUMBER_RE.finditer(normalize_text(sent_text))
    }
    source_depth = {_depth_key(m.group(0)) for m in _DEPTH_RE.finditer(sent_text)}

    flags: list[NarrativeFlag] = []
    for sentence in split_sentences(text):
        numbers = [
            m.group(0)
            for m in _NUMBER_RE.finditer(normalize_text(sentence))
            if _number_key(m.group(0)) not in source_numbers
        ]
        if numbers:
            flags.append(NarrativeFlag("unsupported_number", sentence, tuple(numbers)))

        terms = []
        for match in _TERM_RE.finditer(sentence):
            if not _term_is_checked(sentence, match):
                continue
            tokens = normalized_tokens(match.group(0))
            if tokens and not all(token in source_tokens for token in tokens):
                terms.append(match.group(0))
        if terms:
            flags.append(NarrativeFlag("unsupported_term", sentence, tuple(dict.fromkeys(terms))))

        pronouns = [m.group(0) for m in _THIRD_PERSON_RE.finditer(sentence)]
        if not _FIRST_PERSON_RE.search(sentence):
            pronouns += [m.group(0) for m in _THEY_RE.finditer(sentence)]
        if pronouns:
            flags.append(NarrativeFlag("third_person", sentence, tuple(dict.fromkeys(pronouns))))

        depth = [
            m.group(0)
            for m in _DEPTH_RE.finditer(sentence)
            if _depth_key(m.group(0)) not in source_depth
        ]
        if depth:
            flags.append(NarrativeFlag("depth_claim", sentence, tuple(dict.fromkeys(depth))))

        flags += _combined_claim_flags(sentence, excerpts)

    return NarrativeCheck(text=text, removed=removed, flags=tuple(flags))
