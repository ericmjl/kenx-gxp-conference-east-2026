-- ============================================================
-- Seed data: one running example that exercises all four change types,
-- plus drafts and evidence for the strength layer.
--
--   a-0001  gate is-a deadline        superseded  (relabeled -> trigger)
--   a-0002  gate due-on 2026-05-01    superseded  (value update)
--   a-0003  carol leads project-x     retracted   (was never true)
--   a-0004  bob member-of project-x   expired     (was true, then stopped)
--   a-0005  bob reports-to alice      expired
--   a-0006  alice leads project-x     current     (strength 1.0, corroborated)
--   a-0007  gate due-on 2026-06-01    expired     (closed by the relabeling)
--   a-0008  gate is-a trigger         current     (strength 0.75, disputed)
--   a-0009  gate triggers request-reviews  current
--   a-0010  gate triggers-at 2026-06-01    current
--
-- Drafts: d-0001 pending (bob member-of team-y), d-0002 rejected.
-- Retracted and expired rows store closed_by_source_id: the note that
-- justified closing them. Superseded rows leave it NULL; the replacement
-- row cites its own source.
-- ============================================================

INSERT INTO entity VALUES ('q3-submission-gate','Q3 submission gate','artifact','2026-01-03');
INSERT INTO entity VALUES ('project-x','Project X','project','2026-01-03');
INSERT INTO entity VALUES ('team-y','Team Y','project','2026-09-15');
INSERT INTO entity VALUES ('alice','Alice Chen','person','2026-01-03');
INSERT INTO entity VALUES ('bob','Bob Rivera','person','2026-01-03');
INSERT INTO entity VALUES ('carol','Carol Nakamura','person','2026-01-03');
INSERT INTO entity VALUES ('deadline','deadline','concept','2026-01-03');
INSERT INTO entity VALUES ('trigger','trigger','concept','2026-06-10');
INSERT INTO entity VALUES ('request-reviews','Request reviews','action','2026-06-10');

INSERT INTO source VALUES ('planning-2026-01-03','notes/planning/2026-01-03.md','Q3 planning (January)','2026-01-03');
INSERT INTO source VALUES ('org-read-2026-01-05','notes/planning/2026-01-05.md','Org chart read','2026-01-05');
INSERT INTO source VALUES ('standup-2026-01-08','notes/standups/2026-01-08.md','Standup corrections','2026-01-08');
INSERT INTO source VALUES ('schedule-2026-03-01','notes/planning/2026-03-01.md','Schedule update','2026-03-01');
INSERT INTO source VALUES ('retro-2026-06-10','notes/retros/2026-06-10.md','June retro: gate semantics','2026-06-10');
INSERT INTO source VALUES ('hr-2026-09-15','notes/admin/2026-09-15.md','Team moves','2026-09-15');
INSERT INTO source VALUES ('chat-2026-12-01','chats/2026-12-01-team-sync.md','Team sync chat','2026-12-01');
INSERT INTO source VALUES ('standup-2026-12-03','notes/standups/2026-12-03.md','Standup notes','2026-12-03');

-- Admission policy: which predicates need a human before they are believed.
-- multivalued = 1: many objects can be true (alice knows bob AND carol) —
-- such predicates never raise conflicts. Unlisted predicates default to
-- load-bearing + functional (fail safe). Edit rows to tune.
INSERT INTO policy VALUES ('attended','safe',1,NULL);
INSERT INTO policy VALUES ('member-of','safe',1,'cheap to correct, self-correcting');
INSERT INTO policy VALUES ('mentioned-in','safe',1,NULL);
INSERT INTO policy VALUES ('knows','safe',1,NULL);
INSERT INTO policy VALUES ('leads','load-bearing',0,'decides ownership and routing');
INSERT INTO policy VALUES ('is-a','load-bearing',0,'interpretive: deadline vs trigger class');
INSERT INTO policy VALUES ('reports-to','load-bearing',0,'org structure');
INSERT INTO policy VALUES ('due-on','load-bearing',0,'dates drive actions');
INSERT INTO policy VALUES ('triggers','load-bearing',0,NULL);
INSERT INTO policy VALUES ('triggers-at','load-bearing',0,NULL);

-- column order:
-- id, subject_id, predicate, object_id, object_literal,
-- believed_from, believed_until, valid_from, valid_until,
-- status, source_id, supersedes_id, closed_by_source_id, reason

INSERT INTO assertion VALUES
  ('a-0001','q3-submission-gate','is-a','deadline',NULL,
   '2026-01-03','2026-06-10','2026-01-03',NULL,
   'superseded','planning-2026-01-03',NULL,NULL,NULL),

  ('a-0002','q3-submission-gate','due-on',NULL,'2026-05-01',
   '2026-01-03','2026-03-01','2026-01-03',NULL,
   'superseded','planning-2026-01-03',NULL,NULL,NULL),

  ('a-0003','carol','leads','project-x',NULL,
   '2026-01-05','2026-01-08',NULL,NULL,
   'retracted','org-read-2026-01-05',NULL,'standup-2026-01-08',
   'misread the org chart; Alice leads Project X (see a-0006)'),

  ('a-0004','bob','member-of','project-x',NULL,
   '2026-01-05','2026-09-15',NULL,NULL,
   'expired','org-read-2026-01-05',NULL,'hr-2026-09-15',
   'Bob moved to another team'),

  ('a-0005','bob','reports-to','alice',NULL,
   '2026-01-05','2026-09-15',NULL,NULL,
   'expired','org-read-2026-01-05',NULL,'hr-2026-09-15',
   'Bob moved to another team'),

  ('a-0006','alice','leads','project-x',NULL,
   '2026-01-08',NULL,'2026-01-08',NULL,
   'current','standup-2026-01-08',NULL,NULL,NULL),

  ('a-0007','q3-submission-gate','due-on',NULL,'2026-06-01',
   '2026-03-01','2026-06-10','2026-03-01',NULL,
   'expired','schedule-2026-03-01','a-0002','retro-2026-06-10',
   'date moved from May to June; later closed when the gate was reclassified as a trigger (a-0008)'),

  ('a-0008','q3-submission-gate','is-a','trigger',NULL,
   '2026-06-10',NULL,'2026-06-10',NULL,
   'current','retro-2026-06-10','a-0001',NULL,
   'the gate fires an action on the date; nothing is actually due then — it is a trigger, not a deadline'),

  ('a-0009','q3-submission-gate','triggers','request-reviews',NULL,
   '2026-06-10',NULL,NULL,NULL,
   'current','retro-2026-06-10',NULL,NULL,NULL),

  ('a-0010','q3-submission-gate','triggers-at',NULL,'2026-06-01',
   '2026-06-10',NULL,NULL,NULL,
   'current','retro-2026-06-10',NULL,NULL,NULL);

-- Evidence: material support and dispute behind the live claims.
-- The originating citation of each claim is an implicit supporting vote
-- (weight 1.0) and is NOT repeated here.

INSERT INTO evidence VALUES
  ('e-0001','a-0008','schedule-2026-03-01','supports',0.5,'2026-06-10',
   'the June schedule update treated the date as firing an action, not a due date'),
  ('e-0002','a-0008','planning-2026-01-03','disputes',0.5,'2026-06-12',
   'January planning called the gate a deadline; worth re-checking with Alice'),
  ('e-0003','a-0006','schedule-2026-03-01','supports',0.5,'2026-03-01',
   'the March schedule lists Alice as Project X lead');

-- Drafts: claims captured from chat, awaiting (or past) a decision.
-- A draft is not a belief; approval creates the assertion, and belief
-- time starts at approval.

INSERT INTO draft VALUES
  ('d-0001','bob','member-of','team-y',NULL,
   '2026-12-01','chat-agent',
   'Bob: "I''m on Team Y now — same review loop, different crew."',
   'chat-2026-12-01','draft',NULL,NULL,NULL,NULL),
  ('d-0002','carol','leads','project-x',NULL,
   '2026-12-01','chat-agent',
   'Org chart screenshot shows Carol over Project X',
   'chat-2026-12-01','rejected','2026-12-02',
   'carol-leads was already retracted as a-0003 (misread org chart)',NULL,NULL),
  ('d-0003','q3-submission-gate','is-a','deadline',NULL,
   '2026-12-04','chat-agent',
   'Stale planning note calls the Q3 gate a hard deadline',
   'chat-2026-12-01','draft',NULL,NULL,NULL,'a-0008');

-- A second independent source mentioning the d-0001 claim:
-- one more mention and the draft promotes itself (lazy consensus).
INSERT INTO corroboration VALUES ('d-0001','standup-2026-12-03','2026-12-03');
