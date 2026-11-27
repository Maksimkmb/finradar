"""Text normalisation, hashing and meaningful-diff detection for tracked pages."""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass

# Volatile fragments that change on every fetch but carry no product signal.
# Note: plain numbers are intentionally kept - prices and rates live there.
_VOLATILE = [
    re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b"),          # 23.11.2026
    re.compile(r"\b\d{4}-\d{2}-\d{2}(T[\d:.]+Z?)?\b"),          # ISO dates
    re.compile(r"\b\d{1,2}:\d{2}(:\d{2})?\b"),                   # times
    re.compile(r"©\s*\d{4}(\s*[-–]\s*\d{4})?"),                 # copyright years
]
_NOISE_LINES = re.compile(
    r"(cookie|кукі|файли cookie|accept all|прийняти всі|we use cookies)", re.IGNORECASE
)


def normalize(text: str) -> str:
    lines = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line or _NOISE_LINES.search(line):
            continue
        for pat in _VOLATILE:
            line = pat.sub("", line)
        line = " ".join(line.split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def content_hash(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


@dataclass
class TextDiff:
    added: list[str]
    removed: list[str]

    @property
    def changed_chars(self) -> int:
        return sum(len(x) for x in self.added) + sum(len(x) for x in self.removed)

    def is_meaningful(self, min_chars: int = 25) -> bool:
        return self.changed_chars >= min_chars

    def render(self, max_lines: int = 60) -> str:
        out = [f"- {line}" for line in self.removed] + [f"+ {line}" for line in self.added]
        if len(out) > max_lines:
            out = out[:max_lines] + [f"... (+{len(out) - max_lines} рядків)"]
        return "\n".join(out)


def diff_texts(old: str, new: str) -> TextDiff:
    old_lines = normalize(old).splitlines()
    new_lines = normalize(new).splitlines()
    added: list[str] = []
    removed: list[str] = []
    for line in difflib.ndiff(old_lines, new_lines):
        if line.startswith("+ "):
            added.append(line[2:])
        elif line.startswith("- "):
            removed.append(line[2:])
    return TextDiff(added=added, removed=removed)
