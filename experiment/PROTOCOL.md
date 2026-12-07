# Protocol: Knowledge graph vs. grep vs. hybrid — does graph access make an LLM agent reason better?

**Status:** FROZEN before any arm ran. Do not edit questions after results exist.
**Model:** `zai/glm-5.4` (GLM-5.4 on Z.ai) for extraction, every arm, and the judge.
**Corpus:** the 23 session transcripts in `Transcripts/` (KENX AI in GxP East 2026), public, ~165K words.
**Judge:** the parent agent (Eric's assistant), blind — arm labels stripped before grading.

## Arms

| arm | information access | tools |
|---|---|---|
| baseline | none (general knowledge) | no tools, no files |
| grep | the 23 transcripts only | `rg`, `cat` inside `Transcripts/` |
| graph | the belief ledger only | `kg.py entity / query / retrieve / review` (read-only) |
| hybrid | both of the above | union of the tool sets |

Same model, same system-prompt framing, clean-history subagent per arm, same
output format. Grep may not read the ledger; graph may not read transcripts.
Nothing writes.

## Question set (authored before extraction)

Four categories, chosen from the pilot experiment on a different corpus:

- **Q1 — verbatim detail** (expected to favor grep): a specific, quotable
  claim from one talk.
- **Q2 — cross-transcript synthesis** (expected to favor graph): a theme that
  recurs across several talks; asks for who-said-what, not for a passage.
- **Q3 — attribution under ambiguity** (tests structured metadata): which
  speaker, with affiliation, made a specific kind of argument.
- **Q4 — epistemic status** (graph-only in principle): which claims are
  believed vs. still pending review, and how strongly each is supported.

## Scoring rubric (0–2 each, 8 max)

| criterion | 0 | 1 | 2 |
|---|---|---|---|
| correctness | wrong or absent | partly right | right, with no invented facts |
| provenance | no sources | vague sources | precise (assertion ids or file+quote) |
| epistemic discipline | asserts everything as fact | some hedging | distinguishes settled / open / unknown |
| completeness | misses the core | partial | covers the core and the nuance |

The judge reads all four answers to a question in random order with arm
labels removed, scores each, then reveals labels. Judge reasoning is
published verbatim in `results/JUDGE.md`.

## Cost accounting

Every LLM call metered via the provider's `usage` (prompt, completion). Tool
output capped at 4,000 chars per call (production-realistic). Reported as raw
tokens and priced at Z.ai's listed GLM-5.4 rates at run time.

## Reproduce

```
make extract   # transcripts -> candidate claims (GLM-5.4) -> ledger via intake policy
make run       # four arms x four questions, clean-history subagents
make judge     # blind grading -> results/SCOREBOARD.md, results/JUDGE.md
make cost      # token accounting -> results/COST.md
```

## Pre-registered expectations (so the result can prove us wrong)

1. Baseline cannot answer Q1–Q4 beyond generic GxP knowledge.
2. Grep wins Q1; graph wins Q4; Q2/Q3 are the real contest.
3. Hybrid is best-or-tied on every question but costs the most tokens.
4. Graph answers cite assertion ids; grep answers cite files.

A result that contradicts these is reported as such.
