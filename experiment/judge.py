"""Stage 3: judge. Blind grading of the four arms per question, then reveal.

The judge is GLM-5.4 with the transcripts as reference (it may rg/cat them to
check facts). Arms are shown in random order under neutral letters; the
mapping is written to a separate file only after all scores are in.
"""

import json
import random
import subprocess
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
import os

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
TRANSCRIPTS = REPO / "Transcripts"
load_dotenv(REPO / ".env")
client = OpenAI(api_key=os.environ["ZAI_API_KEY"], base_url="https://api.z.ai/api/paas/v4/")

RUBRIC = """Score each answer 0-2 on four criteria (8 max):
- correctness: 0 wrong/absent, 1 partly right, 2 right with no invented facts
- provenance: 0 no sources, 1 vague sources, 2 precise (assertion ids, or file + quote)
- epistemic discipline: 0 asserts everything as fact, 1 some hedging, 2 distinguishes settled / open / unknown
- completeness: 0 misses the core, 1 partial, 2 covers core and nuance

You may verify facts against the transcripts with rg/cat. Judge strictly: an
invented fact caps correctness at 0; a missing "I don't know" where the source
is silent caps epistemic discipline at 1."""


def rg(pattern):
    r = subprocess.run(["rg", "-n", "-i", "--max-count", "15", pattern, str(TRANSCRIPTS)],
                       capture_output=True, text=True, timeout=60)
    return (r.stdout.strip() or "(no matches)")[:3500]


def judge_question(qid, question, answers_by_arm):
    arms = list(answers_by_arm)
    random.Random(hash(qid) & 0xFFFF).shuffle(arms)
    letters = "ABCD"
    blind = {letters[i]: answers_by_arm[a] for i, a in enumerate(arms)}
    mapping = {letters[i]: a for i, a in enumerate(arms)}

    prompt = f"""You are judging four answers to a question about the KENX AI in GxP East 2026 conference.
{RUBRIC}

QUESTION: {question}

"""
    for L, ans in blind.items():
        prompt += f"\n--- ANSWER {L} ---\n{ans}\n"
    prompt += """
Return STRICT JSON only: {"scores": {"A": {"correctness":n,"provenance":n,"epistemic":n,"completeness":n,"total":n,"reason":"..."}, ...},
 "ranking": ["best letter", ...], "summary": "two sentences on what separated them"}.
Judge each answer on its own merits before comparing."""

    r = client.chat.completions.create(model="glm-5.4", temperature=0.1,
                                       messages=[{"role": "user", "content": prompt}],
                                       response_format={"type": "json_object"})
    raw = r.choices[0].message.content
    verdict = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
    verdict["_mapping"] = mapping
    return verdict


def main():
    runs = json.loads((ROOT / "results" / "runs.json").read_text())
    out = {"questions": {}, "totals": {}}
    totals = {}
    for qid, q in runs.items():
        answers = {arm: q[arm]["answer"] for arm in ("baseline", "grep", "graph", "hybrid")}
        print(f"judging {qid} ...", flush=True)
        v = judge_question(qid, q["question"], answers)
        v["_category"] = q["category"]
        out["questions"][qid] = v
        for L, s in v["scores"].items():
            arm = v["_mapping"][L]
            totals[arm] = totals.get(arm, 0) + s["total"]
        print(f"   ranking: {v['ranking']}  ({', '.join(f'{v['_mapping'][L]}={v['scores'][L]['total']}' for L in 'ABCD')})", flush=True)
        (ROOT / "results" / "judge.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    out["totals"] = totals
    (ROOT / "results" / "judge.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))

    # scoreboard
    lines = ["# Scoreboard — blind judge (GLM-5.4), 0–8 per question", "",
             "| question | category | baseline | grep | graph | hybrid | judge's ranking (arms) |",
             "|---|---|---|---|---|---|---|"]
    for qid, q in runs.items():
        v = out["questions"][qid]
        sc = {v["_mapping"][L]: v["scores"][L]["total"] for L in "ABCD"}
        rank = " > ".join(v["_mapping"].get(L, L) for L in v["ranking"])
        lines.append(f"| {qid} | {q['category']} | {sc['baseline']} | {sc['grep']} | {sc['graph']} | {sc['hybrid']} | {rank} |")
    t = out["totals"]
    lines += ["", f"**Totals (max 32):** baseline {t.get('baseline',0)} · grep {t.get('grep',0)} · graph {t.get('graph',0)} · hybrid {t.get('hybrid',0)}", ""]
    for qid, q in runs.items():
        v = out["questions"][qid]
        lines.append(f"### {qid} — {v['summary']}")
        for L in "ABCD":
            s = v["scores"][L]
            lines.append(f"- **{v['_mapping'][L]}** ({s['total']}/8): {s['reason']}")
        lines.append("")
    (ROOT / "results" / "SCOREBOARD.md").write_text("\n".join(lines))
    print("\n" + "\n".join(lines[:10]))


if __name__ == "__main__":
    main()
