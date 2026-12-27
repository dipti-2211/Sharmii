"""Run with python -m repair demo, cases, call or traces."""
import argparse
import json
from contextlib import closing
from pathlib import Path

from .graph import ACK, ASK, MENU, load_day, run
from .language import DATA
from .storage import connect, documents, route, save, schema, sync_mongo, tomorrow


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cases():
    results = []
    for spec in json.loads((DATA / "cases.json").read_text()):
        day = load_day()
        v = next(v for v in day["visits"] if v["id"] == spec["visit"])
        v.update(key=spec["key"], reply=spec.get("reply", ""))
        v.pop("question", None)
        state = run(day)
        i = v["id"]
        with closing(connect()) as db:
            schema(db)
            save(db, state, tomorrow())
            raw, outcome = db.execute("SELECT raw_key,outcome FROM call_responses WHERE visit_id=?", (i,)).fetchone()
        item = {**spec, **state["decisions"][i], **state["calls"][i]}
        item["pass"] = (raw == spec["key"] and outcome == spec["expected"] and
                        item["human"] and item["status"] == "hold" and
                        any(q["id"] == i for q in state["queue"]))
        results.append(item)
    return results


def simulate(v):
    print(MENU)
    key = input("Key or message (Enter = no answer) > ").strip() or None
    v.update(key=key, reply="")
    v.pop("question", None)
    if key in ("1", "3"):
        print(ACK[key], ASK)
        v["reply"] = input("Your answer or question > ").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["demo", "cases", "call", "traces", "sync"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--db", action="store_true", help="Use PostgreSQL and MongoDB")
    parser.add_argument("--model", help="Ollama model, e.g. llama3.2:3b")
    parser.add_argument("--share", action="store_true", help="Publish two mock LangSmith traces")
    args = parser.parse_args()
    if args.action == "traces":
        from .traces import record
        return record(args.out or "traces", args.share)
    out = args.out or Path(".run" if args.action == "call" else "results")
    out.mkdir(parents=True, exist_ok=True)
    if args.action == "cases":
        rows = cases()
        write(out / "cases.json", rows)
        for row in rows:
            print(row["case"], "PASS" if row["pass"] else "FAIL", row["code"], "-", row["reason"])
        if not all(row["pass"] for row in rows):
            raise SystemExit(1)
        return
    date = tomorrow()
    if args.action == "sync":
        with closing(connect(True)) as db:
            print(sync_mongo(db, date))
        return
    day = load_day()
    if args.action == "call":
        if args.db:
            parser.error("Interactive simulations use isolated storage")
        print("Simulating V01 / original time 09:00 IST")
        simulate(day["visits"][0])
    state = run(day, args.model)
    docs = list(documents(state, date))
    with closing(connect(args.db)) as db:
        schema(db)
        save(db, state, date)
        schedule = route(db, date)
        if args.db:
            handoffs = sync_mongo(db, date)
            if {h["visit_id"] for h in handoffs} != {h["id"] for h in state["queue"]}:
                raise RuntimeError("Handoff mismatch")
            print("MongoDB handoffs:", [h["visit_id"] for h in handoffs])
    if args.action == "call":
        print(json.dumps(next(d for d in docs if d["visit_id"] == "V01"), ensure_ascii=False, indent=2))
    print("Dispatch for", date, "IST")
    for row in schedule:
        print(*row.values())
    print("Human queue")
    for h in state["queue"]:
        print(h["id"], h["priority"], h["contact"], h["reason"])
    write(out / "schedule.json", schedule)
    write(out / "documents.json", docs)
    write(out / "handoffs.json", state["queue"])
    write(out / "sample_document.json", next(d for d in docs if d["visit_id"] == "V02"))


if __name__ == "__main__":
    main()
