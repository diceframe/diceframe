# M0 Memory Trial — Report

**Verdict: WEAK SEAM**

Weak-seam thresholds fired: (b) best-plane trace correctness 0.29 < 0.70

## Recall by bucket (mean recall@k)

| bucket | n | A@3 | A@5 | A@8 | B-native@5 | B-relevance@5 |
|---|---|---|---|---|---|---|
| fresh | 35 | 0.914 | 0.943 | 0.943 | 0.057 | 0.429 |
| mid | 25 | 0.64 | 0.8 | 0.84 | 0.12 | 0.52 |
| far | 24 | 0.729 | 0.771 | 0.812 | 0.167 | 0.417 |
| trace | 7 | 0.0 | 0.0 | 0.0 | 0.143 | 0.429 |
| negative | 6 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

A = DiceFrame recall_best (native, limit 8). B-native = ledger query surface ranked by (salience, confidence, reinforcement, turn) — the L2 proxy. B-relevance = same sweep ranked by query-token overlap (diagnostic).

## Semantic probes

- Supersession correctness (current surfaced, stale absent): A 1.00, B 0.29 (n=7)
- Trace probes (prior value recoverable): A 0.00, B 0.29 (n=7) — A replaces values in place; B keeps SUPERSEDED/INVALIDATED items
- Secret visibility (GM sees / party doesn't): A 0.80, B 0.40 (n=5)
- Negative controls (no false positives): A 1.00, B 1.00 (n=6)
- Reinforcement: B counts reached expectation 29/36; A source_round bumped on last reinforcement 51/51 (A records no count)

## Summary channel (Plane A, rolling summary over oMLX)

- ch 10: top-20 fact coverage 0.8
- ch 20: top-20 fact coverage 0.85
- ch 30: top-20 fact coverage 0.8
- ch 40: top-20 fact coverage 0.65
- ch 50: top-20 fact coverage 0.65

## Ledger ingest stats

committed 54 / reinforced 63 / rejected 0 / duplicates 0

## Limitations

L1 extraction confound held constant (scripted ingest) · L2 ledger retrieval is a filter-surface proxy (no text relevance natively) · L3 summary channel calls oMLX directly with the platform prompt, not a live GameInstance · L4 Plane A carries no typed-memory semantics (truth-status/pin/evidence).
