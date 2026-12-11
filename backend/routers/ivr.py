"""The phone line over Twilio, and a simulator for the staff app.

Twilio calls POST /ivr/voice when someone rings the hospital's Twilio number, and again after
every key press. Every request must carry Twilio's signature (X-Twilio-Signature), made with the
account's auth token, so nobody else can drive a call. Without TWILIO_AUTH_TOKEN the line is off.

The simulator (POST /ivr/simulate) runs the same call flow from the staff app, for demos without
Twilio. It needs a staff login and demo mode, because a test call acts as the patient.
"""

import base64
import hashlib
import hmac
import os
import secrets
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.auth.session import get_current_user
from backend.services import ivr_service
from backend.services.ivr_service import Reply

router = APIRouter(prefix="/ivr", tags=["phone line"])


def _config() -> dict:
    return {
        "account_sid": os.getenv("TWILIO_ACCOUNT_SID", "").strip(),
        "auth_token": os.getenv("TWILIO_AUTH_TOKEN", "").strip(),
        "phone_number": os.getenv("TWILIO_PHONE_NUMBER", "").strip(),
        "public_url": os.getenv("TWILIO_PUBLIC_URL", "").strip().rstrip("/"),
        "voice": os.getenv("TWILIO_VOICE", "").strip() or "Polly.Aditi",
        "language": os.getenv("TWILIO_LANGUAGE", "").strip() or "en-IN",
    }


def demo() -> bool:
    return os.getenv("MEDILINK_DEMO_LOGIN") == "1"


# ------------------------------------------------------------ Twilio

def signature_ok(url: str, params: list[tuple[str, str]], signature: str, token: str) -> bool:
    """Twilio's rule: the full URL, then each POST field's name and value, sorted by name,
    signed with HMAC-SHA1 using the auth token, in base64."""
    text = url + "".join(k + v for k, v in sorted(params))
    expected = base64.b64encode(hmac.new(token.encode(), text.encode(), hashlib.sha1).digest()).decode()
    return bool(signature) and hmac.compare_digest(expected, signature)


def _public_url(request: Request, base: str) -> str:
    """The address Twilio called. Behind a tunnel such as ngrok this is not the address the server sees."""
    if not base:
        return str(request.url)
    return base + request.url.path + (f"?{request.url.query}" if request.url.query else "")


def twiml(reply: Reply, action: str, voice: str, language: str) -> str:
    says = "".join(f"<Say voice={quoteattr(voice)} language={quoteattr(language)}>{escape(t)}</Say>" for t in reply.say)
    if reply.digits:
        wait = 10 if reply.digits > 1 else 6
        body = (f'<Gather input="dtmf" numDigits="{reply.digits}" finishOnKey="#" timeout="{wait}" '
                f'action={quoteattr(action)} method="POST">{says}</Gather>'
                f'<Redirect method="POST">{escape(action)}</Redirect>')     # nothing pressed: we are asked again
    else:
        body = says + (f"<Dial>{escape(reply.dial)}</Dial>" if reply.dial else "") + ("<Hangup/>" if reply.end else "")
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'


@router.post("/voice")
async def voice(request: Request):
    config = _config()
    if not config["auth_token"]:
        raise HTTPException(503, "The phone line is not set up: TWILIO_AUTH_TOKEN is missing.")
    form = await request.form()
    params = [(k, str(v)) for k, v in form.multi_items()]
    if not signature_ok(_public_url(request, config["public_url"]), params,
                        request.headers.get("X-Twilio-Signature", ""), config["auth_token"]):
        raise HTTPException(403, "Bad Twilio signature")
    call_sid = str(form.get("CallSid") or "")
    if not call_sid or call_sid.startswith("SIM-"):
        raise HTTPException(400, "Bad call")
    digits = form.get("Digits")
    reply = await run_in_threadpool(ivr_service.handle, call_sid, str(form.get("From") or ""),
                                    str(digits) if digits is not None else None)
    action = (config["public_url"] or str(request.base_url).rstrip("/")) + "/ivr/voice"
    return Response(twiml(reply, action, config["voice"], config["language"]), media_type="application/xml")


# ------------------------------------------------------------ staff app

@router.get("/setup")
def setup(user=Depends(get_current_user)):
    c = _config()
    return {
        "ready": bool(c["auth_token"] and c["public_url"]),
        "has_account_sid": bool(c["account_sid"]), "has_auth_token": bool(c["auth_token"]),
        "phone_number": c["phone_number"] or None, "public_url": c["public_url"] or None,
        "webhook": f"{c['public_url']}/ivr/voice" if c["public_url"] else None,
        "reception_number": bool(ivr_service.reception_number()), "voice": c["voice"], "language": c["language"],
        "simulator": demo(),
    }


class SimulatedTurn(BaseModel):
    call_id: str | None = Field(default=None, max_length=40)
    caller: str = Field(default="", max_length=20)
    digits: str | None = Field(default=None, max_length=20)


@router.post("/simulate")
def simulate(data: SimulatedTurn, user=Depends(get_current_user)):
    if not demo():
        raise HTTPException(403, "The phone simulator is only available in demo mode.")
    call_id = data.call_id or f"SIM-{secrets.token_hex(8)}"
    if not call_id.startswith("SIM-"):
        raise HTTPException(400, "Bad call")
    reply = ivr_service.handle(call_id, data.caller, data.digits, simulated=True)
    return {"call_id": call_id, "say": reply.say, "digits": reply.digits, "dial": reply.dial, "end": reply.end}
