"""PostgreSQL bytea[] with an equivalent hex-array SQLite test representation."""

from sqlalchemy import JSON, LargeBinary
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.types import TypeDecorator


class BlindIndexes(TypeDecorator):
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(ARRAY(LargeBinary) if dialect.name == "postgresql" else JSON)

    def process_bind_param(self, value, dialect):
        if value is None or dialect.name == "postgresql":
            return value
        return [item.hex() for item in value]

    def process_result_value(self, value, dialect):
        if value is None or dialect.name == "postgresql":
            return value
        return [bytes.fromhex(item) for item in value]
