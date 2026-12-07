"""Stage 4: token cost per arm from results/runs.json -> results/COST.md."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Z.ai list prices for GLM-5.4 (USD per 1M tokens) — set at run time; edit if the card changes.
PRICE_IN, PRICE_OUT = 0.60, 2.20


def main():
    runs = json.loads((ROOT / "results" / "runs.json").read_text())
    arms = ("baseline", "grep", "graph", "hybrid")
    agg = {a: {"calls": 0, "prompt": 0, "completion": 0, "sec": 0.0} for a in arms}
    per_q = {}
    for qid, q in runs.items():
        per_q[qid] = {}
        for a in arms:
            u = q[a]["usage"]
            agg[a]["calls"] += u["calls"]
            agg[a]["prompt"] += u["prompt"]
            agg[a]["completion"] += u["completion"]
            agg[a]["sec"] += q[a]["seconds"]
            per_q[qid][a] = (u["prompt"] + u["completion"], q[a]["tool_use"])
    lines = ["# Token cost — GLM-5.4 via Z.ai, four questions per arm", "",
             f"Price used: ${PRICE_IN}/1M input, ${PRICE_OUT}/1M output.", "",
             "| arm | llm calls | prompt tok | completion tok | total tok | cost (USD) | wall time |",
             "|---|---|---|---|---|---|---|"]
    for a in arms:
        g = agg[a]
        cost = g["prompt"] * PRICE_IN / 1e6 + g["completion"] * PRICE_OUT / 1e6
        lines.append(f"| {a} | {g['calls']} | {g['prompt']:,} | {g['completion']:,} | {g['prompt']+g['completion']:,} | ${cost:.3f} | {g['sec']:.0f}s |")
    lines += ["", "## Per question (total tokens · tools used)", ""]
    for qid, d in per_q.items():
        lines.append(f"**{qid}**")
        for a in arms:
            lines.append(f"- {a}: {d[a][0]:,} tok · {d[a][1]}")
        lines.append("")
    (ROOT / "results" / "COST.md").write_text("\n".join(lines))
    print("\n".join(lines[:10]))


if __name__ == "__main__":
    main()
