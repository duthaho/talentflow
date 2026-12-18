import json
from datetime import UTC, datetime
from uuid import UUID

from app.modules.notifications.application.event_consumer import NotificationConsumer, PoisonMessage
from app.modules.search.application.project import EVENTS
from app.modules.search.infrastructure.metrics import projection_lag
from app.shared.observability import broker_depth, consumer_outcomes


def decode_event(body):
    try:
        if len(body) > 256 * 1024:
            raise ValueError
        event = json.loads(body)
        for field in ("id", "tenantid", "subject"):
            UUID(event[field])
        timestamp = datetime.fromisoformat(event["time"])
        if (
            timestamp.tzinfo is None
            or event["specversion"] != "1.0"
            or event["datacontenttype"] != "application/json"
        ):
            raise ValueError
        if not isinstance(event["type"], str) or not isinstance(event["data"], dict):
            raise ValueError
        if event["type"] in EVENTS:
            source = event["type"].split(".")[0]
            expected = {
                "candidate_case": "candidates",
                "interview": "interviews",
                "offer": "offers",
            }[source]
            if event["source"] != f"urn:talentflow:{expected}":
                raise ValueError
            data = event["data"]
            if source == "offer":
                UUID(data["offer_id"])
            if "candidate_case_id" in data:
                UUID(data["candidate_case_id"])
            elif source != "offer":
                raise ValueError
        return event
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeDecodeError):
        raise PoisonMessage("invalid_event") from None


class SearchConsumer(NotificationConsumer):
    name = "search"

    def __init__(self, broker, projector, clock=lambda: datetime.now(UTC)):
        self.broker, self.projector, self.clock = broker, projector, clock

    def apply(self, event):
        outcome = self.projector.apply(event)
        if outcome in {"projected", "deleted"}:
            projection_lag.observe(
                max(0, (self.clock() - datetime.fromisoformat(event["time"])).total_seconds())
            )
        consumer_outcomes.labels(self.name, outcome).inc()
        return outcome

    def drain(self, *, limit=100, should_stop=lambda: False):
        for _ in range(limit):
            if should_stop():
                break
            method, properties, body = self.broker.get()
            if method is None:
                break
            try:
                self.apply(decode_event(body))
            except Exception as error:
                try:
                    self._failed(body, properties, error)
                except Exception:
                    self.broker.requeue(method.delivery_tag)
                    raise RuntimeError("search_republish_failed") from None
            self.broker.ack(method.delivery_tag)
        depths = self.broker.depths()
        for queue, depth in depths.items():
            broker_depth.labels(queue).set(depth)
        return depths["search.events"]
