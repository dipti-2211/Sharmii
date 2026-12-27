"""Allocate only approved work. Every unresolved reservation consumes capacity."""
from .language import SLOTS

REASONS = {
    "wrong_key": "The key was invalid. A person must verify the visit.",
    "no_answer": "No answer. Keep the booking on hold for a consent-checked retry.",
    "unavailable": "The reply withdraws confirmation. A new time needs agreement.",
    "unclear": "The problem, landmark or exact start time needs clarification.",
    "urgent": "Possible appliance hazard. Escalate immediately and pause dispatch.",
    "unknown_faq": "The FAQ has no reliable answer. A person must respond.",
    "opt_out": "Suppress future calls. Review the booking without calling.",
    "full": "All technicians are reserved at that time. Keep the original on hold.",
    "unchanged": "Rescheduling requires a different start time. Clarify the request.",
    "conflict": "The requested time differs from the confirmation. Verify the change.",
    "cancelled": "The customer cancelled. Release the original slot.",
    "confirmed": "The customer confirmed the original time and supplied all details.",
    "moved": "The requested time is available. Release the previous slot.",
    "promoted": "First eligible standby customer for this released time.",
    "waiting": "No matching released slot remained at this queue position.",
    "extraction_error": "Details could not be validated. A person must check the reply."
}


def allocate(day, calls):
    techs = day["technicians"]
    occupied = {(v["tech"], v["slot"]): v["id"] for v in day["visits"]}
    ids = [v["id"] for v in day["visits"] + day["waiting"]]
    if (len(occupied) != len(day["visits"]) or len(ids) != len(set(ids))
            or any(t not in techs or s not in SLOTS for t, s in occupied)
            or any(w["slot"] not in SLOTS for w in day["waiting"])):
        raise ValueError("Invalid or duplicate reservation")
    original = set(occupied)
    decisions = {}

    def decide(visit, code, tech=None, slot=None):
        status = "scheduled" if code in ("confirmed", "moved", "promoted") else (
            code if code in ("cancelled", "waiting") else "hold")
        decisions[visit["id"]] = dict(code=code, reason=REASONS[code], status=status,
                                      tech=tech, slot=slot, human=status == "hold")

    # First free cancellations, so input order never hides a cancellation.
    moves = []
    for v in day["visits"]:
        c = calls[v["id"]]
        old = v["tech"], v["slot"]
        if c["issue"]:
            decide(v, c["issue"], *old)
        elif v["key"] == "2":
            del occupied[old]
            decide(v, "cancelled")
        elif v["key"] == "1":
            decide(v, "confirmed" if c["details"]["slot"] == v["slot"] else "conflict", *old)
        else:
            moves.append(v)

    for v in moves:
        old = v["tech"], v["slot"]
        wanted = calls[v["id"]]["details"]["slot"]
        free = [t for t in techs if (t, wanted) not in occupied]
        if wanted == v["slot"]:
            decide(v, "unchanged", *old)
        elif not free:
            decide(v, "full", *old)
        else:
            tech = v["tech"] if v["tech"] in free else free[0]
            occupied[tech, wanted] = v["id"]
            del occupied[old]
            decide(v, "moved", tech, wanted)

    # Waiting customers have pre-accepted one exact time. Skip incompatible entries.
    for w in day["waiting"]:
        cell = next(((t, w["slot"]) for t in techs
                     if (t, w["slot"]) in original and (t, w["slot"]) not in occupied), None)
        if cell:
            occupied[cell] = w["id"]
            decide(w, "promoted", *cell)
        else:
            decide(w, "waiting")
    return decisions
