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


def seq_conflicts(session, ev):
    """A re-delivery of a known seq with a different payload is a conflict.

    Checked before field validation so that changing a field on an
    already-seen event is a payload mismatch, not a validation error.
    """
    seq = ev["seq"]
    sig = payload_sig(ev)
    if seq in session.responses:
        return session.sigs.get(seq) != sig
    if seq in session.pending:
        return session.pending[seq][1] != sig
    return False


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
        if session is not None and seq_conflicts(session, ev):
            return err(409, "PAYLOAD_MISMATCH")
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
