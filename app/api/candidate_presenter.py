"""Apply current caller permissions to candidate responses, including replays."""

from app.modules.candidates.domain.pii_terms import mask_email
from app.modules.identity.security import permissions_for


def present_candidate(value, actor):
    if isinstance(value, list):
        return [present_candidate(item, actor) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: present_candidate(item, actor) for key, item in value.items()}
    if {"first_name", "last_name", "email"} <= result.keys():
        if "candidate:pii:read" not in permissions_for(actor.role):
            result["email"] = mask_email(result["email"])
    return result
