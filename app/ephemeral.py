"""Gemini Live ephemeral token minting (client-to-server mode).

Default architecture is the guarded WebSocket gateway (/ws/live). Direct mode trades guardrails for latency, so it is
OFF unless ALLOW_DIRECT_LIVE=true, limited to 3 tokens per session, single-use, 30-minute lifetime, and locked to a
server-built model + system instruction + config (the browser cannot change the persona or model).
Direct mode cannot run server-side tools, so facts come from the verified brief embedded in the locked system prompt.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from typing import Dict, List

from . import prompts, telemetry as tm
from .logging_setup import get_logger

log = get_logger("ephemeral")
MAX_PER_SESSION = 3


class EphemeralDenied(Exception):
    pass


def mint(settings, store, guard, session_id: str, lang: str, docs: List[Dict]) -> Dict:
    if not settings.allow_direct_live:
        raise EphemeralDenied("Direct Live mode is disabled. Use the guarded gateway (/ws/live).")
    if not docs:
        raise EphemeralDenied("Upload a document first.")
    if store.ephemeral_count(session_id) >= MAX_PER_SESSION:
        guard("budget", "ephemeral_token_cap", "block", "medium", session_id, session_id=session_id)
        raise EphemeralDenied("Token limit for this session reached.")
    now = dt.datetime.now(dt.timezone.utc)
    expire, new_session = now + dt.timedelta(minutes=30), now + dt.timedelta(minutes=1)
    system = prompts.explainer_system(lang, docs, prompts.canary_for(settings.secret_key, session_id), voice=True)
    system += "\nNOTE: tools are unavailable in this mode; answer only from DOCUMENT FACTS and cite page and clause from them."
    if settings.mock:
        name = "mock-ephemeral-" + hashlib.sha256(f"{session_id}{now.timestamp()}".encode()).hexdigest()[:16]
    else:
        from google import genai
        client = genai.Client(api_key=settings.gemini_api_key)
        tok = client.auth_tokens.create(config={
            "uses": 1, "expire_time": expire, "new_session_expire_time": new_session,
            "live_connect_constraints": {"model": settings.live_model,
                                         "config": {"session_resumption": {}, "response_modalities": ["AUDIO"], "system_instruction": system,
                                                    "input_audio_transcription": {}, "output_audio_transcription": {}}},
        })
        name = tok.name
    store.add_ephemeral(session_id, hashlib.sha256(name.encode()).hexdigest(), settings.live_model, expire.timestamp(), 1)   # never store the raw token
    tm.EPHEMERAL.inc(mode="mock" if settings.mock else "live")
    guard("session", "ephemeral_token_minted", "allow", "info", f"model={settings.live_model} ttl=30m uses=1", session_id=session_id)
    log.info("ephemeral_minted", extra={"event": "ephemeral_minted", "model": settings.live_model, "expires": expire.isoformat()})
    return {"token": name, "model": settings.live_model, "expires_at": expire.isoformat(), "new_session_expires_at": new_session.isoformat(), "uses": 1,
            "mode": "direct", "warning": "Server-side guardrails and tool citations do not apply in direct mode. Report usage to /live-usage."}
