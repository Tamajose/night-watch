"""Compiler cases in the desk's style: `python -m tests.compiler_cases`."""
import json

from app.compiler import compile_text


def L(f, op, v=None):
    return {"fact": f, "op": op, "value": v}


def R(when, decision, reason, stop, freeze=False):
    return {"when": when, "decision": decision, "reason": reason, "freeze": freeze, "stop": stop}


CASES = [
    ("If the number of failed logins by this customer in the 30 minutes before this event is 3 or more, "
     "hold it for the analysts as an account takeover, and keep checking the rest.",
     R(L("f.failed_logins_30m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("Decline it as card testing when the same card has made 5 or more card payments in the 10 minutes "
     "before this one. Don't check any further rules.",
     R(L("f.card_count_10m", "gte", 5), "DECLINE", "CARD_TESTING", True)),
    ("When the number of small card payments of 100 Taka or less on the same card in the 10 minutes before "
     "this one is at least 3, and the amount is more than 5000 Taka, decline it as card testing, freeze the "
     "account, and don't check any further rules.",
     R({"all": [L("f.small_card_10m", "gte", 3), L("event.amount", "gt", 5000)]}, "DECLINE", "CARD_TESTING", True, True)),
    ("If the customer's segment is one of \"ELDERLY\" or \"EXPAT_FAMILY\", and the memo contains any of these, "
     "ignoring case: \"gift\", \"lottery\", \"prize\", hold it for the analysts as a social engineering scam "
     "and keep checking the rest.",
     R({"all": [L("event.customer.segment", "in", ["ELDERLY", "EXPAT_FAMILY"]),
                L("event.memo", "contains_any", ["gift", "lottery", "prize"])]}, "HOLD", "SOCIAL_ENGINEERING_SCAM", False)),
    ("If the customer was last active 365 days ago or more and the amount is at least 20000 Taka, decline it as a "
     "dormant reactivation and don't check any further rules.",
     R({"all": [L("event.customer.last_active_days", "gte", 365), L("event.amount", "gte", 20000)]},
       "DECLINE", "DORMANT_REACTIVATION", True)),
    ("Hold it for the analysts as mule activity, and keep checking the rest, if the number of different "
     "accounts that sent transfers to the same payee in the 30 minutes before this event, this one included, is 3 or more.",
     R(L("f.cp_senders_30m", "gte", 3), "HOLD", "MULE_ACTIVITY", False)),
    ("If the number of different accounts that sent transfers to the same payee account in the 60 minutes before "
     "this one is 4 or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.payers_60m", "gte", 4), "HOLD", "MULE_ACTIVITY", False)),
    ("If the number of different accounts that sent transfers to the same payee account in the 60 minutes before "
     "this event, including this one, is 4 or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.senders_to_cp_60m", "gte", 4), "HOLD", "MULE_ACTIVITY", False)),
    ("Approve it with no fraud reason and don't check any further rules when the transfer is sent by RTGS.",
     R(L("event.rail", "eq", "RTGS"), "APPROVE", "NONE", True)),
    ("If it is not the case that the merchant's country is one of \"BD\", and it's an online card payment, "
     "hold it for the analysts as card testing, and keep checking the rest.",
     R({"all": [{"not": L("event.merchant.country", "in", ["BD"])}, L("event.entry_mode", "eq", "ONLINE")]},
       "HOLD", "CARD_TESTING", False)),
    ("If either the customer's SIM was swapped 30 minutes ago or less or the customer's password was reset 30 "
     "minutes ago or less, and the payee is new, decline it as an account takeover and don't check any further rules.",
     R({"all": [{"any": [L("f.mins_since_sim_swap", "lte", 30), L("f.mins_since_reset", "lte", 30)]},
                L("counterparty.is_new", "eq", True)]}, "DECLINE", "ACCOUNT_TAKEOVER", True)),
    ("Decline it as mule activity when any one of these holds: the total amount of outgoing payments (transfers, "
     "MFS cash-outs, card payments or bill payments) from the same account in the 60 minutes before this one is "
     "100000 Taka or more; the number of MFS cash-outs from the same account in the 10 minutes before this one is "
     "at least 3. Keep checking the rest.",
     R({"any": [L("f.out_sum_60m", "gte", 100000), L("f.cashouts_10m", "gte", 3)]}, "DECLINE", "MULE_ACTIVITY", False)),
    ("If the amount is more than 300 percent of the customer's average monthly outgoing amount, hold it for the "
     "analysts as an account takeover and keep checking the rest.",
     R(L("txn.amount_pct_of_monthly_avg", "gt", 300), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the hour on a Dhaka clock is less than 5, and the payment is not made from the customer's home city, "
     "hold it for the analysts as an account takeover and keep checking the rest.",
     R({"all": [L("txn.hour", "lt", 5), L("txn.geo_is_home", "eq", False)]}, "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If whether the payee is new equals the number 1, decline it as an account takeover and don't check any further rules.",
     R(L("counterparty.is_new", "eq", 1), "DECLINE", "ACCOUNT_TAKEOVER", True)),
    ("If the customer's risk score is 80 or more, decline it as an account takeover and don't check any further rules.",
     R(L("unknown.fact", "gte", 80), "DECLINE", "ACCOUNT_TAKEOVER", True)),
    ("If the memo is missing or null, hold it for the analysts with no fraud reason, and keep checking the rest.",
     R(L("event.memo", "is_missing", None), "HOLD", "NONE", False)),
    ("If all of these are true: the minutes since the customer's latest device change are 15 or less, the amount "
     "is at least 10000 Taka, and the payee is new, decline it as an account takeover, freeze the account and don't "
     "check any further rules.",
     R({"all": [L("f.mins_since_device_change", "lte", 15), L("event.amount", "gte", 10000),
                L("counterparty.is_new", "eq", True)]}, "DECLINE", "ACCOUNT_TAKEOVER", True, True)),
    ("If the largest amount among the earlier transfers from the same account in the 60 minutes before this one "
     "is less than 1000 Taka, and the amount is 50000 Taka or more, hold it for the analysts as an account takeover "
     "and keep checking the rest.",
     R({"all": [L("f.tr_max_60m", "lt", 1000), L("event.amount", "gte", 50000)]}, "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the number of different MFS agents used for cash-outs from the same account in the 90 minutes before "
     "this one, counting this one, is 3 or more, decline it as mule activity and don't check any further rules.",
     R(L("f.agents_90m", "gte", 3), "DECLINE", "MULE_ACTIVITY", True)),
    ("If the memo of the latest earlier transfer from the same account contains any of these, ignoring case: "
     "\"invest\", \"bonus\", hold it for the analysts as a social engineering scam and keep checking the rest.",
     R(L("f.last_memo", "contains_any", ["invest", "bonus"]), "HOLD", "SOCIAL_ENGINEERING_SCAM", False)),
    ("If the method of the customer's latest password reset is \"CALL_CENTER\" and the payee was added as a "
     "beneficiary 10 minutes ago or less, decline it as an account takeover and don't check any further rules.",
     R({"all": [L("f.last_reset_method", "eq", "CALL_CENTER"), L("counterparty.mins_since_beneficiary_add", "lte", 10)]},
       "DECLINE", "ACCOUNT_TAKEOVER", True)),
    ("If the customer is aged 60 or more and the number of MFS cash-outs by the same customer in the 60 minutes "
     "before this one is 2 or more, hold it for the analysts as a social engineering scam and keep checking the rest.",
     R({"all": [L("event.customer.age_band", "eq", "60+"), L("f.cash_count_60m", "gte", 2)]},
       "HOLD", "SOCIAL_ENGINEERING_SCAM", False)),
    ("If the available balance is less than the number 100, approve it with no fraud reason and keep checking the rest.",
     R(L("account.balance", "lt", 100), "APPROVE", "NONE", False)),
    ("If the merchant's category is none of these: \"GROCERY\", \"PHARMACY\", and the card's largest card "
     "payment in the 30 minutes before this one is at most 50, decline it as card testing and don't check any further rules.",
     R({"all": [L("event.merchant.category", "not_in", ["GROCERY", "PHARMACY"]), L("f.card_max_30m", "lte", 50)]},
       "DECLINE", "CARD_TESTING", True)),
    ("Hold it for the analysts as an account takeover and keep checking the rest when all of an empty list of "
     "conditions are met, which is always true.",
     R({"all": []}, "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the payee's bank is something other than \"Eastern Bank\", approve it with no fraud reason and keep checking the rest.",
     R(L("event.counterparty.bank", "neq", "Eastern Bank"), "APPROVE", "NONE", False)),
    ("If the number of failed logins on the same device in the 30 minutes before this one is 2 or more, hold it for "
     "the analysts as an account takeover and keep checking the rest.",
     R(L("f.dev_fail_30m", "gte", 2), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the number of different customers who logged in or made transfers on the same device in the 60 minutes "
     "before this one is 3 or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.dev_people_60m", "gte", 3), "HOLD", "MULE_ACTIVITY", False)),
    ("If the number of transfers or MFS cash-outs of 10000 Taka or more from the same device in the 60 minutes "
     "before this one is 2 or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.dev_big_60m", "gte", 2), "HOLD", "MULE_ACTIVITY", False)),
    ("If the total amount of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the "
     "same account in the 30 minutes before this one, including this one, is more than 40000 Taka, hold it for the "
     "analysts as mule activity and keep checking the rest.",
     R(L("f.out_sum_30m_inc", "gt", 40000), "HOLD", "MULE_ACTIVITY", False)),
    ("If the total amount of transfers from the same account to payees it had never paid before in the 90 minutes "
     "before this one is 30000 Taka or more, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.out_new_sum_90m", "gte", 30000), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the customer logged in successfully 5 minutes ago or less, approve it with no fraud reason and keep checking the rest.",
     R(L("f.mins_since_login", "lte", 5), "APPROVE", "NONE", False)),
    ("If the number of different devices the customer logged in from in the 60 minutes before this one is 3 or "
     "more, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.devices_60m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the customer's account was opened 30 days ago or less and the amount is 25000 Taka or more, hold it for "
     "the analysts as mule activity and keep checking the rest.",
     R({"all": [L("event.customer.account_age_days", "lte", 30), L("event.amount", "gte", 25000)]},
       "HOLD", "MULE_ACTIVITY", False)),
    ("If the payee was first paid 2 days ago or less, hold it for the analysts as a social engineering scam and keep checking the rest.",
     R(L("counterparty.first_seen_days", "lte", 2), "HOLD", "SOCIAL_ENGINEERING_SCAM", False)),
    ("If the number of bill payments from the same account in the 20 minutes before this one is 4 or more, decline "
     "it as an account takeover and don't check any further rules.",
     R(L("f.bills_20m", "gte", 4), "DECLINE", "ACCOUNT_TAKEOVER", True)),
    ("If the device used is the new device from the customer's latest device change... ",
     None),
    ("If both the customer's segment is \"STUDENT\" and either the amount is 20000 Taka or more or the rail is one "
     "of BEFTN or RTGS, hold it for the analysts as mule activity, and keep checking the rest.",
     R({"all": [L("event.customer.segment", "eq", "STUDENT"),
                {"any": [L("event.amount", "gte", 20000), L("event.rail", "in", ["BEFTN", "RTGS"])]}]},
       "HOLD", "MULE_ACTIVITY", False)),
    ("If it's an MFS cash-out and the amount is 5000 Taka or more, hold it for the analysts as mule activity and keep checking the rest.",
     R({"all": [L("event.type", "eq", "MFS_CASHOUT"), L("event.amount", "gte", 5000)]}, "HOLD", "MULE_ACTIVITY", False)),
    ("If the number of card payments made with the same card in the 15 minutes before this one is 6 or more, "
     "decline it as card testing and don't check any further rules.",
     R(L("f.card_txn_15m", "gte", 6), "DECLINE", "CARD_TESTING", True)),
    ("If the number of card payments made with the same card in the 5 minutes before this one is 3 or more, "
     "decline it as card testing and don't check any further rules.",
     R(L("f.card_cnt_5m", "gte", 3), "DECLINE", "CARD_TESTING", True)),
    ("If the largest card payment on the same card in the 120 minutes before this one, including this one, is "
     "20000 Taka or more, hold it for the analysts as card testing and keep checking the rest.",
     R(L("f.card_max_120m", "gte", 20000), "HOLD", "CARD_TESTING", False)),
    ("If the total amount of the customer's transfers or logins in the 60 minutes before this one is more than "
     "60000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.cust_amt_60m", "gt", 60000), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same "
     "account in the 60 minutes before this one is 10 or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.out_cnt_60m", "gte", 10), "HOLD", "MULE_ACTIVITY", False)),
    ("If the customer's last failed login was 10 minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.mins_since_fail", "lte", 10), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the minutes since the account's latest outgoing payment (a transfer, MFS cash-out, card payment or bill "
     "payment) are 2 or less, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.mins_since_out", "lte", 2), "HOLD", "MULE_ACTIVITY", False)),
    ("If the memo of the latest earlier transfer or MFS cash-out from the same account is \"urgent\", hold it for the analysts as a social engineering scam and keep checking the rest.",
     R(L("f.last_out_memo", "eq", "urgent"), "HOLD", "SOCIAL_ENGINEERING_SCAM", False)),
    ("If the number of different accounts that sent transfers to the same payee in the 15 minutes before this one, including this one, is 3 or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.senders_15m", "gte", 3), "HOLD", "MULE_ACTIVITY", False)),
    ("If the largest MFS cash-out from the same account in the 45 minutes before this one is 20000 Taka or more, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.cash_max_45m", "gte", 20000), "HOLD", "MULE_ACTIVITY", False)),
    ("If the number of failed logins by the customer in the 25 minutes before this one is 2 or more, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.failed_25m", "gte", 2), "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the total amount of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 15 minutes before this one is at least 30000 Taka, hold it for the analysts as mule activity and keep checking the rest.",
     R(L("f.out_sum_15m", "gte", 30000), "HOLD", "MULE_ACTIVITY", False)),
    ("If the payee's name is \"Rakib Traders\" or the bank's analysts have confirmed the payee as a fraudster, decline it as mule activity and don't check any further rules.",
     R({"any": [L("event.counterparty.name", "eq", "Rakib Traders"), L("counterparty.confirmed_fraud", "eq", True)]},
       "DECLINE", "MULE_ACTIVITY", True)),
    ("If the amount is the string \"7000\", decline it as card testing and don't check any further rules.",
     R(L("event.amount", "eq", "7000"), "DECLINE", "CARD_TESTING", True)),
    ("If the customer's usual city is \"Dhaka\" and the cash-out was made in \"Sylhet\", hold it for the analysts as an account takeover and keep checking the rest.",
     R({"all": [L("event.customer.home_geo", "eq", "Dhaka"), L("event.geo", "eq", "Sylhet")]}, "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("If the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 25 minutes before this one is one of an empty list of values, which is never true, approve it with no fraud reason and keep checking the rest.",
     R(L("f.out_count_25m", "in", []), "APPROVE", "NONE", False)),
]


def main():
    bad = 0
    for text, exp in CASES:
        if exp is None:
            continue
        try:
            got = compile_text(text)
        except Exception as exc:
            got = {"error": repr(exc)}
        if got != exp:
            bad += 1
            print("FAIL:", text)
            print("  got:", json.dumps(got))
            print("  exp:", json.dumps(exp))
    n = sum(1 for _, e in CASES if e is not None)
    print(f"{n - bad}/{n} compiler cases correct")


if __name__ == "__main__":
    main()
