#!/usr/bin/env python3
"""belief-graph ledger helper (standard library only, no installs needed).

The ledger is a SQLite file holding assertions (see schema.sql).
This script is the small write API so you never hand-write INSERT or
UPDATE for everyday use. Read queries live in queries.sql.

Examples
--------
  python3 kg.py add-entity alice "Alice Chen" --kind person
  python3 kg.py add-source retro-2026-06-10 notes/retros/2026-06-10.md --title "June retro" --date 2026-06-10

  python3 kg.py assert alice knows bob --source standup-2026-06-10
  python3 kg.py assert gate due-on 2026-05-01 --literal --source planning-2026-01-03

  python3 kg.py supersede a-0002 --literal 2026-06-01 --source schedule-2026-03-01 --reason "date moved"
  python3 kg.py supersede a-0001 --predicate is-a --object trigger --source retro-2026-06-10 --reason "it gates an action"
  python3 kg.py retract   a-0003 --source standup-2026-01-08 --reason "misread the org chart"
  python3 kg.py expire    a-0005 --source hr-2026-09-15 --reason "Bob moved teams"

  python3 kg.py current q3-submission-gate
  python3 kg.py asof 2026-04-01
  python3 kg.py timeline q3-submission-gate
  python3 kg.py changes

  # drafts: claims captured from chat, awaiting approval
  python3 kg.py draft bob member-of team-y --source chat-2026-12-01 --by chat-agent --quote "..."
  python3 kg.py drafts            # pending proposals
  python3 kg.py approve d-0001    # belief starts at approval time
  python3 kg.py reject d-0002 --reason "..."

  # policy-aware capture (the normal path for chat claims)
  python3 kg.py intake bob member-of team-y --source chat-2026-12-01 --by chat-agent
  python3 kg.py sweep             # lazy-consensus promotions, lapse stale drafts
  python3 kg.py review            # the digest: only what needs a human

  # evidence and claim strength
  python3 kg.py add-evidence a-0008 disputes --source planning-2026-01-03 --weight 0.5 --reason "..."
  python3 kg.py strength [subject]   # weakest claims first
  python3 kg.py trajectory a-0008    # running support-vs-dispute balance over time

  python3 kg.py check
"""

import argparse
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "kg.db"

CLOSED_STATUSES = ("superseded", "retracted", "expired")

# column order used by every INSERT below
COLS = ("id, subject_id, predicate, object_id, object_literal, "
        "believed_from, believed_until, valid_from, valid_until, "
        "status, source_id, supersedes_id, closed_by_source_id, quote, reason")


def connect():
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    con.row_factory = sqlite3.Row
    return con


def today():
    return date.today().isoformat()


def iso_date(value):
    """Validate a date string and return it normalized as YYYY-MM-DD."""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        sys.exit(f"invalid date '{value}' — use YYYY-MM-DD, for example 2026-03-01")


def next_id(con, table="assertion", prefix="a"):
    row = con.execute(
        f"SELECT MAX(CAST(SUBSTR(id, {len(prefix) + 2}) AS INTEGER)) AS n"
        f" FROM {table} WHERE id LIKE ?", (f"{prefix}-%",)
    ).fetchone()
    return f"{prefix}-{(row['n'] or 0) + 1:04d}"


def print_rows(rows):
    if not rows:
        print("(no rows)")
        return
    cols = rows[0].keys()
    widths = {c: max([len(c)] + [len(str(r[c])) for r in rows]) for c in cols}
    print("  ".join(c.ljust(widths[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r[c]).ljust(widths[c]) for c in cols))


def require_entity(con, entity_id):
    if con.execute("SELECT 1 FROM entity WHERE id = ?", (entity_id,)).fetchone() is None:
        sys.exit(f"unknown entity '{entity_id}' — add it first: python3 kg.py add-entity {entity_id} '<name>'")


def require_source(con, source_id):
    if con.execute("SELECT 1 FROM source WHERE id = ?", (source_id,)).fetchone() is None:
        sys.exit(f"unknown source '{source_id}' — add it first: python3 kg.py add-source {source_id} <path>")


def find_conflict(con, subject, predicate, object_id, object_literal):
    """Return (duplicate, clash) among current beliefs for a proposed claim.

    Multi-valued predicates (policy.multivalued = 1) never clash — many
    different objects can be true at once (alice knows bob AND carol).
    """
    dup = con.execute(
        "SELECT id FROM current_assertions"
        " WHERE subject_id = ? AND predicate = ?"
        "   AND COALESCE(object_id, '') = ? AND COALESCE(object_literal, '') = ?",
        (subject, predicate, object_id or '', object_literal or '')).fetchone()
    mv = con.execute(
        "SELECT multivalued FROM policy WHERE predicate = ?", (predicate,)).fetchone()
    if mv is not None and mv["multivalued"]:
        return dup, None
    clash = con.execute(
        "SELECT id FROM current_assertions WHERE subject_id = ? AND predicate = ?",
        (subject, predicate)).fetchone()
    return dup, clash


def policy_tier(con, predicate):
    """'safe' or 'load-bearing'. Unlisted predicates fail safe: review."""
    row = con.execute("SELECT tier FROM policy WHERE predicate = ?", (predicate,)).fetchone()
    return row["tier"] if row else "load-bearing"


def pending_same_triple(con, subject, predicate, object_id, object_literal):
    return con.execute(
        "SELECT * FROM draft WHERE status = 'draft'"
        " AND subject_id = ? AND predicate = ?"
        " AND COALESCE(object_id,'') = ? AND COALESCE(object_literal,'') = ?",
        (subject, predicate, object_id or '', object_literal or '')).fetchone()


def draft_source_count(con, draft_id):
    row = con.execute(
        "SELECT COUNT(DISTINCT source_id) AS n FROM ("
        " SELECT source_id FROM draft WHERE id = ?"
        " UNION SELECT source_id FROM corroboration WHERE draft_id = ?)",
        (draft_id, draft_id)).fetchone()
    return row["n"]


def record_assertion(con, subject, predicate, object_id, object_literal,
                     believed_from, source_id, reason,
                     valid_from=None, supersedes_id=None, quote=None):
    """Insert one current assertion; caller handles conflicts and commit."""
    aid = next_id(con)
    con.execute(
        f"INSERT INTO assertion ({COLS})"
        " VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, 'current', ?, ?, NULL, ?, ?)",
        (aid, subject, predicate, object_id, object_literal,
         believed_from, valid_from, source_id, supersedes_id, quote, reason))
    return aid


def mark_ladybug_stale():
    """Flag the Ladybug projection as outdated so readers can re-sync."""
    Path(DB_PATH).with_name("ladybug").mkdir(exist_ok=True)
    (Path(DB_PATH).parent / "ladybug" / "STALE").write_text(today())


def ladybug_is_stale():
    return (Path(DB_PATH).parent / "ladybug" / "STALE").exists()


def auto_sync_ladybug():
    """Rebuild the Ladybug projection after write batches (best effort, quiet)."""
    if not ladybug_is_stale():
        return
    try:
        from llamabot.components.graphstore import (
            Entity, Relation, ExtractedGraph, LadybugGraphStore)
    except ImportError:
        return  # no ladybug installed; the ledger is still ground truth
    try:
        con = connect()
        ents = con.execute("SELECT id, name, kind FROM entity").fetchall()
        cur = con.execute(
            "SELECT id, subject_id, predicate, object_id, object_literal, believed_from, quote"
            " FROM current_assertions").fetchall()
        strength = {r["id"]: r["strength"]
                    for r in con.execute("SELECT id, strength FROM claim_strength")}
        con.close()
        store = LadybugGraphStore(graph_name="belief",
                                  storage_path=Path(__file__).resolve().parent / "ladybug")
        store.reset()
        entities, relations = [], []
        for e in ents:
            entities.append(Entity(name=e["id"], label=(e["kind"] or "thing").capitalize(),
                                   properties={"display_name": e["name"]}))
        for r in cur:
            target = r["object_id"] or f"literal:{r['object_literal']}"
            if r["object_id"] is None:
                entities.append(Entity(name=target, label="Value", properties={"value": r["object_literal"]}))
            relations.append(Relation(
                source=r["subject_id"], relation=r["predicate"], target=target,
                properties={"assertion_id": r["id"], "believed_from": r["believed_from"],
                            "strength": strength.get(r["id"], 1.0), "quote": r["quote"] or ""}))
        store.append(ExtractedGraph(entities=entities, relations=relations))
        store.close()
        (Path(DB_PATH).parent / "ladybug" / "STALE").unlink(missing_ok=True)
    except Exception as exc:  # never block a ledger write because the index failed
        print(f"note: ladybug re-sync failed ({exc}); run sync-ladybug later", file=sys.stderr)


def promote_draft(con, d, decided_reason, valid_from=None):
    """Turn a pending draft into a believed assertion. Belief starts today."""
    decided = today()
    aid = record_assertion(con, d["subject_id"], d["predicate"], d["object_id"],
                           d["object_literal"], decided, d["source_id"],
                           decided_reason, valid_from=valid_from, quote=d["utterance"])
    con.execute(
        "UPDATE draft SET status = 'approved', decided_at = ?, decided_reason = ?,"
        " assertion_id = ? WHERE id = ?", (decided, decided_reason, aid, d["id"]))
    return aid


# ---------------------------------------------------------------- writes

def cmd_add_entity(a):
    con = connect()
    con.execute("INSERT INTO entity (id, name, kind, created_at) VALUES (?, ?, ?, ?)",
                (a.id, a.name, a.kind, iso_date(a.date) if a.date else today()))
    con.commit()
    print(f"entity {a.id} added")


def cmd_add_source(a):
    con = connect()
    existing = con.execute("SELECT id FROM source WHERE id = ? OR (path IS NOT NULL AND path = ?)",
                           (a.id, a.path)).fetchone()
    if existing is not None:
        print(f"source already registered as {existing['id']} — reusing it (idempotent)")
        return
    con.execute("INSERT INTO source (id, path, title, date) VALUES (?, ?, ?, ?)",
                (a.id, a.path, a.title, iso_date(a.date) if a.date else None))
    con.commit()
    print(f"source {a.id} added")


def cmd_assert(a):
    con = connect()
    require_entity(con, a.subject)
    require_source(con, a.source)
    if not a.literal:
        require_entity(con, a.object)
    believed_from = iso_date(a.believed_from) if a.believed_from else today()
    valid_from = iso_date(a.valid_from) if a.valid_from else None
    object_id = None if a.literal else a.object
    object_literal = a.object if a.literal else None

    dup, clash = find_conflict(con, a.subject, a.predicate, object_id, object_literal)
    if dup is not None:
        sys.exit(f"'{a.subject} {a.predicate} {a.object}' is already current as {dup['id']}"
                 f" — supersede it instead: python3 kg.py supersede {dup['id']} --source <note-id> ...")
    if clash is not None:
        print(f"WARNING: {clash['id']} already states {a.subject} {a.predicate} with a"
              f" different object. Recording both — resolve the contradiction with"
              f" retract/supersede, then run: python3 kg.py check")

    aid = record_assertion(con, a.subject, a.predicate, object_id, object_literal,
                           believed_from, a.source, a.reason, valid_from=valid_from,
                           quote=a.quote)
    con.commit()
    mark_ladybug_stale(); auto_sync_ladybug()
    print(f"inserted {aid}: {a.subject} {a.predicate} {a.object}")


def cmd_supersede(a):
    con = connect()
    old = con.execute("SELECT * FROM assertion WHERE id = ?", (a.id,)).fetchone()
    if old is None:
        sys.exit(f"no such assertion: {a.id}")
    if old["believed_until"] is not None:
        sys.exit(f"{a.id} is already closed (status={old['status']})")
    require_source(con, a.source)
    close = iso_date(a.on) if a.on else today()
    valid_from = iso_date(a.valid_from) if a.valid_from else None

    predicate = a.predicate or old["predicate"]
    if a.literal is not None:
        object_id, object_literal = None, a.literal
    elif a.object is not None:
        require_entity(con, a.object)
        object_id, object_literal = a.object, None
    else:
        object_id, object_literal = old["object_id"], old["object_literal"]

    aid = next_id(con)
    con.execute("UPDATE assertion SET believed_until = ?, status = 'superseded'"
                " WHERE id = ? AND believed_until IS NULL", (close, a.id))
    con.execute(
        f"INSERT INTO assertion ({COLS}) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, 'current', ?, ?, NULL, ?, ?)",
        (aid, old["subject_id"], predicate, object_id, object_literal,
         close, valid_from, a.source, a.id, a.quote, a.reason))
    con.commit()
    mark_ladybug_stale(); auto_sync_ladybug()
    print(f"{a.id} superseded by {aid} on {close}")


def close_out(a, status):
    con = connect()
    require_source(con, a.source)   # the closing citation gets stored, not discarded
    closed_on = iso_date(a.on) if a.on else today()
    cur = con.execute(
        "UPDATE assertion SET believed_until = ?, status = ?, closed_by_source_id = ?"
        " WHERE id = ? AND believed_until IS NULL",
        (closed_on, status, a.source, a.id))
    if cur.rowcount == 0:
        sys.exit(f"could not close {a.id}: not found, or already closed")
    con.execute("UPDATE assertion SET reason = COALESCE(?, reason) WHERE id = ?", (a.reason, a.id))
    con.commit()
    mark_ladybug_stale(); auto_sync_ladybug()
    print(f"{a.id} marked {status} on {closed_on} (closing citation: {a.source})")


def cmd_retract(a):
    close_out(a, "retracted")


def cmd_expire(a):
    close_out(a, "expired")


# ---------------------------------------------------------------- reads

def cmd_current(a):
    con = connect()
    rows = con.execute(
        "SELECT predicate, COALESCE(object_id, object_literal) AS object,"
        "       believed_from AS since, source_id"
        " FROM current_assertions WHERE subject_id = ? ORDER BY believed_from",
        (a.subject,)).fetchall()
    print_rows(rows)


def cmd_asof(a):
    con = connect()
    d = iso_date(a.date)
    rows = con.execute(
        "SELECT id, subject_id, predicate, COALESCE(object_id, object_literal) AS object"
        " FROM assertion"
        " WHERE ? >= believed_from AND (believed_until IS NULL OR believed_until > ?)"
        " ORDER BY believed_from",
        (d, d)).fetchall()
    print(f"beliefs held on {d}:")
    print_rows(rows)


def cmd_timeline(a):
    con = connect()
    rows = con.execute(
        "SELECT believed_from, believed_until, status, predicate,"
        "       COALESCE(object_id, object_literal) AS object, source_id,"
        "       closed_by_source_id, quote, reason"
        " FROM assertion"
        " WHERE subject_id = ? OR object_id = ?"
        " ORDER BY believed_from, id",
        (a.subject, a.subject)).fetchall()
    print_rows(rows)


def cmd_changes(a):
    con = connect()
    rows = con.execute(
        "SELECT changed_at, old_id, subject_id, predicate,"
        "       COALESCE(old_object, old_literal) AS was,"
        "       COALESCE(new_object, new_literal) AS now_is,"
        "       reason FROM belief_changes ORDER BY changed_at").fetchall()
    print_rows(rows)
    rows = con.execute(
        "SELECT believed_until AS ended_on, id, subject_id, predicate,"
        "       COALESCE(object_id, object_literal) AS object, status,"
        "       closed_by_source_id, reason"
        " FROM assertion WHERE status IN ('retracted','expired')"
        " ORDER BY believed_until").fetchall()
    print_rows(rows)


def cmd_check(a):
    """Report contradictions and duplicate live beliefs (both should be none)."""
    con = connect()
    clean = True
    rows = con.execute(
        "SELECT a1.id AS first, a2.id AS second, a1.subject_id, a1.predicate,"
        "       COALESCE(a1.object_id, a1.object_literal) AS obj_1,"
        "       COALESCE(a2.object_id, a2.object_literal) AS obj_2"
        " FROM current_assertions a1"
        " JOIN current_assertions a2"
        "   ON  a1.subject_id = a2.subject_id"
        "   AND a1.predicate  = a2.predicate"
        "   AND a1.id < a2.id"
        "   AND COALESCE(a1.object_id, a1.object_literal)"
        "       <> COALESCE(a2.object_id, a2.object_literal)"
        " LEFT JOIN policy p ON p.predicate = a1.predicate"
        " WHERE COALESCE(p.multivalued, 0) = 0").fetchall()
    if rows:
        clean = False
        print("contradictions (same subject + predicate, different objects, both current):")
        print_rows(rows)
    else:
        print("contradictions: none")
    rows = con.execute(
        "SELECT subject_id, predicate,"
        "       COALESCE(object_id, object_literal) AS object,"
        "       GROUP_CONCAT(id) AS duplicate_ids"
        " FROM current_assertions"
        " GROUP BY subject_id, predicate, COALESCE(object_id, ''), COALESCE(object_literal, '')"
        " HAVING COUNT(*) > 1").fetchall()
    if rows:
        clean = False
        print("duplicate live beliefs (same subject + predicate + object):")
        print_rows(rows)
    else:
        print("duplicates: none")
    if clean:
        print("ledger is clean")


# ---------------------------------------------------------------- drafts

def cmd_draft(a):
    """Record a proposed claim from a chat or note; it is not a belief yet."""
    con = connect()
    require_entity(con, a.subject)
    require_source(con, a.source)
    if not a.literal:
        require_entity(con, a.object)
    did = next_id(con, "draft", "d")
    con.execute(
        "INSERT INTO draft (id, subject_id, predicate, object_id, object_literal,"
        " proposed_at, proposed_by, utterance, source_id, status)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')",
        (did, a.subject, a.predicate,
         None if a.literal else a.object,
         a.object if a.literal else None,
         iso_date(a.on) if a.on else today(),
         a.by, a.quote, a.source))
    con.commit()
    print(f"draft {did} recorded: {a.subject} {a.predicate} {a.object} (by {a.by}) —"
          f" awaiting approval")


def cmd_drafts(a):
    con = connect()
    where = "" if a.all else " WHERE status = 'draft'"
    rows = con.execute(
        "SELECT id, status, subject_id, predicate,"
        "       COALESCE(object_id, object_literal) AS object,"
        "       proposed_at, proposed_by, source_id"
        " FROM draft" + where + " ORDER BY proposed_at, id").fetchall()
    print_rows(rows)


def cmd_approve(a):
    con = connect()
    failures = 0
    for draft_id in a.ids:
        d = con.execute("SELECT * FROM draft WHERE id = ?", (draft_id,)).fetchone()
        if d is None:
            print(f"skip {draft_id}: no such draft"); failures += 1; continue
        if d["status"] != "draft":
            print(f"skip {draft_id}: already {d['status']}"); failures += 1; continue
        dup, clash = find_conflict(con, d["subject_id"], d["predicate"],
                                   d["object_id"], d["object_literal"])
        if dup is not None:
            print(f"skip {draft_id}: already current as {dup['id']} — reject it instead")
            failures += 1
            continue
        aid = promote_draft(con, d, a.reason or "approved manually",
                            iso_date(a.valid_from) if a.valid_from else None)
        print(f"{draft_id} approved as {aid} (believed from {today()})")
        if clash is not None:
            print(f"  WARNING: {clash['id']} states {d['subject_id']} {d['predicate']}"
                  f" differently — run: python3 kg.py check")
    con.commit()
    mark_ladybug_stale(); auto_sync_ladybug()
    if failures:
        sys.exit(1)


def cmd_reject(a):
    con = connect()
    failures = 0
    for draft_id in a.ids:
        d = con.execute("SELECT * FROM draft WHERE id = ?", (draft_id,)).fetchone()
        if d is None:
            print(f"skip {draft_id}: no such draft"); failures += 1; continue
        if d["status"] != "draft":
            print(f"skip {draft_id}: already {d['status']}"); failures += 1; continue
        con.execute(
            "UPDATE draft SET status = 'rejected', decided_at = ?, decided_reason = ?"
            " WHERE id = ?", (today(), a.reason, draft_id))
        print(f"{draft_id} rejected on {today()}")
    con.commit()
    mark_ladybug_stale(); auto_sync_ladybug()
    if failures:
        sys.exit(1)


# ---------------------------------------------------------------- evidence & strength

def cmd_add_evidence(a):
    con = connect()
    row = con.execute("SELECT id FROM assertion WHERE id = ?", (a.id,)).fetchone()
    if row is None:
        sys.exit(f"no such assertion: {a.id}")
    require_source(con, a.source)
    eid = next_id(con, "evidence", "e")
    con.execute(
        "INSERT INTO evidence (id, assertion_id, source_id, stance, weight, noted_at, reason)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (eid, a.id, a.source, a.stance, a.weight,
         iso_date(a.noted_at) if a.noted_at else today(), a.reason))
    con.commit()
    print(f"evidence {eid}: {a.stance} {a.id} (weight {a.weight})")


def cmd_strength(a):
    con = connect()
    cols = ("id, subject_id, predicate, object, believed_from,"
            " n_support, n_dispute, support_w, dispute_w, strength, last_dispute")
    if a.subject:
        rows = con.execute(
            f"SELECT {cols} FROM claim_strength WHERE subject_id = ?"
            " ORDER BY strength, believed_from", (a.subject,)).fetchall()
    else:
        rows = con.execute(
            f"SELECT {cols} FROM claim_strength ORDER BY strength, believed_from").fetchall()
    print_rows(rows)


def cmd_trajectory(a):
    con = connect()
    claim = con.execute(
        "SELECT subject_id, predicate, COALESCE(object_id, object_literal) AS object, status"
        " FROM assertion WHERE id = ?", (a.id,)).fetchone()
    if claim is None:
        sys.exit(f"no such assertion: {a.id}")
    print(f"trajectory of {a.id}: {claim['subject_id']} {claim['predicate']}"
          f" {claim['object']} [{claim['status']}]")
    rows = con.execute(
        "WITH events(seq, noted_at, stance, weight, note) AS ("
        "  SELECT 0, a.believed_from, 'supports', 1.0,"
        "         'originating citation (' || a.source_id || ')'"
        "    FROM assertion a WHERE a.id = ?"
        "  UNION ALL"
        "  SELECT 1, e.noted_at, e.stance, e.weight,"
        "         COALESCE(e.reason, '') || ' [' || e.source_id || ']'"
        "    FROM evidence e WHERE e.assertion_id = ?"
        ")"
        "SELECT noted_at, stance, weight, note,"
        "       ROUND(SUM(CASE WHEN stance = 'supports' THEN weight ELSE -weight END)"
        "             OVER (ORDER BY noted_at, seq"
        "                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 3) AS balance"
        " FROM events ORDER BY noted_at, seq", (a.id, a.id)).fetchall()
    print_rows(rows)


# ---------------------------------------------------------------- intake policy

def cmd_intake(a):
    """Policy-aware capture: the normal path for claims from chats and notes."""
    con = connect()
    require_entity(con, a.subject)
    require_source(con, a.source)
    if not a.literal:
        require_entity(con, a.object)
    object_id = None if a.literal else a.object
    object_literal = a.object if a.literal else None
    tier = policy_tier(con, a.predicate)
    claimed_on = iso_date(a.on) if a.on else today()

    dup, clash = find_conflict(con, a.subject, a.predicate, object_id, object_literal)
    if dup is not None:
        print(f"skip: already believed as {dup['id']} (novelty filter)")
        return

    if a.by == "user":
        # The owner's own verbatim statement: transcription, never review.
        if clash is not None:
            con.execute(
                "UPDATE assertion SET believed_until = ?, status = 'superseded',"
                " closed_by_source_id = ? WHERE id = ? AND believed_until IS NULL",
                (claimed_on, a.source, clash["id"]))
            aid = record_assertion(
                con, a.subject, a.predicate, object_id, object_literal,
                claimed_on, a.source,
                f"owner stated the contrary verbatim via {a.source}",
                supersedes_id=clash["id"], quote=a.quote)
            con.commit()
            mark_ladybug_stale(); auto_sync_ladybug()
            print(f"believed (verbatim): {aid} — supersedes {clash['id']}:"
                  f" the owner said otherwise on {claimed_on}")
        else:
            aid = record_assertion(
                con, a.subject, a.predicate, object_id, object_literal,
                claimed_on, a.source, f"verbatim from owner via {a.source}",
                quote=a.quote)
            con.commit()
            mark_ladybug_stale(); auto_sync_ladybug()
            print(f"believed (verbatim): {aid}: {a.subject} {a.predicate} {a.object}")
        return

    # Agent-claimed: policy decides whether a human needs to see this.
    if clash is not None:
        did = next_id(con, "draft", "d")
        con.execute(
            "INSERT INTO draft (id, subject_id, predicate, object_id, object_literal,"
            " proposed_at, proposed_by, utterance, source_id, status, conflicts_with)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?)",
            (did, a.subject, a.predicate, object_id, object_literal,
             claimed_on, a.by, a.quote, a.source, clash["id"]))
        con.commit()
        print(f"queued for review (CONFLICT with {clash['id']}): draft {did}:"
              f" {a.subject} {a.predicate} {a.object}")
        return

    pend = pending_same_triple(con, a.subject, a.predicate, object_id, object_literal)
    if pend is not None:
        if pend["source_id"] == a.source:
            print(f"repeat mention of pending draft {pend['id']} from the same source — ignored")
            return
        con.execute(
            "INSERT OR IGNORE INTO corroboration (draft_id, source_id, noted_at)"
            " VALUES (?, ?, ?)", (pend["id"], a.source, claimed_on))
        n = draft_source_count(con, pend["id"])
        if n >= 2:
            aid = promote_draft(con, pend, f"lazy consensus: {n} independent sources, no disputes")
            con.commit()
            mark_ladybug_stale(); auto_sync_ladybug()
            print(f"lazy consensus: draft {pend['id']} promoted to {aid} ({n} independent sources)")
        else:
            con.commit()
            print(f"corroboration recorded on draft {pend['id']} ({n} independent sources) — still pending")
        return

    if tier == "safe":
        aid = record_assertion(
            con, a.subject, a.predicate, object_id, object_literal,
            claimed_on, a.source,
            f"auto-admitted: predicate '{a.predicate}' is policy-safe, no conflict",
            quote=a.quote)
        con.commit()
        mark_ladybug_stale(); auto_sync_ladybug()
        print(f"believed (auto, safe predicate): {aid}: {a.subject} {a.predicate} {a.object}")
    else:
        did = next_id(con, "draft", "d")
        con.execute(
            "INSERT INTO draft (id, subject_id, predicate, object_id, object_literal,"
            " proposed_at, proposed_by, utterance, source_id, status, conflicts_with)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', NULL)",
            (did, a.subject, a.predicate, object_id, object_literal,
             claimed_on, a.by, a.quote, a.source))
        con.commit()
        print(f"queued for review (load-bearing '{a.predicate}'): draft {did}:"
              f" {a.subject} {a.predicate} {a.object}")


def cmd_sweep(a):
    con = connect()
    lapse_before = (date.today() - timedelta(days=a.days)).isoformat()
    promoted = []
    pend = con.execute(
        "SELECT * FROM draft WHERE status = 'draft' ORDER BY proposed_at, id").fetchall()
    for d in pend:
        n = draft_source_count(con, d["id"])
        if d["conflicts_with"] is None and n >= a.threshold:
            aid = promote_draft(con, d, f"lazy consensus: {n} independent sources, no disputes")
            promoted.append((d["id"], aid))
    cur = con.execute(
        "UPDATE draft SET status = 'lapsed', decided_at = ?, decided_reason = ?"
        " WHERE status = 'draft' AND proposed_at < ?",
        (today(), f"no decision within {a.days} days; may resurface later", lapse_before))
    con.commit()
    mark_ladybug_stale(); auto_sync_ladybug()
    print(f"sweep: promoted {len(promoted)}, lapsed {cur.rowcount}")
    for draft_id, aid in promoted:
        print(f"  {draft_id} -> {aid} (lazy consensus)")


def cmd_review(a):
    """The digest: only what genuinely needs a human."""
    con = connect()
    items = 0
    conflicts = con.execute(
        "SELECT id, subject_id, predicate,"
        "       COALESCE(object_id, object_literal) AS object,"
        "       conflicts_with, proposed_at, source_id"
        " FROM draft WHERE status = 'draft' AND conflicts_with IS NOT NULL"
        " ORDER BY proposed_at, id").fetchall()
    if conflicts:
        items += len(conflicts)
        print(f"CONFLICTS — decide which claim is right ({len(conflicts)}):")
        print_rows(conflicts)
    pending = con.execute(
        "SELECT id, subject_id, predicate,"
        "       COALESCE(object_id, object_literal) AS object,"
        "       proposed_at, proposed_by, source_id"
        " FROM draft WHERE status = 'draft' AND conflicts_with IS NULL"
        " ORDER BY proposed_at, id").fetchall()
    if pending:
        items += len(pending)
        print(f"PENDING DRAFTS — load-bearing claims awaiting your call ({len(pending)}):")
        print_rows(pending)
    disputed = con.execute(
        "SELECT id, subject_id, predicate, object, strength, n_dispute, last_dispute"
        " FROM claim_strength WHERE strength < ? OR n_dispute > 0"
        " ORDER BY strength, last_dispute", (a.min_strength,)).fetchall()
    if disputed:
        items += len(disputed)
        print(f"DISPUTED BELIEFS — eroding or freshly hit ({len(disputed)}):")
        print_rows(disputed)
    soon_line = (date.today() - timedelta(days=max(a.days - 7, 0))).isoformat()
    expiring = con.execute(
        "SELECT id, subject_id, predicate,"
        "       COALESCE(object_id, object_literal) AS object, proposed_at"
        " FROM draft WHERE status = 'draft' AND proposed_at <= ?"
        " ORDER BY proposed_at, id", (soon_line,)).fetchall()
    if expiring:
        items += len(expiring)
        print(f"EXPIRING SOON — sweep will lapse these ({len(expiring)}):")
        print_rows(expiring)
    if items == 0:
        print("nothing needs you today")
    else:
        print(f"{items} item(s) need your attention")


# ---------------------------------------------------------------- agent-facing reads & ladybug sync

def cmd_query(a):
    """Run one read-only SQL query; the guard rejects anything else."""
    sql = a.sql.strip().rstrip(";")
    if not sql.upper().startswith(("SELECT", "WITH")):
        sys.exit("read-only: only SELECT or WITH queries are allowed")
    if ";" in sql:
        sys.exit("read-only: one statement at a time (no ';')")
    con = connect()
    con.execute("PRAGMA query_only = ON")
    try:
        rows = con.execute(sql).fetchall()
    except sqlite3.Error as exc:
        sys.exit(f"SQL error: {exc}")
    print_rows(rows)


def cmd_entity(a):
    """One-shot 360-degree view of one entity for agents and humans."""
    con = connect()
    e = con.execute("SELECT id, name, kind FROM entity WHERE id = ?", (a.entity_id,)).fetchone()
    if e is None:
        sys.exit(f"unknown entity '{a.entity_id}'")
    print(f"== {e['id']} ({e['name']}, {e['kind'] or '?'}) ==")
    rows = con.execute(
        "SELECT a.id, a.predicate, COALESCE(a.object_id, a.object_literal) AS object,"
        "       a.believed_from AS since, c.strength, c.n_dispute, a.quote"
        " FROM current_assertions a LEFT JOIN claim_strength c ON c.id = a.id"
        " WHERE a.subject_id = ? OR a.object_id = ?"
        " ORDER BY a.believed_from", (a.entity_id, a.entity_id)).fetchall()
    if rows:
        print("current beliefs:")
        print_rows(rows)
    else:
        print("current beliefs: none")
    closed = con.execute(
        "SELECT id, status, predicate, COALESCE(object_id, object_literal) AS object,"
        "       believed_until AS ended_on, reason"
        " FROM assertion WHERE status != 'current' AND (subject_id = ? OR object_id = ?)"
        " ORDER BY believed_until DESC LIMIT 5", (a.entity_id, a.entity_id)).fetchall()
    if closed:
        print("recently closed beliefs:")
        print_rows(closed)
    drafts = con.execute(
        "SELECT id, predicate, COALESCE(object_id, object_literal) AS object, proposed_at"
        " FROM draft WHERE status = 'draft' AND (subject_id = ? OR object_id = ?)",
        (a.entity_id, a.entity_id)).fetchall()
    if drafts:
        print("pending drafts:")
        print_rows(drafts)


def cmd_sync_ladybug(a):
    """Project current beliefs into a llamabot LadybugGraphStore (rebuildable index)."""
    try:
        from llamabot.components.graphstore import (
            Entity, Relation, ExtractedGraph, LadybugGraphStore)
    except ImportError as exc:
        sys.exit(f"ladybug sync needs llamabot>=0.19.21 + ladybug installed: {exc}")
    con = connect()
    ents = con.execute("SELECT id, name, kind FROM entity").fetchall()
    cur = con.execute(
        "SELECT id, subject_id, predicate, object_id, object_literal, believed_from, quote"
        " FROM current_assertions").fetchall()
    strength = {r["id"]: r["strength"]
                for r in con.execute("SELECT id, strength FROM claim_strength")}
    store = LadybugGraphStore(graph_name=a.graph, storage_path=Path(a.path).expanduser())
    store.reset()
    entities, relations = [], []
    for e in ents:
        entities.append(Entity(name=e["id"],
                               label=(e["kind"] or "thing").capitalize(),
                               properties={"display_name": e["name"]}))
    for r in cur:
        if r["object_id"] is not None:
            target = r["object_id"]
        else:
            target = f"literal:{r['object_literal']}"
            entities.append(Entity(name=target, label="Value",
                                   properties={"value": r["object_literal"]}))
        relations.append(Relation(
            source=r["subject_id"], relation=r["predicate"], target=target,
            properties={"assertion_id": r["id"],
                        "believed_from": r["believed_from"],
                        "strength": strength.get(r["id"], 1.0),
                        "quote": r["quote"] or ""}))
    store.append(ExtractedGraph(entities=entities, relations=relations))
    (Path(a.path).expanduser() / "STALE").unlink(missing_ok=True)
    print(f"synced {len(entities)} entities / {len(relations)} current beliefs "
          f"into ladybug graph '{a.graph}' at {a.path}")
    if a.smoke_query:
        sub = store.retrieve(a.smoke_query, n_results=3, hops=1)
        print("smoke retrieval:\n" + sub.text)
    store.close()


def cmd_retrieve(a):
    """Semantic + neighborhood retrieval from the Ladybug projection (read-only)."""
    try:
        from llamabot.components.graphstore import LadybugGraphStore
    except ImportError as exc:
        sys.exit(f"retrieve needs llamabot + ladybug installed: {exc}")
    if ladybug_is_stale():
        auto_sync_ladybug()
    store = LadybugGraphStore(graph_name=a.graph, storage_path=Path(a.path).expanduser())
    try:
        print(store.retrieve(a.question, n_results=a.n_results, hops=a.hops).text)
    finally:
        store.close()


def cmd_policy(a):
    """List the admission policy: predicate, tier, multivalued, note."""
    con = connect()
    rows = con.execute(
        "SELECT predicate, tier, multivalued, note FROM policy"
        " ORDER BY tier, predicate").fetchall()
    print_rows(rows)


def cmd_policy_set(a):
    """Add or update one predicate's admission policy."""
    con = connect()
    con.execute(
        "INSERT INTO policy (predicate, tier, multivalued, note) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(predicate) DO UPDATE SET tier = excluded.tier,"
        " multivalued = excluded.multivalued,"
        " note = COALESCE(excluded.note, policy.note)",
        (a.predicate, a.tier, 1 if a.multivalued else 0, a.note))
    con.commit()
    print(f"policy: {a.predicate} -> tier={a.tier}, multivalued={int(a.multivalued)}")


# ---------------------------------------------------------------- cli

def main():
    p = argparse.ArgumentParser(description="belief-graph ledger helper")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("add-entity", help="register a stable entity")
    s.add_argument("id")
    s.add_argument("name")
    s.add_argument("--kind")
    s.add_argument("--date", help="creation date (default: today)")
    s.set_defaults(func=cmd_add_entity)

    s = sub.add_parser("add-source", help="register a note as a source")
    s.add_argument("id")
    s.add_argument("path")
    s.add_argument("--title")
    s.add_argument("--date")
    s.set_defaults(func=cmd_add_source)

    s = sub.add_parser("assert", help="add a new current belief")
    s.add_argument("subject")
    s.add_argument("predicate")
    s.add_argument("object", help="entity id, or a plain value with --literal")
    s.add_argument("--literal", action="store_true", help="object is a plain value, not an entity")
    s.add_argument("--source", required=True, help="source note id")
    s.add_argument("--believed-from", help="default: today")
    s.add_argument("--valid-from", help="world-time start, if known")
    s.add_argument("--quote", help="verbatim sentence the claim came from")
    s.add_argument("--reason")
    s.set_defaults(func=cmd_assert)

    s = sub.add_parser("supersede", help="replace an open belief with a newer one")
    s.add_argument("id")
    s.add_argument("--predicate")
    s.add_argument("--object")
    s.add_argument("--literal")
    s.add_argument("--source", required=True)
    s.add_argument("--reason")
    s.add_argument("--on", help="close date (default: today)")
    s.add_argument("--valid-from")
    s.add_argument("--quote", help="verbatim sentence behind the new value")
    s.set_defaults(func=cmd_supersede)

    for name, fn, help_text in (("retract", cmd_retract, "mark a belief as never true"),
                                ("expire", cmd_expire, "mark a belief as no longer true")):
        s = sub.add_parser(name, help=help_text)
        s.add_argument("id")
        s.add_argument("--source", required=True,
                       help="note that justified closing this belief (stored)")
        s.add_argument("--reason")
        s.add_argument("--on", help="close date (default: today)")
        s.set_defaults(func=fn)

    s = sub.add_parser("current", help="current beliefs about one entity")
    s.add_argument("subject")
    s.set_defaults(func=cmd_current)

    s = sub.add_parser("asof", help="all beliefs held on a date")
    s.add_argument("date")
    s.set_defaults(func=cmd_asof)

    s = sub.add_parser("timeline", help="full history of one entity")
    s.add_argument("subject")
    s.set_defaults(func=cmd_timeline)

    s = sub.add_parser("changes", help="ledger of every change of mind")
    s.set_defaults(func=cmd_changes)

    s = sub.add_parser("check", help="hygiene: contradictory and duplicate live beliefs")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("draft", help="record a proposed claim from chat (not a belief yet)")
    s.add_argument("subject")
    s.add_argument("predicate")
    s.add_argument("object")
    s.add_argument("--literal", action="store_true", help="object is a plain value, not an entity")
    s.add_argument("--source", required=True, help="chat/note id the claim came from")
    s.add_argument("--by", default="user", help="who proposed it: 'user' or the agent's name")
    s.add_argument("--quote", help="the exact utterance that produced the claim")
    s.add_argument("--on", help="proposal date (default: today)")
    s.set_defaults(func=cmd_draft)

    s = sub.add_parser("drafts", help="list drafts (pending by default)")
    s.add_argument("--all", action="store_true", help="include approved and rejected")
    s.set_defaults(func=cmd_drafts)

    s = sub.add_parser("approve", help="promote draft(s) to believed assertions")
    s.add_argument("ids", nargs="+", help="draft id(s)")
    s.add_argument("--reason")
    s.add_argument("--valid-from", help="world-time start, if known")
    s.set_defaults(func=cmd_approve)

    s = sub.add_parser("reject", help="decline draft(s)")
    s.add_argument("ids", nargs="+")
    s.add_argument("--reason")
    s.set_defaults(func=cmd_reject)

    s = sub.add_parser("add-evidence", help="attach supporting or disputing evidence to a claim")
    s.add_argument("id")
    s.add_argument("stance", choices=["supports", "disputes"])
    s.add_argument("--source", required=True, help="note/chat id carrying the evidence")
    s.add_argument("--weight", type=float, default=1.0, help="<1 weak, 1 normal, >1 authoritative")
    s.add_argument("--noted-at", help="when the evidence surfaced (default: today)")
    s.add_argument("--reason")
    s.set_defaults(func=cmd_add_evidence)

    s = sub.add_parser("strength", help="strength of live claims, weakest first")
    s.add_argument("subject", nargs="?", help="optional: filter to one entity")
    s.set_defaults(func=cmd_strength)

    s = sub.add_parser("trajectory", help="running support-vs-dispute balance for one claim")
    s.add_argument("id")
    s.set_defaults(func=cmd_trajectory)

    s = sub.add_parser("intake", help="policy-aware capture of a claim from chat/notes")
    s.add_argument("subject")
    s.add_argument("predicate")
    s.add_argument("object")
    s.add_argument("--literal", action="store_true", help="object is a plain value, not an entity")
    s.add_argument("--source", required=True, help="chat/note id the claim came from")
    s.add_argument("--by", required=True,
                   help="'user' for verbatim owner statements, else the agent's name")
    s.add_argument("--quote", help="the exact utterance that produced the claim")
    s.add_argument("--on", help="claim date (default: today)")
    s.set_defaults(func=cmd_intake)

    s = sub.add_parser("sweep", help="promote corroborated drafts, lapse stale ones")
    s.add_argument("--days", type=int, default=30, help="lapse drafts untouched this many days")
    s.add_argument("--threshold", type=int, default=2,
                   help="independent sources needed for lazy consensus")
    s.set_defaults(func=cmd_sweep)

    s = sub.add_parser("review", help="digest: only what needs human attention")
    s.add_argument("--min-strength", type=float, default=0.5,
                   help="flag live beliefs weaker than this")
    s.add_argument("--days", type=int, default=30, help="lapse horizon for the expiring section")
    s.set_defaults(func=cmd_review)

    s = sub.add_parser("query", help="run one read-only SQL query against the ledger")
    s.add_argument("sql")
    s.set_defaults(func=cmd_query)

    s = sub.add_parser("entity", help="360-degree view of one entity")
    s.add_argument("entity_id")
    s.set_defaults(func=cmd_entity)

    s = sub.add_parser("sync-ladybug", help="project current beliefs into a llamabot Ladybug graph")
    s.add_argument("--graph", default="belief")
    s.add_argument("--path", default=str(Path(__file__).resolve().parent / "ladybug"))
    s.add_argument("--smoke-query", default=None,
                   help="after syncing, run this natural-language retrieval as a smoke test")
    s.set_defaults(func=cmd_sync_ladybug)

    s = sub.add_parser("policy", help="list admission policy (tier + multivalued per predicate)")
    s.set_defaults(func=cmd_policy)

    s = sub.add_parser("policy-set", help="add or update one predicate's admission policy")
    s.add_argument("predicate")
    s.add_argument("tier", choices=["safe", "load-bearing"])
    s.add_argument("--multivalued", action="store_true",
                   help="many objects can be true at once; never raises conflicts")
    s.add_argument("--note")
    s.set_defaults(func=cmd_policy_set)

    s = sub.add_parser("retrieve", help="semantic retrieval from the Ladybug projection (read-only)")
    s.add_argument("question")
    s.add_argument("--graph", default="belief")
    s.add_argument("--path", default=str(Path(__file__).resolve().parent / "ladybug"))
    s.add_argument("--n-results", type=int, default=5)
    s.add_argument("--hops", type=int, default=2)
    s.set_defaults(func=cmd_retrieve)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
