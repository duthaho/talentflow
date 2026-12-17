"""Catalog inventory and recursive sentinel scan; never return leaked values."""

from sqlalchemy import text


def _contains(value, sentinel):
    if isinstance(value, str):
        return sentinel in value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return sentinel.encode() in bytes(value)
    if isinstance(value, dict):
        return any(_contains(k, sentinel) or _contains(v, sentinel) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_contains(v, sentinel) for v in value)
    return False


def scan_sentinels(connection, sentinels):
    """Read every physical column in the isolated application schema as migrator.

    Fetch native values so JSON, binary and arrays cannot hide behind SQL casts.
    No tenant predicate: BYPASSRLS sees leaks in every seeded tenant.
    """
    assert connection.scalar(text("SELECT current_user")) == "talentflow_migrator"
    assert connection.scalar(text("SELECT rolbypassrls FROM pg_roles WHERE rolname=current_user"))
    columns = connection.execute(
        text("""
        SELECT n.nspname, c.relname, a.attname
        FROM pg_catalog.pg_namespace n
        JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname=current_schema() AND c.relkind IN ('r', 'p')
          AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY n.nspname, c.relname, a.attnum
    """)
    ).all()
    assert columns
    quote = connection.dialect.identifier_preparer.quote
    leaks = set()
    for schema, table, column in columns:
        statement = f"SELECT {quote(column)} FROM {quote(schema)}.{quote(table)}"
        for row in connection.exec_driver_sql(statement):
            if any(_contains(row[0], sentinel) for sentinel in sentinels):
                leaks.add((table, column))
    return leaks, {(table, column) for _, table, column in columns}
