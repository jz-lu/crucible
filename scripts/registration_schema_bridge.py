"""Finite, read-only startup bridge for the reviewed 0044 -> 0046 expansion.

This is intentionally not a configurable minimum-version check. A checkout with
any other head cannot use it. The final 0046 checkout retains its exact-head gate.
No account or registration behavior is changed by this module.
"""
import json
from pathlib import Path

from sqlalchemy import Float, Integer, String, Text, inspect


CONTRACT = Path(__file__).with_suffix('.json')


def column_shape(column):
    kind = column['type']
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
        if {column['name']: column_shape(column) for column in columns} != expected['columns']:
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
        if sorted(key['column_names'] for key in database.get_unique_constraints(table)) != expected['unique']:
            return False
    return True
