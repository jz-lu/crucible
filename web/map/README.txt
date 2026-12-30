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

Open each card with a short paragraph that walks through one exchange.
Give the reader a concrete detail that distinguishes the design from its neighbors.
When the source summary already does this, the card uses it directly. Otherwise
add an entry to introductions in catalogue.json with the design's ID, note
content_sha256 and text. Recheck the paragraph when the note changes.
Search still uses the source summary. Preserve the original notes and credits.

When crediting a scheme’s authors, set design_source to a cited source
with an author byline. Link the nominator to the separate Crucible proposal.
Put earlier constructions under Research sources.

The map contains 13 constructions in three mathematical areas.
ShannonKEM and eKEM appear in Codes & rank as literature entries.
Optional pairs in each area's rows place the labels outside the comparison lines.
If the membership changes, the map can place the remaining points automatically.

Only an actual release with challenge admission can show a challenge marker.
The Challenges only filter uses the current catalogue. A reading list or
implementation passage grants no challenge access. Specification links use
the exact line of a pinned curated note, including for paused releases.
Optional row_labels name the profiles in the first column of a parameter table.
The two size columns give the public key and ciphertext lengths in bytes.
Add them when both are transmitted. Transport overhead is separate.
CSIDH-KEM is a research entry under Number theory. Read research note opens
the curated companion. The proposer credit links to christine's exact original
proposal. Implementation notes cite jzlu's reference and parameter analysis.
The ten proposed settings confer no admission or points. The MR39 card links
to its published notebook revision and its current scheme overview.
Challenges only filters out locked and unlisted entries. Show connections controls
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
Open scheme goes to the current registered overview, the same destination as
the Schemes list. It also works for a locked release, with the lock explained
separately. A candidate table appears only after the catalogue confirms there
is no registered release. Each open card refreshes its release links without
changing the pinned reading link or using the historical scoring snapshot.
Only explicitly admitted descriptive notes become scheme nodes. Literature
leads, attacks, comparisons and procedural notes remain in the note browser.
Full source notes can now be frozen into server-backed research requests; see
docs/research-notebook-draft.txt for the distinction between assessment and activation.
