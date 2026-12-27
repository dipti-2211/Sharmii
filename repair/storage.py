"""Same relational schema for PostgreSQL and an isolated, offline SQLite demo."""
import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DB = Path(__file__).resolve().parents[1] / "db"


def tomorrow():
    return (datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)).isoformat()


def connect(live=False, path=":memory:"):
    if live:
        import psycopg
        return psycopg.connect(os.environ["DATABASE_URL"])
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def execute(conn, sql, params=()):
    if not isinstance(conn, sqlite3.Connection):
        sql = sql.replace("?", "%s")
    return conn.execute(sql, params)


def schema(conn):
    for sql in (DB / "schema.sql").read_text().split(";"):
        if sql.strip():
            conn.execute(sql)
    conn.commit()


def documents(state, date):
    standby = {w["id"]: {k: w[k] for k in ("problem", "landmark", "slot")}
               for w in state["day"]["waiting"]}
    handoffs = {q["id"]: q for q in state["queue"]}
    for ident, decision in state["decisions"].items():
        call = state["calls"].get(ident, {})
        yield {"_id": f"{date}/{ident}", "service_date": date, "visit_id": ident,
               "transcript": call.get("transcript", []), "extracted": call.get("details", standby.get(ident)),
               "faq": call.get("faq"), "decision": decision, "handoff": handoffs.get(ident),
               "error": call.get("error")}


def save(conn, state, date):
    """Insert one immutable daily plan. Replaying an identical batch is a no-op."""
    day = state["day"]
    docs = list(documents(state, date))
    encoded = {d["_id"]: json.dumps(d, ensure_ascii=False, sort_keys=True) for d in docs}
    try:
        existing = dict(execute(conn, "SELECT document_id,payload FROM audit_outbox WHERE document_id LIKE ?",
                                (date + "/%",)).fetchall())
        if existing:
            if existing != encoded:
                raise ValueError("This date already has a different plan")
            conn.commit()
            return False
        for tech, name in day["technicians"].items():
            execute(conn, "INSERT INTO technicians VALUES (?,?) ON CONFLICT(id) DO NOTHING", (tech, name))
        for v in day["visits"] + day["waiting"]:
            i = v["id"]
            d = state["decisions"][i]
            c = state["calls"].get(i)
            customer = "C-" + i
            row = execute(conn, "SELECT do_not_call FROM customers WHERE id=?", (customer,)).fetchone()
            if row and row[0] and c:
                raise ValueError(f"{customer} has opted out")
            execute(conn, """INSERT INTO customers VALUES (?,?,?) ON CONFLICT(id) DO UPDATE
                          SET do_not_call=customers.do_not_call OR excluded.do_not_call""",
                    (customer, v["name"], bool(c and c["do_not_call"])))
            execute(conn, "INSERT INTO visits VALUES (?,?,?,?,?,?,?)",
                    (date, i, customer, v.get("tech"), v["slot"] if c else None, d["status"], d["reason"]))
            if c:
                execute(conn, "INSERT INTO call_responses VALUES (?,?,?,?,?,?,?)",
                        (date, i, 1, v["key"], v.get("question"), v.get("reply"), d["code"]))
            if d["tech"]:
                execute(conn, "INSERT INTO schedule VALUES (?,?,?,?)", (date, d["tech"], d["slot"], i))
        for pos, w in enumerate(day["waiting"], 1):
            execute(conn, "INSERT INTO waiting_list VALUES (?,?,?,?,?)",
                    (date, w["id"], pos, w["slot"], state["decisions"][w["id"]]["code"] == "promoted"))
        for doc_id, payload in encoded.items():
            execute(conn, "INSERT INTO audit_outbox(document_id,payload) VALUES (?,?)", (doc_id, payload))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def drain(conn, collection):
    """Retry-safe even after a crash between MongoDB acknowledgement and SQL commit."""
    rows = conn.execute("SELECT document_id,payload FROM audit_outbox WHERE NOT delivered").fetchall()
    for doc_id, payload in rows:
        collection.replace_one({"_id": doc_id}, json.loads(payload), upsert=True)
        execute(conn, "UPDATE audit_outbox SET delivered=TRUE WHERE document_id=?", (doc_id,))
        conn.commit()
    return len(rows)


def route(conn, date):
    sql = (DB / "tomorrow.sql").read_text().replace(
        "(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kolkata')::date + 1", "?")
    cur = execute(conn, sql, (date,))
    return [dict(zip([col[0] for col in cur.description], row)) for row in cur.fetchall()]


def sync_mongo(conn, date):
    from pymongo import MongoClient
    with MongoClient(os.environ["MONGODB_URI"], serverSelectionTimeoutMS=5000) as client:
        collection = client.get_default_database().calls
        drain(conn, collection)
        return list(collection.find({"service_date": date, "decision.human": True}))
