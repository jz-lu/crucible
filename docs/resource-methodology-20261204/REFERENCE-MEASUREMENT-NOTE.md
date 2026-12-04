# What Crucible's resource estimates tell us

**Draft, 4 December 2026.** We have collected eight research schemes, a separate
Diffie–Hellman implementation and six published baselines: 450 parameter and
implementation combinations across 15 reports. The evidence has been copied off
the VM and every graph independently rebuilt. The estimates remain provisional
because the machine's stability checks found variation that needs further
investigation. The completed data has been handed to the website release owner;
this note does not establish that it has been published on the live website.

Crucible studies schemes that let two people establish a shared secret. Resource
estimates help you judge how practical a scheme would be to use: how much data
the exchange needs, how much computation each person does, and how those costs
change with the parameters.

## What we're measuring

We record the sizes of the public key and ciphertext, and time three steps:

- **Key generation:** create the public key and the private key kept secret.
- **Encapsulation:** use the public key to create a shared secret and a ciphertext
  to send back.
- **Decapsulation:** use the private key and ciphertext to recover that secret.

We time the complete operations in compiled code, including generating
randomness and preparing the encoded data. Each result names the exact code and
parameters used. Some implementations follow published standards; others are
research variants, and we keep that distinction explicit. Improving the code
can improve its results even when the underlying scheme stays the same.

The research implementations let us vary parameters and study how costs change.
They use native code and established libraries where appropriate, but haven't
all received the same optimization effort. We also run published implementations
at selected parameter sets to give those costs a useful point of comparison.

## Why use one reference machine?

Running schemes on the same machine makes their computation costs easier to
compare. Our reference is a small Linux server with two dedicated CPU
threads and 8 GiB of RAM. We run one measurement at a time and record the
processor, software and build settings so someone else can inspect or reproduce
the setup.

Reserved CPU capacity reduces one source of variation found on shared-CPU plans.
The physical server still shares resources with other users, so we also need to
check how stable the timings are. The RAM gives us room for builds and later
memory analysis; it isn't a statement that a scheme needs 8 GiB to run.

## How we check the results

We repeat measurements, keep all trials, and check that the machine and software
have stayed consistent. Slow results and failed runs remain visible. We also
run fixed amounts of work at different times and after a reboot to see whether
the environment is behaving consistently. Checks that the implementations do
what they claim are a separate part of the evidence.

The memory-access test exceeded our chosen stability limit. Earlier repeated
KEM measurements were steadier, but those observations do not establish the
precision of the new graphs. Controls around the full collection also varied.
We retain those results alongside the timings so the limits are visible. These
graphs can help estimate the scale of an application's costs; a close speed
comparison or a strict latency budget needs further measurements.

## Using the estimates

Message sizes translate directly into a communication budget once you know
which objects the application sends. For example, the published ML-KEM-768
public key and ciphertext total 2,272 bytes. At an assumed 10 Mbit/s payload
rate, that takes about 1.82 ms to transmit. A whole connection also needs time
for round trips and the rest of its protocol.

Computation times help estimate the work each party must do and the request rate
a comparable machine could support. The answer depends on the application:
creating a new key for every exchange costs more than reusing one where the
security requirements allow it. Deployment decisions also need the application's
other work and measurements on its intended hardware.

The initial focus is communication and computation, with an initial reading of
how much memory each test process uses. More detailed memory analysis can follow. Together,
these results provide a concrete starting point for assessing feasibility;
security and suitability for a particular protocol still need their own checks.

([Technical details](#technical-details))

## Technical details

The sections below specify the implementation boundary, hardware rationale,
qualification policy, evidence still needed, and application-budget calculations.
The local software checks validate the collection tools; neither the earlier
fixed-work campaign nor the current machine epoch is qualified. The complete
collection has passed its offline evidence audit, which checks a different
property. This draft is not a claim that new estimates are live on Crucible.

### The implementation behind a point on the graph

Every estimate should identify the construction and release, exact parameters,
implementation revision, dependency sources, build options, measurement profile
and machine epoch. A challenge level is a convenient position in a parameter
progression; it is not an implementation identity or a unit of equal security.

Crucible includes research progressions as well as named published parameter
sets. A research ML-KEM-derived construction, for example, must not inherit a
claim of FIPS 203 conformance from the family name. Changing compression,
sampling, rejection rules, failure handling or a timeout can change behavior and
performance. Those changes require an explicit new identity. Portable reference
code and optimized assembly are also distinct implementations; a common `-O3`
flag does not equalize the optimization work invested in them.

The initial pilot targeted the reviewed first-six research releases recorded in
the [operator plan](REFERENCE-VM.md#representative-scheme-pilot-after-machine-approval).
The native build source combines the reviewed NTRU version 4 candidate with the
worker at commit `09be601`. Diagnostic collection uses `42fead6`, which fixes
the scheduler's missing OpenSSL dependency for RSA version 5 without changing
its arithmetic. Changing the public default to NTRU version 4 is still pending
adoption. RSA's small-input generation path and larger native backend must remain
distinguishable. Its randomized generation and aborts must not be filtered into
a misleading success-only timing series. Short-message ML-KEM research settings
can permit enumeration even though the output key is 32 bytes. Changes in NTRU
density or field-selection rules do not by themselves establish increasing
hardness. These are reasons to retain exact parameters and their security notes.

The original 320-pair collection uses producer `28a768f`, including the explicit
RSA OpenSSL dispatch and the separately identified `montgomery-context-v1` DH
comparison. It contains all 254 first-six research settings, 50 DH comparison
settings and 16 settings across six published baseline implementations. It does
not include the newly proposed HQC or McEliece progressions. These were then
collected separately: 67 HQC settings using producer `8f4df46` and 63 Classic
McEliece settings using `92187b5`. Together the three collections contain 450
parameter/implementation pairs. Each keeps its own source, plan, conformance
receipts and admission status. Measurement does not authorize a new scheme's
hosted challenges or transfer an old construction's security claims.

Measurements cover complete native KeyGen, Encaps and Decaps operations.

The serialized-operation boundary includes randomness, validation, arithmetic,
hashing, temporary allocation, encoding and cleanup performed by the operation.
Python manages the experiment outside the timing interval. Context setup and
first calls are retained separately. A benchmark that reuses an expanded key,
excludes randomness, measures only a mathematical inner loop or batches calls
answers a different question. See [measurement boundaries](MEASUREMENT-PROFILES.md).

Correctness checks and performance evidence serve different purposes. Native
conformance checks must accompany the implementation; successful sampled key
exchanges do not prove a negligible failure probability, side-channel resistance
or the claimed security level. The resource pipeline does not assign bits of
security. Classical attack estimates and quantum logical work are separate from
the nanoseconds measured on this VM.

### Why this machine

The provisioned reference is a **DigitalOcean General Purpose VM with 2 dedicated
vCPUs, 8 GiB RAM, Ubuntu 24.04 on x86-64, Clang 18, and one serial measurement
pinned to a guest CPU**. Its compiler, libraries, kernel, CPU features, affinity
and measurement code are recorded, rather than relying on this short label.
The first profile records an Intel Xeon Platinum 8168, Ubuntu 24.04.5,
kernel 6.8.0-149-generic and Clang 18.1.3. The guest exposes two logical CPUs;
this does not attest their placement on separate physical cores. Measurements
are pinned to guest CPU 0. The complete collection used a later, separately
named profile with kernel 6.8.0-151-generic after a security update. That profile
has not yet been qualified. The earlier profile and interrupted observations
were retained; they were not renamed or pooled with the new collection.

Dedicated vCPU access removes the explicitly shared-CPU scheduling entitlement
of a Basic VM. It does not buy the physical server, a fixed clock rate or freedom
from contention in shared caches and memory. DigitalOcean defines a vCPU as a
hardware thread. We therefore require measured repeatability rather than calling
the plan itself a scientific guarantee. [Provider CPU description](https://docs.digitalocean.com/products/droplets/concepts/choosing-a-plan/).

This is a practical server-class reference: x86-64 has widely available native
cryptographic implementations, Linux makes the execution environment observable,
and a persistent host keeps the environment more stable than a changing pool of
CI runners. These are engineering reasons to choose it, not evidence that every
server, phone or embedded device will behave similarly. Pinning and serial work
reduce interference we control. Provider-managed frequency and physical-host
behavior remain limitations. SUPERCOP's discussion of scheduling, hyperthreads
and frequency illustrates why these factors belong in benchmark methodology.
[SUPERCOP measurement guidance](https://bench.cr.yp.to/supercop.html).

The **8 GiB choice is headroom for builds and later memory instrumentation**, not
a minimum RAM requirement of the schemes. A 2-vCPU/4-GiB CPU-Optimized VM is a
reasonable cheaper timing-first candidate. The purchased VM plus 50 GiB evidence
volume costs $68/month; that alternative costs $47/month, before tax and extra
usage. Prices were checked on 4 December 2026. The extra $21 buys capacity, not
greater statistical validity. The representative pilot must justify that
headroom; the volume is for retained evidence and needs an independent backup.
[VM prices](https://www.digitalocean.com/pricing/droplets),
[volume prices](https://docs.digitalocean.com/products/volumes/details/pricing/).

A dedicated bare-metal system could offer tighter control of frequency and
physical-core placement, at a different operating cost. We should move or add a
second target if the VM fails repeatability checks or a research claim requires
effects smaller than its observed variability. More RAM alone would not repair
scheduling noise. Choosing a documented commodity VM is defensible for a scoped
reference baseline; it is not a universal cryptographic performance standard or
an endorsement by a standards body.

### What evidence would make the estimates trustworthy?

There are several separate questions: did the intended code run, did it implement
the intended construction, was the measurement stable, and is it relevant to the
application? None is answered by a single successful benchmark.

| Evidence | What it supports | Current status |
|---|---|---|
| Exact construction, source, compiler, dependencies and raw receipts | Inspectability and repeatability of the procedure | All 15 complete reports retain their exact inputs and raw receipts; website publication is separate |
| Linux native conformance and known-answer/round-trip checks | Implementation behavior on the selected build | Passed for all 50 RSA, 50 finite-field DH, 50 EC, 80 Frodo, 6 ML-KEM, 18 NTRU version 4, 67 HQC and 63 McEliece research configurations, with family-specific independent and endpoint checks; these are finite checks, not a general correctness proof |
| Fixed-work controls across times and a reboot | Stability of these controls on this machine | All three sessions retained and audited. Integer medians span 0.18%; memory medians 7.57%, with two phase-drift failures. Original campaign is **not qualified** |
| Repeated representative KEM timings, all trials and failures | Variability of actual operations, including randomized key generation | Three diagnostic sessions completed for 26 configurations, including a reboot extension declared after the first two. Diagnostics use a separate store and cannot populate the official cache |
| Controls before and after the full collection's batches | Environmental observations during these specific intervals | No observed swapping; reported CPU steal below 0.035%. Before/after median changes reached 7.61% for the integer control and 19.95% for the memory control. These do not establish a timing error bound |
| Published baseline implementations measured under matched conditions | A useful connection to external performance literature | X25519, published ML-KEM, salted FrodoKEM, NTRU Prime, HQC and Classic McEliece: 16 settings in total, each under its own construction/implementation identity |
| Restore and independent offline audit | Evidence survives the measurement host | Earlier diagnostics and all 15 reports copied off the VM. All 450 configuration/implementation pairs rebuilt identically with native execution forbidden; 135,000 timed operation observations and 6,750 process-RSS observations retained. Ongoing automated backup policy still needed |
| Application-specific load/latency or target-device experiment | Whether the deployment meets its own requirements | Required for a deployment claim; not supplied by primitive benchmarks |

The qualification collector retains three sessions with deterministic integer
and memory-access controls, at least 30 minutes apart and spanning a reboot.
Each control has fourteen observations per session. It rejects missing trials,
changed work, changed output, changed machine identity, paging, and excessive
observed CPU steal. Provisional limits are 5% for control session-median spread
and early/late median drift, and 1% for observed steal. The full rules and code
are linked in the [qualification procedure](REFERENCE-VM.md#fixed-work-qualification).

These limits are operational screening rules, not a confidence interval, a
proof that timings are accurate to 5%, or evidence that a 2% speed difference is
real. Zero reported steal does not prove isolation. The memory-access control
is not a measurement of a scheme's RAM requirement. Passing these controls
deliberately does not mark the VM ready for official publication. Controls also
need to bracket future KEM batches; the current qualification command runs only
its own early and late phases, with no intervening KEM workload.

The full-collection operator did bracket each of its 13 batches with three
samples of each control before and after the batch. This small descriptive
sample is distinct from the earlier 84-observation qualification campaign.
The largest before/after median changes, 7.61% integer and 19.95% memory, both
occurred around the Frodo batch. Several other memory-control intervals also
exceeded 5%. These observations are retained rather than screened away. They
neither imply that a KEM timing is wrong by 19.95% nor support an accuracy claim
of 0.5% or 5%. The earlier repeated-KEM results below used a different kernel
epoch and cannot automatically qualify this one.

The later HQC and McEliece batches used the same control policy and separately
retained source and plan identities. Before/after median changes were 0.115%
integer and 5.13% memory for HQC, and 0.029% integer and 1.99% memory for
McEliece. All three collections reported no swap activity and less than 0.035%
CPU steal during their measured intervals. The steadier later intervals do not
erase the earlier variation or qualify the machine.

See the [full-collection quality review](evidence/reference-full-graphs-quality-20261204.json)
for all control medians and scheduling counters, and the
[collection receipt](evidence/reference-full-graphs-20261204.json) for exact source,
profile, plan and retained-archive hashes. Independent offline rebuilding proves
consistency of these saved observations; it does not establish measurement
accuracy, independent replication, scientific admission or production suitability.

The [final collection ledger](evidence/reference-release-graphs-20261204.json)
adds the separately audited HQC and McEliece reports, their exact archive and
handoff hashes, and the completed VM closeout. Each configuration retains 100
timings and five fresh-process RSS observations for each of KeyGen, Encaps and
Decaps. More expensive heap/stack instrumentation was not collected; its
unavailable status remains explicit rather than being treated as zero. All
required timing/RSS evidence is present. The two new candidate data packages
still require the website owner's actual protocol and runtime bindings; the
intended 130-row parameter mapping has been verified without inventing those
bindings. Any security axis must come from a reviewed analysis of the exact
parameters, never from old challenge-level indices or these VM timings.

For each selected KEM configuration, the existing plan collects five worker
processes, each with a separate first exchange, three warmups and twenty measured
fresh-key exchanges: **100 observations per operation**. Workers run serially.
Keep the mean, median, quartiles, range, per-worker summaries and all raw samples.
Repeat selected cases in separated sessions. Report slow and failed attempts;
do not retry until a fast result appears. Randomized RSA key generation needs its
own distribution analysis, not the deterministic-control 5% rule. One hundred
samples cannot establish an extreme-tail latency guarantee.

For very short calls, quantify clock and harness overhead before claiming small
differences. For changes comparable to environmental variation, use a separately
declared repeated comparison experiment; do not infer an improvement from two
rounded graph points. A larger sample policy must have a new measurement identity.

The first two KEM observations were on the same boot, separated by more than
30 minutes. A separately declared third observation followed another reboot and
another 30-minute gap. Across the 73 operation comparisons other than RSA key
generation, the largest spread of session medians was 4.97%; the typical spread
(median across operations) was 0.53%. Spread here is the maximum minus minimum,
divided by the median of the three session values. The largest spread of session
means was 20.27%, and individual worker medians
were less steady than pooled medians. These numbers describe these observations;
they are not error bounds or evidence of independence. RSA key generation has
real variability from searching for primes, so its full distributions are retained
and are not forced through a deterministic-control threshold.

The graphs currently display medians and quartiles. That makes the median
comparison relevant to their typical-cost estimates, but a sustained-throughput
budget needs the mean and its uncertainty. Retain both rather than selecting the
more favorable statistic after collection. The additional reboot observation was
declared after reviewing the two-session results and is reported as such;
it is not a replacement for the failed fixed-work campaign.

The observed intervals had no swap activity and at most 0.122% reported CPU steal.
The largest observed process peak RSS was 5,750,784 bytes. That is an observed
process footprint for these cases, not a worst-case RAM bound or a build-memory
measurement. None of these diagnostic figures is an official website estimate.
The [sanitized evidence summary](reference-vm-evidence-20261204.json) records
these figures and the hashes of the retained archives.

### Optimization and comparison boundaries

| Implementation | What the baseline includes | What needs care |
|---|---|---|
| RSA version 5 | Native OpenSSL for the larger settings, with the separately retained small-input generation path | Prime search and bounded aborts are real costs. Keep the backend transition visible |
| Finite-field DH version 7 | OpenSSL big-integer exponentiation | The separate Montgomery-context implementation is measured alongside the baseline. Its reusable context depends only on the fixed public modulus; include setup time and persistent context memory in application budgets. No default switch or constant-time claim follows |
| Research elliptic curves | OpenSSL arithmetic on the exact custom curves | These costs are not X25519 or P-256 implementation benchmarks |
| Frodo research | Native matrix operations and SHAKE expansion | Matrix expansion is substantive scheme work. The published Frodo baseline is a separately identified comparison |
| ML-KEM research | Native polynomial/NTT code and OpenSSL hashing | Reduced rings differ from the published endpoint; a faster published implementation does not supply costs for the reduced settings |
| NTRU version 4 | The exact rejection and partial-shuffle samplers in the reviewed native source | Sampler/key-generation variability belongs in the results. No full constant-time audit or best-known optimization claim is made |
| HQC staged v5.1 research | The admitted-to-measurement native candidate, including regeneration from the encoded private seed during decapsulation | Keep the exact correctness premises and endpoint admission separate; these timings do not grant either |
| Classic McEliece rate research | The native candidate with its exact sampling, support, encoding and bounded key-generation retries | Genuine key-generation variability and any bounded aborts belong in the evidence. No constant-time or optimality claim follows |

OpenSSL was built with Clang 18 and `-O3`, without disabling assembly. The
liboqs comparison uses its declared generic Release target, not a claim of the
fastest available SIMD implementation. A future optimized build receives a new
identity and its own conformance and timing evidence. The aim is a defensible
common baseline with room to improve, not to turn today's code into an intrinsic
lower bound on each scheme's cost.

Software and security updates remain part of operating the machine. A changed
compiler, kernel, library, hardware identity or measurement policy triggers
review and a new named epoch. Old measurements retain their original identities
and dates. Re-rendering or reusing a result is not a new experiment.

### Turning the numbers into an application budget

Begin with the application: which party creates the public key, which party
encapsulates, which objects are already cached, how often keys change, and what
latency, throughput and memory budget matters? NIST's PQC cost criteria likewise
separate object sizes, public/private operations, key generation and application
tradeoffs. [NIST cost criteria](https://csrc.nist.gov/Projects/Post-Quantum-Cryptography/Post-Quantum-Cryptography-Standardization/Evaluation-Criteria/Cost-%28Evaluation-Criteria%29).

#### Communication: a direct calculation

Let `P` be the encoded public-key bytes, `C` the ciphertext bytes, and `S` any
public setup bytes that actually need delivery. A fresh exchange transmits
`S + P + C`. If that setup and recipient key are already available, it transmits
`C`. For `m` exchanges reusing the same setup and key, the total is
`S + P + m*C`, if the application permits that reuse. Private keys and the
recovered shared secret are not transmitted. Crucible's current fixed-parameter
primitive profiles have built-in setup; new delivered-setup constructions need
their own measurement profile.

For a real size example, the separately identified published ML-KEM-768 baseline
declares a 1,184-byte public key and 1,088-byte ciphertext: 2,272 bytes for the
fresh primitive exchange. These are encoding sizes, not newly measured VM
results or the sizes of every Crucible ML-KEM research configuration.
[FIPS 203, Table 3](https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf).
The declared sizes can also be inspected without executing a scheme:

```sh
python3 -m crucible_schemes costs ml-kem --release fips203-oqs016-v1 \
  --configuration ml-kem-fips203-oqs016-v1-ml-kem-768
```

At an assumed 10,000,000-bit/s payload rate, transmitting those 2,272 bytes takes
`8 * 2272 / 10,000,000 = 1.8176 ms` of serialization time. At 1,000,000 bit/s it
takes 18.176 ms. Equivalently, a 2 ms primitive serialization budget at 10 Mbit/s
allows 2,500 bytes, so this example fits that particular budget. This arithmetic
lets us rule some choices in or out without predicting a whole connection.

It excludes propagation, round trips, packet headers, certificates, protocol
framing, retransmission, loss and congestion. It also assumes the stated
effective rate for both message directions; asymmetric links need separate
`8P / upstream_rate` and `8C / downstream_rate` terms. TLS handshakes have
authentication and key-schedule work as well as key exchange, and resumption
has a different flow. A hybrid exchange adds the other component and framing.
Benchmark those flows before making a TLS latency claim.
[TLS 1.3 handshake and resumption](https://www.rfc-editor.org/rfc/rfc8446.html#section-2).

#### Computation: a conditional capacity estimate

Keep the parties separate. With a fresh recipient key, the key holder does
KeyGen plus Decaps; the peer does Encaps. If the application's security policy
allows the same recipient key for `m` exchanges, its average operation time is
approximately `T_keygen / m + T_decaps`. Do not amortize key generation merely
to make a forward-secret fresh-key protocol look cheaper.

Use the **arithmetic mean** for average work budgets and report uncertainty and
variation alongside it. The median describes a typical sample, not total work
or tail behavior. On an otherwise idle matched machine, the observed elapsed
time can be a service-time proxy. With `R` operations per second and mean time
`T` seconds, `R*T` is the estimated serial service time needed per second.
For a chosen utilization allowance `u`, a preliminary single-worker budget is
`R <= u/T`. This is a model, not a measured capacity guarantee; elapsed time is
not automatically processor time, and multiple vCPUs need a scaling experiment.

For illustration only, suppose the key holder's measured mean KeyGen plus
Decaps were 1.1 ms. Allocating half of one comparable worker's time to this work
would suggest about `0.5 / 0.0011 = 455` exchanges/s. Those are invented example
timings and a chosen 50% allowance, **not Crucible results or a service promise**.
A real budget must add protocol authentication, application work, allocation,
concurrency and queueing, then test the intended load and latency target. For
randomized key generation, an average alone can hide expensive individual calls.

#### Memory and smaller devices

Initially, timing and communication are the primary results. The existing native
collector also provides inexpensive fresh-process peak RSS. On Linux that is
the current executable's `VmHWM`, including resident code, libraries, buffers,
initialization and collector overhead. It is an observed process footprint, with
approximate kernel accounting. It is not the additional memory of one more
connection or the minimum RAM a port could use. [Linux process accounting](https://docs.kernel.org/filesystems/proc.html).

Keep baseline RSS alongside the result; do not subtract unrelated peaks. Later
stack and heap instruments can explain allocations, with their own boundaries
and overhead. Never add independent maxima as if they were simultaneous. A
microcontroller or mobile claim needs a target-specific port and measurement;
the 8 GiB host allocation says nothing about that scheme's intrinsic RAM need.

### Comparing with papers and public benchmarks

Use the same construction, exact parameters, security interpretation, operation
boundary, key lifetime, implementation and optimization path where possible.
Record CPU/ISA, compiler flags, dependency versions, clock method, sample policy
and units. Cycles from a paper cannot be converted to these elapsed nanoseconds
by dividing by an advertised GHz number; clock domains, frequency behavior and
measurement boundaries can differ.

The strongest bridge is a recognized published implementation measured on this
same VM, alongside the research implementation under matched conditions. That
provides an understandable anchor, such as time and bytes relative to a named
published ML-KEM configuration. It does not make differently secure schemes
equivalent, or supply a universal conversion factor to another CPU. Different
instruction mixes can respond differently to a new machine.

For a feasibility statement, publish the assumptions with the conclusion:
**which implementation and parameters, which machine, which party and key
lifetime, which data is sent, which measured distribution, and which application
budget**. Then readers can see both what follows from the evidence and what
still needs a deployment experiment.

### Evidence to attach before calling this a qualified reference

- Provisioning declaration and final machine profile hash; measured CPU model,
  topology, ISA, kernel, toolchain, memory and frequency policy.
- Every qualification campaign, including failed or replaced campaigns, with
  control distributions, scheduling observations and reboot evidence.
- Final implementation/dependency bindings and native conformance receipts.
- Representative KEM pilot receipts with first-call, worker/session distributions,
  failures, capacity observations and matched published baseline results.
- Backup/restore audit and explicit publication capability/profile identities.

### Initial observed evidence, 4 December 2026

The frozen profile `do-x86-reference-v1` has SHA-256
`7691686a238405effebd868e79199b9318c4ff3b77259842eea2a198c91e6205`.
Its first qualification campaign uses producer source `288f93a`; the separate
pilot build adds the reviewed NTRU version 4 source at `09be601`. Those are
different source identities, retained deliberately rather than rewriting the
campaign after a source change.

Session 1 ran at 02:53 UTC. The integer-control early and late medians differed
by about 0.023%. The 16 MiB memory-access control differed by 6.74%, exceeding
the declared 5% drift limit. The collector observed no CPU steal or swap I/O;
that does not explain or excuse the variation. Process CPU time closely tracked
elapsed time, so the samples do not point to a long descheduling pause. The
cause is unresolved and this campaign is **not qualified**. Later sessions must
retain this failed observation; repeating until a pass would not establish
stability.

Functional checks passed for all 50 RSA settings, all 50 finite-field DH
settings, all 50 elliptic-curve settings, all six ML-KEM research degrees and
all 18 NTRU version 4 settings. Frodo was initially checked at dimensions 8, 328
and 640; the follow-up completed all 80 declared dimensions. The checks include fixed examples,
independent reference comparisons and invalid-input cases according to each
family's checker. Pinned liboqs endpoint tests also passed. These finite checks
do not establish negligible failure probability or side-channel safety.

The first orchestration attempt omitted a dependency argument required by the
ML-KEM checker and stopped before that check ran. Its log was retained. An
explicit continuation supplied the missing pinned liboqs dependency and passed;
no failed scheme exchange was discarded or converted into a timing result.

The first-session archive was copied to a separate machine, extracted and
audited without executing its binaries. That audit reproduced the same failure
and missing-session findings. Its SHA-256 is
`a902797e194d3e9022cc8faed081ce8d931ff4e2ac8f4747ca66dfbfed1994ed`.
The copied implementation-check receipts have archive SHA-256
`83569064bfbe2c4f620737ddb63877840b5874503fa92bb68c36c1988a198054`.
These identifiers record retained evidence; they are not substitutes for making
the full relevant evidence downloadable with a future published result.

Representative operation timings and matched published baselines are now retained
and independently audited across all three diagnostic sessions. A local format
test also passed all six ML-KEM research configurations through the new producer
and website receiver without changing their graph values. Its activation was a
test fixture; no publication occurred. A recurring evidence-backup procedure,
final scientific acceptance, the full hosted handoff and coordinated production
cutover remain pending. Nothing here establishes a new performance result on the
website.
