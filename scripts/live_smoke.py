"""One-minute verification of the REAL Gemini paths (run this first on your machine):

    export GEMINI_API_KEY=...        # optional: TEXT_MODEL / LIVE_MODEL to override defaults
    python scripts/live_smoke.py

Checks: (1) structured JSON generate + usage_metadata, (2) count_tokens, (3) function-calling round trip,
(4) Live API session: text in -> audio + transcript out + per-turn usage_metadata, (5) ephemeral token mint.
Prints the raw usage_metadata field names so you can confirm the token ledger maps them correctly.
"""
import asyncio, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LOANLENS_MOCK"] = "0"

from app.config import Settings
from app.tokens import usage_from_metadata

S = Settings()
if not S.gemini_api_key:
    sys.exit("Set GEMINI_API_KEY first.")
from google import genai
from google.genai import types
client = genai.Client(api_key=S.gemini_api_key)
results = []


def rec(name, ok, detail=""):
    results.append((name, ok)); print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


async def main():
    # 1. structured output + usage
    try:
        r = await client.aio.models.generate_content(model=S.text_model, contents="Return {\"ok\": true, \"n\": 3}",
            config=types.GenerateContentConfig(response_mime_type="application/json", response_json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}, "n": {"type": "integer"}}, "required": ["ok", "n"]}))
        um = r.usage_metadata; u = usage_from_metadata(um)
        rec("generate_content structured JSON", json.loads(r.text).get("ok") is True, f"usage={u.prompt}/{u.output}/{u.thinking} total={u.total}")
        print("      raw usage fields:", {k: v for k, v in um.model_dump().items() if v})
    except Exception as e:
        rec("generate_content structured JSON", False, repr(e)[:200])
    # 2. count_tokens
    try:
        c = await client.aio.models.count_tokens(model=S.text_model, contents="How many tokens is this sentence?")
        rec("count_tokens", c.total_tokens > 0, f"total_tokens={c.total_tokens}")
    except Exception as e:
        rec("count_tokens", False, repr(e)[:200])
    # 3. function calling
    try:
        decl = {"name": "lookup_clause", "description": "Find a clause", "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING"}}, "required": ["query"]}}
        r = await client.aio.models.generate_content(model=S.text_model, contents="Is there a prepayment penalty? Use the tool.",
            config=types.GenerateContentConfig(tools=[types.Tool(function_declarations=[decl])], automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)))
        fcs = r.function_calls or []
        rec("function calling", bool(fcs), f"called={[f.name for f in fcs]}")
    except Exception as e:
        rec("function calling", False, repr(e)[:200])
    # 4. Live API
    try:
        cfg = types.LiveConnectConfig(response_modalities=["AUDIO"], output_audio_transcription=types.AudioTranscriptionConfig(),
                                      system_instruction="You are a concise assistant. Answer in one short sentence.")
        audio = 0; transcript = ""; usage = None; t0 = time.time(); first = None
        async with client.aio.live.connect(model=S.live_model, config=cfg) as sess:
            await sess.send_realtime_input(text="Say hello and tell me what a prepayment penalty is.")
            async for msg in sess.receive():
                sc = msg.server_content
                if sc and sc.model_turn:
                    for p in sc.model_turn.parts or []:
                        if p.inline_data and p.inline_data.data:
                            audio += len(p.inline_data.data); first = first or time.time() - t0
                if sc and sc.output_transcription and sc.output_transcription.text:
                    transcript += sc.output_transcription.text
                if msg.usage_metadata:
                    usage = msg.usage_metadata
                if sc and sc.turn_complete:
                    break
        u = usage_from_metadata(usage, live=True) if usage else None
        rec("Live API audio turn", audio > 0, f"audio_bytes={audio} first_audio={first and round(first,2)}s transcript={transcript[:60]!r}")
        rec("Live usage_metadata present", u is not None and u.total > 0, f"in={u and u.in_by_modality} out={u and u.out_by_modality} thinking={u and u.thinking}")
        if usage: print("      raw live usage fields:", {k: v for k, v in usage.model_dump().items() if v})
    except Exception as e:
        rec("Live API audio turn", False, f"{repr(e)[:200]}  (check LIVE_MODEL={S.live_model})")
    # 5. ephemeral token
    try:
        import datetime as dt
        now = dt.datetime.now(dt.timezone.utc)
        tok = client.auth_tokens.create(config={"uses": 1, "expire_time": now + dt.timedelta(minutes=5), "new_session_expire_time": now + dt.timedelta(minutes=1),
                                                "live_connect_constraints": {"model": S.live_model, "config": {"response_modalities": ["AUDIO"]}}})
        rec("ephemeral token mint", bool(tok.name), f"token_prefix={tok.name[:14]}...")
    except Exception as e:
        rec("ephemeral token mint", False, repr(e)[:240])
    print(f"\n{sum(ok for _, ok in results)}/{len(results)} checks passed")

asyncio.run(main())
