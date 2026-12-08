"""Offline intent and slot extraction for browser-agent commands."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True)
class SubGoal:
    kind: str
    target: str
    order: int


_ACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("NAVIGATE", re.compile(r"\b(?:navigate|go|open|visit)\s+(?:to\s+)?(.+)", re.I)),
    ("FILL_FORM", re.compile(r"\b(?:fill|complete|enter)\s+(?:in\s+)?(?:the\s+)?(.+?)(?:\s+and\s+|$)", re.I)),
    ("SUBMIT", re.compile(r"\b(?:submit|send)\s+(?:the\s+)?(.+)", re.I)),
    ("CLICK", re.compile(r"\b(?:click|press|select)\s+(?:on\s+)?(?:the\s+)?(.+)", re.I)),
    ("FIND", re.compile(r"\b(?:find|look\s+for|search\s+for)\s+(?:the\s+)?(.+)", re.I)),
    ("VERIFY", re.compile(r"\b(?:check|verify|confirm)\s+(?:that\s+)?(?:the\s+)?(.+)", re.I)),
)


def parse_command(command: str) -> list[SubGoal]:
    """Extract ordered action intents and short target descriptors without network calls."""
    clauses = [part.strip(" ,.;") for part in re.split(r"\bthen\b|\band\b|[,;]", command, flags=re.I) if part.strip()]
    goals: list[SubGoal] = []
    for clause in clauses:
        match = next(((kind, pattern.search(clause)) for kind, pattern in _ACTION_PATTERNS
                      if pattern.search(clause)), None)
        if match:
            kind, found = match
            if found:
                target = found.group(1).strip(" .,!?")
                if target:
                    goals.append(SubGoal(kind, target, len(goals)))
            continue
        lowered = clause.lower()
        if any(token in lowered for token in ("fill", "complete", "registration form")):
            goals.append(SubGoal("FILL_FORM", re.sub(r"\b(?:fill|complete|in|the)\b", "", clause, flags=re.I).strip(), len(goals)))
        elif lowered.startswith(("navigate", "go to", "open ")):
            goals.append(SubGoal("NAVIGATE", re.sub(r"^(?:navigate\s+to|go\s+to|open)\s+", "", clause, flags=re.I), len(goals)))
    return goals


def _tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", value.lower()) if token not in {"the", "a", "an", "to", "in", "on"}}


def score_candidate(descriptor: str, element: object) -> float:
    """Score a geometry-free SafeVisualElement with token and type affinity."""
    safe_text = str(getattr(element, "safe_text", getattr(element, "text", "")))
    label = str(getattr(element, "label", ""))
    role = str(getattr(element, "element_type", "unknown"))
    if role == "unknown":
        role = str(getattr(element, "role", "unknown"))
    desired = _tokens(descriptor)
    available = _tokens(f"{safe_text} {label} {role}")
    overlap = len(desired & available) / len(desired) if desired else 0.0
    phrase = " ".join(sorted(desired))
    candidate = " ".join(sorted(available))
    fuzzy = SequenceMatcher(None, phrase, candidate).ratio() if phrase and candidate else 0.0
    type_boost = 0.0
    if "button" in desired and role in {"button", "link"}:
        type_boost = 0.2
    elif any(token in desired for token in {"field", "input", "email", "name", "password"}) and role in {
        "text_input", "password_input", "textbox", "text", "input",
    }:
        type_boost = 0.2
    synonym_boost = 0.15 if {"login", "sign", "in"} & desired and any(token in available for token in {"login", "signin", "sign"}) else 0.0
    confidence = float(getattr(element, "confidence", 0.0))
    return min(1.0, overlap * 0.55 + fuzzy * 0.2 + type_boost + synonym_boost + confidence * 0.05)


def rank_candidates(descriptor: str, elements: tuple[object, ...] | list[object]) -> list[tuple[object, float]]:
    return sorted(((element, score_candidate(descriptor, element)) for element in elements),
                  key=lambda item: item[1], reverse=True)