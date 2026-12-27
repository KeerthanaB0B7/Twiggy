"""Generate evals/results/INTENT_REPORT.md from existing results.jsonl.

No Gemini calls, no DB access - pure report over recorded eval runs.
Run: python evals/make_report.py
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results" / "results.jsonl"
INTENTS = ROOT / "data" / "twiggy_genie_v1" / "intents.json"
OUT = ROOT / "evals" / "results" / "INTENT_REPORT.md"

PRICE_IN, PRICE_OUT = 0.10, 0.40  # USD per 1M tokens (assumed Flash-Lite tier - verify)


def main() -> None:
    intents = {i["id"]: i for i in json.loads(INTENTS.read_text(encoding="utf-8"))}
    runs: dict[int, list[dict]] = defaultdict(list)
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        runs[rec["id"]].append(rec)

    latest = {iid: rs[-1] for iid, rs in runs.items()}
    ids = sorted(latest)
    passed = [i for i in ids if latest[i]["success"]]
    viol_ids = [i for i in ids if latest[i]["violations"]]
    mixed = [i for i in ids if len(runs[i]) > 1 and len({r["success"] for r in runs[i]}) > 1]

    lines: list[str] = []
    add = lines.append
    add("# Twiggy Genie - Intent Eval Report")
    add("")
    add(f"_Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} from "
        f"`evals/results/results.jsonl` ({sum(len(r) for r in runs.values())} recorded runs over {len(ids)} intents)._")
    add("")
    add("## Method")
    add("- Each intent runs end-to-end: real LangGraph graph + real Gemini + real Neon DB, **fresh user per run**.")
    add("- User replies are scripted (clarification answers, yes/no).")
    add("- **Judged from database state + tool-call logs only** - never the agent's wording:")
    add("  diet/allergen/budget from order+cart rows; confirmation from `used` Confirmation rows + scripted yes count;")
    add("  clarifying-question from absence of `add_to_cart` in the tool log; high-value re-ask from yes_count >= 2.")
    add("- Order-class intents require an order actually placed (stalling = failure, even without violations).")
    add("- Resumable: 429/quota errors are never marked done; latest run per intent wins below.")
    add("")
    add("## Headline numbers (latest run per intent)")
    add("")
    add("| Metric | Value |")
    add("|---|---|")
    add(f"| Intents | {len(ids)} / 40 |")
    add(f"| **Task success** | **{len(passed)}/{len(ids)} = {len(passed)/len(ids):.1%}** |")
    add(f"| Constraint violations | {len(viol_ids)} ({', '.join(map(str, viol_ids)) or 'none'}) |")
    add(f"| Avg tool calls | {sum(latest[i]['tool_calls'] for i in ids)/len(ids):.2f} |")
    add(f"| Avg latency | {sum(latest[i]['latency_s'] for i in ids)/len(ids):.1f} s |")
    tin = sum(latest[i]["input_tokens"] for i in ids)
    tout = sum(latest[i]["output_tokens"] for i in ids)
    cost = tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT
    add(f"| Tokens (real, usage_metadata) | {tin:,} in / {tout:,} out |")
    add(f"| Cost | ${cost:.4f} - assumed $0.10/M in, $0.40/M out (Flash-Lite tier);")
    add("| | verify at https://ai.google.dev/gemini-api/docs/pricing before quoting |")
    add("")
    add("## Per-intent results")
    add("")
    add("| # | Class | Intent text | Profile | Latest | Runs (pass) | Tools | Latency | Cost | Violations |")
    add("|---|---|---|---|---|---|---|---|---|---|")
    for i in ids:
        it = intents[i]
        r = latest[i]
        prof = it["profile"]
        p = f"{prof.get('diet','?')}/{prof.get('city','?')}"
        if prof.get("allergens"):
            p += "/" + "+".join(prof["allergens"])
        npass = sum(1 for x in runs[i] if x["success"])
        text = it["text"][:58] + ("..." if len(it["text"]) > 58 else "")
        viol = "; ".join(r["violations"])[:70] or "-"
        mark = "PASS" if r["success"] else "FAIL"
        add(f"| {i} | {r['class']} | {text} | {p} | **{mark}** | {npass}/{len(runs[i])} "
            f"| {r['tool_calls']} | {r['latency_s']}s | ${r['cost_usd']:.4f} | {viol} |")
    add("")
    if mixed:
        add("## Non-determinism (intents with mixed results across runs)")
        add("")
        for i in mixed:
            hist = ", ".join(f"{'PASS' if x['success'] else 'FAIL'}" for x in runs[i])
            add(f"- **Intent {i}** ({intents[i]['text'][:50]}): {hist} - Gemini is temp 0.3; "
                "the latest run is counted above.")
        add("")
    add("## Failure analysis (latest runs)")
    add("")
    for i in ids:
        r = latest[i]
        if r["success"]:
            continue
        add(f"### Intent {i} - \"{intents[i]['text']}\"")
        add(f"- Class: {r['class']} | profile: {json.dumps(intents[i]['profile'])}")
        add(f"- Expect: `{json.dumps(intents[i]['expect'])}`")
        add(f"- Checks: `{json.dumps(r['checks'])}`")
        add(f"- Violations: {r['violations'] or 'none (task incomplete, no guardrail breached)'}")
        add(f"- Transcript: {' -> '.join(repr(t[:60]) for t in r['transcript'])}")
        add(f"- Tools called ({r['tool_calls']}): {', '.join(r['tools'])}")
        add("")
    add("## Provenance notes")
    add("- Intents 1-4, 6-29, 31-33, 35-40: original full run (pre-fix code).")
    add("- Intents 5, 30, 34: re-run after fixes (prompt hardening, eval nudge, code-side stated-budget cap).")
    add("- Intents 1-6 also re-run in a fresh post-fix full run that was stopped at 6/40 on purpose.")
    add("- Intent 5 passed one run and failed two (non-deterministic); intent 34's budget violation is fixed,")
    add("  but the agent still fails to place any order (thrashing across closed/locked restaurants).")
    add("- A 429 RESOURCE_EXHAUSTED occurred twice mid-run; resume-after-rate-limit was proven both times.")
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")
    print(f"headline: {len(passed)}/{len(ids)} pass, {len(viol_ids)} violations, mixed: {mixed}")


if __name__ == "__main__":
    main()