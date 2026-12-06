"""Bounded local drafting providers and deterministic evidence grounding.

Only neutral, doctor-facing prose over typed verified evidence is produced here.
Providers never read the database, verify facts, select patients, approve runs,
create tasks, or call non-loopback endpoints.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from app.llm.contracts import DraftOutcome, DraftRequest, LLMProvider
from app.llm.fallback import DeterministicFallbackProvider
from app.llm.ollama import GroundedDraftingService, OllamaProvider

__all__ = [
    "DeterministicFallbackProvider",
    "DraftOutcome",
    "DraftRequest",
    "GroundedDraftingService",
    "LLMProvider",
    "OllamaProvider",
]
