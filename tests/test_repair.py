import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

from langsmith import Client
from ollama import ChatResponse

from repair.__main__ import cases
from repair.graph import load_day, run
from repair.language import DATA, Citation, Details, answer, extract
from repair.storage import connect, drain, route, save, schema, sync_mongo, tomorrow
from repair.traces import record


def scenario(key, reply=""):
    day = load_day()
    day["visits"] = day["visits"][:1]
    day["visits"][0].update(key=key, reply=reply)
    day["waiting"] = []
    return run(day)


class CallTests(unittest.TestCase):
    def test_brief(self):
        rows = cases()
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r["pass"] for r in rows))
        self.assertIn("don't have", rows[6]["faq"]["text"])
        self.assertTrue(rows[7]["do_not_call"])
        self.assertIsNone(rows[1]["key"])
        self.assertEqual(rows[0]["transcript"][1]["text"], "7")

    def test_samples(self):
        rows = (DATA / "training.jsonl").read_text().splitlines()
        self.assertEqual(len(rows), 10)
        for row in map(json.loads, rows):
            with self.subTest(text=row["input"]):
                self.assertEqual(extract(row["input"]), Details(**row["output"]).model_dump())

    def test_opt_out_and_hazard_together(self):
        s = scenario("1", "Do not call me again. Oven smells burnt, smoke everywhere")
        self.assertEqual(s["queue"][0]["priority"], "urgent")
        self.assertEqual(s["queue"][0]["contact"], "no calls")

    def test_hindi(self):
        self.assertEqual(scenario("1", "जलने की बदबू आ रही है")["queue"][0]["priority"], "urgent")
        self.assertEqual(scenario("1", "मुझे फोन मत करना")["queue"][0]["contact"], "no calls")
        self.assertEqual(scenario("1", "मैं घर पर नहीं रहूँगा")["decisions"]["V01"]["code"], "unavailable")

    def test_no_silent_change(self):
        for reply in ("AC leaking, near City Mall, 4 pm", "AC leaking, near City Mall, after 9 am",
                      "AC leaking, near City Mall, 9 am or 2 pm", "AC leaking, 9 am"):
            self.assertEqual(scenario("1", reply)["decisions"]["V01"]["status"], "hold")
        self.assertEqual(scenario("3", "AC leaking, near City Mall, 9 am")["decisions"]["V01"]["code"], "unchanged")

    def test_faq(self):
        self.assertEqual(answer("जांच शुल्क क्या है?")["source"], "P01")
        self.assertIsNone(answer("Is the inspection fee refundable?")["source"])
        self.assertEqual(answer("How can I pay?")["source"], "F02")
        self.assertIsNone(answer("What is the inspection fee and total repair cost?")["source"])
        self.assertIsNone(answer("How much will the repair cost?")["source"])
        self.assertEqual(scenario("How much will the repair cost?")["decisions"]["V01"]["code"], "unknown_faq")

    def test_model_guards(self):
        # Exercise ChatOllama and both JSON schemas without a network server.
        def stream(client, **request):
            data = {"problem": "AC leaking", "landmark": "near City Mall", "slot": "09"}
            if "quote" in request["format"]["properties"]:
                data = {"source": "P01", "quote": answer("visit fee?")["text"]}
            yield ChatResponse(message={"role": "assistant", "content": json.dumps(data)}, done=True)
        with patch("ollama.Client.chat", stream):
            self.assertEqual(extract("AC leaking, near City Mall, 9 am", "test")["slot"], "09")
            self.assertEqual(answer("visit fee?", "test")["source"], "P01")

        with patch("repair.language.answer_chain") as chain:
            chain.return_value.invoke.return_value = Citation(source="P01", quote="Everything is free")
            self.assertIsNone(answer("visit fee?", "test")["source"])
        with patch("repair.language.extractor") as chain:
            chain.return_value.invoke.return_value = Details(problem="made up", landmark=None, slot=None)
            with self.assertRaises(ValueError):
                extract("Oven leaking", "test")
            chain.return_value.invoke.side_effect = TimeoutError()
            self.assertEqual(scenario("1", "AC leaking")["decisions"]["V01"]["code"], "extraction_error")

    def test_trace_status(self):
        # Capture create/update requests in memory. No hosted trace is created.
        requests = {}
        def create(client, **kwargs):
            requests[str(kwargs["id"])] = kwargs
        def update(client, run_id, **kwargs):
            requests[str(run_id)].update(kwargs)
        def read(client, run_id):
            data = requests[str(run_id)]
            return SimpleNamespace(error=data.get("error"), end_time=data.get("end_time"))
        with (tempfile.TemporaryDirectory() as path,
              patch.dict(os.environ, LANGSMITH_API_KEY="offline-test"),
              patch.object(Client, "create_run", create), patch.object(Client, "update_run", update),
              patch.object(Client, "read_run", read),
              patch.object(Client, "share_run", return_value="offline-test") as share):
            record(path, share=True)
            self.assertEqual(share.call_count, 2)

        with tempfile.TemporaryDirectory() as path:
            record(path)
            for label in ("success", "failure"):
                tree = json.loads((Path(path) / f"{label}.json").read_text())
                self.assertEqual(bool(tree["error"]), label == "failure")
                self.assertTrue(any(n["name"] == "decision_agent" for n in tree["child_runs"]))


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        schema(self.db)
        self.state = run(load_day())
        self.date = tomorrow()
        save(self.db, self.state, self.date)

    def test_route_and_capacity(self):
        decisions = self.state["decisions"]
        self.assertEqual(len(route(self.db, self.date)), 7)
        self.assertEqual(decisions["V07"]["slot"], "14")
        self.assertEqual(decisions["W01"]["slot"], "16")
        self.assertEqual(decisions["W02"]["slot"], "11")
        self.assertEqual(decisions["W04"]["status"], "waiting")
        self.assertEqual(decisions["V05"]["code"], "full")
        self.assertEqual(self.state["queue"][0]["id"], "V06")
        self.assertEqual(self.db.execute("SELECT count(*) FROM call_responses").fetchone()[0], 10)
        self.assertTrue(self.db.execute("SELECT do_not_call FROM customers WHERE id='C-V08'").fetchone()[0])

    def test_double_book_rejected_even_on_hold(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO schedule VALUES (?,?,?,?)", (self.date, "T2", "11", "V04"))

    def test_duplicate_plan(self):
        self.assertFalse(save(self.db, self.state, self.date))
        day = load_day()
        day["visits"][0]["key"] = "2"
        with self.assertRaises(ValueError):
            save(self.db, run(day), self.date)

    def test_replay_after_mongo_outage(self):
        mongo = Mock()
        mongo.replace_one.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            drain(self.db, mongo)
        self.assertEqual(len(route(self.db, self.date)), 7)
        mongo.replace_one.side_effect = None
        self.assertEqual(drain(self.db, mongo), 14)
        self.assertEqual(drain(self.db, mongo), 0)
        self.assertTrue(mongo.replace_one.call_args.kwargs["upsert"])

    def test_move_uses_later_cancellation(self):
        day = load_day()
        day["visits"][2].update(key="2", reply="")
        day["visits"].reverse()
        d = run(day)["decisions"]
        self.assertEqual((d["V05"]["tech"], d["V05"]["slot"]), ("T3", "09"))
        self.assertEqual(d["W04"]["code"], "promoted")

    def test_duplicate_input(self):
        day = load_day()
        day["visits"][1]["tech"] = "T1"
        with self.assertRaises(ValueError):
            run(day)


@unittest.skipUnless(os.getenv("SHRAMII_TEST_DB") == "1", "Requires isolated Compose databases")
class ServiceTests(unittest.TestCase):
    def test_postgres_and_mongo(self):
        import psycopg
        date = tomorrow()
        with connect(True) as db:
            schema(db)
            state = run(load_day())
            save(db, state, date)
            self.assertEqual(len(route(db, date)), 7)
            self.assertEqual(len(sync_mongo(db, date)), 4)
            with self.assertRaises(psycopg.errors.UniqueViolation), db.transaction():
                db.execute("INSERT INTO schedule VALUES (%s,'T2','11','V04')", (date,))
