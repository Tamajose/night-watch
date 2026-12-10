"""Evaluation of compiled rules (Rule Language §1.3, §1.4)."""
import unicodedata

from .features import fact_value, is_known_keyword

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def jtype(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "num"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return "arr"
    return "obj"


def _eq(a, b):
    return jtype(a) == jtype(b) and a == b


def _norm(s):
    return unicodedata.normalize("NFC", s).lower()


def leaf(v, op, value):
    if op == "is_missing":
        return v is None
    if v is None:
        return False
    if op == "eq":
        return _eq(v, value)
    if op == "neq":
        return jtype(v) == jtype(value) and v != value
    if op in ("gt", "gte", "lt", "lte"):
        if jtype(v) != "num" or jtype(value) != "num":
            return False
        return {"gt": v > value, "gte": v >= value, "lt": v < value, "lte": v <= value}[op]
    if op == "in":
        return isinstance(value, list) and any(_eq(v, e) for e in value)
    if op == "not_in":
        return isinstance(value, list) and not any(_eq(v, e) for e in value)
    if op == "contains_any":
        if not isinstance(v, str) or not isinstance(value, list):
            return False
        nv = _norm(v)
        return any(isinstance(e, str) and _norm(e) in nv for e in value)
    return False


def evaluate(cond, get):
    if "all" in cond:
        return all(evaluate(c, get) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, get) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], get)
    return leaf(get(cond["fact"]), cond["op"], cond.get("value"))


def facts_of(cond, out):
    if "all" in cond:
        for c in cond["all"]:
            facts_of(c, out)
    elif "any" in cond:
        for c in cond["any"]:
            facts_of(c, out)
    elif "not" in cond:
        facts_of(cond["not"], out)
    else:
        if cond["fact"] not in out:
            out.append(cond["fact"])
    return out


def run_rules(ruleset, default, ev, t, session, history):
    """Returns (decision, reason_codes, matched_rule_ids, freeze, facts)."""
    cache = {}

    def get(name):
        if name not in cache:
            cache[name] = fact_value(name, ev, t, session, history)
        return cache[name]

    rules = [] if ruleset is None else ruleset["rules"]
    facts = {}
    for r in rules:
        for name in facts_of(r["when"], []):
            if name.startswith("event.") or not is_known_keyword(name):
                continue
            facts[name] = get(name)

    matched = []
    for r in rules:
        if evaluate(r["when"], get):
            matched.append(r)
            if r["stop"]:
                break

    if not matched:
        return default["decision"], [default["reason"]], [], False, facts

    decision = max((r["decision"] for r in matched), key=lambda d: SEVERITY[d])
    reasons = []
    for r in matched:
        if r["decision"] == decision and r["reason"] not in reasons:
            reasons.append(r["reason"])
    if len(reasons) > 1 and "NONE" in reasons:
        reasons.remove("NONE")
    freeze = decision == "DECLINE" and any(
        r["decision"] == "DECLINE" and r["freeze"] for r in matched)
    return decision, reasons, [r["id"] for r in matched], freeze, facts
