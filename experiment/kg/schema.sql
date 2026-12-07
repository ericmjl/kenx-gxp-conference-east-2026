-- ============================================================
-- belief-graph schema: an append-only ledger of assertions
--
-- Two clocks:
--   belief time = when WE held the belief    (believed_from / believed_until)
--   world time  = when it was true OUT THERE (valid_from   / valid_until)
--
-- Rules:
--   Never UPDATE or DELETE an assertion row, except to close it out
--   (set believed_until, status, and closed_by_source_id). That closing
--   edit is itself history.
--   Entity ids are stable slugs and never get renamed, so a relabeled
--   idea ("deadline" -> "trigger") keeps pointing at the same node.
-- ============================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS entity (
  id         TEXT PRIMARY KEY,   -- stable slug: e.g. 'q3-submission-gate'
  name       TEXT NOT NULL,      -- human-readable label
  kind       TEXT,               -- free hint: person / project / artifact / concept / action
  created_at TEXT NOT NULL       -- belief time: when this entity entered our world
);

CREATE TABLE IF NOT EXISTS source (
  id    TEXT PRIMARY KEY,       -- stable note id, e.g. 'retro-2026-06-10'
  path  TEXT,                   -- file path of the note in your vault
  title TEXT,
  date  TEXT                    -- the note's own date
);

CREATE TABLE IF NOT EXISTS assertion (
  id              TEXT PRIMARY KEY,            -- 'a-0001'
  subject_id      TEXT NOT NULL REFERENCES entity(id),
  predicate       TEXT NOT NULL,               -- 'is-a', 'leads', 'member-of', 'due-on', 'triggers', ...
  object_id       TEXT REFERENCES entity(id),  -- set when the object is another entity
  object_literal  TEXT,                        -- set when the object is a plain value (a date, number, string)

  -- belief time
  believed_from   TEXT NOT NULL,               -- when we started believing it
  believed_until  TEXT,                        -- NULL = we still believe it

  -- world time
  valid_from      TEXT,                        -- when it started holding in the world
  valid_until     TEXT,                        -- when it stopped holding in the world

  status          TEXT NOT NULL,

  source_id       TEXT NOT NULL REFERENCES source(id),  -- the note this came from
  supersedes_id   TEXT REFERENCES assertion(id),        -- set on the NEWER row; points at the row it replaces
  closed_by_source_id TEXT REFERENCES source(id),       -- closing citation: the note that justified a
                                                        -- retraction or expiry. Superseded rows leave it
                                                        -- NULL; their replacement cites its own source.
  quote           TEXT,                         -- verbatim sentence the claim came from (provenance)
  reason          TEXT,                         -- why it changed, in your own words

  -- table-level checks (must come after all columns in SQLite)
  CHECK (status IN ('current','superseded','retracted','expired')),
  CHECK (status != 'current' OR believed_until IS NULL),
  CHECK (object_id IS NOT NULL OR object_literal IS NOT NULL),
  CHECK (believed_from GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  CHECK (believed_until IS NULL OR believed_until GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  CHECK (valid_from IS NULL OR valid_from GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  CHECK (valid_until IS NULL OR valid_until GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
);

CREATE INDEX IF NOT EXISTS ix_assertion_subject ON assertion(subject_id);
CREATE INDEX IF NOT EXISTS ix_assertion_object  ON assertion(object_id);
CREATE INDEX IF NOT EXISTS ix_assertion_status  ON assertion(status);
CREATE INDEX IF NOT EXISTS ix_assertion_pred    ON assertion(predicate);

-- At most one live belief per (subject, predicate, object) triple.
-- A duplicate assert through kg.py exits and names the row to supersede.
-- Contradictions (same subject + predicate, different object) stay allowed;
-- `python3 kg.py check` reports them.
CREATE UNIQUE INDEX IF NOT EXISTS ix_unique_current_triple
  ON assertion(subject_id, predicate,
               COALESCE(object_id, ''), COALESCE(object_literal, ''))
  WHERE status = 'current';

-- The everyday read: what we believe right now.
CREATE VIEW IF NOT EXISTS current_assertions AS
  SELECT * FROM assertion WHERE status = 'current';

-- The audit trail: every change of mind, old row joined to its replacement.
CREATE VIEW IF NOT EXISTS belief_changes AS
  SELECT new.id              AS new_id,
         old.id              AS old_id,
         old.subject_id,
         old.predicate,
         old.object_id       AS old_object,
         new.object_id       AS new_object,
         old.object_literal  AS old_literal,
         new.object_literal  AS new_literal,
         old.status          AS old_status,
         new.status          AS new_status,
         new.believed_from   AS changed_at,
         new.source_id,
         COALESCE(new.reason, old.reason) AS reason
  FROM assertion old
  JOIN assertion new ON new.supersedes_id = old.id;

-- ============================================================
-- Drafts: claims captured from chats or notes, awaiting approval.
-- A draft is NOT a belief. It becomes one only when the owner approves,
-- and belief time starts at approval, not at proposal time.
-- ============================================================

CREATE TABLE IF NOT EXISTS draft (
  id             TEXT PRIMARY KEY,            -- 'd-0001'
  subject_id     TEXT NOT NULL REFERENCES entity(id),
  predicate      TEXT NOT NULL,
  object_id      TEXT REFERENCES entity(id),
  object_literal TEXT,
  proposed_at    TEXT NOT NULL,               -- when the chat produced it
  proposed_by    TEXT NOT NULL,               -- 'user' or the agent's name
  utterance      TEXT,                        -- the exact quote that produced it
  source_id      TEXT NOT NULL REFERENCES source(id), -- the chat/note it came from
  status         TEXT NOT NULL,
  decided_at     TEXT,
  decided_reason TEXT,
  assertion_id   TEXT REFERENCES assertion(id),        -- set on approval
  conflicts_with TEXT REFERENCES assertion(id),        -- current belief this contradicts, if any
  CHECK (object_id IS NOT NULL OR object_literal IS NOT NULL),
  CHECK (status IN ('draft','approved','rejected','lapsed')),
  CHECK (status = 'draft' OR decided_at IS NOT NULL),
  CHECK (status != 'approved' OR assertion_id IS NOT NULL)
);

-- ============================================================
-- Evidence: material supporting or disputing a claim.
-- Evidence informs decisions; it never changes belief status by itself.
-- The claim's originating citation (source_id on the assertion) counts
-- as an implicit supporting vote with weight 1.0.
-- ============================================================

CREATE TABLE IF NOT EXISTS evidence (
  id           TEXT PRIMARY KEY,              -- 'e-0001'
  assertion_id TEXT NOT NULL REFERENCES assertion(id),
  source_id    TEXT NOT NULL REFERENCES source(id),
  stance       TEXT NOT NULL CHECK (stance IN ('supports','disputes')),
  weight       REAL NOT NULL DEFAULT 1.0 CHECK (weight > 0),  -- <1 weak/hearsay, >1 authoritative
  noted_at     TEXT NOT NULL,                 -- when this evidence surfaced
  reason       TEXT
);

CREATE INDEX IF NOT EXISTS ix_evidence_assertion ON evidence(assertion_id);
CREATE INDEX IF NOT EXISTS ix_draft_status ON draft(status);

-- ============================================================
-- Admission policy: which predicates need a human before they are
-- believed. Tiers:
--   safe         agent claims auto-admit when they conflict with nothing
--   load-bearing agent claims wait as drafts for review
-- Predicates NOT listed here default to load-bearing (fail safe).
-- The owner edits rows to tune the policy — no migrations.
-- ============================================================

CREATE TABLE IF NOT EXISTS policy (
  predicate   TEXT PRIMARY KEY,
  tier        TEXT NOT NULL CHECK (tier IN ('safe','load-bearing')),
  multivalued INTEGER NOT NULL DEFAULT 0,  -- 1: many objects can be true (never conflicts)
  note        TEXT
);

-- Independent second mentions of a pending draft. Enough of them with no
-- dispute promotes the draft (lazy consensus); see kg.py sweep.
CREATE TABLE IF NOT EXISTS corroboration (
  draft_id  TEXT NOT NULL REFERENCES draft(id),
  source_id TEXT NOT NULL REFERENCES source(id),
  noted_at  TEXT NOT NULL,
  UNIQUE (draft_id, source_id)
);

-- Strength of each live claim, from the evidence table.
-- strength = S / (S + D): 1.0 when undisputed, 0.5 when evenly split.
CREATE VIEW IF NOT EXISTS claim_strength AS
SELECT a.id,
       a.subject_id,
       a.predicate,
       COALESCE(a.object_id, a.object_literal) AS object,
       a.believed_from,
       1.0 + COALESCE(SUM(CASE WHEN e.stance = 'supports' THEN e.weight END), 0) AS support_w,
       COALESCE(SUM(CASE WHEN e.stance = 'disputes'  THEN e.weight END), 0)      AS dispute_w,
       1 + COUNT(CASE WHEN e.stance = 'supports' THEN e.id END) AS n_support,
       COUNT(CASE WHEN e.stance = 'disputes'  THEN e.id END)    AS n_dispute,
       MAX(CASE WHEN e.stance = 'disputes' THEN e.noted_at END) AS last_dispute,
       ROUND((1.0 + COALESCE(SUM(CASE WHEN e.stance = 'supports' THEN e.weight END), 0))
             / (1.0 + COALESCE(SUM(CASE WHEN e.stance = 'supports' THEN e.weight END), 0)
                    + COALESCE(SUM(CASE WHEN e.stance = 'disputes'  THEN e.weight END), 0)), 3) AS strength
FROM assertion a
LEFT JOIN evidence e ON e.assertion_id = a.id
WHERE a.status = 'current'
GROUP BY a.id;

-- Schema version, for future migrations (check: PRAGMA user_version;)
-- History: 1 = initial; 2 = policy/corroboration tables, draft.conflicts_with,
--          'lapsed' draft status; 3 = policy.multivalued (multi-object predicates
--          never raise conflicts); 4 = assertion.quote (verbatim provenance on every
--          belief). Rebuild from schema.sql + seed.sql.
PRAGMA user_version = 4;
