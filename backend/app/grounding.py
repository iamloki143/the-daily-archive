"""Deterministic guards that keep generated text tied to its sources.

A small local model will sometimes add a score, a year or a name from memory.
These helpers detect numbers, quotations and proper-noun sequences that do not
occur in the evidence (or the reader's own question) and remove those
sentences instead of letting them reach the page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_NUM = re.compile(r"\d+(?:\.\d+)?")
_CITATION = re.compile(r"\[(?:R)?\d+(?:\s*[,;]\s*(?:R)?\d+)*\]")
_LIST_NUMBER = re.compile(r"^\s*(?:[-*•]\s*)?\d+[.)]\s+", re.M)
_QUOTE = re.compile(r"[\"“”]([^\"“”]{12,}?)[\"“”]")
_CAP_SEQ = re.compile(r"\b([A-Z][\w’'\-]+(?:\s+(?:of|de|the|van|von|and|&)?\s*[A-Z][\w’'\-]+)*)")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[\*\"“(])")

# Capitalised words that are not claims about the world.
COMMON_CAPS = set("""
the a an and or but if in on at to for of with by from as it its this that these those there here he she they we you i
what why how when where who which while although however therefore also then thus yet still because since after before
background analysis sources source verified facts fact context note notes interpretation uncertain unavailable summary
answer archive daily newspaper article articles publisher report reports reporting reader question section desk
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september
october november december yes no not none based according mr mrs ms dr
""".split())

LABEL_LINE = re.compile(r"^\s*(?:#+\s*)?\**\s*(?:from the sources|verified|verified facts|background|historical context|analysis|interpretation|not confirmed|not established|uncertain|what happened\??|why does it matter\??|what happens next\??|sources?)\s*:?\**\s*:?\s*$", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower().replace("’", "'").replace("“", '"').replace("”", '"'))


def numbers_in(text: str) -> set[str]:
    cleaned = _CITATION.sub(" ", text or "")
    cleaned = _LIST_NUMBER.sub("", cleaned)
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in _NUM.findall(cleaned.replace(",", ""))}


def unsupported_numbers(answer: str, *evidence: str) -> set[str]:
    allowed: set[str] = set()
    for chunk in evidence:
        allowed |= numbers_in(chunk)
    return numbers_in(answer) - allowed


def _unsupported_quotes(sentence: str, evidence_norm: str) -> list[str]:
    bad = []
    for match in _QUOTE.finditer(sentence):
        if _norm(match.group(1)).strip(" .,") not in evidence_norm:
            bad.append(match.group(1))
    return bad


def _unsupported_names(sentence: str, evidence_norm: str) -> list[str]:
    bad = []
    stripped = _CITATION.sub(" ", sentence)
    stripped = re.sub(r"[*_`#]", "", stripped)
    for match in _CAP_SEQ.finditer(stripped):
        phrase = match.group(1)
        words = phrase.split()
        start = match.start()
        at_sentence_start = not stripped[:start].strip() or stripped[:start].rstrip().endswith((".", "!", "?", ":", "•", "-"))
        # trim leading/trailing common words ("The Manchester United" -> "Manchester United")
        while words and words[0].lower().strip("’'") in COMMON_CAPS:
            words = words[1:]
            at_sentence_start = False
        while words and words[-1].lower().strip("’'") in COMMON_CAPS:
            words = words[:-1]
        if not words:
            continue
        if len(words) == 1 and (at_sentence_start or len(words[0]) < 4 or words[0].isupper() and len(words[0]) <= 3):
            continue
        normalized = _norm(" ".join(words)).replace("'s", "")
        singular = normalized.rstrip("s")
        if normalized in evidence_norm or singular in evidence_norm:
            continue
        # a multi-word name is fine if every word is individually supported (e.g. "United's")
        if len(words) > 1 and all(_norm(w).replace("'s", "").rstrip("s") in evidence_norm for w in words):
            continue
        bad.append(" ".join(words))
    return bad


@dataclass
class GroundingReport:
    text: str
    removed: list[str] = field(default_factory=list)       # removed sentences (for logs/tests)
    unsupported: list[str] = field(default_factory=list)   # offending tokens

    @property
    def removed_count(self) -> int:
        return len(self.removed)


def enforce(answer: str, evidence_texts: list[str], extra_allowed: str = "") -> GroundingReport:
    """Remove sentences with numbers, quotes or names not found in the evidence.

    `extra_allowed` is text whose numbers/names may be repeated (the reader's own
    question). Headings and bold labels are always kept.
    """
    evidence = "\n".join(evidence_texts) + "\n" + extra_allowed
    evidence_norm = _norm(evidence)
    allowed_numbers = numbers_in(evidence)
    kept_lines, removed, offenders = [], [], []
    for line in (answer or "").splitlines():
        if not line.strip() or line.lstrip().startswith("#") or LABEL_LINE.match(line):
            kept_lines.append(line)
            continue
        prefix_match = re.match(r"^(\s*(?:[-*•]|\d+[.)])\s+)", line)
        prefix = prefix_match.group(1) if prefix_match else ""
        body = line[len(prefix):]
        label_match = re.match(r"^(\*\*[^*]{2,40}:?\*\*:?\s*)", body)
        label = label_match.group(1) if label_match else ""
        body = body[len(label):]
        sentences = _SENT_SPLIT.split(body.strip()) if body.strip() else []
        good = []
        for sentence in sentences:
            bad_numbers = numbers_in(sentence) - allowed_numbers
            bad_quotes = _unsupported_quotes(sentence, evidence_norm)
            bad_names = _unsupported_names(sentence, evidence_norm)
            if bad_numbers or bad_quotes or bad_names:
                removed.append(sentence)
                offenders.extend(sorted(bad_numbers) + bad_quotes + bad_names)
            else:
                good.append(sentence)
        if sentences and not good:
            continue  # whole line removed
        kept_lines.append(prefix + label + " ".join(good) if (good or label) else line)
    text = "\n".join(kept_lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    text = _drop_empty_sections(text)
    return GroundingReport(text=text, removed=removed, unsupported=offenders)


def _drop_empty_sections(text: str) -> str:
    """Remove a heading/label that no longer has any body under it."""
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        if LABEL_LINE.match(line) or line.lstrip().startswith("#"):
            nxt = next((l for l in lines[i + 1:] if l.strip()), "")
            if not nxt or LABEL_LINE.match(nxt) or nxt.lstrip().startswith("#"):
                continue
        out.append(line)
    return "\n".join(out).strip()


def valid_citations(answer: str, max_index: int, allow_related: bool = False) -> tuple[str, set[int]]:
    """Strip citation markers that do not point at a retrieved source; return cited numbers."""
    cited: set[int] = set()

    def fix(match: re.Match) -> str:
        nums = [int(n) for n in re.findall(r"\d+", match.group(0))]
        keep = [n for n in nums if 1 <= n <= max_index]
        cited.update(keep)
        return "[" + ", ".join(str(n) for n in keep) + "]" if keep else ""

    cleaned = re.sub(r"\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]", fix, answer or "")
    cleaned = re.sub(r"[ \t]+([.,;])", r"\1", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned), cited


def strip_model_sources_block(answer: str) -> str:
    """Drop any 'Sources' list the model wrote itself; the server appends the real one."""
    return re.sub(r"(?:^|\n)[ \t]*(?:#+\s*)?\**\s*sources?\s*:?\**\s*:?.*\Z", "", (answer or "").rstrip(), flags=re.I | re.S).strip()
