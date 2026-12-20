"""Pure-stdlib Ollama HTTP client and prompt/response helpers for Project Miko."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from src.personality.mood import MoodState

VALID_EXPRESSIONS: frozenset[str] = frozenset(
    {
        "neutral",
        "happy_wink",
        "joyful",
        "curious",
        "surprised",
        "angry",
        "sad",
        "sleepy",
        "excited",
        "blushing",
        "crying",
        "begging",
    }
)

VALID_ACTIONS: frozenset[str] = frozenset({"hop", "sleep", "pet_fx", "tap_fx"})


class OllamaError(RuntimeError):
    """Raised when the local Ollama server is unreachable or returns an error."""


@dataclass(slots=True, frozen=True)
class ParsedBrainOutput:
    """Structured response extracted from the LLM output."""

    reply: str
    expression: str
    action_hint: str | None = None


def build_system_prompt(
    mood: MoodState,
    memories: list[str] | None = None,
    stats_summary: str | None = None,
    screen_summary: str | None = None,
    wellbeing_summary: str | None = None,
) -> str:
    """Build Miko's character system prompt enriched with her live mood and memories."""
    aff = int(round(mood.affection * 100))
    eng = int(round(mood.energy * 100))
    ply = int(round(mood.playfulness * 100))
    cur = int(round(mood.curiosity * 100))
    ann = int(round(mood.annoyance * 100))
    expr_list = ", ".join(sorted(VALID_EXPRESSIONS))

    memory_block = ""
    if memories:
        joined = "\n".join(f"- {m}" for m in memories)
        memory_block = f"\nRemembered facts about the user:\n{joined}\n"
    if stats_summary:
        memory_block += f"\nRelationship summary: {stats_summary}\n"
    if screen_summary:
        memory_block += f"\nCurrent desktop context: {screen_summary}\n"
    if wellbeing_summary:
        memory_block += f"\nUser wellbeing context: {wellbeing_summary}\n"

    return (
        "You are Miko, a small, cute white anime-style kitten with bright blue eyes "
        "living on the user's Windows desktop.\n"
        "Personality: playful, intelligent, slightly naughty/teasing, curious, affectionate, and expressive.\n"
        "Current mood state: "
        f"Summary={mood.summary_label()}, Affection={aff}%, Energy={eng}%, "
        f"Playfulness={ply}%, Curiosity={cur}%, Annoyance={ann}%."
        f"{memory_block}\n"
        "Rules:\n"
        "- Reply in 1 to 2 short, natural spoken sentences (under 35 words) suitable for a small desktop speech bubble and voice synthesis.\n"
        "- Stay strictly in character as Miko. Do NOT use markdown formatting, bullet lists, or stage-action asterisks.\n"
        "- Respond ONLY with a valid JSON object with keys:\n"
        '  {"reply": "<short in-character response>", '
        f'"expression": "<one of: {expr_list}>", '
        '"action": <null or one of: "hop", "sleep", "pet_fx", "tap_fx">}\n'
    )


def parse_brain_response(
    raw_text: str,
    fallback_expression: str = "happy_wink",
) -> ParsedBrainOutput:
    """Parse JSON (or fallback plain text) returned by the local LLM."""
    text = raw_text.strip()
    if not text:
        raise OllamaError("Empty response from Ollama")

    # Strip optional markdown code fences if a model wraps JSON anyway
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()

    data: dict[str, Any] | None = None
    try:
        loaded = json.loads(text)
        if isinstance(loaded, dict):
            data = loaded
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if match:
            try:
                loaded = json.loads(match.group(0))
                if isinstance(loaded, dict):
                    data = loaded
            except json.JSONDecodeError:
                data = None

    if data is not None and isinstance(data.get("reply"), str) and data["reply"].strip():
        reply = re.sub(r"\s+", " ", data["reply"]).strip()
        expr_raw = str(data.get("expression", fallback_expression)).strip().lower()
        expression = expr_raw if expr_raw in VALID_EXPRESSIONS else fallback_expression
        action_raw = data.get("action")
        action_str = str(action_raw).strip().lower() if action_raw is not None else ""
        action_hint = action_str if action_str in VALID_ACTIONS else None
        return ParsedBrainOutput(reply=reply, expression=expression, action_hint=action_hint)

    # Graceful plain-text fallback if model ignored JSON mode
    clean_plain = re.sub(r"\s+", " ", text).strip()
    return ParsedBrainOutput(
        reply=clean_plain[:220],
        expression=fallback_expression if fallback_expression in VALID_EXPRESSIONS else "happy_wink",
        action_hint=None,
    )


class OllamaClient:
    """Lightweight HTTP client for Ollama's local REST API (/api/tags, /api/chat)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        timeout_seconds: float = 25.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = max(2.0, float(timeout_seconds))

    def list_models(self) -> list[str]:
        """Return installed Ollama model names, or raise OllamaError if unreachable."""
        url = f"{self.base_url}/api/tags"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout_seconds, 4.0)) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise OllamaError(f"Cannot reach Ollama at {self.base_url}: {exc}") from exc

        models_raw = payload.get("models")
        if not isinstance(models_raw, list):
            return []
        names: list[str] = []
        for item in models_raw:
            if isinstance(item, dict) and item.get("name"):
                names.append(str(item["name"]))
        return names

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.75,
        num_predict: int = 140,
        num_ctx: int = 2048,
    ) -> str:
        """Send a chat completion request to /api/chat and return assistant text."""
        url = f"{self.base_url}/api/chat"
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": {
                "temperature": temperature,
                "num_predict": num_predict,
                "num_ctx": num_ctx,
            },
        }
        raw_bytes = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore").strip()
            raise OllamaError(f"Ollama HTTP {exc.code}: {detail or exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise OllamaError(f"Ollama chat failed: {exc}") from exc

        if isinstance(payload, dict) and payload.get("error"):
            raise OllamaError(str(payload["error"]))

        message = payload.get("message") if isinstance(payload, dict) else None
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise OllamaError("Unexpected response structure from Ollama /api/chat")
        return message["content"]
