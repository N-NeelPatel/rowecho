"""Bounded snapshots, deterministic PK matching, and redacted reports."""
import datetime as dt
import decimal
import hashlib
import hmac
import json
import math
import re
from dataclasses import dataclass

class CaptureError(Exception):
    """A safe, deliberately generic error suitable for a terminal."""

@dataclass
class Table:
    keys: tuple
    rows: list

def normalized(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else {"$float": repr(v)}
    if isinstance(v, decimal.Decimal):
        return {"$decimal": str(v)}
    if isinstance(v, (dt.datetime, dt.date, dt.time, dt.timedelta)):
        return {"$time": str(v)}
    if isinstance(v, bytes):
        return {"$bytes": v.hex()}
    if isinstance(v, (list, tuple)):
        return [normalized(x) for x in v]
    if isinstance(v, dict):
        return {str(k): normalized(w) for k, w in v.items()}
    return {"$type": type(v).__name__, "value": str(v)}

def decimal_identity(value):
    # PostgreSQL numeric compares by value, not scale. Avoid Decimal.normalize(),
    # which can round large values under the active decimal context.
    if not value.is_finite():
        return str(value)
    if not value:
        return [0, "0", 0]
    sign, digits, exponent = value.as_tuple()
    digits = list(digits)
    while digits[-1] == 0:
        digits.pop()
        exponent += 1
    return [sign, "".join(map(str, digits)), exponent]


def comparison_value(value):
    # Separate comparison identity from display serialization. JSON objects can
    # contain the same field names as our display markers; they are not scalars.
    if isinstance(value, dict):
        return ["mapping", {k: comparison_value(v) for k, v in value.items()}]
    if isinstance(value, (list, tuple)):
        return ["sequence", [comparison_value(v) for v in value]]
    if isinstance(value, decimal.Decimal):
        return ["decimal", decimal_identity(value)]
    if isinstance(value, float) and value == 0:
        return ["scalar", "builtins", "float", 0.0]
    typ = type(value)
    return ["scalar", typ.__module__, typ.__qualname__, normalized(value)]


def encode(v):
    return json.dumps(comparison_value(v), sort_keys=True, separators=(",", ":"), ensure_ascii=True)

def table_name(value):
    parts = value.split(".")
    if len(parts) == 1:
        parts = ["public", parts[0]]
    if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", p) for p in parts):
        raise CaptureError("Use schema.table names with letters, numbers and underscores.")
    return tuple(parts)

def index(table):
    indexed = {}
    for row in table.rows:
        key = encode([row[k] for k in table.keys])
        if key in indexed:
            raise CaptureError("Duplicate primary key encountered; capture rejected.")
        indexed[key] = row
    return indexed

def make_diff(before, after, show, salt):
    events = []
    for name in sorted(before.keys() | after.keys()):
        a, b = before.get(name), after.get(name)
        if not a or not b or a.keys != b.keys:
            raise CaptureError("Table or primary-key definition changed between snapshots.")
        ai, bi = index(a), index(b)
        for key in sorted(ai.keys() | bi.keys()):
            old, new = ai.get(key), bi.get(key)
            kind = "inserted" if old is None else "deleted" if new is None else "updated"
            columns = sorted((old or {}).keys() | (new or {}).keys())
            changes = []
            for col in columns:
                ov = old.get(col) if old else None
                nv = new.get(col) if new else None
                if kind == "updated" and col in old and col in new and encode(ov) == encode(nv):
                    continue
                visible = (name, col) in show
                changes.append({"column": col,
                                "before": normalized(ov) if visible else "[redacted]" if old and col in old else None,
                                "after": normalized(nv) if visible else "[redacted]" if new and col in new else None,
                                "before_present": old is not None and col in old,
                                "after_present": new is not None and col in new,
                                "redacted": not visible})
            if changes:
                events.append({"table": name, "kind": kind,
                               "row": hmac.new(salt, (name + "\0" + key).encode(), hashlib.sha256).hexdigest()[:12],
                               "changes": changes})
    return events

def local_connection(dsn):
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        raise CaptureError('Install PostgreSQL support: pip install -e ".[postgres]"') from None
    # Validate the actual libpq options rather than accepting arbitrary remote DSNs.
    try:
        params = psycopg.conninfo.conninfo_to_dict(dsn)
    except Exception:
        raise CaptureError("Invalid PostgreSQL connection string.") from None
    host = params.get("host", "")
    if host not in ("localhost", "127.0.0.1", "::1") or params.get("hostaddr") or params.get("service") or not params.get("dbname"):
        raise CaptureError("Only explicit localhost PostgreSQL databases are supported.")
    # Restrict resolved address and disable multi-host/service indirection.
    addr = "::1" if host == "::1" else "127.0.0.1"
    return psycopg.connect(dsn, hostaddr=addr, connect_timeout=5,
                           row_factory=dict_row, application_name="rowecho", client_encoding="UTF8")


def snapshot_postgres(dsn, names, cap):
    try:
        with local_connection(dsn) as conn:
            from psycopg import sql
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '10s'")
                cur.execute("SET LOCAL lock_timeout = '2s'")
                out = {}
                for schema, name in names:
                    cur.execute("""
                        SELECT a.attname FROM pg_catalog.pg_index i
                        JOIN pg_catalog.pg_class c ON c.oid=i.indrelid
                        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                        JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum,ord)
                             ON k.ord <= i.indnkeyatts
                        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.attnum
                        WHERE n.nspname=%s AND c.relname=%s AND i.indisprimary
                          AND c.relkind IN ('r','p') ORDER BY k.ord""", (schema, name))
                    keys = tuple(row["attname"] for row in cur.fetchall())
                    if not keys:
                        raise CaptureError(f"{schema}.{name}: no primary key; select another table.")
                    query = sql.SQL("SELECT * FROM {}.{} ORDER BY {} LIMIT %s").format(
                        sql.Identifier(schema), sql.Identifier(name),
                        sql.SQL(",").join(map(sql.Identifier, keys)))
                    cur.execute(query, (cap + 1,))
                    rows = cur.fetchall()
                    if len(rows) > cap:
                        raise CaptureError(f"{schema}.{name}: row cap exceeded; use a smaller dev fixture.")
                    out[f"{schema}.{name}"] = Table(keys, rows)
                return out
    except CaptureError:
        raise
    except Exception:
        raise CaptureError("PostgreSQL capture failed. Check local connection, permissions and table names.") from None

def parse_show(values, tables):
    result = set()
    for value in values:
        bits = value.split(".")
        if len(bits) != 3 or ".".join(bits[:2]) not in tables or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", bits[2]):
            raise CaptureError("Use --show schema.table.column for selected tables.")
        result.add((".".join(bits[:2]), bits[2]))
    return result


def discover_tables(dsn):
    """Return selectable local schema metadata, never row values."""
    try:
        with local_connection(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '5s'")
                cur.execute("""
                    SELECT n.nspname AS schema, c.relname AS name,
                           array_agg(a.attname ORDER BY a.attnum) AS columns
                    FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
                    WHERE c.relkind IN ('r','p') AND a.attnum > 0 AND NOT a.attisdropped
                      AND n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
                      AND has_table_privilege(c.oid, 'SELECT')
                      AND EXISTS (SELECT 1 FROM pg_catalog.pg_index i
                                  WHERE i.indrelid=c.oid AND i.indisprimary)
                    GROUP BY n.nspname,c.relname ORDER BY n.nspname,c.relname LIMIT 201
                """)
                rows = cur.fetchall()
                if len(rows) > 200:
                    raise CaptureError("Too many tables; use a smaller dev database or CLI with explicit table selection.")
                return [{"name": row["schema"] + "." + row["name"], "columns": row["columns"]}
                        for row in rows
                        if all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", x)
                               for x in [row["schema"], row["name"]])]
    except CaptureError:
        raise
    except Exception:
        raise CaptureError("Could not inspect local database. Check connection and read permissions.") from None
