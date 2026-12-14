# CSIDH-KEM release review

The beta selection includes the 64 levels of `csidh-kem@csidh-action-v1`.
The qualification record is in [the beta policy](beta-release-policy.txt).
MinRank keeps its existing protocol and profile mapping. The new shared producer input changes measurement
fingerprints across the catalogue. Install receiver support for both new
schemes before the registry additions. Select `all` for the first published
measurement run and check 17 bindings and 501 configurations. Even a single
live publishing request can move the other reports into history. The [QFESTA Split candidate](qfesta-release.md) has its own review and
worker selection.

## What to review

1. Compare the adapter, header and construction specification with the
   [reviewed schemes repository](https://github.com/countableclouds/crucible-kems/tree/b3fc5208a527f40e0aac619d5ea7945ed159d7ca/schemes/csidh-kem).
   Check the odd-prime count, field prime, final prime and wire length at each
   level. Counts 11 through 74 give levels 1 through 64. The last prime can
   change when the prefix grows.
2. Read the human explanation, technical derivation and assumption sheet.
   The construction covers one honest passive exchange. Its bound on running
   out of internal draws assumes correct arithmetic and ideal randomness.
   External process limits are separate. The variable-time worker is for
   isolated research challenges.
3. Check that the notes still credit christine and jzlu, preserve earlier
   revisions and open the exact pinned sources. The updated MR39 companion
   explains the choice of 39 rows. Its accepted construction remains revision 4.
4. Check policy v16. Each eligible strict advance of the global frontier
   earns 100 points. Jumping several levels earns one award. A reviewer
   can advance the frontier and earn zero. A 64-level route has more
   potential advances than a ten-level route. Neither count measures difficulty.

## Local reproduction

Run from the website root with the project dependencies, a C11 compiler,
pkg-config and OpenSSL 3. Point `PRODUCER` at the schemes checkout above.

```sh
python3 -B -m deploy.check_csidh_vectors --producer "$PRODUCER"
python3 -B scripts/build_csidh_worker.py
python3 -B -m pytest -q tests/test_csidh.py tests/test_release_csidh_native.py
python3 -B scripts/package_mr39_note.py --check
python3 -B deploy/release.py contract
```

The vector test checks 256 outputs in a separate temporary executable. The
ordinary worker does not include the deterministic test source. The local build
uses system libcrypto. Its receipt does not qualify a production image.

## Qualify and pin a worker

The manual `code-native-candidates.yml` workflow with `csidh` selected runs
only the CSIDH job on Ubuntu 24.04 x86-64. It compares the three source files
with the pinned producer, builds the pinned OpenSSL library, repeats the vector
test and runs fresh exchanges at every level. This workflow has read-only
repository permissions and no deployment step.

Check the workflow path, successful run, resolved source commit, attempt,
artifact ID, size, expiry and SHA-256 against the independent run record.
Use the unmodified ZIP from that run. With those values, the offline inspector
prints the proposed contract fragment to standard output.

```sh
python3 -B deploy/review_csidh_worker.py "$ARCHIVE" --sha256 "$DIGEST" \
  --revision "$SOURCE_SHA" --run "$RUN_ID" --attempt "$ATTEMPT" --artifact "$ARTIFACT_ID"
```

The inspector checks the bytes and receipts. The operator establishes their
provenance. Review the `csidh_native_addition` fragment before selecting it
in `deploy/release-runtime.json`. The qualified source hashes must still
match. Requalify if the sources or dependency change, or if the archive expires.

## Verify activation before promotion

* Review any addition to `crucible/data/approved_beta_releases.json` with
  `docs/beta-release-policy.txt`, the exact package test and the expected
  CSIDH admission state. Update the corresponding reviewed file digest.
  Keep a separate test for a restricted production selection. All other
  issuance decisions stay independent.
* Review any environment override. A blank selection uses the packaged
  list. A subset can restrict it. The value `none` disables all issuance.
  Existing lock decisions and implementation admission still apply.
* Run the source checks on the exact proposed head. For a validation-only
  image build, explicitly set both `publish` and `promote` to false in
  `release-beta.yml`. Both inputs default to true. Inspect the native runtime
  result for worker hashes and 64 agreeing exchanges. Check startup, historical
  manifests, database compatibility and the private participant journey.
  A local, emulated or ARM build cannot satisfy this gate.
* Check the live revision and recovery point again before any authorized
  promotion. Recheck admission, note pins, read-only history and the challenge
  download after the rollout. Reserve scoring submissions for deliberate solves.

## Resource publication

The website receiver expects the complete ordered `native-v1` binding digest
`4d0ef331798e901bbf6740eebe0c914d749bc55231cadf40005f3ef524f973c9`.
Install receiver support before a producer announces the expanded set. A
published report needs the authenticated workflow and an accepted complete
bundle. After publication check the exact run, 64 configurations, three
operation selectors, size labels and units. The resource graphs measure
honest work. Leave the recovery-cost axes uncalibrated until matching evidence
is available.
