# Review of the December 15 reference measurements

The recommended graph values are the original medians for all 490 settings. The [comparison receipt](evidence/reference-comparison-20261215/candidate.json) binds the 11 reports to the same plan and machine profile. The [five repeat rounds](evidence/reference-comparison-20261215/repeat) provide a check on short periods of machine load. No repeat observation was substituted into the first pass.

We reconstructed 147,000 warm timings in each pass. The median absolute change relative to the first pass across 1,470 medians was 0.33%. The 90th percentile was 2.94%. All 23 ratios above 1.25 involved key generation alone. The larger of the two medians goes in the numerator of this ratio. At these settings, the ratios for encapsulation and decapsulation stayed below 1.109. No setting reached the [stop condition](resource-publications.txt) for two operations.

## Classic McEliece

The first 22 flags have a common explanation consistent with the data. Each pair of interquartile ranges overlaps. Each pair of medians falls on opposite sides of a gap in the observed times. For each row we sorted the 200 calls together and found the largest multiplicative gap between consecutive times inside the interval between the two medians. In each case the higher time exceeded the lower by at least 23.8%.

The table gives times in milliseconds. The counts show how many calls in the first and second passes fell below the gap, out of 100 each. Each count moves across 50. That is enough to move the median between clusters. Retain each point, with caution about interpreting the change between adjacent levels.

| Level | First median (Q1–Q3) | Repeat median (Q1–Q3) | Ratio | Gap in ms | Counts |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 18 | 8.69 (6.85–12.34) | 6.91 (5.05–12.29) | 1.258 | 6.94–8.60 | 42 / 52 |
| 19 | 9.43 (5.33–14.15) | 7.45 (5.32–12.11) | 1.267 | 7.54–9.42 | 49 / 53 |
| 20 | 10.29 (7.91–14.98) | 8.03 (5.59–14.98) | 1.282 | 8.15–10.24 | 41 / 51 |
| 21 | 8.43 (5.83–14.32) | 10.98 (6.07–16.19) | 1.302 | 8.50–10.98 | 53 / 49 |
| 25 | 21.30 (15.54–43.54) | 26.66 (21.04–33.86) | 1.252 | 21.35–26.63 | 51 / 48 |
| 26 | 22.46 (16.17–34.91) | 28.50 (16.20–36.30) | 1.269 | 22.46–28.40 | 51 / 44 |
| 27 | 23.47 (16.78–43.65) | 30.19 (16.74–43.83) | 1.286 | 23.59–30.13 | 56 / 49 |
| 29 | 34.33 (18.11–42.87) | 26.36 (24.32–50.59) | 1.302 | 26.38–34.26 | 48 / 51 |
| 32 | 41.95 (31.11–73.91) | 31.19 (20.56–55.29) | 1.345 | 31.68–41.63 | 39 / 57 |
| 33 | 43.73 (21.29–66.33) | 32.55 (21.26–55.01) | 1.343 | 32.71–43.66 | 46 / 60 |
| 36 | 37.62 (23.82–65.31) | 51.28 (23.84–65.28) | 1.363 | 38.03–49.58 | 56 / 48 |
| 38 | 41.86 (25.95–73.40) | 57.53 (41.54–89.33) | 1.374 | 42.18–57.26 | 54 / 40 |
| 44 | 119.47 (59.30–158.27) | 89.45 (59.24–149.85) | 1.336 | 89.66–119.18 | 45 / 54 |
| 45 | 124.56 (92.58–156.77) | 92.94 (60.89–188.45) | 1.340 | 94.84–124.12 | 43 / 51 |
| 49 | 149.41 (69.34–189.86) | 109.40 (69.21–189.72) | 1.366 | 110.91–149.11 | 45 / 57 |
| 51 | 164.35 (75.48–254.13) | 119.36 (74.21–209.24) | 1.377 | 123.01–164.08 | 45 / 60 |
| 52 | 123.60 (76.37–217.68) | 170.24 (76.30–217.88) | 1.377 | 126.13–169.96 | 52 / 49 |
| 53 | 127.78 (78.37–226.34) | 177.16 (127.75–275.87) | 1.386 | 128.12–176.85 | 59 / 39 |
| 59 | 165.33 (96.63–297.99) | 230.65 (99.55–364.81) | 1.395 | 166.66–230.08 | 51 / 44 |
| 60 | 238.04 (99.04–446.74) | 168.71 (99.02–307.51) | 1.411 | 169.30–237.14 | 42 / 53 |
| 62 | 254.89 (179.52–405.73) | 180.67 (104.56–330.37) | 1.411 | 180.90–254.19 | 45 / 51 |
| 63 | 183.00 (106.19–336.86) | 259.57 (182.32–413.52) | 1.418 | 185.68–259.39 | 58 / 45 |

The repeat median decreased at 12 of these levels and increased at 10. At level 38 even the highest first-pass worker median was slightly below the lowest repeat worker median. The individual calls still showed overlapping middle ranges, and both passes sampled both sides of the gap. The [key generator](https://github.com/countableclouds/crucible-kems/blob/2266aaaed466eacd32ea068cda6a48335ec74974/upstream/mceliece-rate/research_kem.c#L24-L50) can retry after polynomial or public-key generation fails. The timings do not identify the retry count of an individual call.

## RSA

Level 50 had a first median of 144.97 (95.43–241.51) ms and a repeat median of 191.20 (119.14–277.86) ms, a ratio of 1.319. The middle ranges overlap substantially. [RSA key generation](https://github.com/countableclouds/crucible-kems/blob/2266aaaed466eacd32ea068cda6a48335ec74974/implementations/rsa_v5_adapter.c#L146-L168) includes a variable search for primes. Other operations at this level agreed within a factor of 1.018. Retain the first median and use the spread when comparing key generation costs.

## Which changes persisted?

At CSIDH-KEM levels 15, 41 and 49, every operation in each pass took over 1.34 times as long at the median as the slower neighbor. Even the lower quartile exceeded both neighboring upper quartiles. Level 43 had no comparable peak. These observations support reporting the peaks. Identifying the cost of particular implementation choices would require a separate experiment.

Large local peaks in the elliptic-curve series at 24 and 37 and in RSA and teaching Diffie–Hellman at odd levels from 43 to 49 also recurred. Classic McEliece key generation peaks at 37, 60 and 62 were sensitive to the sample. For example, level 37 itself changed from 55.35 to 55.42 ms, but the repeat medians on either side moved up.

For eight releases an older report supported a comparison of the shape of the series. All eight used a different measurement profile. After dividing each new-to-old ratio by the typical ratio for its operation and release, the changes outside 0.80–1.25 involved Classic McEliece and RSA key generation, plus all three operations at sntrup level 1 and teaching Diffie–Hellman level 19. The two new passes agreed to within 1% on all six timings at those last two settings. The earlier reports remain separate. No historical value or adjustment enters the new comparison.

See [the measurement guide](examples/reference-comparison-reading.md) for the control results, excluded attempts and limitations of comparisons across implementations.
