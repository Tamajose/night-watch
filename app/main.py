"""Night Watch - real-time rule engine service for Byte City Bank."""
import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .pipeline import process
from .session import Orderer, Session, payload_sig
from .validation import Invalid, validate_body, validate_envelope, validate_session_start

app = FastAPI(title="Night Watch")

SESSIONS = {}   # session_id -> Session
ORDERERS = {}   # session_id -> Orderer


def err(status, code):
    return JSONResponse(status_code=status, content={"error": code})


@app.api_route("/health", methods=["GET", "HEAD"])  # uptime monitors use HEAD
async def health():
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    raw = await request.body()
    try:
        ev = json.loads(raw)
    except Exception:
        return err(400, "MALFORMED_JSON")
    if not isinstance(ev, dict):
        return err(400, "MALFORMED_JSON")

    try:
        etype = validate_envelope(ev)
        sid = ev["session_id"]
        session = SESSIONS.get(sid)
        if etype == "SESSION_START":
            validate_session_start(ev)
            if session is None:
                session = Session(sid, ev["config"])
                SESSIONS[sid] = session
                ORDERERS[sid] = Orderer(session, process)
        else:
            if session is None:
                raise Invalid("UNKNOWN_SESSION")
            validate_body(ev, etype, session.accounts)
    except Invalid as exc:
        return err(exc.status, exc.code)

    status, body = await ORDERERS[sid].submit(ev)
    return JSONResponse(status_code=status, content=body)


__all__ = ["app", "payload_sig"]
