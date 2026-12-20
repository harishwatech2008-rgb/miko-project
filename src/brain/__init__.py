"""Local AI conversational brain package (Ollama + fallback personality) for Project Miko."""

from src.brain.brain import BrainReply, MikoBrain
from src.brain.ollama_client import (
    OllamaClient,
    OllamaError,
    build_system_prompt,
    parse_brain_response,
)

__all__ = [
    "BrainReply",
    "MikoBrain",
    "OllamaClient",
    "OllamaError",
    "build_system_prompt",
    "parse_brain_response",
]
