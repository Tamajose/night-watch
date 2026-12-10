# Night Watch

Real-time fraud rule engine for Byte City Bank (BYTE CITY AI Hackathon, RUET CSE Fest 2K27, Mission 01).

Endpoints:

- `GET /health` -> `{"status":"ok"}`
- `POST /decide` -> one decision per bank event

Run locally:

```
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
