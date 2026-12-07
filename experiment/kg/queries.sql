-- ============================================================
-- belief-graph query cookbook
--
-- Run everything in this file as a demo:
--   sqlite3 -header -column kg.db < queries.sql
--
-- Run one query day to day:
--   sqlite3 -header -column kg.db "SELECT ... ;"
-- (or use the shortcuts in kg.py: current / asof / timeline / changes)
-- ------------------------------------------------------------
-- Q1. What do we currently believe about one entity?
-- ------------------------------------------------------------
SELECT predicate,
       COALESCE(object_id, object_literal) AS object,
       believed_from AS since,
       source_id
FROM current_assertions
WHERE subject_id = 'q3-submission-gate'
ORDER BY believed_from;

-- ------------------------------------------------------------
-- Q2. What did we believe ON a given date? (belief time travel)
--     Change the date literal to visit another day.
-- ------------------------------------------------------------
SELECT a.id, a.subject_id, a.predicate,
       COALESCE(a.object_id, a.object_literal) AS object
FROM assertion a
WHERE '2026-04-01' >= a.believed_from
  AND (a.believed_until IS NULL OR a.believed_until > '2026-04-01')
ORDER BY a.believed_from;

-- ------------------------------------------------------------
-- Q3. Full timeline of one entity: watch your understanding evolve.
-- ------------------------------------------------------------
SELECT a.believed_from AS believed_from,
       a.believed_until AS believed_until,
       a.status,
       a.predicate,
       COALESCE(a.object_id, a.object_literal) AS object,
       a.source_id,
       a.closed_by_source_id,
       a.reason
FROM assertion a
WHERE a.subject_id = 'q3-submission-gate' OR a.object_id = 'q3-submission-gate'
ORDER BY a.believed_from, a.id;

-- ------------------------------------------------------------
-- Q4a. The change-of-mind ledger: every belief replaced by a newer one.
-- ------------------------------------------------------------
SELECT changed_at, old_id, old_status,
       subject_id, predicate,
       COALESCE(old_object, old_literal) AS was,
       COALESCE(new_object, new_literal) AS now_is,
       reason, source_id
FROM belief_changes
ORDER BY changed_at;

-- ------------------------------------------------------------
-- Q4b. Beliefs that ended without a replacement:
--      retractions (never true) and expiries (true, then stopped).
-- ------------------------------------------------------------
SELECT believed_until AS ended_on, id,
       subject_id, predicate,
       COALESCE(object_id, object_literal) AS object,
       status, closed_by_source_id, reason, source_id
FROM assertion
WHERE status IN ('retracted', 'expired')
ORDER BY believed_until;

-- ------------------------------------------------------------
-- Q5. The current people-and-projects picture, as plain edges.
-- ------------------------------------------------------------
SELECT s.name AS subject, a.predicate,
       COALESCE(o.name, a.object_literal) AS object
FROM current_assertions a
JOIN entity s ON s.id = a.subject_id
LEFT JOIN entity o ON o.id = a.object_id
ORDER BY s.name, a.predicate;

-- ------------------------------------------------------------
-- Q6. Multi-hop traversal with only current beliefs:
--     everything reachable from a starting entity, up to 2 hops.
--     This is the graph part of the graph database;
--     the recursive CTE walks edges for you.
-- ------------------------------------------------------------
WITH RECURSIVE walk(entity_id, via, depth) AS (
  SELECT 'alice', NULL, 0
  UNION
  SELECT CASE WHEN a.subject_id = w.entity_id THEN a.object_id ELSE a.subject_id END,
         a.predicate,
         w.depth + 1
  FROM walk w
  JOIN current_assertions a
    ON a.subject_id = w.entity_id OR a.object_id = w.entity_id
  WHERE a.object_id IS NOT NULL
    AND w.depth < 2
)
SELECT DISTINCT depth, e.id, e.name, via
FROM walk
JOIN entity e ON e.id = walk.entity_id
ORDER BY depth, e.id;

-- ------------------------------------------------------------
-- Q7. Hygiene check: two live beliefs that assign different objects
--     to the same subject and predicate. A clean ledger prints nothing.
-- ------------------------------------------------------------
SELECT a1.id AS first, a2.id AS second,
       a1.subject_id, a1.predicate,
       COALESCE(a1.object_id, a1.object_literal) AS obj_1,
       COALESCE(a2.object_id, a2.object_literal) AS obj_2
FROM current_assertions a1
JOIN current_assertions a2
  ON  a1.subject_id = a2.subject_id
  AND a1.predicate  = a2.predicate
  AND a1.id < a2.id
  AND COALESCE(a1.object_id, a1.object_literal)
      <> COALESCE(a2.object_id, a2.object_literal)
LEFT JOIN policy p ON p.predicate = a1.predicate
WHERE COALESCE(p.multivalued, 0) = 0;

-- ------------------------------------------------------------
-- Q7b. Exact duplicate live beliefs. The unique index in schema.sql
--      prevents these from being written through kg.py; hand-written
--      SQL can still create them. Or just run: python3 kg.py check
-- ------------------------------------------------------------
SELECT subject_id, predicate,
       COALESCE(object_id, object_literal) AS object,
       GROUP_CONCAT(id) AS duplicate_ids
FROM current_assertions
GROUP BY subject_id, predicate,
         COALESCE(object_id, object_literal)
HAVING COUNT(*) > 1;

-- ------------------------------------------------------------
-- Q8. Claim strength: supporting vs disputing weight per live claim.
--     The originating citation counts as one implicit supporting vote.
--     strength = S / (S + D): 1.0 undisputed, 0.5 evenly split.
-- ------------------------------------------------------------
SELECT id, subject_id, predicate, object, believed_from,
       n_support, n_dispute, support_w, dispute_w, strength, last_dispute
FROM claim_strength
ORDER BY strength, believed_from;

-- ------------------------------------------------------------
-- Q9. Trajectory of one claim: when support and dispute arrived,
--     and the running balance after each event.
-- ------------------------------------------------------------
WITH events(seq, noted_at, stance, weight, note) AS (
  SELECT 0, a.believed_from, 'supports', 1.0,
         'originating citation (' || a.source_id || ')'
    FROM assertion a WHERE a.id = 'a-0008'
  UNION ALL
  SELECT 1, e.noted_at, e.stance, e.weight,
         COALESCE(e.reason, '') || ' [' || e.source_id || ']'
    FROM evidence e WHERE e.assertion_id = 'a-0008'
)
SELECT noted_at, stance, weight, note,
       ROUND(SUM(CASE WHEN stance = 'supports' THEN weight ELSE -weight END)
             OVER (ORDER BY noted_at, seq
                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 3) AS balance
FROM events
ORDER BY noted_at, seq;

-- ------------------------------------------------------------
-- Q10. Pending drafts: claims captured from chat, awaiting approval.
-- ------------------------------------------------------------
SELECT id, subject_id, predicate,
       COALESCE(object_id, object_literal) AS object,
       proposed_at, proposed_by, source_id, utterance
FROM draft
WHERE status = 'draft'
ORDER BY proposed_at, id;
