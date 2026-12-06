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
# The original Trend Line route was the only module still reading MT5 directly.
s=s.replace("candles_data = get_mt5_candles(interval, 320, key)","candles_data, shared_mode, shared_warning = await get_candles(key, interval, 320)")
s=s.replace("closed = candles_data[:-1] if len(candles_data) > 1 else candles_data\n        tl = _trendline_analysis(closed)","closed = candles_data\n        tl = _trendline_analysis(closed)")
s=s.replace('"mode": "mt5", "warning": None, "provider": "Exness MT5", "source": f"MT5 {key} terminal candles"','"mode": shared_mode, "warning": shared_warning, "provider": "Twelve Data", "source": f"Twelve Data {key} closed candles"')
s=s.replace('"mode": "mt5_unavailable", "warning": str(exc), "provider": "Exness MT5"','"mode": "unavailable", "warning": str(exc), "provider": "Twelve Data"')
s=s.replace("Based ONLY on the supplied XAU/USD technical context","Based ONLY on the supplied instrument-specific technical context")
s=s.replace("quantitative XAU/USD trading system","quantitative trading system for the supplied instrument")
s=s.replace("second-opinion validator for XAU/USD","second-opinion validator for the supplied instrument")
s=s.replace("for XAU/USD and EUR/USD","for XAU/USD and BTC/USD")
s=s.replace("Return strict JSON with keys: answer, bias, confidence, risk_note.","Return strict JSON with keys: answer (plain readable Uzbek text with paragraphs), bias (string), confidence (NUMBER 0-100, never words), risk_note (string). For simple greetings answer normally without irrelevant market commentary.")
s=s.replace('answer, bias, confidence, risk_note = _ai_qa_local_fallback(context, question)','answer, bias, confidence, risk_note = _ai_qa_local_fallback(context, question)\n        answer = "AI javobi olinmadi. Quyida faqat avtomatik texnik ma’lumot: "+answer')
source.write_text(s,encoding="utf-8")
import main as core
import httpx
from fastapi.responses import JSONResponse
from fastapi import Request
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import asyncio, time, math
from contextvars import ContextVar
REQUEST_SYMBOL=ContextVar("pro_request_symbol",default="XAU/USD")
MANUAL_AI=ContextVar("pro_manual_ai",default=False)
SMART_CACHE={}
SMART_LOCKS={}
SMART_LAST={}
MANUAL_PENDING=0
core.app.router.on_startup.clear()
def extract_qa_answer(raw):
    import json,re
    text=(raw or "").strip()
    if not text:raise ValueError("Empty AI response")
    for i,c in enumerate(text):
        if c!="{":continue
        try:data,_=json.JSONDecoder().raw_decode(text[i:])
        except ValueError:continue
        if not isinstance(data,dict):continue
        answer=data.get("answer") or data.get("response")
        if not isinstance(answer,str) or not answer.strip():continue
        # Qualitative confidence must not invalidate an otherwise valid answer.
        try:confidence=float(str(data.get("confidence",0)).strip().rstrip("%"))
        except (ValueError,TypeError):confidence=0.0
        if not math.isfinite(confidence):confidence=0.0
        return {"answer":answer.strip(),"bias":str(data.get("bias") or "NEUTRAL").upper(),"confidence":max(0,min(100,confidence)),"risk_note":str(data.get("risk_note") or "").strip()}
    if text.startswith(("{","[")) or text.lower().startswith("```json"):raise ValueError("Malformed AI JSON")
    return {"answer":text,"bias":"NEUTRAL","confidence":0.0,"risk_note":""}
core._ai_qa_extract_answer=extract_qa_answer
# All original analysis functions share the parent worker's validated OHLC feed.
# Keep original formulas; do not use a separate TradingView websocket or vendor key.
SHARED_CACHE={}
SHARED_LOCKS={}
def market_closed(symbol="XAU/USD"):
    if symbol!="XAU/USD":return False
    local=datetime.now(ZoneInfo("America/New_York"));d,h=local.weekday(),local.hour
    return d==5 or (d==4 and h>=17) or (d==6 and h<18) or (d<4 and h==17)

async def shared_feed(symbol,interval,limit=260):
    symbol=core.clean_symbol(symbol);interval=core.validate_interval(interval)
    key=(symbol,interval)
    async with SHARED_LOCKS.setdefault(key,asyncio.Lock()):
        now=time.monotonic();cached=SHARED_CACHE.get(key)
        if cached and now-cached[0]<10:return cached[1]
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                r=await client.get(os.environ["LEGACY_PARENT_URL"]+"/api/internal/legacy-market",
                    headers={"X-Legacy-Bridge":os.environ["LEGACY_BRIDGE_TOKEN"]},
                    params={"symbol":symbol,"interval":interval,"limit":500})
                r.raise_for_status();data=r.json()
            if data.get("symbol")!=symbol or data.get("interval")!=interval or not data.get("candles"):
                raise ValueError("Invalid shared candle data")
            SHARED_CACHE[key]=(now,data);return data
        except Exception:
            raise core.MarketDataError("Shared Twelve Data candle feed unavailable for "+interval)
async def shared_candles(symbol,interval,limit=260,allow_stale=True):
    data=await shared_feed(symbol,interval,limit)
    return [dict(b) for b in data["candles"][-limit:]]
async def shared_get_candles(symbol,interval,limit):
    data=await shared_feed(symbol,interval,limit)
    mode="market-closed" if data["market_closed"] else "historical-stale" if data["stale"] else "closed-candle"
    return [dict(b) for b in data["candles"][-limit:]],mode,"Twelve Data · "+mode
async def shared_price(symbol,interval=core.DEFAULT_INTERVAL):
    data=await shared_feed(symbol,interval,2)
    return float(data["candles"][-1]["close"]),"Twelve Data · closed OHLC"
core.fetch_tradingview_candles=shared_candles
core.get_candles=shared_get_candles
core.fetch_live_price_any=shared_price
core.tv_symbol_for=lambda symbol:"Twelve Data "+core.clean_symbol(symbol)
original_advisory=core.ai_validate_module_signal
async def closed_advisory(source,symbol,interval,candle_time,deterministic):
    data=await shared_feed(symbol,interval)
    if MANUAL_PENDING or str(deterministic.get("signal","WAIT")).upper() not in ("BUY","SELL"):
        return {"mode":"rule_based","signal":"WAIT","confidence":0,"agreement":0,"risk_flags":[],"reasoning":"No actionable candidate or manual AI request pending; automatic token use skipped"}
    if data["market_closed"] or data["stale"]:
        return {"mode":"historical","signal":"WAIT","confidence":0,"agreement":0,"risk_flags":["Market closed or stale"],"reasoning":"Historical technical analysis; no fresh AI confirmation"}
    return await original_advisory(source,symbol,interval,candle_time,deterministic)
core.ai_validate_module_signal=closed_advisory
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
    symbol=REQUEST_SYMBOL.get()
    feed=await shared_feed(symbol,"5min")
    manual=MANUAL_AI.get()
    historical=feed["market_closed"] or feed["stale"]
    if historical and not manual:raise RuntimeError("Market closed or stale; historical analysis only")
    if historical:prompt="Market data is historical. For market questions label it historical and do not issue a fresh trading signal. Answer greetings normally.\n"+prompt
    if MANUAL_PENDING and not manual:raise RuntimeError("Manual AI request has priority")
    experiential=core.AI_PROVIDER_ENABLED.get("experiential",True)
    try:
        async with httpx.AsyncClient(timeout=48) as client:
            r=await client.post(os.environ["LEGACY_PARENT_URL"]+"/api/internal/legacy-ai",
                headers={"X-Legacy-Bridge":os.environ["LEGACY_BRIDGE_TOKEN"]},json={"prompt":prompt,"symbol":symbol,"manual":manual,"experiential":experiential})
            if r.status_code==200:
                d=r.json();answer=d.get("text")
                if isinstance(answer,str) and answer.strip():
                    pid=d.get("provider","experiential")
                    core.AI_PROVIDER_STATUS[pid]={"status":"ONLINE","checked_at":datetime.now(timezone.utc).isoformat()}
                    return answer,pid
    except Exception:pass
    if experiential:core.AI_PROVIDER_STATUS["experiential"]={"status":"LIMITED","checked_at":datetime.now(timezone.utc).isoformat(),"error":"Shared free quota, busy worker or provider unavailable"}
    raise RuntimeError("No approved shared free AI provider responded")
core.ai_json_completion=bridge
@core.app.middleware("http")
async def bridge_provider_status(request:Request,call_next):
    # Only loopback proxy is permitted to invoke legacy. Keep all existing
    # FastAPI auth checks; this middleware only augments provider status.
    global MANUAL_PENDING
    symbol=request.headers.get("X-SignalX-Symbol","XAU/USD")
    if symbol not in ("XAU/USD","BTC/USD"):return JSONResponse({"detail":"Unsupported symbol"},status_code=400)
    token=REQUEST_SYMBOL.set(symbol)
    manual=request.method=="POST" and request.url.path in ("/api/v1/ai/chat","/api/v1/ai-smart-analysis/manual")
    manual_token=MANUAL_AI.set(manual)
    if manual:MANUAL_PENDING+=1
    try:response=await call_next(request)
    finally:
        if manual:MANUAL_PENDING-=1
        MANUAL_AI.reset(manual_token)
        REQUEST_SYMBOL.reset(token)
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
@core.app.post("/api/v1/ai-smart-analysis/manual")
async def manual_smart(request:Request):
    if not secrets.compare_digest(request.headers.get("Authorization",""),"Bearer "+os.environ["AUTOTRADE_INTERNAL_TOKEN"]):
        return JSONResponse({"detail":"Unauthorized"},status_code=401)
    body=await request.json()
    symbol=REQUEST_SYMBOL.get()
    if body.get("symbol")!=symbol:return JSONResponse({"detail":"Instrument mismatch"},status_code=400)
    interval=core.validate_interval(body.get("interval","5min"))
    key=(symbol,interval)
    async with SMART_LOCKS.setdefault(key,asyncio.Lock()):
        feed=await shared_feed(symbol,interval)
        stamp=feed["candle_close"]
        previous=SMART_CACHE.get(key)
        if previous and previous["candle_close"]==stamp:return previous
        now=time.monotonic()
        if now-SMART_LAST.get(symbol,-1000)<25:return JSONResponse({"detail":"AI test cooldown: 25 seconds"},status_code=429)
        SMART_LAST[symbol]=now
        bars=feed["candles"][-160:]
        if len(bars)<35:return JSONResponse({"detail":"Not enough closed candles"},status_code=503)
        levels,_=await core.calculate_pivot_for_interval(symbol,interval)
        setup=core.build_key_level_signal(bars,levels,news_blocked=False)
        tech=core.technical_analysis(bars,levels,setup)
        historical=feed["market_closed"] or feed["stale"]
        import json
        context={"symbol":symbol,"interval":interval,"closed_at":stamp,"historical":historical,"price":bars[-1]["close"],"technical":tech,"levels":levels,"setup":setup}
        prompt="Analyze the supplied closed-candle context in Uzbek. No invented data. Return only JSON with summary, bias, confidence (0-100), advice. Historical context is not a fresh signal. "+json.dumps(context,ensure_ascii=False,default=str)
        try:
            raw,provider=await bridge(prompt)
            answer=json.loads(raw)
            if not isinstance(answer,dict) or not str(answer.get("summary","")).strip():raise ValueError("Invalid AI answer")
            ai={"mode":provider,"summary":str(answer["summary"])[:4000],"bias":str(answer.get("bias","NEUTRAL"))[:50],"confidence":max(0,min(100,int(answer.get("confidence",0)))),"advice":str(answer.get("advice",""))[:2000]}
            if historical:ai["summary"]="Tarixiy tahlil · "+ai["summary"]
            result={"ok":True,"symbol":symbol,"interval":interval,"direction":"WAIT","technical":tech,"levels":levels,"ai":ai,"market_closed":feed["market_closed"],"stale":feed["stale"],"candle_close":stamp,"manual":True}
            SMART_CACHE[key]=result
            return result
        except Exception:
            return JSONResponse({"detail":"AI javobi olinmadi: provider band, limit yoki javob formati. Texnik tahlil saqlangan."},status_code=503)

@core.app.middleware("http")
async def smart_cached(request:Request,call_next):
    if request.method=="GET" and request.url.path.startswith("/api/v1/ai-smart-analysis/"):
        symbol=core.clean_symbol(request.url.path.split("/api/v1/ai-smart-analysis/",1)[1])
        if symbol in ("XAU/USD","BTC/USD"):
            interval=core.validate_interval(request.query_params.get("interval","5min"))
            cached=SMART_CACHE.get((symbol,interval))
            if cached and secrets.compare_digest(request.headers.get("Authorization",""),"Bearer "+os.environ["AUTOTRADE_INTERNAL_TOKEN"]):
                result=dict(cached)
                result["ai"]={**cached["ai"],"summary":"Oxirgi qo‘lda olingan AI javobi · "+cached["ai"]["summary"]}
                return JSONResponse(result)
    return await call_next(request)

app=core.app
