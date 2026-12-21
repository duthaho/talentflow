import base64
import json
import math


def encode_cursor(values: list) -> str:
    return base64.urlsafe_b64encode(json.dumps(values, separators=(",", ":")).encode()).decode()


def decode_cursor(value: str | None) -> tuple | None:
    if value is None:
        return None
    try:
        if len(value) > 1024:
            raise ValueError
        values = json.loads(base64.b64decode(value, altchars=b"-_", validate=True))
        if (
            not isinstance(values, list)
            or len(values) != 2
            or type(values[0]) not in (int, float)
            or not math.isfinite(values[0])
            or not isinstance(values[1], str)
            or not 1 <= len(values[1]) <= 36
        ):
            raise ValueError
        return tuple(values)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Invalid search cursor") from None
