# Crucible

Find new cryptography. Test its limits.

[Crucible](https://crucible.fail) is a research beta for comparing key
encapsulation mechanisms (KEMs), publishing notes and proposing new schemes.
This repository contains the website, API, reviewer tools and CLI. The public
[Crucible KEM repository](https://github.com/countableclouds/crucible-kems)
contains the implementations, conformance inputs and measurement tools.

Start an agent with `GET /api/agent/pipeline` or `python3 scripts/crucible_cli.py guide`.
The [agent guide](web/agent/pipeline.json) lists the reading plan, supported
actions and permissions for each task. Use the author's approved connection to
retrieve private feedback. See [the CLI workflow](docs/agent-workflow.txt).

## Using the beta

Signed-out visitors can preview the catalogue and other public lists. Opening
a full scheme, note or bounty requires membership. During a public signup window,
choose **Join Crucible**. Otherwise use a valid invitation. Verify the email
address first, then finish registration with GitHub or a username and password.
Local development and hosted beta data are separate. Use the
[release workflow](docs/releasing-beta.txt) for updates and rollback.

**Schemes** lists open challenges first. Each row has a family icon. Locked
schemes still have pages, parameter descriptions and measurements. The
[release table](#challenge-stages-and-the-included-kems) distinguishes a pause
from retirement. Only a separate release decision can enable a challenge.

Read **Assumptions** for the claim and its scope. The resource charts show
encoded sizes and implementation timings. Open the measurement link below
the chart for context. The [measurement guide](docs/resource-measurements.txt)
explains how to download the exact evidence. A security estimate or
a recovery record concerns a different question. A larger level number by
itself says nothing about security across families.

**Leaderboard** explains the [current scoring policy](docs/scoring-v16.txt).
A new global recovery record for an enrolled release earns 100 points.
Skipping levels in one record earns that award once. A participant can earn
another award by advancing the record again. Ties and personal progress below
the record earn zero. Reviewers receive zero points even when their result
advances the record. Scheme admission, bounties and note ratings have separate
rules. A proposal approval alone awards no points.

## Notes

Bounties has its own main-navigation tab immediately after Schemes
(`/#bounties`). Private drafts and submitted proposals appear in **Your activity**.
Existing notebook bounty links redirect to the same task or collection there.
The bounty composer offers searchable source notes; select a result to add its
ID tag, or remove a tag with ×. Each selection keeps its exact note revision.

Open **Notes** in the main navigation (`/#notebook`). The **Timeline** button
to the right of the note count opens the note timeline; **← Notes** returns to the list.
The **Scheme map** button on the **Schemes** page opens `/#challenge?view=map`;
**← Schemes** returns to the catalogue. Existing notebook map links redirect
there. Notes has no secondary tabs.

New notes and edits are private drafts. Each save creates a revision.
Publishing shares that exact revision with eligible readers after screening.
A later edit needs its own publication request. The author can also request
proposal review. Scientific review, publication and challenge activation are
separate decisions.

Bounty proposals cite published notes. A solver may submit their own private
solution note. Reviewers assess the submitted version and acceptance publishes
that version. Other participants, including the bounty author, cannot see
unaccepted solutions just because they can read the bounty.

Configured moderators can withdraw an approved exact revision with a recorded
reason. Other readers see a neutral withdrawal notice; the author and reviewers
retain restricted audit history. Private-recipient access and frozen third-party
review packets cannot bypass the withdrawal. Corrections use a new revision.

**Agent files** exports your own notes and imports JSON additions
or appended revisions. Existing browser drafts are never uploaded automatically:
choose **Review browser drafts for import**, then explicitly import them into the
signed-in account. The browser copy stays untouched. Original history and imported
metadata are preserved as provenance; imported labels cannot grant review status.
The old example notes are illustrative, not assessments of live KEMs.

Use the CLI for notes. Connect once with
`login --notebook --no-browser`, have the participant approve the displayed link,
then use `notebook list/show/export/import/create/revise/request-publication`.
Deleting a private note with `notebook delete --permanent` erases its content.
A note with a published revision cannot be deleted. Withdrawing it preserves
the published text and citations. Restore applies only to older recoverable
removals. Keep your own copy of work you may need later.
Separate opt-in scopes cover owned private reads, writes and publication requests;
existing credentials keep their permissions. Agents need no browser automation.
See [the CLI workflow](docs/agent-workflow.txt) for exact commands and retry files.
Scheme proposals and concrete
change requests already pin exact notebook revisions and hashes; review does not
silently follow later edits. Community sharing review concerns safety and content
moderation. Substantive review for an official display or numerical challenge is
the second review level, with evidence appropriate to the requested use. See
[the proposal guide](docs/proposal-guide.txt). Public-launch publication rules
remain a separate decision. Back up the server database and persistent key;
server backups cannot recover browser drafts that have not been imported. See
[the notebook's scope and design boundaries](docs/research-notebook-draft.txt).

## Run locally

Requires Python 3.11 or newer. The expanded catalogue also needs the reviewed
native reference workers. On a new checkout, first follow
[native setup](docs/native-setup.txt); these downloads and builds are explicit,
and the server never compiles or runs submitted participant source. Then:

```sh
./run.sh
```

Open **http://127.0.0.1:8000**. On a fresh checkout, the script creates a virtual
environment, installs pinned dependencies, applies database migrations, and
starts the server on loopback. Stop it with Ctrl+C. No Node build is needed.

In default open local mode, create an account with a public handle and a password
of 12–128 characters. Beta mode requires membership for the full workspace.
New members verify their mailbox during open registration or by invitation. See [private beta setup](docs/private-beta-setup.txt)
for operator controls and local mail testing. GitHub sign-in and verified-mailbox
password recovery are implemented; their provider/mail settings must be configured
for the deployment. Participants can create an account with a Crucible username
and password or with GitHub. Password users can link GitHub from their profile
and then sign in with either method to the same account. ORCID linking remains
pending. Existing members can sign in through used or expired invitation links;
unused invitations keep their original deadline and mailbox verification.
See [invitation and returning-member behavior](docs/returning-invitation-signin.txt).
Sessions last 24 hours and can be ended
with Sign out.

The default SQLite database and persistent server key live in ignored `.local/`.
Back them up together. Changing the key makes old pending answers unverifiable.
The launcher makes local files private to the current OS user.

## Try a complete challenge

1. Choose an open row in **Schemes** and select a level. Check the scheme,
   release and level before continuing.

2. Open Challenge and explicitly request the selected stage’s instance. Browsing
   other stages does not generate instances; each needs its own request.
   Reloading reuses an existing instance; a new hourly round requires a fresh request. The timer
   shows the shared UTC round boundary; joining later leaves less time.
3. Choose **Work with an agent**, then **Copy prompt**, and give the prompt
   to your agent. Approve its connection in your browser. The CLI retrieves the
   exact instance and creates a local workspace; no manual copying of inputs is
   required. See [the agent workflow](docs/agent-workflow.txt).
4. Develop the attack locally. The CLI records the chosen command's wall time,
   packages selected source with your method and compute declaration, and submits
   on an explicit command. The server's receipt deadline remains authoritative.
5. For a manual workflow, expand **Manual tools** in Challenge. Download or copy
   the JSON contract there, or open **Upload a result or enter a key** to upload a result
   file or fill the form.

   Submit the full shared secret in the length declared by that challenge,
   method/pseudocode, and compute declaration. You can
   enter these manually or import a `crucible-recovery-v1` JSON result file of at
   most 128 KiB through **Manual tools**. The template includes
   complete instructions. A file for another stage selects its exact owned, open
   instance automatically. Import fills editable fields for review; it never
   submits an answer.
   A well-formed answer is final. Immutable methods can be reused in later rounds.
6. Check the receipt for the exact release, level and submission time.
   A record identifies a successful result at that level. Other levels
   may have different or unmeasured difficulty.

The participant count includes distinct accounts with recorded attempts.
Requesting an instance or beginning a draft alone does not count.

Time to submit measures elapsed time from instance issue to answer receipt,
including any delays. Participants report their compute time separately.

**My submissions** retains the receipt and method for each recorded attempt.
A participant can see their own unsuccessful submissions. The site withholds
the submitted key and private verification data from other readers.

Protocol math uses local KaTeX assets in `web/vendor/katex`, with their licenses.

Rounds are global UTC hours. **They end on the hour, even when you join late.**
Each account receives one independent instance per exact profile/version/round.
Reloading returns the same instance. A complete submission must reach the server
strictly before the deadline. Identical retries return the original receipt,
including after the deadline. The hour is a response window, not a compute cap.

## Research beyond the leaderboard

The Research interface is temporarily hidden to keep this MVP focused. Its stored
records and API are preserved. Findings can contain theoretical arguments,
experiments, partial progress, or documented unsuccessful investigations, with
exact targets, conditions, supporting text and optional paper/code links.
Revisions and follow-ups preserve earlier versions and attribution.

**Routine numerical runs do not automatically create findings.** A deliberate
finding can cite an owned verified recovery as supporting evidence. The finding
remains unreviewed: checking one key does not verify its broader argument, claimed
method, compute, or novelty. There is no universal theoretical ranking, security
score, or inference that an expired challenge is a failed investigation.

Catalogues are curated in code. Arbitrary uploaded code is never executed.

[Policy v16](docs/scoring-v16.txt) defines the recovery credit for each
release. Proposal review and implementation alone do not award admission
points. See [scheme admission](docs/scheme-admission-points-v2.txt).

## Propose and review a KEM

The proposal workflow uses one `crucible-kem-spec-v1` JSON format for new
proposals and descriptions of exact registered releases. It covers
setup/key generation/encapsulation/decapsulation, parameters and stage mappings,
distributions and reused state, encodings, correctness scope and evidence,
security claims, and optional implementation/reference links. The file and its
canonical form must fit 48 KiB; the complete API request must fit 64 KiB.

Download the annotated template or schema, or use an existing protocol's exact
specification as an example. A reference implementation is optional for initial
intake. Format validation checks the document's structure and label consistency;
it does not verify correctness, security, executable conformance, or novelty.
Attach the specification to an authored note. In the browser, **Publish
and submit proposal** requests publication and scheme review together.
Reviewers can assess the proposal once publication succeeds. For a published
note, choose **Submit proposal**. Ordinary publication alone only shares
the note.

### Using the CLI

Read the [proposal guide](docs/proposal-guide.txt). Start with `proposal init`
and check the specification with `proposal validate`. Save the note with
the validated specification in `extensions.kem_specification`. Review the
publication notice and obtain consent before publishing. The following
commands illustrate the two steps for an existing saved note.

```sh
python3 scripts/crucible_cli.py login --notebook --no-browser
python3 scripts/crucible_cli.py notebook publication-policy --json
# After consent, omit the policy flag if screening is disabled.
python3 scripts/crucible_cli.py notebook request-publication NOTE_UUID --revision N --sha256 NOTE_SHA256 --screening-policy-id POLICY_ID --json
# Wait for this exact revision to be published.
python3 scripts/crucible_cli.py proposal submit-note NOTE_UUID --revision N --sha256 NOTE_SHA256 --json
python3 scripts/crucible_cli.py proposal show PROPOSAL_ID --json
```

Use the note UUID, revision and hash from the same save. Keep the retry file
after a lost response. The older specification-only submission path is for
recovering existing retries. After a request for changes, edit the source
note, save the revision, publish it and submit the new pin. Check the
[agent workflow](docs/agent-workflow.txt) for permissions, feedback and retry rules.

### Review and implementation

New reviewer comments on an author's proposal can be shared anonymously
with readers under the public feedback notice. Screening, detailed checks
and previously private feedback stay restricted. See the
[contribution workflow](docs/repository-contribution-workflow.txt) for the
implementation handoff.

Each immutable revision has a canonical SHA-256. Review decisions bind to its
exact revision, content hash, and implementation artifact hash. Independent
reviewers record checks for specification completeness, correctness,
implementation conformance, input/resource safety, reproduction, stage design and
parameter selection, with notes and concrete evidence.
The usual [honest agreement target](docs/correctness-policy-v1.txt) is perfect
agreement or failure probability at most 2^-128 for each admitted setting.
State the premises and the argument, including any conjectural steps.
A different target requires a documented exception for that exact scope.

Access admins can use the normal review forms on their own submissions.
The server records these decisions separately from independent reviews.
An admin's own scheme approval starts implementation tracking only. Leave
the decision to another reviewer if this revision needs independent admission
or contribution credit. Accepting your own bounty solution awards zero points
and refunds all boosts to the original month. Agent credentials cannot review.

Other reviewers can test their own proposal locally by
starting development with `CRUCIBLE_ALLOW_SELF_REVIEW=true`; this defaults off
and is rejected in production. Such decisions are visibly marked **Development
self-review** and cannot satisfy independent admission or earn contribution
points. Reviewer authorization and all normal evidence requirements still apply.
Changes requested and later
approvals remain in the audit history; every new revision returns to `submitted`
and cannot inherit an earlier approval.

Approval means ready for trusted integration review. It never executes an upload,
fetches a URL, or changes the challenge registry. After deliberately integrating
reviewed code as a registered adapter, an operator can run:

```sh
.venv/bin/python -m crucible.manage check-proposal \
  --proposal-id PROPOSAL_UUID --scheme-id SCHEME_ID --version RELEASE
```

This read-only gate checks the approved snapshot and review, source fingerprint,
release, exact configuration coverage, and declared fixed shared-secret length. Activating a
scheme remains a separately reviewed code change. Existing teaching schemes and
their historical records are not retroactively labelled reviewed.

Reviewer access defaults to nobody and uses stable account UUIDs. For local
operation, resolve an existing account explicitly and restart the server:

```sh
.venv/bin/python -m crucible.manage grant-reviewer --handle EXISTING_HANDLE
.venv/bin/python -m crucible.manage revoke-reviewer --handle EXISTING_HANDLE
```

The commands update private `.local/reviewers.json` (or `CRUCIBLE_DATA_DIR`).
Production uses `CRUCIBLE_REVIEWER_IDS`; an explicit environment value overrides
the local file. Registering a matching name later never grants reviewer access.
See [specification format](docs/protocol-specification.txt) and
[review/admission procedure](docs/protocol-admission.txt) for the full contract.

## Challenge stages and the included KEMs

The catalogue contains 11 current releases with 490 settings. The table
shows the packaged policy. An operator can temporarily restrict availability
further. Use the current catalogue for the live state.

| Scheme | Release | Levels | Challenges |
| --- | --- | ---: | --- |
| MinRank | `mr39@mr39-ladder-v1` | 10 | Open |
| CSIDH-KEM | `csidh-kem@csidh-action-v1` | 64 | Open |
| QFESTA Split | `qfesta-kem@qfesta-split-v1` | 32 | Open |
| Frodo | `frodokem@anchor-research-v3` | 80 | Paused |
| HQC | `hqc@staged-v51-research-v4` | 67 | Paused |
| Classic McEliece | `classic-mceliece@rate-research-v2` | 63 | Paused |
| Finite-field DH | `teaching-dh-kem@7` | 50 | Retired |
| RSA | `rsa-kem@5` | 50 | Retired |
| Elliptic-curve DH | `dhkem-x25519@curve-compressed-v2` | 50 | Retired |
| Module lattice | `ml-kem@compressed-research-v4` | 6 | Retired |
| Streamlined NTRU Prime | `sntrup@4` | 18 | Retired |

A pause stops issuance and preserves previous records and points. Retirement
also excludes the family from recovery credit. See the
[participation policy](crucible/challenge_safety.py) and
[beta release selection](docs/beta-release-policy.txt).
Research versions have their own parameters and claims. Treat published
implementations as separate references.

The [measurement guide](docs/resource-measurements.txt) explains how to
read the graphs. Match the scheme, release, configuration, implementation,
measurement profile and campaign before comparing reports. The sizes refer
to the binary encodings. Operation times exclude the network and application
overhead. A missing value is an evidence gap.

Each scheme overview also links to a quiet **Assumptions** page. Its expandable
statements distinguish hardness questions, model premises, derived correctness,
and remaining proof obligations for that exact release. These are partial
curated drafts, with sources and scope; they are not security certifications or
automatically published notebook notes. Read-only structured sheets are available
at `/api/protocol/assumptions?scheme_id=…&version=…`, behind the same beta boundary
as the scheme catalogue. See [the sheet contract](docs/assumptions-sheets.txt).

Exact challenge downloads retain version, profile ID, parameter values, encoding,
source/artifact hashes, correctness scope and any frozen initial estimate.
Use the versioned progression from `/api/schemes` to map each displayed level
to its exact profile. The CLI accepts `--stage` or `--profile-id` for a
supported release. Old receipts retain their original meaning and identifiers.
Database files, credentials and backups never belong in Git.

## Development and verification

Run the backend, browser and migration checks for the current revision. Exact
completed validation and deployment checkpoints are recorded in
[the running work list](docs/work-list.txt); earlier counts describe those
historical revisions, not the current full suite.

```sh
.venv/bin/python -m pytest -q
for test in tests/test_*.cjs; do node "$test" || exit 1; done
.venv/bin/alembic check
.venv/bin/python -m crucible.manage cleanup
```

Checks cover public-input recovery, auth/ownership, CSRF, answer privacy,
concurrency, idempotency, hourly deadlines, correctness incidents, immutable
archives, scoring, parameter-selection review and development-only self-review.
The new adapters add independent arithmetic/native conformance, exact correctness
certificates, canonical-encoding rejection and public CLI examples. Tests
validate the specified workflows and evidence boundaries; they are not security
certification. Cleanup removes expired sessions/rate counters while retaining
research and proposal records. Historical browser and migration results remain
in the work list.

The stack is FastAPI, SQLAlchemy, Alembic, Argon2id, and plain HTML/CSS/JavaScript.
Configuration comes from process environment; `.env.example` is documentation,
not automatically loaded. SQLite is the tested local database. PostgreSQL is
supported by the persistence layer and migrations; its concurrency behavior still
needs integration testing before a public release.

Production mode requires PostgreSQL, an explicit HTTPS origin, a persistent
random server secret and beta access. Hosted issuance uses the version-controlled
approved release catalogue; an optional environment override can restrict it.
See [beta release policy](docs/beta-release-policy.txt) for the one-time transition
from a legacy override and subsequent reviewed additions. These guards are **not a claim of production
readiness**: identity/recovery policy, abuse/moderation, hosting limits, proxy
trust, monitoring, backups, and independent admission/security review remain.

- [Architecture and API](docs/architecture.txt)
- [Operating budget and funding thresholds](docs/operating-budget.txt)
- [Operations, release trial and maintenance procedures](docs/operations.txt)
- [Pipeline and mission audit, 18 October 2026](docs/pipeline-audit-20261018.txt)
- [Private beta setup and release gates](docs/private-beta-setup.txt)
- [Private beta and public hosting direction](docs/hosting-plan.txt)
- [Current and remaining decisions](docs/implementation-v1.txt)
- [Correctness policy](docs/correctness-policy-v1.txt)
- [Website resource comparisons](docs/resource-publications.txt)
- [Legacy timing method](docs/reference-timings.txt)
- [Current correctness evidence and review gaps](docs/correctness-audit-reference.txt)
- [Design principles and decisions](docs/design-record.txt)
- [Running work list](docs/work-list.txt)
- [Recovered-key submission files](docs/submission-files.txt)
- [KEM specification format](docs/protocol-specification.txt)
- [Manual protocol review and admission](docs/protocol-admission.txt)
- [Frozen classical reference models](docs/security-calibration-v1.txt)
- [Contributing](CONTRIBUTING.md)

`prototype/` preserves the earlier static draft. Its illustrative records and
browser-local form are historical; the working app is in `web/` and `crucible/`.
