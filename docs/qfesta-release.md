# QFESTA Split release review

The beta selection includes the 32 levels of `qfesta-kem@qfesta-split-v1`.
The [beta policy](beta-release-policy.txt) records the selected Linux worker.
The 32 enrolled profiles use the same record rule as MinRank and CSIDH.
A new global record earns 100 points, even if it skips several levels.
Reviewer records set the frontier and earn zero. The exact identifiers
are listed in the [scoring policy](scoring-v16.txt).

The correctness claim is conditional. Enrollment in the research map, the
measurement catalogue and hosted play each require separate review.

## Check the construction and the page

* Keep the QFESTA-I proposal, its implementation review and the Split variant
  distinct. The map credits jzlu and countableclouds. The Split companion
  explains what happens if a calculation separates into two curves early.
  Its readable text links to the unchanged mathematical argument.
* The route uses scales 10 through 17, even scales from 18 through 32,
  multiples of four from 36 through 64, and multiples of eight from 72
  through 128. The scale controls the sizes of the arithmetic. Level 32
  reaches the largest setting. It carries no measured security rating.
* Check the conditions on the failure bound in the full note. The two
  sampling searches at each of 32 levels give 64 cases. The note records
  the original 28 certificates. Three further checks in the producer
  extend the key-generation bound through Level 20 and encryption through
  Level 11. Reproduce them using tests/fixtures/qfesta/README.md. The
  remaining 33 cases use a frequency assumption. Review NORM-RATE.md for
  the exact counting problem and RATE-CHECK.md for a separate randomized
  check. Its soundness guarantee needs a fresh first draw from the reviewer.
  Review the signed quotient and ternary walk arguments against the
  implementation before accepting the proposal.
* Key generation and encapsulation produce one public curve and two
  ciphertext curves, respectively, including their marked points. All
  levels derive a 49-byte key. The protocol name in the original packet
  stays fixed. The page calls this variant QFESTA Split.

## Reproduce the local checks

Use the website environment and OpenSSL 3. Set `PRODUCER` to a clean copy
of the corresponding crucible-kems source. The qualification job names
revision `08d8a0084b7d243d202d5349b09939d9724bd4e0`. Confirm that the
reviewed commit is available to the runner before dispatch. If a squash
changes that commit, review and update the pin and its test together.

```sh
python3 -B -m deploy.check_qfesta_vectors --producer "$PRODUCER"
python3 -B scripts/build_qfesta_worker.py
python3 -B scripts/package_mr39_note.py --check
python3 -B -m pytest -q tests/test_qfesta.py tests/test_scheme_companions.py tests/test_release_csidh_native.py
python3 -B deploy/release.py contract
```

The verifier checks the source and setup table against the producer and
compares all 32 fixed synthetic transcripts. The process wrapper then checks
fresh exchanges. The production image requires a separate Linux build.

## Prepare the reviewed image

1. Run the manual `code-native-candidates.yml` workflow with `qfesta`
   selected. It builds the pinned OpenSSL dependency on Ubuntu x86-64,
   checks the known transcripts and exercises every setting. It retains a
   worker, its receipt and dependency evidence for review.
2. Verify the exact source commit, workflow, run, attempt, artifact ID,
   archive SHA-256, size and expiry with the independent run record.
   Use the original ZIP to produce a proposed contract fragment.

   ```sh
   python3 -B deploy/review_research_worker.py "$ARCHIVE" --family qfesta \
     --sha256 "$DIGEST" --revision "$COMMIT" --run "$RUN" \
     --attempt "$ATTEMPT" --artifact "$ARTIFACT"
   ```

3. Review the proposed `qfesta_native_addition` before selecting it in
   `deploy/release-runtime.json`. The image verifier checks all 32 fresh
   exchanges against the declared key lengths. For an image validation
   run, explicitly set both `publish` and `promote` to false. The release
   workflow defaults both inputs to true. Check the unchanged historical
   releases and run the participant journey on the exact image.
4. Install the website receiver before merging the binding into the
   producer's scheduled registry. The shared dependency selector changes
   the measurement fingerprint for every release. Use `publish=false` for
   single-scheme rehearsals, then select `all` for the first full refresh.
   Check 17 bindings and 501 configurations, including the 32 QFESTA
   profile mappings and verified download. Keep local timing data clearly marked
   as provisional. A missing attack estimate stays empty.
5. Obtain independent review of the mathematical conditions, any change
   to the hosted release list, and any future scoring decision. The
   [CSIDH instructions](csidh-release.md) cover the parallel worker and
   the restricted beta policy. Selecting either worker leaves the other
   release independent.
