# Twenty-minute walkthrough

## Minutes 0–3 · Show the outcome

Play [the demo](demo.mp4). Begin with the operational question, “Which homes should technicians actually visit tomorrow?” Ten initial visits yield four confirmations, one move, one cancellation and four holds. Two pre-consented customers take the newly open slots. That gives seven dispatches. A hold still occupies capacity, so the final calendar has seven dispatches, four holds and one unused slot.

## Minutes 3–7 · Follow one call

Open [the flow](flow.pdf) alongside [the graph](../repair/graph.py). Show how the call index advances and how each transcript is stored under a visit ID. Run `python -m repair call`, press 1 and enter `फ्रिज ठंडा नहीं कर रहा है, मंदिर के पास, सुबह 9 बजे`. Find the three extracted values in the JSON.

Explain why the scheduler waits until all calls finish. A cancellation near the end of the input can make an earlier reschedule request possible. The unit test reverses the input order to check that case.

## Minutes 7–10 · Explain what the model can decide

Open [the extraction code](../repair/language.py). A prompt requests verbatim evidence and an explicit time. Pydantic validates the shape. The application verifies the text and the time independently. Only the decision agent can reserve capacity.

Compare the [inspection fee response](../results/sample_document.json) with case 7. The fee is documented. The repair total depends on unknown work. A plausible-sounding guess would mislead the customer, so the agent admits the gap and hands it off.

## Minutes 10–14 · Demonstrate edge cases

Run `python -m repair cases`. Show V05's original 11:00 reservation and three occupied 09:00 slots. Show how an urgent report combined with an opt-out results in both high priority and no phone contact. Explain why “after lunch” cannot be silently converted to 14:00.

## Minutes 14–17 · Defend the storage design

Open [the schema](../db/schema.sql) and [query](../db/tomorrow.sql). Two simultaneous writers might both see availability. The composite primary key is the final authority. The second insert fails and the transaction rolls back. The sample replay records the actual database error code.

Show [the document](../results/sample_document.json) and [handoff query](../db/handoffs.js). If MongoDB is down, the committed SQL outbox retains the payload. A crash after an upsert can cause a repeat, so the same document ID is reused.

## Minutes 17–20 · Trace and integrate

Compare the [successful run](https://aws.smith.langchain.com/public/6fbac6e0-71a7-40dd-8030-fa37a42deefa/r) with the [deliberate failure](https://aws.smith.langchain.com/public/0f4795e6-0a77-4f98-871e-5e753267a3a3/r) in LangSmith. The local JSON files in `traces/` are offline replays. Search for `decision_agent` and `Invalid or duplicate reservation`. The failure is deliberate and reproducible. Mention which paths ran offline. Close with [the integration design](integration.pdf).

Likely follow-up topics include route optimization, matching skills, and real callback ordering. The prototype assumes interchangeable technicians, exact start times and pre-approved standby preferences. A real integration should validate consent before dialing, identify each event and attempt, reject stale booking versions, and publish a confirmation only after the booking platform commits the change.
