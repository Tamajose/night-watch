"""Request validation: turns a raw event into either None (valid) or an error code.

Each invalid test event has exactly one problem, so the order of checks only
matters for being deterministic.
"""
import re
from datetime import datetime

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY = MONEY_IN | MONEY_OUT

EVENT_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE",
    "LOGIN", "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE",
    "SALARY_CREDIT", "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER",
}

SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}


class Invalid(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def parse_ts(v):
    """Epoch seconds of a contest timestamp, or None if malformed."""
    if not isinstance(v, str) or not TS_RE.match(v):
        return None
    try:
        return int(datetime.fromisoformat(v).timestamp())
    except ValueError:
        return None


def valid_date(v):
    if not isinstance(v, str) or not DATE_RE.match(v):
        return False
    try:
        datetime.strptime(v, "%Y-%m-%d")
        return True
    except ValueError:
        return False


# Field kinds -------------------------------------------------------------

def _req(obj, key, nullable=False):
    if key not in obj:
        raise Invalid("MISSING_FIELD")
    v = obj[key]
    if v is None and not nullable:
        raise Invalid("MISSING_FIELD")
    return v


def f_str(obj, key):
    v = _req(obj, key)
    if not isinstance(v, str):
        raise Invalid("INVALID_FIELD")
    return v


def f_int(obj, key, minimum=None):
    v = _req(obj, key)
    if not is_int(v):
        raise Invalid("INVALID_FIELD")
    if minimum is not None and v < minimum:
        raise Invalid("INVALID_FIELD")
    return v


def f_bool(obj, key):
    v = _req(obj, key)
    if not isinstance(v, bool):
        raise Invalid("INVALID_FIELD")
    return v


def f_enum(obj, key, values):
    v = _req(obj, key)
    if not isinstance(v, str) or v not in values:
        raise Invalid("INVALID_FIELD")
    return v


def f_ts(obj, key):
    v = _req(obj, key)
    if parse_ts(v) is None:
        raise Invalid("INVALID_FIELD")
    return v


def f_obj(obj, key):
    v = _req(obj, key)
    if not isinstance(v, dict):
        raise Invalid("INVALID_FIELD")
    return v


def f_customer(ev):
    c = f_obj(ev, "customer")
    f_str(c, "id")
    f_enum(c, "segment", SEGMENTS)
    f_enum(c, "age_band", AGE_BANDS)
    f_int(c, "account_age_days", 0)
    f_int(c, "last_active_days", 0)
    f_int(c, "avg_monthly_out", 0)
    f_str(c, "home_geo")


def f_amount(ev):
    v = _req(ev, "amount")
    if not is_int(v) or v <= 0:
        raise Invalid("INVALID_FIELD")


def f_memo(ev):
    if "memo" in ev and ev["memo"] is not None and not isinstance(ev["memo"], str):
        raise Invalid("INVALID_FIELD")


def validate_envelope(ev):
    """Checks shared by every event. Returns the event type."""
    for k in ("session_id", "seq", "type", "ts", "received_at"):
        _req(ev, k)
    if not isinstance(ev["session_id"], str):
        raise Invalid("INVALID_FIELD")
    if not is_int(ev["seq"]) or ev["seq"] < 1:
        raise Invalid("INVALID_FIELD")
    if not isinstance(ev["type"], str):
        raise Invalid("INVALID_FIELD")
    if ev["type"] not in EVENT_TYPES:
        raise Invalid("UNKNOWN_TYPE")
    f_ts(ev, "ts")
    f_ts(ev, "received_at")
    return ev["type"]


def validate_ruleset(rs):
    if not isinstance(rs, dict):
        raise Invalid("INVALID_FIELD")
    for k in ("version", "default", "rules"):
        _req(rs, k)
    if not isinstance(rs["default"], dict) or not isinstance(rs["rules"], list):
        raise Invalid("INVALID_FIELD")


def validate_session_start(ev):
    cfg = f_obj(ev, "config")
    f_ts(cfg, "night_start")
    f_ts(cfg, "night_end")
    f_int(cfg, "hold_capacity_per_hour", 0)
    f_int(cfg, "gap_timeout_ms", 0)
    accounts = _req(cfg, "accounts")
    if not isinstance(accounts, list):
        raise Invalid("INVALID_FIELD")
    for a in accounts:
        if not isinstance(a, dict):
            raise Invalid("INVALID_FIELD")
        f_str(a, "account_id")
        f_str(a, "customer_id")
        f_int(a, "balance")
    _req(cfg, "rules")
    validate_ruleset(cfg["rules"])


def validate_body(ev, etype, accounts):
    """Type-specific checks. `accounts` is the set of the night's account ids."""
    if etype == "SESSION_END":
        return
    if etype == "RULES_UPDATE":
        _req(ev, "rules")
        validate_ruleset(ev["rules"])
        return
    if etype == "ANALYST_VERDICT":
        f_int(ev, "ref_seq", 1)
        f_enum(ev, "verdict", VERDICTS)
        return

    f_customer(ev)
    if etype == "SIM_SWAP":
        return
    if etype == "LOGIN":
        f_str(ev, "device_id")
        f_str(ev, "geo")
        f_bool(ev, "success")
        return
    if etype == "DEVICE_CHANGE":
        f_str(ev, "old_device_id")
        f_str(ev, "new_device_id")
        return
    if etype == "PASSWORD_RESET":
        f_str(ev, "device_id")
        f_str(ev, "method")
        return
    if etype == "BENEFICIARY_ADD":
        b = f_obj(ev, "beneficiary")
        f_str(b, "account_id")
        f_str(b, "bank")
        f_str(b, "name")
        return

    # money events
    f_str(ev, "account_id")
    f_amount(ev)
    if etype == "TRANSFER":
        f_enum(ev, "rail", RAILS)
        f_str(ev, "device_id")
        f_str(ev, "geo")
        cp = f_obj(ev, "counterparty")
        f_str(cp, "account_id")
        f_str(cp, "bank")
        f_str(cp, "name")
        if "first_seen" not in cp:
            raise Invalid("MISSING_FIELD")
        if cp["first_seen"] is not None and not valid_date(cp["first_seen"]):
            raise Invalid("INVALID_FIELD")
        f_memo(ev)
    elif etype == "MFS_CASHOUT":
        f_str(ev, "agent_id")
        f_str(ev, "geo")
        f_memo(ev)
    elif etype == "CARD_TXN":
        f_str(ev, "card_id")
        m = f_obj(ev, "merchant")
        f_str(m, "id")
        f_str(m, "category")
        f_str(m, "country")
        f_enum(ev, "entry_mode", ENTRY_MODES)
    elif etype == "BILL_PAY":
        f_str(ev, "biller_category")
    elif etype == "SALARY_CREDIT":
        f_str(ev, "source")
    elif etype == "REMITTANCE_IN":
        f_str(ev, "source_country")

    if ev["account_id"] not in accounts:
        raise Invalid("UNKNOWN_ACCOUNT")
    if etype == "TRANSFER" and ev["rail"] == "INTERNAL":
        if ev["counterparty"]["account_id"] not in accounts:
            raise Invalid("UNKNOWN_ACCOUNT")
