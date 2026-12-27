// Run in mongosh on the repair database. Also includes priority and contact limits.
db.calls.find(
  {"decision.human": true},
  {_id: 1, "decision.code": 1, "decision.reason": 1, handoff: 1}
).sort({"handoff.priority": -1, _id: 1})
