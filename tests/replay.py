"""Replay a Night file (e.g. data/Night_Watch_Night_0.json) against the app.

Usage:
    python -m tests.replay data/Night_Watch_Night_0.json            # in-process
    python -m tests.replay data/Night_Watch_Night_0.json --url https://host

Deliveries of the same out-of-order block are sent concurrently in the listed
order with a small stagger, exactly like the grader's waves.
"""
import asyncio
import json
import sys

import httpx

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after")


def compare(expected_status, expected, status, got):
    problems = []
    if status != expected_status:
        problems.append(f"status {status} != {expected_status}")
    if expected_status != 200:
        if got.get("error") != expected.get("error"):
            problems.append(f"error {got.get('error')} != {expected.get('error')}")
        return problems
    for k in GRADED:
        if k == "balance_after" and expected.get(k) is None:
            continue
        if got.get(k) != expected.get(k):
            problems.append(f"{k}: {got.get(k)!r} != {expected.get(k)!r}")
    for k, v in (expected.get("facts") or {}).items():
        gv = (got.get("facts") or {}).get(k, "<absent>")
        if gv != v or type(gv) is not type(v):
            problems.append(f"facts.{k}: {gv!r} != {v!r}")
    return problems


async def run(path, url=None):
    night = json.load(open(path, encoding="utf-8"))
    if url:
        client = httpx.AsyncClient(base_url=url, timeout=10)
    else:
        from app.main import app
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=10)

    deliveries = night["deliveries"]
    groups, i = [], 0
    while i < len(deliveries):
        d = deliveries[i]
        if d.get("wave") == "seq":
            groups.append([d])
            i += 1
            continue
        key = (d.get("wave"), d.get("block"))
        g = []
        while i < len(deliveries) and (deliveries[i].get("wave"), deliveries[i].get("block")) == key:
            g.append(deliveries[i])
            i += 1
        groups.append(g)

    fails = total = 0

    async def send(d, delay):
        await asyncio.sleep(delay)
        r = await client.post("/decide", content=json.dumps(d["event"]))
        try:
            body = r.json()
        except Exception:
            body = {"raw": r.text}
        return d, r.status_code, body

    for g in groups:
        results = await asyncio.gather(*(send(d, k * 0.02) for k, d in enumerate(g)))
        for d, status, body in results:
            total += 1
            probs = compare(d["status"], d["body"], status, body)
            seq = d["event"].get("seq")
            if probs:
                fails += 1
                print(f"FAIL seq={seq} type={d['event'].get('type')}: " + "; ".join(probs))
            else:
                print(f"ok   seq={seq} type={d['event'].get('type')} -> {body.get('decision', body.get('error'))}")
    await client.aclose()
    print(f"\n{night.get('night')}: {total - fails}/{total} deliveries correct")
    return fails


if __name__ == "__main__":
    args = sys.argv[1:]
    url = None
    if "--url" in args:
        url = args[args.index("--url") + 1]
        args = [a for a in args if a not in ("--url", url)]
    sys.exit(1 if asyncio.run(run(args[0] if args else "data/Night_Watch_Night_0.json", url)) else 0)
