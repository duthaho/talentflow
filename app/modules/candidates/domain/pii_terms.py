"""Frozen PII normalization and query semantics; changing these needs index rebuilds."""

import re
import unicodedata
from dataclasses import dataclass


class EmptyCandidateQuery(ValueError):
    def __init__(self):
        super().__init__("Invalid candidate query")


def normalize_email(value: str) -> str:
    return value.strip().lower()


def name_tokens(*parts: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", " ".join(parts)).casefold()
    return tuple(sorted(set(filter(None, re.split(r"[\s\-'’]+", normalized)))))


@dataclass(frozen=True)
class EmailQuery:
    email: str


@dataclass(frozen=True)
class NameQuery:
    tokens: tuple[str, ...]


def parse_candidate_query(value: str) -> EmailQuery | NameQuery:
    value = value.strip()
    if not 2 <= len(value) <= 100 or any(unicodedata.category(c) == "Cc" for c in value):
        raise EmptyCandidateQuery() from None
    if "@" in value:
        return EmailQuery(normalize_email(value))
    tokens = name_tokens(value)
    if not tokens:
        raise EmptyCandidateQuery() from None
    return NameQuery(tokens)


def mask_email(value: str) -> str:
    local, _, domain = value.partition("@")
    return f"{local[:1]}***@{domain}"


def email_input(value: str) -> bytes:
    return b"email\x1f" + normalize_email(value).encode()


def name_input(token: str) -> bytes:
    return b"name\x1f" + token.encode()
