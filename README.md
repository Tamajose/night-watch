# Night Watch

| Endpoint | Purpose |
|---|---|
| `GET /health` | `{"status":"ok"}` |
| `POST /decide` | one decision per bank event |

## How it works

| File | Responsibility |
|---|---|
| `app/validation.py` | exact 400 error codes for malformed events |
| `app/session.py` | per-night state, seq re-ordering, gap timeout, duplicates |
| `app/compiler.py` | spoken English rule -> condition tree + outcome (deterministic, no AI API) |
| `app/features.py` | built-in facts and history features of the keyword table |
| `app/engine.py` | rule evaluation with strict types |
| `app/pipeline.py` | bank mechanics: funds, holds, capacity, freeze, verdicts |

Key choices:

- **Concurrency:** an event is processed in one synchronous step on a single event loop,
   so simultaneous requests for one account can never double-spend. Run **one worker**.
- __Ordering:__ an early event waits for the missing ones; after `gap_timeout_ms`
   the gap is given up and a late copy gets `409 STALE_SEQ`.
- **Rules:** outcome words are fixed by the desk's conventions, so they are read first;
   the rest is split by the grouping words (`both`, `either`, `any one of these`,
   `it is not the case that`) and each phrase is matched to a keyword.
- **State** is in memory: a restart loses the nights in progress.

## Run

```sh
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1

```

## Test

```sh
python -m tests.replay data/Night_Watch_Night_0.json
python -m tests.scenarios
python -m tests.compiler_cases

```

Replay against a deployed service:

```sh
python -m tests.replay data/Night_Watch_Night_0.json --url https://YOUR-SERVICE

```

Restart the service (or change the file's `session_id`) before replaying a second time.
