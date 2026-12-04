"""Connection setup preserves TLS and separates web, worker and operator work."""
import pytest
from sqlalchemy.engine import URL

from crucible.db import Database, DatabaseDeadlines, WEB_DATABASE_DEADLINES
from test_publication_screening_database import capture_connection


def test_web_connections_enforce_budgets_without_changing_tls_or_reconnects():
    url = URL.create('postgresql+psycopg', username='synthetic', password='synthetic-only',
        host='invalid.example', database='synthetic', query={
            'sslmode':'verify-full', 'sslrootcert':'/synthetic/ca.crt', 'connect_timeout':'0',
            'options':'-c application_name=crucible_web -c statement_timeout=0 -c lock_timeout=0'})
    parameters = capture_connection(Database(url.render_as_string(hide_password=False), deadlines=WEB_DATABASE_DEADLINES))
    assert parameters['connect_timeout'] == 5
    assert parameters['sslmode'] == 'verify-full' and parameters['sslrootcert'] == '/synthetic/ca.crt'
    assert parameters['options'] == ('-c application_name=crucible_web -c statement_timeout=0 -c lock_timeout=0 '
        '-c statement_timeout=15000 -c lock_timeout=3000 -c idle_in_transaction_session_timeout=15000')


@pytest.mark.parametrize('values', [(0,15000,3000,15000), (5,1000,1000,15000), (5,15000,-1,15000), (True,15000,3000,15000)])
def test_invalid_internal_deadlines_are_rejected(values):
    with pytest.raises(ValueError):
        DatabaseDeadlines(*values)


def test_operator_database_does_not_inherit_the_web_query_deadline():
    parameters = capture_connection(Database('postgresql+psycopg://synthetic@invalid.example/unused'))
    assert 'connect_timeout' not in parameters and 'options' not in parameters
