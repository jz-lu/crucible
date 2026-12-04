The release workflow runs `startup_check.py` after the native tests and before
publishing. It starts the exact verified application image through its inherited
production entrypoint, with no command override. The image ID, source revision,
non-root identity, entrypoint bytes and eventual Uvicorn command are checked.

The database is the same digest-pinned PostgreSQL 17 fixture used by source CI,
on a fresh internal-only Docker network. Neither container publishes ports.
There are no provider inputs, participant records, mail credentials or API keys.
All host environment values are excluded from the application environment.
TLS uses a new, one-day certificate for the fixture hostname. Database contents
live on a disposable tmpfs. Cleanup checks the unique ownership label before
removing containers or the empty network; it never selects an existing service.

The real image migrations create schema 0038 and a synthetic beta reviewer.
Actual entrypoint execution must reject that old schema. After migration to head,
the normal entrypoint must pass its full runtime/database preflight and serve
readiness, the exact source revision and the public page. An anonymous private
notebook read must still return 401. The application uses a separate runtime
role without ownership or schema-creation privileges; the setup owner is never
passed to the web process. Screening and its child are disabled, with no provider
credential or network egress. This check covers entrypoint/web/TLS/schema startup;
the screening worker's separate mandatory tests cover its process behavior.

Synthetic artifact-baseline and platform-review records exercise the real
preflight checks. These fixture records prove neither scientific admission nor
compatibility with production's existing implementation history. They are not
exported as approval records. Production preflight, current configuration checks,
fresh paired recovery, writer drain and the actual migration remain separate
cutover requirements. This check does not make 0038 and 0044 safe for rolling
overlap or make an image-only rollback safe after the schema commit.

The workflow retains `startup-verified.json` and bounded-duration synthetic
container logs alongside the native receipts. It does not retain the synthetic
private key or database. A failed startup step prevents publication and promotion.
