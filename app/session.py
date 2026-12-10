"""Per-night state and the re-ordering of messy deliveries.

Every valid event of a night is processed exactly once, strictly in seq order.
An event that arrives ahead of a missing one waits; if the gap is not filled
within gap_timeout_ms the missing seqs are given up and the night moves on.
All processing is synchronous code with no awaits, so on one event loop it is
atomic: a rush of requests for the same account can never double-spend.
"""
import asyncio
import json


def payload_sig(ev):
    """Identity of a delivery, ignoring the network-dependent received_at."""
    body = {k: v for k, v in ev.items() if k != "received_at"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Session:
    def __init__(self, sid, config):
        self.id = sid
        self.config = config
        self.gap_timeout = max(0, config.get("gap_timeout_ms", 1500)) / 1000.0
        self.hold_capacity = config.get("hold_capacity_per_hour", 0)
        self.accounts = {}       # account_id -> available balance
        self.account_owner = {}  # account_id -> customer_id
        for a in config["accounts"]:
            self.accounts[a["account_id"]] = a["balance"]
            self.account_owner[a["account_id"]] = a["customer_id"]
        self.ruleset = None      # compiled ruleset (dict) or None
        self.default = {"decision": "APPROVE", "reason": "NONE"}
        self.frozen = set()
        self.holds = {}          # seq -> open hold
        self.hold_used = {}      # dhaka hour bucket -> holds taken
        self.confirmed_fraud = set()
        self.history = []        # processed events in seq order (with "_t")
        self.by_seq = {}         # seq -> processed event
        self.responses = {}      # seq -> (status, body)
        self.sigs = {}           # seq -> payload signature
        self.next_seq = 1
        self.pending = {}        # seq -> (event, sig, future)
        self.timer_gen = 0
        self.timer = None


class Orderer:
    """Feeds events of one session to `process` in seq order."""

    def __init__(self, session, process):
        self.s = session
        self.process = process

    def _run(self, ev, sig):
        status, body = self.process(self.s, ev)
        seq = ev["seq"]
        self.s.responses[seq] = (status, body)
        self.s.sigs[seq] = sig
        self.s.next_seq = seq + 1
        return status, body

    def _drain(self):
        s = self.s
        while s.next_seq in s.pending:
            ev, sig, fut = s.pending.pop(s.next_seq)
            try:
                res = self._run(ev, sig)
            except Exception as exc:  # never leave a waiter hanging
                res = (500, {"error": "INTERNAL"})
                s.next_seq = ev["seq"] + 1
                print("process error", repr(exc))
            if not fut.done():
                fut.set_result(res)
        self._rearm()

    def _rearm(self):
        s = self.s
        s.timer_gen += 1
        if s.timer is not None:
            s.timer.cancel()
            s.timer = None
        if s.pending:
            gen = s.timer_gen
            s.timer = asyncio.get_running_loop().call_later(
                s.gap_timeout, self._give_up, gen)

    def _give_up(self, gen):
        s = self.s
        if gen != s.timer_gen:
            return
        s.timer = None
        if not s.pending or s.next_seq in s.pending:
            self._drain()
            return
        s.next_seq = min(s.pending)  # seqs in between are given up
        self._drain()

    async def submit(self, ev):
        s = self.s
        seq = ev["seq"]
        sig = payload_sig(ev)
        if seq in s.responses:
            if s.sigs[seq] != sig:
                return 409, {"error": "PAYLOAD_MISMATCH"}
            return s.responses[seq]
        if seq in s.pending:
            pev, psig, fut = s.pending[seq]
            if psig != sig:
                return 409, {"error": "PAYLOAD_MISMATCH"}
            return await asyncio.shield(fut)
        if seq < s.next_seq:
            return 409, {"error": "STALE_SEQ"}
        if seq == s.next_seq:
            res = self._run(ev, sig)
            self._drain()
            return res
        fut = asyncio.get_running_loop().create_future()
        s.pending[seq] = (ev, sig, fut)
        if s.timer is None:
            self._rearm()
        return await asyncio.shield(fut)
