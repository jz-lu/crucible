"""Finite, read-only startup bridge for the reviewed 0044 -> 0046 expansion.

This is intentionally not a configurable minimum-version check. A checkout with
any other head cannot use it. The final 0046 checkout retains its exact-head gate.
No account or registration behavior is changed by this module.
"""
import json
from pathlib import Path

from sqlalchemy import Float, Integer, String, Text, inspect
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION


CONTRACT = Path(__file__).with_suffix('.json')


def column_shape(column, dialect):
    kind = column['type']
    # PostgreSQL REAL is also a SQLAlchemy Float, but cannot represent current
    # Unix timestamps accurately enough for session/proof expiry boundaries.
    if dialect == 'postgresql' and isinstance(kind, Float) and not isinstance(kind, DOUBLE_PRECISION):
        return ['unsupported-float-precision', None, column['nullable']]
    name = ('text' if isinstance(kind, Text) else
            'string' if isinstance(kind, String) else
            'float' if isinstance(kind, Float) else
            'integer' if isinstance(kind, Integer) else 'unsupported')
    return [name, getattr(kind, 'length', None), column['nullable']]


def accepts_expansion(connection, expected_heads, actual_heads):
    # These constants deliberately cannot be broadened by an environment value
    # or a contract edit alone. Unknown, intermediate and multiple heads fail.
    if set(expected_heads) != {'0044'} or set(actual_heads) != {'0046'}:
        return False
    contract = json.loads(CONTRACT.read_text())
    if (contract.get('format') != 'crucible-registration-schema-bridge-v1' or
            contract.get('old_head') != '0044' or contract.get('expanded_head') != '0046'):
        return False
    database = inspect(connection)
    for table, expected in contract['tables'].items():
        columns = database.get_columns(table)
        if {column['name']: column_shape(column, connection.dialect.name) for column in columns} != expected['columns']:
            return False
        if any(column.get('default') is not None or column.get('computed') is not None
               or column.get('identity') is not None for column in columns):
            return False
        if database.get_pk_constraint(table)['constrained_columns'] != expected['primary_key']:
            return False
        foreign_keys = []
        for key in database.get_foreign_keys(table):
            if len(key['constrained_columns']) != 1 or len(key['referred_columns']) != 1:
                return False
            if key.get('referred_schema') not in (None, database.default_schema_name):
                return False
            foreign_keys.append([key['constrained_columns'][0], key['referred_table'],
                                 key['referred_columns'][0], key['options'].get('ondelete')])
        if sorted(foreign_keys) != expected['foreign_keys']:
            return False
        unique = database.get_unique_constraints(table)
        if sorted(key['column_names'] for key in unique) != expected['unique']:
            return False
        # PostgreSQL reflects constraint-backed indexes twice. Accept those
        # already checked above, but refuse every independently added unique
        # index (including expressions/partial indexes that restrict writes).
        constraint_names = {key['name'] for key in unique if key.get('name') is not None}
        if any(index['unique'] and index.get('duplicates_constraint') not in constraint_names
               for index in database.get_indexes(table)):
            return False
    return True
