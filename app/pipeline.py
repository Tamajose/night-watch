"""Bank mechanics: the decision pipeline of Problem Statement §10."""
from .compiler import CompileError, compile_ruleset
from .engine import run_rules
from .features import DHAKA, get_path
from .validation import MONEY_IN, MONEY_OUT, parse_ts

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
COMPILE_FAILED = (422, {"error": "COMPILATION_FAILED"})


def ack():
    return 200, dict(ACK, reason_codes=["NONE"], matched_rules=[], actions=[])


def apply_ruleset(session, rs):
    """Compile and install a ruleset. Returns False when it cannot be compiled."""
    default = rs.get("default") or {}
    try:
        compiled = compile_ruleset(rs)
    except CompileError as exc:
        print("compile failed:", exc)
        return False, default
    session.ruleset = compiled
    session.default = {"decision": default.get("decision", "APPROVE"),
                       "reason": default.get("reason", "NONE")}
    return True, default


def explain(decision, reasons, matched, facts, extra=""):
    parts = []
    if matched:
        parts.append(f"{decision} by {', '.join(matched)} ({', '.join(reasons)})")
    else:
        parts.append(f"{decision} ({', '.join(reasons)})")
    if facts:
        parts.append("facts: " + ", ".join(f"{k}={_fmt(v)}" for k, v in facts.items()))
    if extra:
        parts.append(extra)
    return "; ".join(parts) + "."


def _fmt(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def process(session, ev):
    """Process one valid, new event of the night in seq order."""
    t = parse_ts(ev["ts"])
    etype = ev["type"]
    stored = dict(ev)
    stored["_t"] = t

    if etype == "SESSION_START":
        ok, default = apply_ruleset(session, ev["config"]["rules"])
        if not ok:
            session.ruleset = None
            session.default = {"decision": default.get("decision", "APPROVE"),
                               "reason": default.get("reason", "NONE")}
        result = ack() if ok else COMPILE_FAILED
    elif etype == "RULES_UPDATE":
        ok, _ = apply_ruleset(session, ev["rules"])
        result = ack() if ok else COMPILE_FAILED
    elif etype == "ANALYST_VERDICT":
        verdict(session, ev)
        result = ack()
    elif etype in MONEY_IN:
        result = money_in(session, ev)
    elif etype in MONEY_OUT:
        result = money_out(session, ev, t)
    else:
        result = ack()

    session.history.append(stored)
    session.by_seq[ev["seq"]] = stored
    return result


def money_in(session, ev):
    acc = ev["account_id"]
    session.accounts[acc] += ev["amount"]
    return 200, {"decision": "APPROVE", "reason_codes": ["NONE"], "matched_rules": [],
                 "actions": [], "balance_after": session.accounts[acc], "facts": {},
                 "explanation": f"Incoming {ev['type']} of {ev['amount']} credited; no rules apply."}


def money_out(session, ev, t):
    acc = ev["account_id"]
    amount = ev["amount"]
    seq = ev["seq"]

    if acc in session.frozen:
        return 200, {"decision": "DECLINE", "reason_codes": ["ACCOUNT_FROZEN"],
                     "matched_rules": [], "actions": [],
                     "balance_after": session.accounts[acc], "facts": {},
                     "explanation": f"DECLINE: account {acc} is frozen."}
    if session.accounts[acc] < amount:
        return 200, {"decision": "DECLINE", "reason_codes": ["INSUFFICIENT_FUNDS"],
                     "matched_rules": [], "actions": [],
                     "balance_after": session.accounts[acc], "facts": {},
                     "explanation": f"DECLINE: available balance {session.accounts[acc]} is lower than {amount}."}

    decision, reasons, matched, freeze, facts = run_rules(
        session.ruleset, session.default, ev, t, session, session.history)
    extra = ""

    if decision == "HOLD":
        bucket = (t + DHAKA) // 3600
        used = session.hold_used.get(bucket, 0)
        if used >= session.hold_capacity:
            decision = "APPROVE"
            reasons = ["HOLD_CAPACITY_EXCEEDED"]
            extra = "analyst hold capacity for this hour is used up, so it is approved"
        else:
            session.hold_used[bucket] = used + 1

    actions = []
    if decision == "DECLINE" and freeze:
        actions = [{"type": "FREEZE", "account_id": acc}]
        session.frozen.add(acc)

    internal_to = None
    if ev["type"] == "TRANSFER" and ev.get("rail") == "INTERNAL":
        internal_to = get_path(ev, "counterparty.account_id")

    if decision == "APPROVE":
        session.accounts[acc] -= amount
        if internal_to in session.accounts:
            session.accounts[internal_to] += amount
    elif decision == "HOLD":
        session.accounts[acc] -= amount
        session.holds[seq] = {"account": acc, "amount": amount, "to": internal_to}

    body = {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
            "actions": actions, "balance_after": session.accounts[acc], "facts": facts,
            "explanation": explain(decision, reasons, matched, facts, extra)}
    return 200, body


def verdict(session, ev):
    ref = ev["ref_seq"]
    target = session.by_seq.get(ref)
    if target is None:
        return
    hold = session.holds.pop(ref, None)
    if hold is not None:
        if ev["verdict"] == "FRAUD":
            session.accounts[hold["account"]] += hold["amount"]
        else:
            if hold["to"] in session.accounts:
                session.accounts[hold["to"]] += hold["amount"]
    if ev["verdict"] == "FRAUD" and target["type"] == "TRANSFER":
        payee = get_path(target, "counterparty.account_id")
        if payee is not None:
            session.confirmed_fraud.add(payee)
