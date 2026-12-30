#!/usr/bin/env python3
"""
TailorFlow Voice Calling Agent Relay (Human-Voice Calls)
Supports:
  - Sarvam AI TTS (Marathi mr-IN, Hindi hi-IN, English en-IN)
  - Exotel / Twilio outbound phone call trigger
Note: Outbound cellular calls require internet + your API keys.
Set VOICE_WEBHOOK_URL in TailorFlow Settings to:
  http://127.0.0.1:8770/call
Run: python3 voice_agent.py
"""

import base64
import json
import os
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("VOICE_AGENT_PORT", "8770"))

# Configure via environment variables or edit below:
SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "")
EXOTEL_SID = os.environ.get("EXOTEL_SID", "")
EXOTEL_API_KEY = os.environ.get("EXOTEL_API_KEY", "")
EXOTEL_API_TOKEN = os.environ.get("EXOTEL_API_TOKEN", "")
EXOTEL_CALLER_ID = os.environ.get("EXOTEL_CALLER_ID", "")
EXOTEL_FLOW_URL = os.environ.get("EXOTEL_FLOW_URL", "")  # Optional Exotel voice flow / applet URL


def synthesize_sarvam_tts(text: str, language: str = "mr-IN", speaker: str = "meera") -> dict:
    """Calls Sarvam AI TTS API to generate natural human-voice audio (base64 WAV)."""
    if not SARVAM_API_KEY:
        return {"ok": False, "error": "SARVAM_API_KEY not set"}
    payload = {
        "inputs": [text],
        "target_language_code": language,
        "speaker": speaker,
        "model": "bulbul:v1",
    }
    req = urllib.request.Request(
        "https://api.sarvam.ai/text-to-speech",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "api-subscription-key": SARVAM_API_KEY,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return {"ok": True, "audios": data.get("audios", [])}


def trigger_exotel_call(to_phone: str) -> dict:
    """Places an outbound voice call via Exotel API."""
    if not all([EXOTEL_SID, EXOTEL_API_KEY, EXOTEL_API_TOKEN, EXOTEL_CALLER_ID]):
        return {"ok": False, "error": "Missing Exotel credentials (EXOTEL_SID, API_KEY, API_TOKEN, CALLER_ID)."}
    digits = "".join(c for c in to_phone if c.isdigit())
    if len(digits) == 10:
        digits = "0" + digits
    url = f"https://api.exotel.com/v1/Accounts/{EXOTEL_SID}/Calls/connect.json"
    form = urllib.parse.urlencode({
        "From": digits,
        "CallerId": EXOTEL_CALLER_ID,
        "Url": EXOTEL_FLOW_URL or "http://my.exotel.com/exoml/start_voice/your_app_id",
    }).encode("utf-8")
    auth = base64.b64encode(f"{EXOTEL_API_KEY}:{EXOTEL_API_TOKEN}".encode()).decode()
    req = urllib.request.Request(
        url,
        data=form,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return {"ok": True, "status": resp.status, "response": json.loads(resp.read().decode("utf-8"))}


class VoiceAgentHandler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/health":
            return self._send(HTTPStatus.OK, {"ok": True, "sarvam_configured": bool(SARVAM_API_KEY), "exotel_configured": bool(EXOTEL_SID and EXOTEL_API_KEY)})
        return self._send(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/call":
            return self._send(HTTPStatus.NOT_FOUND, {"error": "Use POST /call"})
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        phone = body.get("to", "")
        script = body.get("script", "")
        language = body.get("language", "mr-IN")
        speaker = body.get("tts_voice", "meera")

        if not phone or not script:
            return self._send(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "to and script required"})

        tts_res = synthesize_sarvam_tts(script, language=language, speaker=speaker)
        if not tts_res.get("ok"):
            return self._send(HTTPStatus.BAD_REQUEST, {"ok": False, "step": "tts", "detail": tts_res.get("error")})

        call_res = trigger_exotel_call(phone)
        if not call_res.get("ok"):
            return self._send(HTTPStatus.BAD_REQUEST, {"ok": False, "step": "call", "detail": call_res.get("error")})

        return self._send(HTTPStatus.OK, {"ok": True, "tts_ready": True, "call": call_res})


if __name__ == "__main__":
    print(f"TailorFlow Voice Agent Relay running on http://127.0.0.1:{PORT}/call")
    HTTPServer(("127.0.0.1", PORT), VoiceAgentHandler).serve_forever()
