# Shramii | Repair visit confirmation

A text-based Voice AI simulation for ten appliance repair visits. Each call yields a transcript, a structured decision and a reason. The scheduler assigns technicians only after all replies are collected. Everything in the fixture is synthetic. The simulator never dials customers.

[Three-minute demo](docs/demo.mp4) · [Agent flow](docs/flow.pdf) · [One-page integration design](docs/integration.pdf) · [Review guide](docs/review.md) · [Public LangSmith traces](#langsmith-traces)

## What happened in the sample run

Four customers confirmed, Sara moved to 14:00 and Dev cancelled. Four bookings need human review. Two standby customers accepted the released times in advance, bringing the dispatch list to **seven visits**.

| Technician | 09:00 | 11:00 | 14:00 | 16:00 |
|---|---|---|---|---|
| Amit | Neha | Om (standby) | Sara (moved) | Tara (standby) |
| Meera | Arun | Hold V05 | Hold V08 | Kiran |
| Kabir | Isha | Hold V06 | Hold V09 | Open |

The dispatch query excludes holds. The scheduler still counts them against capacity. See the [returned rows](results/postgres.json), [human queue](results/handoffs.json) and [all 14 decisions](results/documents.json).

## Run locally

Use Python 3.11 on macOS or Linux. The first installation needs access to PyPI. The default simulation needs no server, API key or model download.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m repair demo
python -m repair cases
python -m unittest discover -v
```

Try one call with `python -m repair call`. This replaces Neha's reply in the ten-visit fixture. Press Enter for no answer, enter 2 to cancel, or enter 1 followed by either example below. Results go to `.run/`. The other nine calls retain their scripted replies.

- `Fridge leaking, near Lake School, 9 am`
- `फ्रिज ठंडा नहीं कर रहा है, मंदिर के पास, सुबह 9 बजे`

The default demo uses in-memory SQLite with the same relational schema, then writes the schedule, handoffs and MongoDB-ready documents to `results/`. Pass `--out .run` to leave the included evidence untouched. Tomorrow is computed in Asia/Kolkata. The video replays the saved run for 28 December 2026.

## Run with PostgreSQL and MongoDB

Use Docker Compose v2 from this directory. The services use a private Compose network and synthetic development data. No database ports are published.

```sh
docker compose run --build --rm demo
docker compose run --rm -e SHRAMII_TEST_DB=1 demo python -m unittest discover -v
docker compose exec -T postgres psql -U repair -d repair < db/tomorrow.sql
docker compose exec -T mongo mongosh --quiet repair --eval 'db.calls.findOne({visit_id:"V02"})'
docker compose exec -T mongo mongosh --quiet repair < db/handoffs.js
```

If MongoDB is temporarily unavailable, retry the committed outbox with `docker compose run --rm demo python -m repair sync`. Stop the isolated services with `docker compose down`. The bundled day is a single immutable snapshot. Use a fresh Compose project for a different fixture, for example `docker compose -p repair2 run --build --rm demo`.

For existing **disposable** services, install `requirements-db.txt`, set `DATABASE_URL` and `MONGODB_URI` with a database name and run `python -m repair demo --db`. The command creates tables and inserts mock records. Do not point it at production.

### Why two stores

- **PostgreSQL** owns customers, technicians, original visits, standby order, responses and the schedule. Foreign keys tie the records together. The primary key on `(service_date, technician_id, slot)` blocks conflicting transactions. A second unique constraint prevents scheduling one visit twice. The whole plan commits or rolls back together. [Schema](db/schema.sql) · [Tomorrow by technician](db/tomorrow.sql)
- **MongoDB** keeps variable-length transcripts, partial or complete extraction, FAQ evidence, handoff and decision together. A reviewer can read one conversation without joining turns. [Sample outbox document](results/sample_document.json) · [Human review query](db/handoffs.js)
- **Delivery** uses a SQL outbox in the same transaction as reservations. The worker upserts by date and visit ID and acknowledges delivery afterward. Repeating a write after a crash preserves a single MongoDB document. A duplicate daily snapshot is a no-op. A changed snapshot for that date is rejected.

## Model and retrieval

The default reproducible path runs LangChain prompts, a conservative bilingual rule parser and a Pydantic output parser. The **model path** calls Ollama through LangChain for both detail extraction and grounded FAQ responses. With Ollama installed and running locally, use the following commands.

```sh
ollama pull llama3.2:3b
python -m repair demo --model llama3.2:3b --out .run/model
python -m repair call --model llama3.2:3b
```

[The schema and prompts](repair/language.py) limit output to a fault, landmark and one of four local start times. A model-supplied fault or landmark must occur in the input. Time must agree with a separately parsed explicit preference. A timeout or invalid extraction goes to a human. Model results may differ from the deterministic fixture.

The LangChain retriever searches the [bilingual FAQ and price list](data/faq.json) for a single supported phrase. The offline path quotes the passage. The model path receives the question and retrieved passage and must return the exact source ID and quote. A missing, mixed or unverified answer goes to a human. The inspection fee is ₹299. The total repair price is unknown. The ten [JSONL examples](data/training.jsonl) illustrate the extraction schema only. No model was fine-tuned.

## LangGraph and decisions

[Graph implementation](repair/graph.py) · [Allocation policy](repair/schedule.py) · [Mock input](data/day.json)

1. The calling agent saves the menu, input and acknowledgement. The detail agent follows a confirmation or reschedule request. Questions go to retrieval. Urgency and opt-out flags take priority.
2. The graph carries the current index, call records, decisions and human queue. A collection node loops over the batch. A conditional edge sends unresolved cases to the human handoff node, which puts hazards first.
3. The decision agent releases cancellations before evaluating requests in booking order. A successful move secures its new slot before releasing the old one. All technicians can handle all fixture appliances. Slots are fixed and non-overlapping.
4. Standby customers have pre-agreed to one time. The first compatible entry gets each newly released slot. Pre-existing empty capacity stays available for reschedules. An opt-out suppresses future calls and preserves the booking for non-phone review.

## Eight required cases

Each test overrides one visit in a fresh ten-visit day. The runner verifies the saved SQL input and outcome, the hold and the human queue entry. [Inputs](data/cases.json) · [Results and transcripts](results/cases.json)

| # | Input | Observed action | Result |
|---|---|---|---|
| 1 | Key 7 | Explain valid keys and keep the original reservation | Pass |
| 2 | No answer | Save a null key and hold for a consent-checked retry | Pass |
| 3 | Confirms, then says they will be away | Withdraw confirmation and request a new agreement | Pass |
| 4 | Sometime after lunch, maybe | Leave time unset and request clarification | Pass |
| 5 | Requests 09:00 when all three are reserved | Deny the move and retain the original 11:00 hold | Pass |
| 6 | Burning smell | Pause dispatch and give the case urgent priority | Pass |
| 7 | Asks for the total repair cost | Acknowledge the missing quote and refer to a person | Pass |
| 8 | Do not call me again | Set the suppression flag and route to non-phone review | Pass |

## LangSmith traces

The **shramii-repair** project recorded one success and one intentional failure. Open either public run to inspect the graph.

| Public trace | What to inspect |
|---|---|
| [Successful visit confirmations](https://aws.smith.langchain.com/public/6fbac6e0-71a7-40dd-8030-fa37a42deefa/r) | V01 supplies Hindi details. V02 asks about the inspection fee in English. Both visits are confirmed. |
| [Duplicate booking rejected](https://aws.smith.langchain.com/public/0f4795e6-0a77-4f98-871e-5e753267a3a3/r) | V01 and V02 both reserve T1 at 09:00. The decision agent raises `Invalid or duplicate reservation` before the schedule can be saved. |

These runs use the deterministic parser, so the dashboard shows no LLM calls. A human handoff is a valid outcome. The failure example instead demonstrates a broken scheduling constraint.

[Saved links](traces/links.json) · [Offline success](traces/success.json) · [Offline failure](traces/failure.json) · [Trace exporter](repair/traces.py)

To replay locally without uploading any data, run `python -m repair traces --out .run/traces`.

To publish a fresh pair, set `LANGSMITH_API_KEY` in your shell or in a private `.env` file at the repository root. Use the API endpoint for your workspace. The example below targets the AWS workspace used for this submission. Anyone with a public link can view the synthetic data. The command checks both hosted statuses and saves new links separately from the submitted pair.

```sh
LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com python -m repair traces --share --out .run/hosted
```

## Verification and boundaries

- [Local test log](results/tests.txt) shows 14 passing tests and one skipped live database test. The unit tests use test doubles for network requests. The two public traces were generated separately on LangSmith. Live Ollama inference remains unverified.
- [Embedded PostgreSQL replay](tests/postgres_replay.cjs) ran the actual schema, parameterized writes and schedule query on PGlite PostgreSQL 17.5. It verified all seven rows and a rejected duplicate insert with SQLSTATE 23505. To repeat in a temporary Node environment, install `@electric-sql/pglite@0.3.15` and run `node tests/postgres_replay.cjs` with the Python environment active.
- The PostgreSQL server plus MongoDB integration test is included in [CI](.github/workflows/test.yml). It requires Docker and has not run here. The video shows a saved outbox document and the MongoDB query. It makes no claim of a live MongoDB read.
- The simulator uses one attempt per visit, a short phrase index, and a queue for human action. It does not dial, send notifications, automatically retry calls, infer travel times or assign a human operator. The production design covers those integration boundaries.
