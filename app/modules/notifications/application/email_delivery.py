from typing import Protocol

from sqlalchemy.orm import sessionmaker

from app.modules.candidates.persistence import CandidateCase
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.notifications.persistence import NotificationDelivery
from app.modules.onboarding.recipients import recipients_for
from app.modules.organization.persistence import User


class EmailAdapter(Protocol):
    def send(self, *, recipient: str, subject: str, text: str) -> None: ...


class EmailDeliverySender:
    """Maps a notification delivery into an email through the application port."""

    def __init__(self, sessions: sessionmaker, adapter: EmailAdapter):
        self.sessions = sessions
        self.adapter = adapter

    def __call__(self, delivery: NotificationDelivery) -> None:
        with self.sessions() as session:
            recipient = session.get(User, delivery.recipient_id)
            if delivery.kind == "onboarding_ready" and delivery.recipient_id not in recipients_for(
                session
            ).resolve(delivery.tenant_id, delivery.payload_json["candidate_case_id"]):
                return
            if recipient is None or not recipient.email:
                raise ValueError("Notification recipient has no email address")
        if delivery.kind == "onboarding_ready":
            with self.sessions() as session:
                candidate = session.get(CandidateCase, delivery.payload_json["candidate_case_id"])
                name = "a new hire"
                if (
                    candidate is not None
                    and candidate.tenant_id == delivery.tenant_id
                    and candidate.anonymized_at is None
                ):
                    pii = CandidatePiiVault(session).open_cases(
                        delivery.tenant_id, [candidate], fields=("first_name", "last_name")
                    )[candidate.id]
                    name = f"{pii['first_name']} {pii['last_name']}"
            self.adapter.send(
                recipient=recipient.email,
                subject="TalentFlow onboarding ready",
                text=f"Onboarding for {name} is ready. Start date: {delivery.payload_json['start_date']}. Tasks: {', '.join(delivery.payload_json['task_keys'])}.",
            )
            return
        decision = str(delivery.payload_json.get("decision", "updated"))
        self.adapter.send(
            recipient=recipient.email,
            subject="TalentFlow offer approval update",
            text=f"An offer approval was recorded with decision: {decision}.",
        )
