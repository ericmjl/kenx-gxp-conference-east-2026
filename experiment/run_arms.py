"""Stage 2: run the four arms over the frozen questions with GLM-5.4, metering every call.

Arms: baseline (no tools), grep (rg over Transcripts/ only), graph (ledger
CLI read-only), hybrid (both). Clean context per question. Tool output capped
at 4,000 chars. Raw answers + usage written to results/runs.json.
"""

import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
TRANSCRIPTS = REPO / "Transcripts"
KG = [sys.executable, str(ROOT / "kg" / "kg.py")]
LADYBUG = ROOT / "kg" / "ladybug"
MODEL = "glm-5.4"
MAX_ROUNDS = 14
TOOL_CAP = 4000

load_dotenv(REPO / ".env")
client = OpenAI(api_key=os.environ["ZAI_API_KEY"], base_url="https://api.z.ai/api/paas/v4/")

QUESTIONS = json.loads((ROOT / "questions" / "questions.json").read_text())["questions"]


# ----------------------------------------------------------------- tools (OpenAI function-calling schema)
def run_kg(*args):
    r = subprocess.run(KG + list(args), capture_output=True, text=True, timeout=180)
    out = (r.stdout + r.stderr).strip()
    return out or "(no output)"


def t_kg_entity(entity_id):
    return run_kg("entity", entity_id)


def t_kg_query(sql):
    return run_kg("query", sql)


def t_kg_retrieve(question):
    return run_kg("retrieve", question, "--n-results", "8")


def t_kg_review():
    return run_kg("review")


def t_rg(pattern):
    r = subprocess.run(["rg", "-n", "-i", "--max-count", "20", pattern, str(TRANSCRIPTS)],
                       capture_output=True, text=True, timeout=60)
    return r.stdout.strip() or "(no matches)"


def t_cat(relpath):
    p = (TRANSCRIPTS / relpath).resolve()
    if TRANSCRIPTS.resolve() not in p.parents:
        return "forbidden: path outside Transcripts/"
    return p.read_text(errors="replace")[:TOOL_CAP]


TOOL_DEFS = {
    "kg_entity": {"fn": t_kg_entity, "spec": {"type": "function", "function": {
        "name": "kg_entity", "description": "360-degree view of one entity: current beliefs with strength, quotes, recently closed beliefs, pending drafts.",
        "parameters": {"type": "object", "properties": {"entity_id": {"type": "string", "description": "slug, e.g. 'william-gargano' or 'fda'"}}, "required": ["entity_id"]}}}},
    "kg_query": {"fn": t_kg_query, "spec": {"type": "function", "function": {
        "name": "kg_query", "description": "Read-only SQL on ledger tables: entity(id,name,kind), current_assertions(id,subject_id,predicate,object_id,object_literal,believed_from,source_id,quote,reason), claim_strength(id,subject_id,predicate,object,strength,n_dispute), draft(id,subject_id,predicate,object_id,status,conflicts_with,utterance), source(id,path,title).",
        "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}}}},
    "kg_retrieve": {"fn": t_kg_retrieve, "spec": {"type": "function", "function": {
        "name": "kg_retrieve", "description": "Semantic search over the knowledge graph (entities + relations as text). Good for fuzzy lookup when you don't know the entity slug.",
        "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}}}},
    "kg_review": {"fn": t_kg_review, "spec": {"type": "function", "function": {
        "name": "kg_review", "description": "Digest of what needs human attention: conflicts, pending drafts, disputed beliefs.",
        "parameters": {"type": "object", "properties": {}}}}},
    "rg": {"fn": t_rg, "spec": {"type": "function", "function": {
        "name": "rg", "description": "Ripgrep the 23 conference transcripts; returns matching lines with filenames. Use alternation (a|b) and synonyms.",
        "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}}}},
    "cat": {"fn": t_cat, "spec": {"type": "function", "function": {
        "name": "cat", "description": "Read a transcript (first 4000 chars). Pass the filename only.",
        "parameters": {"type": "object", "properties": {"relpath": {"type": "string"}}, "required": ["relpath"]}}}},
}

ARMS = {
    "baseline": {"tools": [], "system": "You are a knowledgeable assistant. Answer from general knowledge only. Be concise (under 180 words). Say plainly when you don't know."},
    "grep": {"tools": ["rg", "cat"], "system": "You are a careful researcher. Answer ONLY from the conference transcripts using rg and cat. Search several terms; cite filenames. Be concise (under 180 words). If the transcripts don't contain it, say NOT IN CORPUS."},
    "graph": {"tools": ["kg_entity", "kg_query", "kg_retrieve", "kg_review"], "system": "You are the keeper of a belief graph built from a conference. Ground every answer in the ledger tools before answering. Cite assertion ids (a-XXXX) and mark each claim as BELIEVED or PENDING DRAFT. Be concise (under 180 words). If the ledger holds nothing, say LEDGER SILENT."},
    "hybrid": {"tools": ["kg_entity", "kg_query", "kg_retrieve", "kg_review", "rg", "cat"], "system": "You are the keeper of a belief graph built from a conference; the transcripts are also searchable. Ground every answer in tools before answering. Cite assertion ids (a-XXXX) for ledger facts and filenames for transcript text; mark claims BELIEVED or PENDING DRAFT where the ledger has status. Be concise (under 180 words)."},
}


def run_question(arm, q):
    tools = [TOOL_DEFS[t] for t in ARMS[arm]["tools"]]
    specs = [t["spec"] for t in tools]
    dispatch = {t["spec"]["function"]["name"]: t["fn"] for t in tools}
    messages = [{"role": "system", "content": ARMS[arm]["system"]},
                {"role": "user", "content": q["question"]}]
    usage = {"prompt": 0, "completion": 0, "calls": 0}
    tool_use = {}
    t0 = time.time()
    for _ in range(MAX_ROUNDS):
        kwargs = {"tools": specs} if specs else {}
        r = client.chat.completions.create(model=MODEL, messages=messages, temperature=0.3, **kwargs)
        usage["prompt"] += r.usage.prompt_tokens
        usage["completion"] += r.usage.completion_tokens
        usage["calls"] += 1
        m = r.choices[0].message
        if not m.tool_calls:
            return {"answer": m.content, "usage": usage, "tool_use": tool_use,
                    "seconds": round(time.time() - t0, 1)}
        messages.append({"role": "assistant", "content": m.content or "",
                         "tool_calls": [tc.model_dump() for tc in m.tool_calls]})
        for tc in m.tool_calls:
            tool_use[tc.function.name] = tool_use.get(tc.function.name, 0) + 1
            try:
                args = json.loads(tc.function.arguments or "{}")
                out = dispatch[tc.function.name](**args)
            except Exception as exc:
                out = f"tool error: {exc}"
            out = str(out)
            if len(out) > TOOL_CAP:
                out = out[:TOOL_CAP] + f"\n[... {len(out) - TOOL_CAP} chars truncated]"
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
    return {"answer": "(max rounds reached without a final answer)", "usage": usage,
            "tool_use": tool_use, "seconds": round(time.time() - t0, 1)}


def main():
    results = {}
    # interleave arms per question so rate-limit noise is shared evenly
    for q in QUESTIONS:
        results[q["id"]] = {"question": q["question"], "category": q["category"]}
        for arm in ARMS:
            print(f"== {q['id']} / {arm} ...", flush=True)
            res = run_question(arm, q)
            results[q["id"]][arm] = res
            print(f"   calls={res['usage']['calls']} tokens={res['usage']['prompt']+res['usage']['completion']:,} "
                  f"tools={res['tool_use']} {res['seconds']}s", flush=True)
            (ROOT / "results" / "runs.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))
    print("\nwrote results/runs.json")


if __name__ == "__main__":
    main()
