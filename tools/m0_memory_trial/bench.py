"""M0 memory trial — bench: ingest a 50-chapter corpus into both memory
planes, fire the query bench at each ask_chapter, score, and emit
report.md + results.json against the pre-registered thresholds in
docs/internal/m0-memory-trial.md.

Run:  env -u PYTHONPATH .venv/bin/python tools/m0_memory_trial/bench.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from plane_diceframe import PlaneA, GAME_KEY          # noqa: E402
from plane_ledger import PlaneB                       # noqa: E402

SCRATCH = Path("/Users/ryan/.hermes/cache/scratch")
DB_PATH = SCRATCH / "m0_memory.db"
KS = (3, 5, 8)
LIMIT = 8


def load(name: str):
    return json.loads((HERE / name).read_text())


def bucket_of(q: dict, facts_by_id: dict[str, dict]) -> str:
    if q["type"] == "negative":
        return "negative"
    if q["type"] == "trace_probe":
        return "trace"
    ref = q["expected"][0] if q["expected"] else (q["expect_absent"][0] if q["expect_absent"] else None)
    if ref is None:
        return "fresh"
    dist = q["ask_ch"] - facts_by_id[ref]["introduced_ch"]
    return "fresh" if dist <= 5 else ("mid" if dist <= 20 else "far")


def hit(cands: list[dict], fact: dict) -> bool:
    val = fact["value"].casefold()
    return any(val in c["text"].casefold() for c in cands)


def recall_at(cands: list[dict], expected: list[dict], k: int) -> float:
    if not expected:
        return 0.0
    top = cands[:k]
    return sum(hit(top, f) for f in expected) / len(expected)


def absent_violation(cands: list[dict], absent: list[dict], k: int) -> bool:
    top = cands[:k]
    return any(hit(top, f) for f in absent)


async def main() -> None:
    facts = load("facts.json")["facts"]
    chapters_raw = load("chapters.json")["chapters"]
    queries = load("queries.json")["queries"]
    chapters = {c["ch"]: c for c in chapters_raw}
    facts_by_id = {f["id"]: f for f in facts}
    facts_by_ch: dict[int, list[dict]] = {}
    for f in facts:
        facts_by_ch.setdefault(f["introduced_ch"], []).append(f)
        for rc in f.get("reinforced_ch") or []:
            facts_by_ch.setdefault(rc, []).append(f)
        if f.get("forgotten_ch"):
            facts_by_ch.setdefault(f["forgotten_ch"], []).append(f)
    # dedupe per chapter (a fact can appear via introduce+reinforce lists)
    for ch, fl in facts_by_ch.items():
        seen, ded = set(), []
        for f in fl:
            if f["id"] not in seen:
                seen.add(f["id"])
                ded.append(f)
        facts_by_ch[ch] = ded

    a = PlaneA(DB_PATH)
    b = PlaneB()

    by_ask: dict[int, list[dict]] = {}
    for q in queries:
        by_ask.setdefault(q["ask_ch"], []).append(q)

    rows: list[dict] = []
    for ch in range(1, 51):
        cfacts = facts_by_ch.get(ch, [])
        await a.ingest_chapter(ch, cfacts)
        b.ingest_chapter(ch, cfacts, chapters)
        for q in by_ask.get(ch, []):
            expected = [facts_by_id[e] for e in q["expected"]]
            absent = [facts_by_id[e] for e in q["expect_absent"]]
            is_trace = q["type"] == "trace_probe"
            cands_a = await a.query(q["text"], q["view"], limit=LIMIT)
            cands_b = b.query(q["text"], q["view"], ch,
                              include_inactive=is_trace, limit=LIMIT, rank="native")
            cands_b_rel = b.query(q["text"], q["view"], ch,
                                  include_inactive=is_trace, limit=LIMIT, rank="relevance")
            row = {
                "id": q["id"], "type": q["type"], "view": q["view"],
                "ask_ch": ch, "bucket": bucket_of(q, facts_by_id),
                "expected": [f["id"] for f in expected],
                "expect_absent": [f["id"] for f in absent],
                "a": {f"recall@{k}": round(recall_at(cands_a, expected, k), 3) for k in KS},
                "b": {f"recall@{k}": round(recall_at(cands_b, expected, k), 3) for k in KS},
                "b_rel": {f"recall@{k}": round(recall_at(cands_b_rel, expected, k), 3) for k in KS},
                "a_absent_violation@5": absent_violation(cands_a, absent, 5),
                "b_absent_violation@5": absent_violation(cands_b, absent, 5),
            }
            if q["type"] == "negative":
                traps = q.get("trap_tokens", [])
                row["a_negative_fp"] = any(t in c["text"].casefold()
                                           for c in cands_a[:5] for t in traps)
                row["b_negative_fp"] = any(t in c["text"].casefold()
                                           for c in cands_b[:5] for t in traps)
            rows.append(row)

    # summary channel (Plane A only)
    await a.run_summaries(chapters)
    summary_coverage: dict[int, float] = {}
    for boundary, text in a.summaries.items():
        if not text:
            summary_coverage[boundary] = -1.0
            continue
        eligible = [f for f in facts if f["introduced_ch"] <= boundary]
        eligible.sort(key=lambda f: (-(len(f.get("reinforced_ch") or [])), f["introduced_ch"]))
        top20 = eligible[:20]
        tl = text.casefold()
        covered = sum(1 for f in top20 if any(k.casefold() in tl for k in f["answer_keys"]))
        summary_coverage[boundary] = round(covered / max(1, len(top20)), 3)

    # reinforcement probes — A is key-level (source_round reflects the last
    # delta touching an (entity, relation) key, including a superseding
    # version's update); B is item-level (reinforcement_count per version).
    reinforced_facts = [f for f in facts if f.get("reinforced_ch")]
    b_counts = b.reinforcement_counts()
    b_reinf = {f["id"]: {"expected": len(f["reinforced_ch"]),
                         "actual": b_counts.get(f["id"], 0)} for f in reinforced_facts}
    last_touch: dict[tuple[str, str], int] = {}
    for f in facts:
        key = (f["entity"], f["relation"])
        touches = [f["introduced_ch"]] + (f.get("reinforced_ch") or [])
        if f.get("superseded_ch"):
            sup = next((g for g in facts if g["id"] == f["superseded_by"]), None)
            # only a SAME-KEY supersede bumps this row's source_round; a
            # cross-relation resolution (deadline -> outcome) is a different key.
            if sup and (sup["entity"], sup["relation"]) == key:
                touches.append(f["superseded_ch"])
        last_touch[key] = max(last_touch.get(key, 0), max(touches))
    forgotten_keys = {(f["entity"], f["relation"]) for f in facts if f.get("forgotten_ch")}
    a_reinf_probe: dict[str, dict] = {}
    entries = a.store.list_entries(GAME_KEY, limit=500, viewer_is_gm=True)
    by_key = {(e.get("entity"), e.get("relation")): e for e in entries}
    for key, lt in last_touch.items():
        e = by_key.get(key)
        struck = key in forgotten_keys
        # struck rows drop out of the active listing entirely — absence IS the trace
        ok = (e is None) if struck else (e.get("source_round") == lt)
        a_reinf_probe[f"{key[0]}|{key[1]}"] = {"expected_last_round": lt,
                                               "source_round": e.get("source_round") if e else None,
                                               "struck": struck, "ok": ok}
    a_reinf = a_reinf_probe

    results = {"rows": rows, "summary_coverage": summary_coverage,
               "b_reinforcement": b_reinf, "a_reinforcement": a_reinf,
               "ledger_stats": b.stats, "ledger_rejected_issues": b.rejected_issues[:20],
               "summaries": {str(k): (v[:400] + "…") if v and len(v) > 400 else v
                             for k, v in a.summaries.items()}}

    # ---- aggregates + verdict ------------------------------------------
    def mean(rs, plane, k):
        vals = [r[plane][f"recall@{k}"] for r in rs if r[plane][f"recall@{k}"] is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    def bucket_rows(bucket):
        return [r for r in rows if r["bucket"] == bucket]

    agg = {}
    for bucket in ("fresh", "mid", "far", "trace", "negative"):
        rs = bucket_rows(bucket)
        agg[bucket] = {
            "n": len(rs),
            "a@3": mean(rs, "a", 3), "a@5": mean(rs, "a", 5), "a@8": mean(rs, "a", 8),
            "b@5": mean(rs, "b", 5), "b_rel@5": mean(rs, "b_rel", 5),
        }

    superseded_rs = [r for r in rows if r["type"] == "superseded"]
    superseded_corr = {
        "a": sum(1 for r in superseded_rs
                 if r["a"]["recall@5"] > 0 and not r["a_absent_violation@5"]) / max(1, len(superseded_rs)),
        "b": sum(1 for r in superseded_rs
                 if r["b"]["recall@5"] > 0 and not r["b_absent_violation@5"]) / max(1, len(superseded_rs)),
        "n": len(superseded_rs),
    }
    trace_rs = [r for r in rows if r["type"] == "trace_probe"]
    trace_corr = {
        "a": sum(1 for r in trace_rs if r["a"]["recall@8"] > 0) / max(1, len(trace_rs)),
        "b": sum(1 for r in trace_rs if r["b"]["recall@8"] > 0) / max(1, len(trace_rs)),
        "n": len(trace_rs),
    }
    secret_rs = [r for r in rows if r["type"] == "secret_visibility"]
    secret_corr = {
        "a": sum(1 for r in secret_rs
                 if (r["view"] == "gm" and r["a"]["recall@5"] > 0)
                 or (r["view"] == "party" and not r["a_absent_violation@5"]
                     and (not r["expected"] or r["a"]["recall@5"] > 0))) / max(1, len(secret_rs)),
        "b": sum(1 for r in secret_rs
                 if (r["view"] == "gm" and r["b"]["recall@5"] > 0)
                 or (r["view"] == "party" and not r["b_absent_violation@5"]
                     and (not r["expected"] or r["b"]["recall@5"] > 0))) / max(1, len(secret_rs)),
        "n": len(secret_rs),
    }
    neg_rs = [r for r in rows if r["type"] == "negative"]
    neg_corr = {
        "a": sum(1 for r in neg_rs if not r.get("a_negative_fp")) / max(1, len(neg_rs)),
        "b": sum(1 for r in neg_rs if not r.get("b_negative_fp")) / max(1, len(neg_rs)),
        "n": len(neg_rs),
    }
    b_reinf_ok = sum(1 for v in b_reinf.values() if v["actual"] >= v["expected"])
    b_reinf_total = len(b_reinf)
    a_reinf_ok = sum(1 for v in a_reinf.values()
                     if v["source_round"] == v["expected_last_round"])

    ratio_a = None
    fresh_a5 = agg["fresh"]["a@5"]
    far_a5 = agg["far"]["a@5"]
    if fresh_a5 and far_a5 is not None:
        ratio_a = round(far_a5 / fresh_a5, 3)
    trace_better = max(trace_corr["a"], trace_corr["b"])
    summary_final = summary_coverage.get(50, -1.0)

    weak_fired = []
    if ratio_a is not None and ratio_a < 0.6:
        weak_fired.append(f"(a) Plane A far/fresh recall@5 ratio {ratio_a} < 0.6")
    if trace_better < 0.70:
        weak_fired.append(f"(b) best-plane trace correctness {trace_better:.2f} < 0.70")
    if summary_final >= 0 and summary_final < 0.50:
        weak_fired.append(f"(c) final summary coverage {summary_final:.2f} < 0.50")
    strong = (ratio_a is not None and ratio_a >= 0.8 and trace_better >= 0.85
              and summary_final >= 0.70)
    verdict = "WEAK SEAM" if weak_fired else ("STRONG" if strong else "MIXED")

    results["aggregates"] = agg
    results["superseded_correctness"] = superseded_corr
    results["trace_correctness"] = trace_corr
    results["secret_correctness"] = secret_corr
    results["negative_correctness"] = neg_corr
    results["reinforcement"] = {"b_ok": f"{b_reinf_ok}/{b_reinf_total}",
                                "a_source_round_ok": f"{a_reinf_ok}/{len(a_reinf)}"}
    results["verdict"] = {"verdict": verdict, "weak_fired": weak_fired,
                          "ratio_a_far_fresh": ratio_a, "trace_better": trace_better,
                          "summary_final": summary_final}

    (HERE / "results.json").write_text(json.dumps(results, indent=1))
    write_report(results, agg, superseded_corr, trace_corr, secret_corr, neg_corr,
                 b_reinf, a_reinf, b.stats, b.rejected_issues, summary_coverage,
                 verdict, weak_fired, ratio_a, trace_better, summary_final)
    print(json.dumps(results["verdict"], indent=1))
    print(json.dumps(agg, indent=1))


def write_report(res, agg, sup, tr, sec, neg, b_reinf, a_reinf, stats, rej_issues,
                 summ_cov, verdict, weak_fired, ratio_a, trace_better, summary_final):
    L = []
    L.append("# M0 Memory Trial — Report\n")
    L.append(f"**Verdict: {verdict}**\n")
    if weak_fired:
        L.append("Weak-seam thresholds fired: " + "; ".join(weak_fired) + "\n")
    else:
        L.append("Pre-registered thresholds: "
                 f"far/fresh ratio {ratio_a}, trace correctness {trace_better:.2f}, "
                 f"final summary coverage {summary_final:.2f}.\n")
    L.append("## Recall by bucket (mean recall@k)\n")
    L.append("| bucket | n | A@3 | A@5 | A@8 | B-native@5 | B-relevance@5 |")
    L.append("|---|---|---|---|---|---|---|")
    for bucket in ("fresh", "mid", "far", "trace", "negative"):
        g = agg[bucket]
        L.append(f"| {bucket} | {g['n']} | {g['a@3']} | {g['a@5']} | {g['a@8']} "
                 f"| {g['b@5']} | {g['b_rel@5']} |")
    L.append("\nA = DiceFrame recall_best (native, limit 8). B-native = ledger query "
             "surface ranked by (salience, confidence, reinforcement, turn) — the L2 proxy. "
             "B-relevance = same sweep ranked by query-token overlap (diagnostic).\n")
    L.append("## Semantic probes\n")
    L.append(f"- Supersession correctness (current surfaced, stale absent): A {sup['a']:.2f}, "
             f"B {sup['b']:.2f} (n={sup['n']})")
    L.append(f"- Trace probes (prior value recoverable): A {tr['a']:.2f}, B {tr['b']:.2f} "
             f"(n={tr['n']}) — A replaces values in place; B keeps SUPERSEDED/INVALIDATED items")
    L.append(f"- Secret visibility (GM sees / party doesn't): A {sec['a']:.2f}, B {sec['b']:.2f} "
             f"(n={sec['n']})")
    L.append(f"- Negative controls (no false positives): A {neg['a']:.2f}, B {neg['b']:.2f} "
             f"(n={neg['n']})")
    b_ok = sum(1 for v in b_reinf.values() if v["actual"] >= v["expected"])
    a_ok = sum(1 for v in a_reinf.values() if v.get("ok"))
    L.append(f"- Reinforcement: B counts reached expectation {b_ok}/{len(b_reinf)}; "
             f"A source_round bumped on last reinforcement {a_ok}/{len(a_reinf)} "
             "(A records no count)\n")
    L.append("## Summary channel (Plane A, rolling summary over oMLX)\n")
    for b, cov in sorted(summ_cov.items()):
        L.append(f"- ch {b}: top-20 fact coverage {cov}")
    L.append("")
    L.append("## Ledger ingest stats\n")
    L.append(f"committed {stats['committed']} / reinforced {stats['reinforced']} / "
             f"rejected {stats['rejected']} / duplicates {stats['duplicates']}")
    if rej_issues:
        L.append("Rejected issues (first 20): " + "; ".join(rej_issues[:20]) + "\n")
    L.append("\n## Limitations\n")
    L.append("L1 extraction confound held constant (scripted ingest) · L2 ledger retrieval "
             "is a filter-surface proxy (no text relevance natively) · L3 summary channel "
             "calls oMLX directly with the platform prompt, not a live GameInstance · "
             "L4 Plane A carries no typed-memory semantics (truth-status/pin/evidence).\n")
    (HERE / "report.md").write_text("\n".join(L))


if __name__ == "__main__":
    asyncio.run(main())
