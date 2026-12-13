# QFESTA-I · research candidate

This review covers revision 1 of the original map note. See the
[QFESTA Split release review](../qfesta-release.md) for the later 32-level candidate.

The original map entry described one finite instance of QFESTA-128. The [proposal by jzlu](https://crucible.fail/#notebook?note=cb419553-1da8-45ee-b469-0c416f90acdb&revision=3&sha256=84d78d473947f812eafbb15af85188409a48f61de753901bad72dd024c041474) selects the published setting and proposes an argument for honest agreement. The [implementation by countableclouds](https://crucible.fail/#notebook?note=070dcc3d-047a-4ac0-ad59-49339f267a76&revision=10&sha256=a13e049e25db0c410a044281b309c2e24f3e1750a9ac49183b474b7df06edc02) supplies the finite choices, working code, setup, test vectors and small counterexamples to unrestricted extrapolation. Cite the exact revision of each. The map companion includes additional editorial work and a proposed geometric argument that requires independent checking.

## What the row measures

Write \(x=2^{130}\), \(y=3^{81}\), \(N=x^3\) and \(p=165N-1\). For \(D_1=x-y\) and \(D_2=x^2+xy+y^2\), the parameter identity is \(D_1D_2+3^{243}=N\). The paper uses \(a=130\) and the implementation uses the exponent \(3a=390\). These conventions describe the same torsion modulus.

One curve record encodes two 50-byte field coefficients and three 49-byte scalars. The public key and ciphertext contain one and two records respectively. Each object has an eight-byte header. This gives 255 and 502 bytes, plus a separate reusable 4,351-byte setup. See [the paper, Tables 2 and 3](https://opencryptology.org/2023/1468/versions/20260428T172000Z.pdf#page=24) for raw lengths and operation counts.

The entry has no stage ordinals, registry entry, scoring approval or issuing action. A literature parameter label cannot serve as a security estimate. The map discusses a passive classical observation of one transcript. A theorem about the original construction requires separate justification before applying it to the finite choices.

## Reproduction

The [upstream arithmetic](https://github.com/hiroshi-onuki/QFESTA-SageMath/tree/18f56d1d4eb4e05f6eddba66cdeadfd656a06981) is used with the published patch and wrapper. The SHA-256 of the extracted `finite_profile.py` is `f22118c18f72efc1516e1655b3d2db623ed6e468269eabdc7bdf63c3ca951e94`. The digest of the note and the digest of the source file identify different things. A hosted worker would require its own implementation manifest.

Use the published note’s `PUBLIC-REPRODUCE.txt` with the setup pinned there. Verify the saved evidence before regenerating the reports in a fresh directory. In SageMath 10.1 with Python 3.11.1 and PyCryptodome 3.23.0 the six full-size examples reproduced byte for byte. The digest of `finite-profile-test-vectors.json` was `a809501e7130251ee9e5144f7f5aec44629ac154bd7b43bc8f2ca8f2cd92572d`. The separate small test set produced 61 successes and three stops. Those stops are equivalent key-generation kernels at the smaller setting.

In an additional local check, twelve full-size synthetic exchanges agreed across three processes. That check also recomputed the final key using a separate implementation of the framed hash. The supplied and additional examples are limited regression tests.

## Which products count?

For one fresh honest exchange include any abort, rejection of the honest ciphertext or mismatch. Key generation, encryption and decryption each start a chain of 390 steps. Deterministic re-encryption on the correctly recovered input repeats earlier choices. There are 389 strict interior positions per chain.

An initial product can be legitimate. For the KeyGen norm \(M=D_1(N-D_1)\), let \(Z=\lfloor\sqrt{\lfloor4M/p\rfloor}\rfloor\). The two initial integer draws \(Z,Z+1210\) have probability \(2^{-128}\) under ideal bits and select the coordinates \(0,1210\). The remainder \(4M-1210^2p\) is \(2^8\cdot29\) times a 509-bit prime congruent to one modulo four. All 64 sign and ordering choices pass. The final two order coordinates are even and the norm is odd, so the graph on two-torsion is induced by a unit. This product step is handled. Any proposed \(2^{-140}\) bound has to identify a narrower event.

The companion counts returns after leaving products or an initial run extending beyond step 198 in the two chains on the initial square. It conservatively counts every interior product in decryption. [Dartois, Maino, Pope and Robert, Appendix A](https://opencryptology.org/2023/1747/versions/20260428T172000Z.pdf#page=29) explain the issue with a pair of elliptic curves in a calculation on theta coordinates.

### Why use 198?

Here is the proposed argument for review. Put \(m=2^k\), take \(d=D_1\) or \(D_2\) and let \(\gamma\) be the sampled endomorphism of norm \(d(N-d)\). The kernel is the image of \((d,-\gamma)\) on \(E_0[m]\). If the principally polarized quotient is a product, let \((g,h)\) be one of its two row maps. Its degrees sum to \(m\). Neither vanishes because both kernel projections are onto the entire \(m\)-torsion. Write \(a=\deg g\) and \(f=h^\dagger g\), so \(\operatorname{nrd}(f)=a(m-a)\).

The row kills the graph, giving \(df=(m-a)\gamma\bmod m\mathcal O\). When \(m^2<p\), the norm is below \(p/4\). In the [published order](https://opencryptology.org/2023/1468/versions/20260428T172000Z.pdf#page=14) this forces \(f\) to lie in the Gaussian integers. Since \(d\) is odd, \(2^v\) divides \(f\) there for \(v=v_2(a)\). After division the norm is odd and would be three modulo four if \(k-v\ge2\). Thus \(a=m/2\) and \(f=(m/2)u\) for a Gaussian unit \(u\).

The first row has \(g=hu\). The other row has the opposite sign since the off-diagonal terms cancel. The map factors through \((P,Q)\mapsto(uP+Q,uP-Q)\) followed by two separate degree-\(m/2\) maps. The first map removes the full rank-two subgroup killed by two. The remaining kernel is the direct product of the two elliptic kernels, which together have rank two. For \(m>2\) each is therefore cyclic. For \(m=2\) they are both trivial. Restricting to each earlier torsion subgroup yields the corresponding product of smaller cyclic quotients. The polarization multipliers agree. All preceding quotients were products. Since \(2^{396}<p<2^{398}\), this applies through step 198.

The argument covers only the two starting graphs on \(E_0^2\). It does not certify the coordinate formulas or the third chain. In particular the global mass of products is insufficient to bound the probability of a visit by this generator. The displayed total in the map is conditional on the two sampler premises, the per-position premise, the ideal model and arithmetic validity off the charged events. No full-size failure rate has been established.
