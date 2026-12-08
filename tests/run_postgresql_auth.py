"""Required auth races and failure boundaries on disposable PostgreSQL 17."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
CHECKS = (
    'test_github_auth.py::test_real_pg_link_restart_during_callback_does_not_invert_user_flow_locks',
    'test_github_auth.py::test_real_pg_concurrent_signup_for_same_provider_cannot_create_duplicate_accounts',
    'test_password_recovery_races.py::test_real_pg_concurrent_reset_completion_has_one_winner',
    'test_database_boundaries_postgresql.py',
    'test_registration_schema_bridge.py::test_real_pg_old_app_continues_and_restarts_after_exact_expansion',
)


def main():
    if os.environ.get('CRUCIBLE_METADATA_POSTGRES') != '1':
        raise SystemExit('Enable the fixed disposable PostgreSQL service; security checks may not skip.')
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    # Do not inherit a live DSN, libpq overrides or service configuration.
    for name in tuple(os.environ):
        if name in {'DATABASE_URL', 'OPENAI_API_KEY'} or name.startswith(('PG', 'CRUCIBLE_')):
            os.environ.pop(name)
    os.environ['CRUCIBLE_BETA_TRANSFER_TEST_DATABASE_URL'] = (
        'postgresql+psycopg://crucible_metadata:synthetic-only@127.0.0.1:5433/crucible_metadata_test')
    from run_critical_workflows import RequireExecutedChecks
    import pytest
    return pytest.main(['-q', '-p', 'no:cacheprovider', '--tb=short',
                        *(str(ROOT / 'tests' / item) for item in CHECKS)],
                       plugins=[RequireExecutedChecks()])


if __name__ == '__main__':
    raise SystemExit(main())
