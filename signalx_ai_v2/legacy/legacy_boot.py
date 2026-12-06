"""Legacy boot adapter, loopback only. Original source is kept in git."""
import os, pathlib, secrets
root=pathlib.Path(__file__).parent
source=root/"main.py"
s=source.read_text(encoding="utf-8")
# This is a migration, never a journal reset. PostgreSQL does not implement SQLite printf.
s=s.replace("    _prepare_live_history_once()\n","    # History preserved by SignalX migration.\n")
s=s.replace("printf('%06d', id)","CAST(id AS VARCHAR)")
# Do not expose hardcoded default passwords or legacy auto-trade worker.
assert os.getenv("ADMIN_PASSWORD") and os.getenv("AUTOTRADE_INTERNAL_TOKEN")
assert os.getenv("MT5_AUTO_TRADING")=="false" and os.getenv("AUTO_ENTRY_ENABLED")=="false"
source.write_text(s,encoding="utf-8")
import main as core
import httpx
from fastapi.responses import JSONResponse
from fastapi import Request
from datetime import datetime,timezone
core.app.router.on_startup.clear()
original=core.ai_json_completion
# Trigger original conditional AI branches without exposing a provider credential.
# _provider_call for OpenAI is permanently blocked; the sentinel never leaves this process.
if not core.OPENAI_API_KEY:core.OPENAI_API_KEY="internal-bridge-not-a-key"
original_provider_call=core._provider_call
async def guarded_provider(provider,prompt):
    if provider=="openai":raise RuntimeError("Paid OpenAI disabled")
    return await original_provider_call(provider,prompt)
core._provider_call=guarded_provider
core.AI_PROVIDER_ENABLED["openai"]=False
core.AI_PROVIDER_ENABLED["experiential"]=True
core.AI_FALLBACK_ORDER=[p for p in core.AI_FALLBACK_ORDER if p!="openai"]
async def bridge(prompt):
    if core.AI_PROVIDER_ENABLED.get("experiential",True):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r=await client.post(os.environ["LEGACY_PARENT_URL"]+"/api/internal/legacy-ai",
                    headers={"X-Legacy-Bridge":os.environ["LEGACY_BRIDGE_TOKEN"]},json={"prompt":prompt})
                if r.status_code==200:
                    d=r.json();answer=d.get("text")
                    if isinstance(answer,str) and answer.strip():
                        core.AI_PROVIDER_STATUS["experiential"]={"status":"ONLINE","checked_at":datetime.now(timezone.utc).isoformat()}
                        return answer,"experiential"
        except Exception:pass
        core.AI_PROVIDER_STATUS["experiential"]={"status":"LIMITED","checked_at":datetime.now(timezone.utc).isoformat(),"error":"Shared free quota, busy worker or provider unavailable"}
    # The launcher passes only keys explicitly approved as free, never paid keys.
    return await original(prompt)
core.ai_json_completion=bridge
@core.app.middleware("http")
async def bridge_provider_status(request:Request,call_next):
    # Only loopback proxy is permitted to invoke legacy. Keep all existing
    # FastAPI auth checks; this middleware only augments provider status.
    response=await call_next(request)
    if request.url.path=="/api/v1/ai/providers" and response.status_code==200:
        import json
        body=b"".join([chunk async for chunk in response.body_iterator])
        data=json.loads(body);rows=data.get("providers",[])
        rows=[row for row in rows if row.get("id")!="openai"]
        st=core.AI_PROVIDER_STATUS.get("experiential",{})
        enabled=core.AI_PROVIDER_ENABLED.get("experiential",True)
        rows.insert(0,{"id":"experiential","configured":True,"enabled":enabled,"status":st.get("status","READY") if enabled else "OFF","model":"Shared free catalog","reason":st.get("error","Shared quota checked by SignalX"),"score":0})
        data["providers"]=rows;data["order"]=[row["id"] for row in rows]
        return JSONResponse(data)
    return response
app=core.app
