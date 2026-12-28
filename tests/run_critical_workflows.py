"""Explicit research/account workflow gate using disposable portable fixtures.

Run from any directory with the project's Python environment. The registry is
restricted only inside this test process; application artifact checks are never
patched. Native generation and PostgreSQL races require their separate gates.
"""
from pathlib import Path
import os
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SUITES = (
    "test_public_signup.py",
    "test_registration_flow.py", "test_registration_github.py", "test_login_identifiers.py",
    "test_account_deletion.py", "test_registration_migration.py", "test_public_preview.py", "test_math_assets.py",
    "test_participant_visibility.py", "test_unfinished_registration.py", "test_author_feedback.py",
    "test_bounty_participant_status.py",
    "test_session_read_performance.py", "test_notebook_read_performance.py",
    "test_research_map.py",
    "test_feedback.py",
    "test_agent_pipeline.py", "test_agent_research_proposals.py",
    "test_database_failures.py",
    "test_web_database_deadlines.py",
    "test_download_limits.py",
    "test_protocol_specs.py", "test_proposal_guide_api.py",
    "test_machine_proposals.py", "test_machine_resources.py", "test_proposal_notes.py", "test_proposal_mvp.py", "test_publish_and_submit.py", "test_proposal_legacy_receipts.py", "test_cli_note_proposals.py", "test_note_requests.py",
    "test_protocol_proposals.py", "test_protocol_admission.py",
    "test_research_reviews.py", "test_proposal_retractions.py",
    "test_proposal_retractions_migration.py",
    "test_proposal_implementation.py",
    "test_proposal_case_lifecycle.py", "test_note_author_withdrawal.py", "test_note_author_withdrawal_migration.py",
    "test_notebook.py", "test_notebook_capacity.py", "test_curated_notebook_limits.py", "test_notebook_storage_migration.py",
    "test_notebook_access.py", "test_notebook_moderation.py",
    "test_notebook_browse.py", "test_notebook_summary_index.py", "test_notebook_bulk_eligibility.py", "test_notebook_timeline.py",
    "test_notebook_agents.py", "test_notebook_trash.py", "test_notebook_graph.py", "test_notebook_link_policy.py",
    "test_notebook_publication_cancellation.py",
    "test_notebook_visibility.py", "test_notebook_locs.py", "test_notebook_section_refs.py",
    "test_notebook_numbers.py", "test_notebook_tags.py",
    "test_statement_workflow.py", "test_heading_passages.py", "test_argument_rosters.py", "test_statement_graph.py",
    "test_local_note_metadata.py", "test_note_presentations.py", "test_statement_trial_fixture.py", "test_statement_migration.py",
    "test_publication_queue_summary.py", "test_note_review_workflow.py", "test_note_review_migration.py", "test_shared_account_flags.py",
    "test_publication_screening_worker.py", "test_publication_screening_integration.py",
    "test_publication_screening_supervisor.py",
    "test_publication_screening_adoption.py", "test_publication_screening_retry.py",
    "test_publication_screening_database.py",
    "test_publication_screening_status.py", "test_publication_screening_findings.py",
    "test_publication_screening_queue.py",
    "test_notebook_cli.py",
    "test_submission_history.py",
    "test_reproduction.py", "test_reproduction_cli.py", "test_attack_recipes.py",
    "test_method_sources.py", "test_source_snapshots.py",
    "test_note_ratings.py", "test_notebook_discovery.py", "test_machine_auth.py", "test_account_points.py",
    "test_researcher_profiles.py", "test_researcher_profiles_migration.py",
    "test_bounties.py", "test_bounties_migration.py",
    "test_bounty_independent_completion.py", "test_bounty_completion_migration.py",
    "test_bounty_agents.py", "test_bounty_cli.py", "test_bounty_private_solutions.py",
    "test_admission_weekly_points.py", "test_scoring_awards.py",
    "test_numerical_frontier_points.py", "test_bounty_scoring.py",
    "test_reviewer_scoring.py",
    "test_points_workflow.py",
)


class RequireExecutedChecks:
    def __init__(self):
        self.skipped = False

    def pytest_runtest_logreport(self, report):
        self.skipped |= report.skipped

    def pytest_collectreport(self, report):
        self.skipped |= report.skipped

    def pytest_sessionfinish(self, session, exitstatus):
        if self.skipped:
            session.exitstatus = 1


def main():
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    # Never inherit a developer's server, provider or database configuration.
    for name in tuple(os.environ):
        if name in {"DATABASE_URL", "OPENAI_API_KEY"} or name.startswith("CRUCIBLE_"):
            os.environ.pop(name)
    with tempfile.TemporaryDirectory(prefix="crucible-workflow-checks-") as tmp:
        os.environ.update(CRUCIBLE_ENV="development", CRUCIBLE_DATA_DIR=tmp)
        from crucible import registry, lattice_frodo
        registry.ADAPTERS = {key: adapter for key, adapter in registry.ADAPTERS.items()
                             if key[0] in {"teaching-dh-kem", "rsa-kem"}}
        registry.ADAPTERS[(lattice_frodo.SCHEME_ID, lattice_frodo.SCHEME_VERSION)] = lattice_frodo
        registry.CURRENT = {
            scheme_id: version for scheme_id, version in registry.CURRENT.items()
            if scheme_id in {"teaching-dh-kem", "rsa-kem"}
        }
        registry.CURRENT[lattice_frodo.SCHEME_ID] = lattice_frodo.SCHEME_VERSION
        import pytest
        print("Workflow scope: disposable SQLite; portable DH/RSA archives and Frodo. "
              "No hosted writes, native conformance or PostgreSQL race claim.", flush=True)
        return pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short",
                            "--basetemp", str(Path(tmp) / "pytest"),
                            *(str(ROOT / "tests" / name) for name in SUITES)],
                           plugins=[RequireExecutedChecks()])


if __name__ == "__main__":
    raise SystemExit(main())
