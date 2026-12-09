Research map integration

Open Schemes, then choose All schemes (map) beside the page title.
The map opens at /#challenge?view=map; ← Schemes returns to the catalogue.
Existing /#notebook?view=map links redirect to that destination.
Notes has its own main tab and a Timeline heading button, with no subtabs.
Its shadow root contains styles without changing the surrounding site.
Switching views preserves the notebook filters and map selection/filter state.
Only the network visualization is offered. The old map URL redirects here.
The map route serves only an explicit asset allowlist and uses the existing beta
membership policy. The visualization itself changes no scoring rules or notebook imports.
The notebook research-review workflow has separate migration 0013.

Source data: notes.json (global notebook format) and catalogue.json (bindings,
relationships, selected highlights and a dated scoring snapshot).
After editing source data, run: python web/map/build.py
The builder checks exact note revision hashes and rejects active map entries
whose descriptive note is archived before emitting browser payloads.
Do not edit catalogue.js or notes-data.js directly.

The active map contains nine constructions with pinned descriptive notes.
The MR39 card links to its published notebook revision. The registered local release offers ten challenge
configurations. Its card also displays the ten published candidate parameter sets.
Challenges only is an optional filter, off by default; Show connections controls
the relationship lines. Inclusion is not a security endorsement, and a local
implementation is not necessarily the published standard. The dated scoring
snapshot and highlights are historical source metadata, not filter tabs or
authority to host challenges.

The undeveloped landscape, literature, starter and launch seed notes have been
removed from the served corpus, including direct note URLs. Saber, NTRU, NTRU
LPRime, BIKE and RQC therefore have no map entry. Developed notes retain their
exact revisions, as do the display-evidence notes used by historical bindings.
Notes may describe constructions before map admission, and a future
explicit map binding can admit an active descriptive note without requiring a
numerical challenge. The builder does not enforce an eight-construction limit.

The default Notes list includes active curated notes alongside account notes.
Curated notes retain exact source IDs, revisions and content hashes; they are
read-only and do not fabricate authors or approvals. Retained archived evidence
is excluded from the active map note index. Historical generator test fixtures
are kept under tests/fixtures and are not served as website notes.
My notes filters to the signed-in author, including their private and published
notes. Other participants see community-approved revisions. Private participant
sharing is retired. The default list orders each reader's latest visible
revisions newest first. Publish requests are reviewed through Review center,
reached from the reviewer's own account; Download my notebook exports owned records.
Published revisions can be added by explicit citation in the catalogue.
Publication alone does not add a map entry.
Scheme detail actions use the main site's current registered catalogue, not the
dated scoring snapshot: Open challenge goes directly to the challenge tab and
View parameters opens the scheme overview with graphs and configuration details; both pin that exact
release. Literature-only entries have no fabricated challenge or parameters
link. The catalogue callback is read when an entry opens, without another fetch.
Only explicitly admitted descriptive notes become scheme nodes. Literature
leads, attacks, comparisons and procedural notes remain in the note browser.
Full source notes can now be frozen into server-backed research requests; see
docs/research-notebook-draft.txt for the distinction between assessment and activation.
