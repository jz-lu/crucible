# What Crucible’s resource estimates tell us

## What crosses the wire?

To establish a shared secret, the recipient sends a public key and the sender returns a ciphertext. The two size graphs show how many bytes each message takes.

At their largest settings, **CSIDH-KEM** uses 128 bytes for the pair, **QFESTA Split** uses 757 and **MinRank** uses 32,223. These totals assume both sides already have the public setup. If the recipient’s public key is already available, only the ciphertext needs to travel.

Those settings illustrate different design choices. A last level tells you where a scheme’s parameter list ends. It tells you little about how much protection the setting offers.

## Who does the work?

The sender pays for encapsulation. The recipient pays for key generation and decapsulation. With a fresh key pair for every connection, all three costs recur. If the protocol permits a key pair to serve many connections, the recipient can spread the cost of key generation across them.

Each timing point is the median of 100 calls after warmup. All 11 implementations ran on the same reference machine. The results describe this code, compiler and processor. If two values are close, inspect the samples before treating the difference as meaningful.

## What would explain a spike?

A small parameter change can add an entire word of arithmetic, change a loop count or increase the number of attempts needed to draw a valid sample. Run times can also vary because other work shares the physical computer.

Compare the level with its neighbors, then check whether the jump appears again in the second pass. In CSIDH-KEM, all three operations took longer at levels 15, 41 and 49 than at either neighboring level in both passes. In the second pass, the benchmark ran 489 other settings between visits to the same level.

Key generation can behave differently. In Classic McEliece, a failed attempt to build a key can lead to another try. The times cluster in groups, so a few more calls in one group can move the median to another. Check the spread of the calls before interpreting a peak as a change in the algorithm.

## What is missing?

The downloads include peak resident memory. That number includes the program, libraries and allocated buffers. It cannot tell you how little memory a different implementation might need.

These graphs measure the cost of an honest exchange. To compare security, specify a task, a probability of success and a model of computation. A quick key exchange can still be difficult to reverse.

## Research details

### Scope

One collection covers 490 parameter settings across 11 releases. Every report has the same machine profile and collection plan. Match the report to the scheme, release, implementation and ordered configuration IDs. Old reports retain the original hardware and collection dates. They do not supply missing points to this collection.

### Timing and size

The native harness runs one job at a time on a pinned virtual CPU. For each configuration, five workers each perform three warmup exchanges and 20 measured exchanges. Key generation, encapsulation and decapsulation are timed separately. All 100 warm observations per operation enter the median, including slow calls. First calls are recorded separately. The report retains the quartiles, individual observations and worker medians.

Lengths count serialized outputs in bytes. Count setup delivery separately when it is needed. The examples above sum public key and ciphertext and exclude transport framing. They neither assume safe key reuse nor assign a common security level.

### Stability checks

Three sessions, at least 30 minutes apart and spanning at least two boots, check fixed amounts of integer and memory work. Each phase has seven observations per control. The same controls run before and after each of the 11 measurement batches. All batches run in one boot.

The integer loop and the 4 and 8 MiB sweeps must each stay within 5% across all 28 phases. The 64 MiB stress test allows 10% variation. For each control in each phase, we total the seven CPU times and the seven elapsed times. Those totals must agree to within 5%. We divide the range of each control’s phase medians by their median. We also check drift within each session, time spent off the CPU, paging and differences between workers.

The December 4 pilot and the first December 15 collection failed the original 16 MiB check. Three further attempts exceeded the former 5% limit at 64 MiB, one before collection and two during it. None supplied graph points. The 16 MiB sweep remains in every phase. Its spread is reported separately in `publication.quality.fixed_work_relative_spread` under `memory-sweep`. All five controls must pass checks on work performed, scheduling and completeness.

The VM has dedicated virtual CPUs on a shared physical host. Different patterns of memory access can respond differently to load. These checks help detect changes in the machine. A control limit gives no precision guarantee for an operation.

The observed spreads were 0.19% for integer work, 0.71% at 4 MiB, 2.89% at 8 MiB and 9.32% at 64 MiB. The 16 MiB diagnostic reached 9.81%. The largest observed process peak was 6.375 MiB. Resident size alone cannot tell us how a program uses the cache.

### A second timing check

A short slowdown could affect all five workers in a row. To check for this, we time each operation another 100 times on the same executable. Each of five rounds visits every setting once. A setting therefore waits for 489 others before its next worker starts.

For each operation, divide the larger median by the smaller. A ratio above 1.25 calls for review. If two or more operations at a setting cross that threshold, the comparison stops. The original median always supplies the graph point.

Across 1,470 pairs of medians, the median absolute change relative to the first pass was 0.33%. Key generation crossed the review threshold at 22 Classic McEliece settings and one RSA setting. No setting crossed it for a second operation.

For example, at Classic McEliece level 63, the two medians were 183 and 260 ms. In the first pass 58 of 100 calls took under 200 ms. In the repeat 45 did. The intervals from the 25th to the 75th percentile overlapped. Neither median alone describes the distribution.

### Memory and reproducibility

Five separate fresh-process trials per operation measure peak resident set size. The downloads also include a setup-only baseline and a separate stack measurement. The stack probe records how much of a marked region the operation touched. Adding it to the process peak would count some memory twice. Subtracting the baseline would give no reliable bound on working memory. This collection does not measure heap allocations separately.

Each citation links to the corresponding evidence ZIP. Its SHA-256 is the publication ID in its URL. Check that ID before extracting the data. The collection plan and the machine profile identify the conditions. The comparison receipt binds all 11 reports and their timing controls.
