"""Mechanics scenarios: run with `python -m tests.scenarios`."""
import asyncio
import json
import random

import httpx

from app.main import app

FAILS = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))
    if not cond:
        FAILS.append(name)


CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
        "home_geo": "Rajshahi", "account_age_days": 1000, "last_active_days": 1}
CUST2 = dict(CUST, id="C-2")


def ts(minute, second=0):
    h, m = divmod(minute, 60)
    return f"2026-12-10T{22 + h:02d}:{m:02d}:{second:02d}+06:00"


def start(sid, rules, balance=100000, cap=5, gap=1500):
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": ts(0), "received_at": ts(0),
            "config": {"night_start": ts(0), "night_end": "2026-12-11T04:00:00+06:00",
                       "hold_capacity_per_hour": cap, "gap_timeout_ms": gap,
                       "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": balance},
                                    {"account_id": "A-2", "customer_id": "C-2", "balance": 500}],
                       "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"},
                                 "rules": rules}}}


def transfer(sid, seq, minute, amount, payee="X-9", rail="NPSB", first_seen=None, acc="A-1", cust=CUST, memo=None):
    ev = {"session_id": sid, "seq": seq, "type": "TRANSFER", "ts": ts(minute, seq % 60), "received_at": ts(minute, seq % 60),
          "customer": cust, "account_id": acc, "amount": amount, "rail": rail, "device_id": "D-1",
          "geo": "Dhaka", "counterparty": {"account_id": payee, "bank": "B", "name": "N", "first_seen": first_seen}}
    if memo is not None:
        ev["memo"] = memo
    return ev


def simple(sid, seq, minute, etype, **kw):
    ev = {"session_id": sid, "seq": seq, "type": etype, "ts": ts(minute, seq % 60), "received_at": ts(minute, seq % 60)}
    ev.update(kw)
    return ev


async def main():
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=20)

    async def post(ev):
        r = await c.post("/decide", content=json.dumps(ev) if not isinstance(ev, str) else ev)
        return r.status_code, r.json()

    # ---------------- validation
    sid = "V"
    s, b = await post(start(sid, []))
    check("start ack", s == 200 and b["decision"] == "ACK", b)
    s, b = await post("{not json")
    check("malformed json", (s, b.get("error")) == (400, "MALFORMED_JSON"), b)
    s, b = await post("[1,2]")
    check("json array", (s, b.get("error")) == (400, "MALFORMED_JSON"), b)
    ev = transfer(sid, 2, 1, 100)
    del ev["amount"]
    s, b = await post(ev)
    check("missing amount", (s, b.get("error")) == (400, "MISSING_FIELD"), b)
    ev = transfer(sid, 2, 1, 100)
    ev["amount"] = -5
    s, b = await post(ev)
    check("negative amount", (s, b.get("error")) == (400, "INVALID_FIELD"), b)
    ev = transfer(sid, 2, 1, 100)
    ev["amount"] = 10.5
    s, b = await post(ev)
    check("float amount", (s, b.get("error")) == (400, "INVALID_FIELD"), b)
    ev = transfer(sid, 2, 1, 100, rail="SWIFT")
    s, b = await post(ev)
    check("unknown rail", (s, b.get("error")) == (400, "INVALID_FIELD"), b)
    ev = transfer(sid, 2, 1, 100)
    ev["ts"] = "2026-12-10 22:01:00"
    s, b = await post(ev)
    check("bad ts", (s, b.get("error")) == (400, "INVALID_FIELD"), b)
    ev = transfer(sid, 2, 1, 100)
    ev["type"] = "WIRE"
    s, b = await post(ev)
    check("unknown type", (s, b.get("error")) == (400, "UNKNOWN_TYPE"), b)
    s, b = await post(transfer("NOPE", 2, 1, 100))
    check("unknown session", (s, b.get("error")) == (400, "UNKNOWN_SESSION"), b)
    s, b = await post(transfer(sid, 2, 1, 100, acc="A-404"))
    check("unknown account", (s, b.get("error")) == (400, "UNKNOWN_ACCOUNT"), b)
    s, b = await post(transfer(sid, 2, 1, 100, rail="INTERNAL", payee="A-404"))
    check("unknown internal payee", (s, b.get("error")) == (400, "UNKNOWN_ACCOUNT"), b)
    ev = transfer(sid, 2, 1, 100)
    del ev["counterparty"]["first_seen"]
    s, b = await post(ev)
    check("missing first_seen key", (s, b.get("error")) == (400, "MISSING_FIELD"), b)
    ev = transfer(sid, 2, 1, 100)
    ev["memo"] = None
    s, b = await post(ev)
    check("null memo is fine", s == 200 and b["decision"] == "APPROVE" and b["balance_after"] == 99900, b)

    # ---------------- duplicates, mismatch, gap, stale
    s2, b2 = await post(ev)
    check("duplicate same answer", (s2, b2) == (s, b), b2)
    ev2 = dict(ev, amount=101)
    s2, b2 = await post(ev2)
    check("payload mismatch", (s2, b2.get("error")) == (409, "PAYLOAD_MISMATCH"), b2)
    ev4 = transfer(sid, 4, 3, 100)
    t0 = asyncio.get_running_loop().time()
    s4, b4 = await post(ev4)
    dt = asyncio.get_running_loop().time() - t0
    check("gap given up after timeout", s4 == 200 and 1.3 < dt < 3.0, (s4, b4, dt))
    s3, b3 = await post(transfer(sid, 3, 2, 100))
    check("late copy is stale", (s3, b3.get("error")) == (409, "STALE_SEQ"), b3)

    # out-of-order wave
    evs = [transfer(sid, 7, 5, 10), transfer(sid, 5, 4, 10), transfer(sid, 6, 4, 10)]
    res = await asyncio.gather(*(post(e) for e in evs))
    bals = {e["seq"]: r[1]["balance_after"] for e, r in zip(evs, res)}
    check("ooo processed in seq order", bals == {5: 99790, 6: 99780, 7: 99770}, bals)

    # ---------------- rush hour: 30 concurrent, only 10 fit
    sid = "R"
    await post(start(sid, [], balance=1000))
    evs = [transfer(sid, i, 1, 100) for i in range(2, 32)]
    random.shuffle(evs)
    res = await asyncio.gather(*(post(e) for e in evs))
    approved = sum(1 for s, b in res if b["decision"] == "APPROVE")
    funds = sum(1 for s, b in res if b["reason_codes"] == ["INSUFFICIENT_FUNDS"])
    check("rush: exactly 10 approved", approved == 10 and funds == 20, (approved, funds))

    # ---------------- holds, capacity, verdicts, freeze
    hold_rule = {"id": "H1", "priority": 10, "enabled": True,
                 "text": "If the amount is 1000 Taka or more, hold it for the analysts as mule activity, and keep checking the rest."}
    freeze_rule = {"id": "D1", "priority": 5, "enabled": True,
                   "text": "Decline it as an account takeover and freeze the account when the amount is at least 90000 Taka. Don't check any further rules."}
    fraud_rule = {"id": "F1", "priority": 1, "enabled": True,
                  "text": "If the bank's analysts have confirmed the payee as a fraudster, decline it as mule activity and don't check any further rules."}
    sid = "H"
    await post(start(sid, [hold_rule, freeze_rule, fraud_rule], cap=1))
    s, b = await post(transfer(sid, 2, 1, 5000, payee="X-1"))
    check("hold", b["decision"] == "HOLD" and b["balance_after"] == 95000 and b["reason_codes"] == ["MULE_ACTIVITY"], b)
    s, b = await post(transfer(sid, 3, 2, 2000, payee="X-2"))
    check("capacity exceeded", b["decision"] == "APPROVE" and b["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
          and b["matched_rules"] == ["H1"] and b["balance_after"] == 93000, b)
    s, b = await post(simple(sid, 4, 3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
    check("verdict ack", b == {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}, b)
    s, b = await post(transfer(sid, 5, 4, 10, payee="X-1"))
    check("fraud released + confirmed payee", b["decision"] == "DECLINE" and b["balance_after"] == 98000
          and b["facts"].get("counterparty.confirmed_fraud") is True, b)
    s, b = await post(transfer(sid, 6, 5, 90000, payee="X-3"))
    check("freeze", b["decision"] == "DECLINE" and b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}], b)
    s, b = await post(transfer(sid, 7, 6, 10, payee="X-4"))
    check("frozen declines", b["reason_codes"] == ["ACCOUNT_FROZEN"] and b["matched_rules"] == [], b)
    s, b = await post(simple(sid, 8, 7, "SALARY_CREDIT", customer=CUST, account_id="A-1", amount=500, source="ACME"))
    check("credit into frozen", b["decision"] == "APPROVE" and b["balance_after"] == 98500, b)

    # LEGIT capture on internal transfer
    sid = "L"
    await post(start(sid, [hold_rule], cap=5))
    s, b = await post(transfer(sid, 2, 1, 5000, payee="A-2", rail="INTERNAL"))
    check("internal hold", b["decision"] == "HOLD", b)
    await post(simple(sid, 3, 2, "ANALYST_VERDICT", ref_seq=2, verdict="LEGIT"))
    s, b = await post(transfer(sid, 4, 3, 5400, payee="A-1", rail="INTERNAL", acc="A-2", cust=CUST2))
    check("legit credited receiver", b["decision"] == "HOLD" and b["balance_after"] == 100, b)
    await post(simple(sid, 5, 4, "ANALYST_VERDICT", ref_seq=2, verdict="LEGIT"))
    s, b = await post(transfer(sid, 6, 5, 10, payee="A-1", rail="INTERNAL", acc="A-2", cust=CUST2))
    check("repeated verdict no effect", b["balance_after"] == 90, b)

    await c.aclose()
    print(f"\n{len(FAILS)} failures" if FAILS else "\nall scenarios passed")


if __name__ == "__main__":
    asyncio.run(main())
