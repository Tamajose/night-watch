"""Built-in facts and history features (Rule Language §1.5, §1.6, §2).

`history` is the list of valid, non-duplicate events already processed in the
night, in seq order. Each stored event carries its epoch seconds in "_t".
"""
import unicodedata  # noqa: F401  (kept for parity with engine imports)
from datetime import date

OUT4 = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})
DHAKA = 6 * 3600

KEY_ACCOUNT = "account_id"
KEY_CUSTOMER = "customer.id"
KEY_CARD = "card_id"
KEY_DEVICE = "device_id"
KEY_PAYEE = "counterparty.account_id"


def get_path(ev, path):
    cur = ev
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def same(a, b):
    return a is not None and b is not None and type(a) is type(b) and a == b


def _failed(e):
    return e.get("success") is False


def _succeeded(e):
    return e.get("success") is True


def _big(e):
    a = e.get("amount")
    return isinstance(a, int) and not isinstance(a, bool) and a >= 10000


def _small(e):
    a = e.get("amount")
    return isinstance(a, int) and not isinstance(a, bool) and a <= 100


def _new_payee(e):
    return get_path(e, "counterparty.first_seen") is None


def F(agg, types, key, window=None, inc=False, filt=None, field=None):
    return {"agg": agg, "types": frozenset(types), "key": key, "window": window,
            "inc": inc, "filter": filt, "field": field}


FEATURES = {
    "f.agents_90m": F("distinct", {"MFS_CASHOUT"}, KEY_ACCOUNT, 90, True, field="agent_id"),
    "f.bills_20m": F("count", {"BILL_PAY"}, KEY_ACCOUNT, 20),
    "f.card_30m": F("count", {"CARD_TXN"}, KEY_CARD, 30),
    "f.card_cnt_5m": F("count", {"CARD_TXN"}, KEY_CARD, 5),
    "f.card_count_10m": F("count", {"CARD_TXN"}, KEY_CARD, 10),
    "f.card_max_120m": F("max", {"CARD_TXN"}, KEY_CARD, 120, True, field="amount"),
    "f.card_max_30m": F("max", {"CARD_TXN"}, KEY_CARD, 30, field="amount"),
    "f.card_txn_15m": F("count", {"CARD_TXN"}, KEY_CARD, 15),
    "f.cash_count_60m": F("count", {"MFS_CASHOUT"}, KEY_CUSTOMER, 60),
    "f.cash_max_45m": F("max", {"MFS_CASHOUT"}, KEY_ACCOUNT, 45, field="amount"),
    "f.cashouts_10m": F("count", {"MFS_CASHOUT"}, KEY_ACCOUNT, 10),
    "f.cp_senders_30m": F("distinct", {"TRANSFER"}, KEY_PAYEE, 30, True, field="account_id"),
    "f.cust_amt_60m": F("sum", {"TRANSFER", "LOGIN"}, KEY_CUSTOMER, 60, field="amount"),
    "f.dev_big_60m": F("count", {"TRANSFER", "MFS_CASHOUT"}, KEY_DEVICE, 60, filt="big"),
    "f.dev_fail_30m": F("count", {"LOGIN"}, KEY_DEVICE, 30, filt="failed"),
    "f.dev_people_60m": F("distinct", {"LOGIN", "TRANSFER"}, KEY_DEVICE, 60, field="customer.id"),
    "f.devices_60m": F("distinct", {"LOGIN"}, KEY_CUSTOMER, 60, field="device_id"),
    "f.failed_25m": F("count", {"LOGIN"}, KEY_CUSTOMER, 25, filt="failed"),
    "f.last_memo": F("last", {"TRANSFER"}, KEY_ACCOUNT, field="memo"),
    "f.last_out_memo": F("last", {"TRANSFER", "MFS_CASHOUT"}, KEY_ACCOUNT, field="memo"),
    "f.last_reset_method": F("last", {"PASSWORD_RESET"}, KEY_CUSTOMER, field="method"),
    "f.mins_since_device_change": F("since", {"DEVICE_CHANGE"}, KEY_CUSTOMER),
    "f.mins_since_fail": F("since", {"LOGIN"}, KEY_CUSTOMER, filt="failed"),
    "f.mins_since_login": F("since", {"LOGIN"}, KEY_CUSTOMER, filt="succeeded"),
    "f.mins_since_out": F("since", OUT4, KEY_ACCOUNT),
    "f.mins_since_reset": F("since", {"PASSWORD_RESET"}, KEY_CUSTOMER),
    "f.mins_since_sim_swap": F("since", {"SIM_SWAP"}, KEY_CUSTOMER),
    "f.new_device": F("last", {"DEVICE_CHANGE"}, KEY_CUSTOMER, field="new_device_id"),
    "f.out_cnt_60m": F("count", OUT4, KEY_ACCOUNT, 60),
    "f.out_new_sum_90m": F("sum", {"TRANSFER"}, KEY_ACCOUNT, 90, filt="new_payee", field="amount"),
    "f.out_sum_30m_inc": F("sum", OUT4, KEY_ACCOUNT, 30, True, field="amount"),
    "f.payers_60m": F("distinct", {"TRANSFER"}, KEY_PAYEE, 60, field="account_id"),
    "f.senders_15m": F("distinct", {"TRANSFER"}, KEY_PAYEE, 15, True, field="account_id"),
    "f.senders_to_cp_60m": F("distinct", {"TRANSFER"}, KEY_PAYEE, 60, True, field="account_id"),
    "f.small_card_10m": F("count", {"CARD_TXN"}, KEY_CARD, 10, filt="small"),
    "f.tr_max_60m": F("max", {"TRANSFER"}, KEY_ACCOUNT, 60, field="amount"),
}
for _n in (20, 30, 45, 60):
    FEATURES[f"f.failed_logins_{_n}m"] = F("count", {"LOGIN"}, KEY_CUSTOMER, _n, filt="failed")
for _n in (10, 15, 20, 25, 30):
    FEATURES[f"f.out_count_{_n}m"] = F("count", OUT4, KEY_ACCOUNT, _n)
for _n in (15, 30, 60, 90):
    FEATURES[f"f.out_sum_{_n}m"] = F("sum", OUT4, KEY_ACCOUNT, _n, field="amount")

FILTERS = {"failed": _failed, "succeeded": _succeeded, "big": _big,
           "small": _small, "new_payee": _new_payee, None: lambda e: True}

BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}


def is_known_keyword(name):
    return name in FEATURES or name in BUILTINS


def _typekey(v):
    return (type(v).__name__, v if not isinstance(v, (dict, list)) else repr(v))


def compute_feature(name, ev, t, history):
    spec = FEATURES[name]
    kv = get_path(ev, spec["key"])
    if kv is None:
        return None
    filt = FILTERS[spec["filter"]]
    w = spec["window"]
    rows = []
    for h in history:
        if h["type"] not in spec["types"]:
            continue
        if not same(get_path(h, spec["key"]), kv):
            continue
        if w is not None and not (t - w * 60 <= h["_t"] <= t):
            continue
        if not filt(h):
            continue
        rows.append(h)
    if spec["inc"] and ev["type"] in spec["types"] and filt(ev):
        rows.append(ev)

    agg = spec["agg"]
    if agg == "count":
        return len(rows)
    if agg == "distinct":
        vals = {_typekey(v) for v in (get_path(r, spec["field"]) for r in rows) if v is not None}
        return len(vals)
    if agg == "sum":
        total = 0
        for r in rows:
            a = get_path(r, spec["field"])
            if isinstance(a, int) and not isinstance(a, bool):
                total += a
        return total
    if agg == "max":
        vals = [get_path(r, spec["field"]) for r in rows]
        vals = [v for v in vals if isinstance(v, int) and not isinstance(v, bool)]
        return max(vals) if vals else None
    if agg == "last":
        if not rows:
            return None
        return get_path(rows[-1], spec["field"])
    if agg == "since":
        if not rows:
            return None
        return (t - rows[-1]["_t"]) // 60
    return None


def dhaka_date(t):
    return date.fromordinal(date(1970, 1, 1).toordinal() + (t + DHAKA) // 86400)


def compute_builtin(name, ev, t, session, history):
    etype = ev["type"]
    out = etype in OUT4
    if name == "account.balance":
        return session.accounts.get(ev.get("account_id")) if out else None
    if name == "txn.hour":
        return ((t + DHAKA) // 3600) % 24 if out else None
    if name == "txn.geo_is_home":
        if not out or ev.get("geo") is None:
            return None
        return ev.get("geo") == get_path(ev, "customer.home_geo")
    if name == "txn.amount_pct_of_monthly_avg":
        if not out:
            return None
        avg = get_path(ev, "customer.avg_monthly_out") or 0
        return (ev["amount"] * 100) // max(1, avg)
    if etype != "TRANSFER":
        return None
    cp = ev.get("counterparty") or {}
    if name == "counterparty.is_new":
        return cp.get("first_seen") is None
    if name == "counterparty.first_seen_days":
        fs = cp.get("first_seen")
        if fs is None:
            return None
        try:
            d = date.fromisoformat(fs)
        except ValueError:
            return None
        return (dhaka_date(t) - d).days
    if name == "counterparty.confirmed_fraud":
        return cp.get("account_id") in session.confirmed_fraud
    if name == "counterparty.mins_since_beneficiary_add":
        cust = get_path(ev, "customer.id")
        payee = cp.get("account_id")
        last = None
        for h in history:
            if (h["type"] == "BENEFICIARY_ADD" and same(get_path(h, "customer.id"), cust)
                    and same(get_path(h, "beneficiary.account_id"), payee)):
                last = h
        if last is None:
            return None
        return (t - last["_t"]) // 60
    return None


def fact_value(name, ev, t, session, history):
    """Value of any fact keyword for the current event; None means missing."""
    if name.startswith("event."):
        return get_path(ev, name[len("event."):])
    if name in FEATURES:
        return compute_feature(name, ev, t, history)
    if name in BUILTINS:
        return compute_builtin(name, ev, t, session, history)
    return None
