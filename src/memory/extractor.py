"""Lightweight deterministic fact extraction from user messages."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class ExtractedFact:
    """Candidate user fact parsed from natural chat text."""

    key: str
    fact_text: str
    category: str
    importance: int


def _slug(text: str, prefix: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not cleaned or len(cleaned) > 36:
        digest = hashlib.sha1(text.lower().encode("utf-8")).hexdigest()[:8]
        cleaned = f"{cleaned[:24]}_{digest}".strip("_")
    return f"{prefix}_{cleaned}"


def extract_user_facts(user_text: str) -> list[ExtractedFact]:
    """Extract durable user identity, preference, and explicit 'remember' facts."""
    text = re.sub(r"\s+", " ", user_text).strip()
    if not text:
        return []

    facts: list[ExtractedFact] = []

    # 1. Explicit "remember that ..." or "don't forget ..."
    remember_match = re.search(
        r"\b(?:please\s+)?(?:remember(?:\s+that)?|don'?t\s+forget(?:\s+that)?)\s+(.+?)(?:[.!?]|$)",
        text,
        flags=re.IGNORECASE,
    )
    if remember_match:
        note = remember_match.group(1).strip(" \"'")
        if 3 <= len(note) <= 140:
            facts.append(
                ExtractedFact(
                    key=_slug(note, "note"),
                    fact_text=note[0].upper() + note[1:],
                    category="note",
                    importance=4,
                )
            )

    # 2. User name: "my name is Harishwa" / "call me Harishwa" (supports clauses like "... and I love ...")
    name_match = re.search(
        r"\b(?:my\s+name\s+is|call\s+me)\s+([A-Za-z][A-Za-z0-9_\-]*(?:\s+[A-Za-z][A-Za-z0-9_\-]*){0,2}?)"
        r"(?=\s+(?:and|but|so|because)\b|[.!?,]|$)",
        text,
        flags=re.IGNORECASE,
    )
    if name_match:
        raw_name = name_match.group(1).strip()
        if 1 <= len(raw_name) <= 32:
            facts.append(
                ExtractedFact(
                    key="user_name",
                    fact_text=f"The user's name is {raw_name}.",
                    category="identity",
                    importance=5,
                )
            )

    # 3. Favorites: "my favorite color is blue"
    fav_match = re.search(
        r"\bmy\s+favou?rite\s+([a-z0-9 ]{2,24}?)\s+is\s+([^.!?\n]{2,50})",
        text,
        flags=re.IGNORECASE,
    )
    if fav_match:
        topic = fav_match.group(1).strip().lower()
        val = fav_match.group(2).strip(" \"'")
        facts.append(
            ExtractedFact(
                key=_slug(topic, "fav"),
                fact_text=f"User's favorite {topic} is {val}.",
                category="preference",
                importance=4,
            )
        )

    # 4. Likes / loves: "I really like anime" / "I love coffee"
    like_match = re.search(
        r"\bi\s+(?:really\s+)?(like|love|enjoy)\s+([^.!?\n]{2,60})",
        text,
        flags=re.IGNORECASE,
    )
    if like_match and "miko" not in like_match.group(2).lower():
        verb = like_match.group(1).lower()
        obj = like_match.group(2).strip(" \"'")
        if not obj.lower().startswith(("to know", "to ask", "how ", "when ", "what ")):
            facts.append(
                ExtractedFact(
                    key=_slug(obj, "like"),
                    fact_text=f"The user {verb}s {obj}.",
                    category="preference",
                    importance=3,
                )
            )

    # 5. Dislikes: "I hate Mondays" / "I dislike loud noises"
    dislike_match = re.search(
        r"\bi\s+(?:really\s+)?(hate|dislike)\s+([^.!?\n]{2,60})",
        text,
        flags=re.IGNORECASE,
    )
    if dislike_match:
        verb = dislike_match.group(1).lower()
        obj = dislike_match.group(2).strip(" \"'")
        facts.append(
            ExtractedFact(
                key=_slug(obj, "dislike"),
                fact_text=f"The user {verb}s {obj}.",
                category="preference",
                importance=3,
            )
        )

    return facts
