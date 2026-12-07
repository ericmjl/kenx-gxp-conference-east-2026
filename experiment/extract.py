"""Stage 1: extract candidate claims from each transcript with GLM-5.4, admit via ledger policy.

Each transcript -> source row; entities and claims extracted with the quote
that produced them -> kg.py intake (policy decides: safe predicates admit,
load-bearing queue as drafts). Idempotent per transcript.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent
KIT = ROOT / "kg"
KG = [sys.executable, str(KIT / "kg.py")]
TRANSCRIPTS = ROOT.parent / "Transcripts"
MODEL = "glm-5.4"
MAX_CHARS = 9000

load_dotenv(ROOT.parent / ".env")
# Direct OpenAI-compatible client to Z.ai. (litellm's Z.ai path trips on JSON
# mode; see NOTE below.) Same model, same key.
_client = OpenAI(api_key=os.environ.get("ZAI_API_KEY"), base_url="https://api.z.ai/api/paas/v4/")

EXTRACT_PROMPT = """You are building a knowledge graph from a conference talk transcript. Return one JSON object with two keys.
The first key is "entities": a list of objects, each with "name" (canonical short form) and "label" (one of Person, Organization, Concept, Regulation, Method, Event, Metric, Product).
The second key is "relations": a list of objects with "source", "relation", "target", "quote". relation is lowercase-hyphenated (argues, proposes, warns-against, cites-stat, works-at, addresses, requires, describes, depends-on, is-regulator-of, spoke-at, affiliated-with). quote is the verbatim supporting sentence(s) from the transcript, copied exactly, max 280 chars. Every source and target must be an entity you listed. Attach each claim to its actual speaker as "source" when it is the speaker's position (Person argues Concept, Person cites-stat Metric).
Extract 10 to 20 substantive claims: positions, arguments, facts, and numbers cited. Speakers are "FirstName LastName" (from the presenter field); their affiliation is the organization name only as a separate entity. Pull cited numbers into Metric entities and link them with cites-stat.

Transcript:
{frontmatter}

{text}"""

# NOTE: no literal JSON example in the prompt — Z.ai's json_object mode infers a
# schema from JSON-looking text in the prompt and fails (KeyError '"entities"').


PREDICATE_TIERS = {
    "works-at": ("load-bearing", False), "affiliated-with": ("safe", False),
    "argues": ("safe", True), "proposes": ("safe", True), "warns-against": ("safe", True),
    "addresses": ("safe", True), "describes": ("safe", True), "cites-stat": ("safe", True),
    "requires": ("load-bearing", True), "is-regulator-of": ("load-bearing", False),
    "depends-on": ("load-bearing", True), "spoke-at": ("safe", True),
}


def slug(v):
    return re.sub(r"[^a-z0-9]+", "-", v.strip().lower()).strip("-")


def kg(*args):
    r = subprocess.run(KG + list(args), capture_output=True, text=True, timeout=120)
    return (r.stdout + r.stderr).strip()


def frontmatter_and_body(text):
    if text.startswith("---"):
        parts = text.split("---", 2)
        return parts[1].strip(), (parts[2] if len(parts) > 2 else "").strip()
    return "", text


def extract(frontmatter, body):
    prompt = EXTRACT_PROMPT.format(frontmatter=frontmatter, text=body[:MAX_CHARS])
    for attempt in range(3):
        try:
            r = _client.chat.completions.create(
                model=MODEL, messages=[{"role": "user", "content": prompt}],
                temperature=0.2, response_format={"type": "json_object"})
            raw = r.choices[0].message.content.strip()
            data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
            assert "entities" in data and "relations" in data
            return data
        except Exception as exc:
            if attempt == 2:
                raise
            print(f"  (retry {attempt+1}: {str(exc)[:60]})")



def main():
    transcripts = sorted(TRANSCRIPTS.glob("*.md"))
    print(f"extracting {len(transcripts)} transcripts with {MODEL}")
    # policy
    for p, (tier, mv) in PREDICATE_TIERS.items():
        kg("policy-set", p, tier, *(["--multivalued"] if mv else []), "--note", "gxp experiment")
    # conference entity
    if "unknown entity" in kg("entity", "kenx-ai-in-gxp-east-2026"):
        kg("add-entity", "kenx-ai-in-gxp-east-2026", "KENX AI in GxP East 2026", "--kind", "event")

    tally = {"believed": 0, "queued": 0, "skipped": 0, "errors": 0}
    for path in transcripts:
        src = "talk-" + slug(path.stem)[:48]
        text = path.read_text(errors="replace")
        fm, body = frontmatter_and_body(text)
        print(f"\n== {path.name}")
        try:
            rel = str(path.relative_to(ROOT.parent))
        except ValueError:
            rel = str(path)
        print("  " + kg("add-source", src, rel, "--title", path.stem, "--date", "2026-09-15"))
        try:
            data = extract(fm, body)
        except Exception as exc:
            print(f"  EXTRACTION FAILED: {exc}"); tally["errors"] += 1; continue
        reg = {e["name"]: (slug(e["name"]), (e.get("label") or "Thing").lower()) for e in data["entities"]}
        kg("intake", "kenx-ai-in-gxp-east-2026", "spoke-at", src, "--source", src, "--by", "kg-agent")
        for name, (eid, kind) in reg.items():
            kg("add-entity", eid, name, "--kind", kind)
        for rel in data["relations"]:
            s = reg.get(rel["source"], (slug(rel["source"]), None))
            t = reg.get(rel["target"], (slug(rel["target"]), None))
            for eid, nm, k in ((s[0], rel["source"], s[1]), (t[0], rel["target"], t[1])):
                if k: kg("add-entity", eid, nm, "--kind", k)
            out = kg("intake", s[0], slug(rel["relation"]), t[0],
                     "--source", src, "--by", "kg-agent", "--quote", rel.get("quote", ""))
            head = out.splitlines()[0] if out else ""
            if head.startswith("believed"): tally["believed"] += 1
            elif head.startswith("queued"): tally["queued"] += 1
            elif head.startswith("skip"): tally["skipped"] += 1
            else: tally["errors"] += 1
            print(f"  {s[0]} -[{slug(rel['relation'])}]-> {t[0]} :: {head[:70]}")
    print("\n" + kg("sync-ladybug"))
    print(f"\ntally: {tally}")
    (ROOT / "results" / "extract_tally.json").write_text(json.dumps(tally, indent=1))


if __name__ == "__main__":
    main()
