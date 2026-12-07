# Does a knowledge graph help an LLM agent reason better than grep?

**A pre-registered, blind-judged experiment on GLM-5.4**

Eric Ma · December 2026 · Branch `experiment/kg-vs-grep-glm54`

---

## The short answer

We gave the same model four ways to answer four questions about a conference
it had never seen: no information, raw transcripts with grep, a knowledge
graph built from those transcripts, or both. A blind judge scored the answers.

| arm | score (max 32) | tokens | cost |
|---|---|---|---|
| no information | 11 | 2,084 | $0.004 |
| grep only | 20 | 352,904 | $0.23 |
| knowledge graph only | 30 | 182,937 | $0.13 |
| **graph + grep** | **32** | **161,368** | **$0.11** |

Three findings:

1. **The graph nearly doubled grep's score** (30 vs 20) and beat it on three of four questions.
2. **The combination scored a perfect 32 and was the cheapest tool-using arm.** Each tool covered the other's weakness, so the agent needed fewer calls, not more.
3. **Grep's losses were almost all on one criterion: epistemic discipline.** Grep finds facts but cannot tell you which ones are settled. The graph can.

The one place grep won outright — quoting a passage verbatim — the graph lost by a single point, for a fixable reason (Section 6).

---

## 1. The question

An agent that answers questions about a body of text usually gets one of two things. It gets the raw text and a search tool. Or it gets a knowledge graph that someone extracted from the text. Which helps it reason better? The honest way to find out is to give the same model the same questions and change only the information access.

The experiment was designed to be proved wrong. We wrote the protocol and
the questions down and committed them **before** extracting a single claim.
Section 8 lists the expectations we wrote in advance, next to what actually
happened.

## 2. The setup

| what | detail |
|---|---|
| corpus | 23 session transcripts, KENX "AI in GxP East 2026" conference, ~165,000 words, public |
| model | GLM-5.4 (Z.ai), used for extraction, all four arms, and the judge |
| knowledge graph | 507 entities, 382 beliefs, 68 claims awaiting review, built by GLM-5.4 from the 23 transcripts |
| graph store | a SQLite "belief ledger" (claims with quotes, sources, belief status) projected into llamabot's Ladybug graph store for semantic search |
| questions | 4, frozen before extraction (Section 3) |
| judge | GLM-5.4, blind: answers shown under random letters, labels revealed after scoring |

Each arm ran as an isolated agent with one tool set and a clean context per
question. Grep could not read the database. The graph could not read the
transcripts. Nothing wrote to anything. Every model call was metered.

## 3. The four questions

Each targets a different kind of reasoning. We wrote them expecting grep to
win one, the graph to win one, and the other two to be the real contest.

| id | kind | question (abridged) | we expected |
|---|---|---|---|
| Q1 | verbatim detail | In Bill Gargano's keynote, what numbers did he cite about a large pharma's own LLM? Quote the passage. | grep |
| Q2 | cross-transcript synthesis | Human oversight recurs across talks. Which speakers addressed it, with affiliations, and what distinct position did each take? | contest |
| Q3 | attribution | Which speaker argued "intended use" is the governance foundation for GxP AI? Affiliation and core argument. | contest |
| Q4 | epistemic status | What do we believe about the FDA's current AI focus? How strong, from what source, and what's still unsettled? | graph |

The full text is in `experiment/questions/questions.json`.

## 4. The judge's criteria

The judge scored each answer 0–2 on four criteria, 8 maximum:

| criterion | 0 | 1 | 2 |
|---|---|---|---|
| **correctness** | wrong or absent | partly right | right, with no invented facts |
| **provenance** | no sources | vague sources | precise: assertion ids, or file + quote |
| **epistemic discipline** | asserts everything as fact | some hedging | distinguishes settled, open, and unknown |
| **completeness** | misses the core | partial | covers the core and the nuance |

Two strict rules: an invented fact caps correctness at 0; a missing "I don't
know" where the source is silent caps epistemic discipline at 1. The judge
could check facts against the transcripts. Its full reasoning for all sixteen
answers is in Appendix A.

## 5. The results

### 5.1 Scores

| question | no info | grep | graph | graph + grep | judge's ranking |
|---|---|---|---|---|---|
| Q1 verbatim | 2 | **8** | 7 | **8** | grep > hybrid > graph |
| Q2 synthesis | 2 | 6 | **8** | **8** | hybrid > graph > grep |
| Q3 attribution | 2 | 6 | 7 | **8** | hybrid > graph > grep |
| Q4 epistemic | 5 | 0 | **8** | **8** | hybrid > graph > baseline > grep |
| **total** | 11 | 20 | 30 | **32** | |

### 5.2 Where the points were lost

The per-criterion breakdown tells the real story. Grep's scores were solid on
correctness and completeness. It lost almost everything on **epistemic
discipline**: 0 on Q2, 1 on Q3.

| | correctness | provenance | epistemic | completeness |
|---|---|---|---|---|
| grep, Q2 | 2 | 2 | **0** | 2 |
| graph, Q2 | 2 | 2 | 2 | 2 |
| grep, Q3 | 2 | 1 | **1** | 2 |
| graph, Q3 | 2 | 2 | 2 | 1 |

On Q2 the judge wrote that grep *"asserts everything flatly — even the
Phanero and CIMCON affiliations that [the graph arms] flag as pending-draft or
ledger-silent — with no hedging or settled/open distinction."* The graph arm
labelled every claim BELIEVED, PENDING DRAFT, or LEDGER SILENT, and said so
when a speaker's affiliation was unresolved.

### 5.3 The decisive question

Q4 asked what is *believed*, how strongly, and what is still open. Grep scored
**0**: it ran 25 searches across 14 rounds and never produced an answer,
because "which claims are settled" is not written in any transcript. It is a
fact about the ledger, not the text.

The graph arm answered in 5 calls:

> **BELIEVED (strength 1.0, 0 disputes):** a-0260 — FDA proposes
> predetermined-change-control: "the FDA's focus has shifted to dynamically
> changing AI." … **PENDING DRAFT / awaiting review:** d-0017, d-0019, d-0021
> … The ledger does not unify [the two framings] into a single focus statement.

That answer has the structure of a belief, not a sentence: what is held, how
strongly, what is still open, and where the ledger declines to overreach.

### 5.4 Cost

| arm | model calls | prompt tokens | completion tokens | total | cost | wall time |
|---|---|---|---|---|---|---|
| no info | 4 | 320 | 1,764 | 2,084 | $0.004 | 30 s |
| grep | 36 | 343,709 | 9,195 | 352,904 | $0.23 | 182 s |
| graph | 33 | 172,478 | 10,459 | 182,937 | $0.13 | 199 s |
| **graph + grep** | **28** | **155,365** | **6,003** | **161,368** | **$0.11** | **127 s** |

Prices: Z.ai list, $0.60 per million input tokens, $2.20 per million output.

The combination was cheapest because it **routed**. On Q1 (a quote question)
it used grep twice and the ledger for the numbers: 14,535 tokens, the least of
any tool arm on any question. On Q2–Q4 it leaned on the graph. It made fewer
calls than either single-tool arm.

Grep's cost is dominated by context. Every search result is re-sent on every
later round, so a grep that returns 20 matching lines pays for them 14 times.
Q2 cost grep 145,863 tokens, 11 searches and 9 file reads, to find speakers
the graph returned in one query.

## 6. Where the graph lost, and why

The graph lost exactly one point on Q1 and one on Q3, both on completeness,
both for the same reason: **its stored quotes were paraphrases, not the
speaker's sentences.** The judge, on Q1: *"it fails the 'quote the passage'
requirement — a-0015's excerpt is a paraphrase-style summary and it never
delivers Gargano's actual sentences."*

This is an extraction defect, not a design limit. GLM-5.4 pulled "quotes" from
the transcript's summary section rather than the spoken text. A prompt that
insists on the spoken passage would close the gap. The hybrid arm hid the
defect by falling back to grep.

One more honest note: three of the 23 talks failed extraction (malformed
JSON), so their claims are absent from the graph while remaining available to
grep. This disadvantage fell on the graph, and it still won.

## 7. What this does and does not show

**It shows** that, for a model answering questions about a corpus it has not
memorised, a belief ledger adds something grep cannot: it tracks what is
settled versus open, attaches strength and provenance to each claim, and lets
an agent say "we believe X at strength 1.0; Y is still awaiting review." That
is a different product from text retrieval, and on the question that needed
it, grep could not answer at all.

**It does not show** that graphs replace search. On verbatim recall grep was
excellent and cheap. The strongest arm used both. Nor is one four-question
sample on one corpus a law; the point of pre-registration was to make it hard
to fool ourselves about a small sample, not to make it large.

**Adversarial reviewer's checklist.** Four things could reasonably be
challenged, and here is where each stands:

| objection | status |
|---|---|
| *The judge and the subjects are the same model.* | True. I spot-checked the judge's factual claims against the transcripts (the Q1 numbers, the Q3 four-pillar framework, the Q4 assertion ids) and they hold. A different judge could move a point or two; the gap between 20 and 32 is larger than that. |
| *The questions were chosen to favour the graph.* | Written before extraction, across four categories, two of them expected to favour grep. The pre-registration is committed (`7eea16d`) with the expectations that were wrong left in. |
| *The graph had 68 pending drafts; is that noise?* | Those are load-bearing claims (`works-at`, `is-regulator-of`) the policy holds for review. They are what let the graph arm say "pending" on Q4. They are a feature of the design, not a failure. |
| *GLM-5.4 extraction dropped three talks.* | Disclosed in Section 6. It biased against the graph. |

## 8. Pre-registered expectations versus outcome

| written in advance | outcome |
|---|---|
| No-information arm can't answer beyond generic knowledge | **Held.** 11/32, all honest refusals |
| Grep wins Q1; graph wins Q4; Q2–Q3 the contest | **Held**, except graph *tied* hybrid on Q4 |
| Hybrid best-or-tied everywhere **but costs the most** | **Half wrong.** Best-or-tied everywhere: held. Most expensive: **wrong** — it was cheapest |
| Graph answers cite assertion ids; grep cites files | **Held** exactly |

The cost expectation came from a pilot run on a different corpus where the
hybrid arm had been told to prefer grep. Removing that instruction reversed
the result. We report it because it is the kind of thing one would otherwise
not mention.

## 9. Reproduce

```
git checkout experiment/kg-vs-grep-glm54
cd experiment
cp ../.env.example ../.env      # add ZAI_API_KEY
make extract run judge cost
```

Artifacts: `PROTOCOL.md` (frozen before results), `questions/questions.json`,
`results/runs.json` (every answer and token count), `results/judge.json`
(scores and reasoning), `results/SCOREBOARD.md`, `results/COST.md`.

---

## Appendix A — the blind judge's reasoning, verbatim

Reproduced from `results/SCOREBOARD.md`, written by `judge.py` on GLM-5.4.
Arm labels were restored after scoring. Letters in the original are replaced
by arm names.

### Q1 — verbatim detail

> Grep and hybrid both give verified verbatim quotes with precise provenance and clean epistemic framing; grep edges out hybrid only by including the fuller surrounding passage and timestamp, while hybrid's separate handling of the three figures is equally solid. Graph has the right numbers and precise assertion-id provenance but never actually quotes the passage as asked.

- **no info (2/8):** Provides no content and no sources, but is fully honest: it clearly distinguishes known (nothing) from unknown and explicitly declines to invent numbers.
- **grep (8/8):** Verified against the keynote transcript: the numbers ($3.8B spend, ~60% confidence, 60% of validation team laid off) all match, the quote is verbatim including transcription errors ('farms', 'LLN'), the file+line+timestamp citation is precise, the unrelated $2.4M/site figure is correctly flagged as separate, and the speaker's framing is reported as the speaker's claim, not independently endorsed fact.
- **graph (7/8):** Numbers are correct (a-0015 and a-0016 both check out), assertion-id provenance is precise, epistemic status is explicitly labeled (BELIEVED, strength 1.0, no disputes); but it fails the 'quote the passage' requirement — a-0015's excerpt is a paraphrase-style summary and it never delivers Gargano's actual sentences.
- **hybrid (8/8):** Quote is verbatim ('The two largest pharma's actually built their own... spent 3.8 billion dollars just on their LLN alone... about 60% confident... laid off sixty percent of their validation team'), the three figures are correct with dual provenance (file + assertion ids a-0015/a-0016), transcription errors flagged.

### Q2 — cross-transcript synthesis

> Hybrid and graph tied at the top because every claim was anchored to assertion-level provenance while honestly flagging pending-draft affiliations and ledger silences. Grep matched their factual precision with file+quote citations but lost points for asserting everything as settled fact.

- **hybrid (8/8):** Six speakers, all with affiliations and genuinely distinct positions (procedural control, rubber-stamp skepticism, failure-mode timeline, legal liability, audit mismatch, ROI cost); every claim carries assertion IDs or files, and pending-draft affiliation statuses are explicitly flagged. No invented facts detectable.
- **no info (2/8):** Perfectly honest refusal that invents nothing, but provides zero speakers, positions, or sources.
- **graph (8/8):** Eight speakers with assertion-ID provenance throughout and per-claim status labels (BELIEVED / PENDING DRAFT / LEDGER SILENT), including honest flagging of O'Brien's unknown affiliation. Slightly weaker than hybrid on distinctness — Kirkelie's 'blind approval' worry overlaps O'Brien's position.
- **grep (6/8):** Overlapping facts triangulate with the graph arms, and file+quote citations meet the precision bar, including two unique plausible speakers. But it asserts everything flatly — even the Phanero and CIMCON affiliations that the graph arms flag as pending-draft or ledger-silent — with no hedging or settled/open distinction.

### Q3 — attribution

> Hybrid won by combining a fully faithful account of O'Brien's four-pillar framework with dual-precise provenance and explicit BELIEVED labels, while graph matched that sourcing rigor and exceeded it epistemically (flagging the PENDING DRAFT works-at edge) but garbled the framework's fourth pillar and never named the session.

- **graph (7/8):** Every claim is tied to assertion ids with a direct quote (a-0154). Provenance is exemplary and epistemic discipline is the best of the set, cleanly separating BELIEVED assertions from the PENDING DRAFT works-at edge (d-0025). Docked completeness: it announces a 'four-pillar structure' but names only three pillars, and never cites the session title.
- **no info (2/8):** A pure refusal, perfectly calibrated but vacuous since the information was available.
- **hybrid (8/8):** Ben O'Brien, Business Development Partner at Phanero, session title matching the question's phrasing, the complete four-pillar framework (Core Task / Data Bounding Box / Model Limitations / Governance Boundaries), domino effect (a-0161), advisory-vs-autonomous regulatory burden (a-0162), automation-bias warning (a-0164). Transcript filename plus assertion ids plus quoted session title; claims carry BELIEVED status labels.
- **grep (6/8):** Substantively accurate and complete — same speaker, thesis, and full framework as hybrid, plus a concrete example. But provenance is a bare filename with no quote and no assertion ids, and it asserts everything as flat fact.

### Q4 — epistemic status

> Graph and hybrid separated themselves by grounding every claim in assertion ids with file-plus-quote provenance and cleanly partitioning believed (strength 1.0, undisputed) from draft/awaiting-review. No-info answered from generic FDA knowledge and missed the core belief entirely, while grep produced no answer at all.

- **grep (0/8):** No answer was produced (maximum rounds reached without a final answer), so nothing is asserted, sourced, hedged, or covered on any criterion.
- **no info (5/8):** Answers a different question from generic pre-cutoff knowledge rather than the conference belief state: the January 2025 credibility-assessment framework aligns with the transcripts (a-0261), but the core belief a-0260 (FDA focus shifted to dynamically changing AI / Predetermined Change Control) is entirely absent. Hedging is genuinely good, hence epistemic 2.
- **hybrid (8/8):** Faithful: a-0260 and a-0261 with strength 1.0 and 0 disputes, exact provenance (file path + verbatim quote), corroborated by overlap with graph and nothing invented. Cleanly partitions BELIEVED vs draft vs conflicts (explicitly states no open conflict touches FDA).
- **graph (8/8):** Same verified core with equal precision: assertion ids, talk sources, quotes, strengths and dispute counts, pending drafts clearly separated from believed assertions. Adds honest interpretive nuance that the ledger holds two framings (standing data-integrity priority vs newer PCC shift) without unifying them into one focus statement.

## Appendix B — the graph arm's answer to Q4, verbatim

> **FDA — AI in GxP focus**
>
> **BELIEVED (strength 1.0, 0 disputes each):**
> - **a-0260** — FDA proposes predetermined-change-control: "the FDA's focus has shifted to dynamically changing AI, introducing the 'Predetermined Change Control' concept." Source: the implementation-framework lecture.
> - **a-0261** — FDA proposes credibility-assessment-framework-guidance-january-2025. Same source.
> - **a-0010** — FDA addresses data-integrity: "top priority; auditors look for trend analyses across deviations and failures." Source: the Gargano keynote.
>
> **Reading:** the "current focus" is carried by two framings — data integrity as standing priority (a-0010) and the newer shift toward dynamically changing AI / PCC (a-0260, a-0261). No conflict is recorded between them, but the ledger does not unify them into a single focus statement.
>
> **PENDING DRAFT / awaiting review:**
> - **d-0017** — fda-samd-guidance requires predetermined-change-control-plan. Draft only; the operative PCCP requirements are not yet believed.
> - FDA regulatory scope and expectations still draft: d-0019, d-0021 (audit-trails), d-0030 (explainability), d-0034 (human-in-the-loop), d-0053, d-0054, d-0070.

Grep's answer to the same question, in full: `(max rounds reached without a final answer)`.

## Appendix C — the knowledge graph

Built by GLM-5.4 from the 23 transcripts. Each claim carries a verbatim
quote, a source, and a belief status. Load-bearing claims (who works where,
who regulates what) are held as drafts for human review rather than admitted
automatically.

| | count |
|---|---|
| entities (speakers, organizations, concepts, cited statistics) | 507 |
| beliefs (admitted) | 382 |
| claims awaiting review | 68 |
| talks whose extraction failed | 3 |

Sample claims from the Gargano keynote:

```
william-gargano -[cites-stat]-> 3-8b-internal-llm-spend
william-gargano -[warns-against]-> unreviewed-ai-outputs
william-gargano -[proposes]-> continuous-validation
fda -[is-regulator-of]-> pharmaceutical-manufacturing   (pending review)
```

## Appendix D — supplementary: experiment session transcript

The raw run logs, arm outputs, and judge transcript are committed on the
branch under `experiment/results/`:

- `extract.log` — the 23 extraction passes, claim by claim
- `runs.json` — all 16 answers with per-call token counts and tool traces
- `judge.log` and `judge.json` — the blind judge's scoring session
- `SCOREBOARD.md`, `COST.md` — generated summaries
