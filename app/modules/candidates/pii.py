"""Public infrastructure facade for candidate PII writes and maintenance."""

from app.modules.candidates.infrastructure.pii_vault import CandidatePiiVault

__all__ = ["CandidatePiiVault"]
