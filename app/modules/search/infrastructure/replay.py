"""Bounded operator redrive, preserving original envelopes and confirmed delivery."""

from copy import copy


def replay_dead_letters(broker, *, limit=100):
    broker.connect()
    count = 0
    for _ in range(limit):
        method, properties, body = broker.channel.basic_get("search.dlq", auto_ack=False)
        if method is None:
            break
        properties = copy(properties)
        properties.headers = {
            key: value
            for key, value in (properties.headers or {}).items()
            if key not in {"x-tf-attempt", "x-tf-failure", "x-tf-error"}
        }
        try:
            broker.publish("", "search.events", body, properties)
        except Exception:
            broker.requeue(method.delivery_tag)
            raise RuntimeError("search_replay_publish_failed") from None
        broker.ack(method.delivery_tag)
        count += 1
    return count
