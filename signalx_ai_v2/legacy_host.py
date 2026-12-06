"""Supervisor and HTTP proxy for the original SignalX application.
The parent owns the session, the child binds loopback, and real orders stay off.
"""
import asyncio, os, re, secrets, sys, time, json
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
import httpx
import psycopg
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse

ROOT=Path(__file__).resolve().parent
LEGACY_ROOT=ROOT/"legacy"
CHILD_URL="http://127.0.0.1:18761"
BRIDGE_TOKEN=secrets.token_urlsafe(48)
INTERNAL_AUTH=secrets.token_urlsafe(48)
CHILD=None
STATUS="initializing"
SEM=asyncio.Semaphore(6)
SCHEMA="signalx_legacy"
# A single shared API key for each explicitly permitted free provider.
PROVIDER_ENV={
 "groq":("GROQ_API_KEY","GROQ_MODEL"),"groq_qwen":("GROQ_API_KEY","GROQ_QWEN_MODEL"),
 "gemini":("GEMINI_API_KEY","GEMINI_MODEL"),"openrouter":("OPENROUTER_API_KEY","OPENROUTER_MODEL"),
 "mistral":("MISTRAL_API_KEY","MISTRAL_MODEL"),"cerebras":("CEREBRAS_API_KEY","CEREBRAS_MODEL")}
def isolated_url(db):
    parts=urlsplit(db.replace("postgresql+psycopg://","postgresql://",1).replace("postgres://","postgresql://",1))
    if parts.scheme!="postgresql":raise RuntimeError("PostgreSQL required")
    query=dict(parse_qsl(parts.query,keep_blank_values=True))
    query.pop("options",None)
    return urlunsplit((parts.scheme,parts.netloc,"/signalx_legacy",urlencode(query),parts.fragment))
def prepare(db):
    isolated=isolated_url(db)
    # Neon pooler may reject the startup search_path option; a distinct database
    # is stronger isolation and cannot accidentally address the parent tables.
    with psycopg.connect(isolated,connect_timeout=8) as conn:
        if conn.execute("SELECT current_database()").fetchone()[0]!="signalx_legacy":raise RuntimeError("Legacy database isolation failed")
    return isolated
def child_env(db):
    env={k:v for k,v in os.environ.items() if k in {"PATH","HOME","LANG","LC_ALL","TZ","SSL_CERT_FILE","SSL_CERT_DIR","PYTHONUNBUFFERED","PYTHONDONTWRITEBYTECODE"}}
    env.update(DATABASE_URL=db,ADMIN_LOGIN="signalx_owner",ADMIN_PASSWORD=secrets.token_urlsafe(48),
        SECRET_KEY=secrets.token_urlsafe(64),AUTOTRADE_INTERNAL_TOKEN=INTERNAL_AUTH,
        MT5_BRIDGE_TOKEN=secrets.token_urlsafe(64),MT5_AUTO_TRADING="false",AUTO_ENTRY_ENABLED="false",
        ALLOW_DEMO="false",ENABLE_API_DOCS="false",LEGACY_BRIDGE_TOKEN=BRIDGE_TOKEN,
        LEGACY_PARENT_URL="http://127.0.0.1:"+str(int(os.getenv("PORT","8000"))),
        AI_PROVIDER="auto",AI_ROUTER_MODE="score",TV_CANDLE_CACHE_TTL="15",RATE_LIMIT_MAX_REQUESTS="300")
    approved={x.strip().lower() for x in os.getenv("SIGNALX_PRO_FREE_PROVIDERS","").split(",")}
    selected=[]
    for p,keys in PROVIDER_ENV.items():
        if p not in approved:continue
        if p=="openrouter":
            model=os.getenv("OPENROUTER_MODEL","openrouter/free")
            if model!="openrouter/free" and not model.endswith(":free"):continue
        if not os.getenv(keys[0]):continue
        for k in keys:
            if os.getenv(k):env[k]=os.environ[k]
        selected.append(p)
    # Groq and Qwen share a key; only approved routes appear in fallback order.
    env["AI_FALLBACK_ORDER"]=",".join(selected)
    # No secrets from the new terminal other than the isolated DB connection.
    return env

async def supervise(db):
    global CHILD,STATUS
    while True:
        try:
            STATUS="initializing database"
            isolated=await asyncio.to_thread(prepare,db)
            STATUS="starting original backend"
            CHILD=await asyncio.create_subprocess_exec(sys.executable,"-m","uvicorn","legacy_boot:app",
                "--host","127.0.0.1","--port","18761","--no-access-log",
                cwd=str(LEGACY_ROOT),env=child_env(isolated),
                stdout=asyncio.subprocess.DEVNULL,stderr=None)
            STATUS="starting"
            for _ in range(30):
                if CHILD.returncode is not None:break
                try:
                    async with httpx.AsyncClient(timeout=2) as client:
                        r=await client.get(CHILD_URL+"/api/health")
                    if r.status_code==200:STATUS="ready";print("PRO legacy backend ready",flush=True);break
                except httpx.HTTPError:pass
                await asyncio.sleep(1)
            if STATUS!="ready":
                STATUS="legacy startup failed"
                if CHILD.returncode is None:CHILD.terminate()
            await CHILD.wait()
            STATUS="legacy backend stopped";print("PRO child exited code",CHILD.returncode,flush=True)
        except asyncio.CancelledError:raise
        except Exception as exc:
            STATUS="legacy initialization failed: "+type(exc).__name__;print("PRO:",STATUS,flush=True)
        finally:
            if CHILD and CHILD.returncode is None:
                try:
                    CHILD.terminate();await asyncio.wait_for(CHILD.wait(),timeout=5)
                except Exception:
                    try:CHILD.kill()
                    except ProcessLookupError:pass
            CHILD=None
        await asyncio.sleep(60)

STATIC={"","app.js","config.js","signalx-premium-theme.css","signalx-master-clean.css","manifest.webmanifest"}
def permitted(path,method):
    if ".." in path or "\\" in path or any(ord(c)<32 for c in path):return False
    if method in ("GET","HEAD"):
        if path in STATIC or path.startswith("assets/"):return True
        if path in ("api/auth/me","api/auth/sessions","api/health"):return True
        # No bearer-token bridge, raw diagnostics, pair codes or order polling.
        if path.startswith("api/v1/mt5"):
            return path in ("api/v1/mt5/status","api/v1/mt5/gateway/accounts","api/v1/mt5/gateway/ui","api/v1/mt5/gateway/health")
        return path.startswith(("api/v1/","api/v2/")) and not path.startswith(("api/v1/ws/","api/v1/mt5/"))
    if method=="POST":
        return path in ("api/v1/ai-smart-analysis/manual","api/v1/ai/chat","api/v1/ai/providers/control","api/v1/signals/save","api/v1/signals/save-advanced","api/v1/signals/record-module","api/v2/signal-history/refresh")
    return False

SYMBOLS={"XAU/USD","BTC/USD"}
def request_symbol(request,path):
    # Market endpoints carry their instrument in the path; the selected
    # workspace header covers history, chat, and provider requests.
    for symbol in SYMBOLS:
        if path.upper().endswith("/"+symbol):return symbol
    return request.headers.get("X-SignalX-Symbol") or request.query_params.get("symbol") or "XAU/USD"

def page_html(html,embedded=False,selected="XAU/USD"):
    # API base is scoped, and the browser never receives the internal bearer.
    banner='<div style="position:fixed;right:12px;bottom:12px;z-index:2147483647;background:#0b1420;color:#f0c979;border:1px solid #d4ae60;padding:10px 14px;border-radius:9px;font:13px system-ui"><a href="/" style="color:#f0c979;text-decoration:none">← SignalX AI</a> · PRO · MT5 OFF</div>'
    script='<script>window.API_BASE_URL=location.origin+"/pro";localStorage.setItem("trading_token","session-only");</script>'
    script=script.replace('window.API_BASE_URL=', 'window.SIGNALX_PRO_SYMBOL='+json.dumps(selected)+';window.API_BASE_URL=')
    html=html.replace("<head>","<head>"+script,1)
    html=html.replace("AI tasdiqlash faqat Auto Trading signalida ishlaydi · oddiy refresh AI request yubormaydi","Qo‘lda Yangilash: AI tahlil · avtomatik sahifa yangilanishi token sarflamaydi")
    if selected=="BTC/USD":
        # Exact instrument labels; do not alter the MT5 transport boundary.
        html=html.replace("OANDA:XAUUSD · real-time market chart","COINBASE:BTCUSD · real-time market chart")
        html=html.replace("XAUUSDm — Auto Trend Line + Fibonacci","BTCUSD — Auto Trend Line + Fibonacci").replace("Exness MT5 · XAUUSDm · tanlangan timeframe","Twelve Data · BTC/USD · yopilgan shamlar")
        html=html.replace("XAUUSD Market Overview","BTCUSD Market Overview").replace("XAUUSD TRADING","BTCUSD TRADING").replace("XAUUSD — Trading Terminal","BTCUSD — Trading Terminal")
        html=html.replace('class="symbol">XAU/USD','class="symbol">BTC/USD').replace("XAUUSD real market history","BTCUSD real market history").replace("XAUUSD · H4","BTCUSD · H4").replace("XAUUSD · M30","BTCUSD · M30").replace('id="ictSymbol">XAU/USD','id="ictSymbol">BTC/USD')
        html=html.replace("Bugun XAUUSD","Bugun BTCUSD").replace("Kecha XAUUSD","Kecha BTCUSD").replace("XAUUSD uchun bullish","BTCUSD uchun bullish")
    else:html=html.replace("Exness MT5 · XAUUSDm · tanlangan timeframe","Twelve Data · XAU/USD · yopilgan shamlar")
    html=html.replace('<option value="EUR/USD">EURUSD</option>','<option value="BTC/USD">BTCUSD</option>').replace('<option value="">ALL</option><option value="XAU/USD">XAUUSD</option>','<option value="">SELECTED</option><option value="XAU/USD">XAUUSD</option>')
    if not embedded:
        banner=banner.replace(' · PRO · MT5 OFF',' · PRO · MT5 OFF · <a style="color:#f0c979" href="/pro/?symbol=XAU%2FUSD">XAU/USD</a> · <a style="color:#f0c979" href="/pro/?symbol=BTC%2FUSD">BTC/USD</a>')
    # Gateway HTML uses an absolute API path; scope it as well.
    html=html.replace("fetch('/api/","fetch('/pro/api/").replace('fetch("/api/','fetch("/pro/api/')
    if embedded:
        # Same-origin parent owns navigation. Original chart/section logic is unchanged.
        banner="""<style>.sidebar,.sx-sidebar-overlay,.topbar,#sxSidebarOverlay{display:none!important}main.main{margin-left:0!important;width:100%!important;max-width:none!important;padding:12px!important}body{min-width:0!important;overflow-x:hidden!important}.layout,.workspace{grid-template-columns:minmax(0,1fr)!important;margin-left:0!important}</style>
<script>
(function(){
const allowed=new Set(["overview","signalEngineSection","signalSection","smartAnalysisSection","algotradeSection","aiFallbackSection","calendarSection","mt5Section","historySection","chartSection","analysisSection","classicSection","snrSection","trendLineSection","ictSection","mtfSection","aiQaSection","signalsSection","sessionsSection","activeSessionsSection"]);
let desired=new URLSearchParams(location.search).get("section")||"overview",tries=0,timer=null;
function select(id){if(!allowed.has(id))return;desired=id;tries=0;clearTimeout(timer);activate();}
function activate(){if(typeof openSection!=="function"||typeof IS_ADMIN==="undefined"||!IS_ADMIN){if(++tries<60)timer=setTimeout(activate,500);return;}
 openSection(desired);
}
window.addEventListener("message",e=>{if(e.origin===location.origin&&e.source===parent&&e.data?.type==="signalx-pro-navigate")select(e.data.section)});
select(desired);
})();
</script>"""
    if "</body>" in html:html=html.replace("</body>",banner+"</body>",1)
    else:html+=banner
    return html

async def proxy(request,path,selected="XAU/USD",market_closed=False,market_stale=False,provider_catalog=None,experiential_configured=False,experiential_enabled=False):
    method=request.method.upper();path=path.lstrip("/")
    if selected not in SYMBOLS:return JSONResponse({"detail":"Unsupported symbol"},status_code=400)
    if path.lower().startswith("api/v1/book-openai-analysis"):return JSONResponse({"detail":"Book + OpenAI disabled"},status_code=410)
    if not permitted(path,method):
        return JSONResponse({"detail":"PRO: real MT5/AutoTrade va eski autentifikatsiya bloklangan; umumiy SignalX sessiyasi ishlatiladi."},status_code=403)
    if method=="POST" and (market_closed or market_stale) and path.startswith(("api/v1/signals/","api/v2/signal-history/")):
        return JSONResponse({"detail":"Bozor yopiq yoki ma’lumot eskirgan; yangi signal saqlanmaydi."},status_code=409)
    if STATUS!="ready":
        if not path:return HTMLResponse('<!doctype html><meta name="viewport" content="width=device-width"><body style="background:#0d1926;color:#e6c782;font:16px system-ui;padding:24px"><h2>SignalX PRO</h2><p>Eski backend tayyorlanmagan: '+STATUS+'</p><p><a style="color:#e6c782" href="/pro/">Qayta tekshirish</a> · <a style="color:#e6c782" href="/">SignalX AI</a></p></body>',status_code=503)
        return JSONResponse({"detail":"PRO backend unavailable","status":STATUS},status_code=503)
    raw=await request.body() if method=="POST" else b""
    if len(raw)>128*1024:return JSONResponse({"detail":"Request too large"},status_code=413)
    if method=="POST":
        try:body=json.loads(raw) if raw else {}
        except ValueError:return JSONResponse({"detail":"Invalid JSON"},status_code=400)
        if isinstance(body,dict) and path=="api/v1/signals/record-module" and "book" in str(body.get("source","")).lower() and "openai" in str(body.get("source","")).lower():
            return JSONResponse({"detail":"Book + OpenAI signals disabled"},status_code=410)
        if not isinstance(body,dict) or (body.get("symbol") and body["symbol"]!=selected) or (request.query_params.get("symbol") and request.query_params["symbol"]!=selected):
            return JSONResponse({"detail":"Instrument mismatch"},status_code=400)
    headers={"Authorization":"Bearer "+INTERNAL_AUTH,"X-SignalX-Symbol":selected}
    if method=="POST":headers["Content-Type"]="application/json"
    async with SEM:
        try:
            async with httpx.AsyncClient(timeout=65,follow_redirects=False) as client:
                r=await client.request(method,CHILD_URL+"/"+path,params=list(request.query_params.multi_items()),content=raw,headers=headers)
        except httpx.HTTPError:return JSONResponse({"detail":"PRO backend timeout or unavailable"},status_code=503)
    ct=r.headers.get("content-type","application/octet-stream")
    if r.is_redirect:return JSONResponse({"detail":"Legacy redirect disabled"},status_code=403)
    if method=="GET" and "text/html" in ct and r.status_code==200:return HTMLResponse(page_html(r.text,embedded=path=="" and request.query_params.get("embedded")=="1",selected=selected))
    if method=="GET" and path=="api/v1/ai/providers" and r.status_code==200:
        try:
            data=r.json();rows=data.get("providers",[])
            existing={x["id"]:x for x in rows}
            if "experiential" in existing:
                x=existing["experiential"]
                if not experiential_configured:x.update(configured=False,enabled=False,status="KEY_REQUIRED",reason="Experiential API key required")
                elif not experiential_enabled:x.update(enabled=False,status="OFF",reason="Main SignalX free AI is disabled")
            for entry in provider_catalog or []:
                pid=entry["id"]
                if pid in existing:continue
                status=entry["status"]
                rows.append({"id":pid,"model":entry.get("model",""),"configured":entry["configured"],"enabled":False,"status":status if status!="READY" else "OFF","reason":"API key kerak" if status=="KEY_REQUIRED" else "Bepul tarif tasdig‘i yoki qo‘llab-quvvatlanadigan ulanish kerak" if status!="READY" else "PRO routerda faol emas"})
            data["providers"]=rows
            return JSONResponse(data,headers={"Cache-Control":"no-store"})
        except (ValueError,TypeError,KeyError):pass
    if method=="GET" and path=="app.js" and r.status_code==200:
        js=r.text
        js=js.replace('${safeText(m.text)}${meta}','<div style="white-space:pre-wrap;overflow-wrap:anywhere">${safeText(m.text)}</div>${meta}')
        js=js.replace("if(ctx)ctx.textContent=d.context?.quote_source?`LIVE · ${d.context.quote_source}`:\'LIVE CONTEXT\';","if(ctx)ctx.textContent=d.context?.quote_source?`OHLC · ${d.context.quote_source}`:\'CLOSED CANDLE CONTEXT\';")
        js=js.replace("async function loadSmartAnalysis(){","async function loadSmartAnalysis(manual=false){")
        js=js.replace("const d=await api(`/api/v1/ai-smart-analysis/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}`);","const d=manual?await api('/api/v1/ai-smart-analysis/manual',{method:'POST',body:JSON.stringify({symbol,interval})}):await api(`/api/v1/ai-smart-analysis/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}`);")
        js=js.replace("run('refreshSmartAnalysis',()=>loadSmartAnalysis())","run('refreshSmartAnalysis',()=>loadSmartAnalysis(true))")
        js=js.replace("await recordModuleSignal('AI Smart Analysis',d,", "if(!d.manual&&!d.market_closed&&!d.stale)await recordModuleSignal('AI Smart Analysis',d,")
        js=js.replace("const names={groq:","const names={experiential:'Experiential Labs',groq:")
        js=js.replace('data-ai-toggle="${safe(x.id)}"','${x.configured===false||[\'KEY_REQUIRED\',\'BLOCKED_FREE_POLICY\',\'NOT_PORTED\'].includes(st)?\'disabled\':\'\'} data-ai-toggle="${safe(x.id)}"')
        js=js.replace("const symbol='XAU/USD';const TV_SYMBOL='OANDA:XAUUSD';","const symbol=window.SIGNALX_PRO_SYMBOL==='BTC/USD'?'BTC/USD':'XAU/USD';const TV_SYMBOL=symbol==='BTC/USD'?'COINBASE:BTCUSD':'OANDA:XAUUSD';")
        js=js.replace("const headers={'Content-Type':'application/json',...(opt.headers||{})}","const headers={'Content-Type':'application/json','X-SignalX-Symbol':symbol,...(opt.headers||{})}")
        js=js.replace("sym=document.getElementById('historyV2Symbol')?.value||''","sym=document.getElementById('historyV2Symbol')?.value||symbol")
        js=js.replace("setText('dedAiSymbol','XAUUSD')","setText('dedAiSymbol',symbol.replace('/',''))")
        js=js.replace("async function loadAnalysisOnly(){","async function loadAnalysisOnly(){\n  if(!$('tvTechnicalWidget')?.children.length)mountTradingViewTechnical('tvTechnicalWidget',interval);")
        js=js.replace("if(!token) return;\n  const x=item||{};","if(!token||response?.market_closed||response?.stale||item?.mode==='market-closed'||item?.mode==='historical-stale') return;\n  const x=item||{};")
        js=js.replace("async function autoEntryTick(){\n  if(!token)return;","async function autoEntryTick(){\n  return; // PRO transport and automatic execution remain disabled.\n  if(!token)return;")
        js=js.replace("if(!phone || $('analysisSection').classList.contains('active') || $('smartAnalysisSection').classList.contains('active'))","if($('analysisSection').classList.contains('active'))")
        js=js.replace("AUTO ENTRY · LIVE CHART · NO QUALITY FILTER","PRO · PAPER SIGNALS")
        js=js.replace("if(sym)p.set('symbol',sym);","p.set('symbol',sym||symbol);")
        js=js.replace("FAQAT Exness MT5 XAUUSDm candlelari","Twelve Data · yopilgan shamlar")
        js=js.replace("if(c.mode!=='live') throw Error", "if(!['live','closed-candle','market-closed','historical-stale'].includes(c.mode)) throw Error")
        js=js.replace("if(q?.mode==='live' && q.price!=null)", "if(['live','closed-candle','market-closed','historical-stale'].includes(q?.mode) && q.price!=null)")
        js=js.replace("$('mode').textContent=marketWS&&marketWS.readyState===WebSocket.OPEN?'LIVE STREAM':'LIVE REST'; $('mode').style.color='var(--green)'; $('chartStatus').textContent='LIVE';", "$('mode').textContent=q.market_closed?'MARKET CLOSED':q.stale?'HISTORICAL':'CLOSED OHLC'; $('mode').style.color=q.market_closed||q.stale?'#e7bd69':'var(--green)'; $('chartStatus').textContent='CLOSED OHLC';")
        js=js.replace("updateLiveCandle(price,Math.floor(Date.parse(q.timestamp)/1000)||Math.floor(Date.now()/1000));","/* shared feed contains completed bars only: do not fabricate live ticks */")
        js=js.replace("TradingView LIVE · ${data.length.toLocaleString()} candles", "Twelve Data closed OHLC · ${data.length.toLocaleString()} candles").replace("TradingView LIVE · ${days}+ days","Twelve Data closed OHLC · ${days}+ days")
        js=js.replace("setText('taState',d?.interval?.toUpperCase()||interval)", "setText('taState',d?.market_closed?'MARKET CLOSED':d?.stale?'HISTORICAL':d?.interval?.toUpperCase()||interval)")
        js=js.replace("if(d?.ok===false){ $('taState').textContent='TV ERROR'; }", "if(d?.ok===false){ $('taState').textContent='ERROR'; $('taSummary').textContent=d.error||'Candle feed unavailable'; }else if(d.market_closed||d.stale){$('taSummary').textContent+=' · Twelve Data: historical closed candles';}")
        js=js.replace("await recordModuleSignal('Technical Analysis',d,d?.setup||{},interval,d?.candle_time);","if(!d.market_closed&&!d.stale)await recordModuleSignal('Technical Analysis',d,d?.setup||{},interval,d?.candle_time);")
        return Response(js,media_type="application/javascript",headers={"Cache-Control":"no-store"})
    if method=="GET" and path.startswith("api/v1/") and "application/json" in ct and r.status_code==200:
        try:
            data=r.json()
            if isinstance(data,dict) and path.startswith(("api/v1/analysis/","api/v1/quote/","api/v1/candles/","api/v1/pivots/","api/v1/multi-timeframe/","api/v1/signals/","api/v1/snr/","api/v1/ai-smart-analysis/","api/v1/ict/","api/v1/trend-lines/","api/v1/algotrade/","api/v1/ai-signals/")):
                data["market_closed"]=market_closed;data["stale"]=market_stale
                data["data_source"]="Twelve Data · closed OHLC"
                if data.get("provider")=="TradingView":data["provider"]="Twelve Data"
                if data.get("mode") in ("live","tradingview","tradingview-live"):
                    data["mode"]="market-closed" if market_closed else "historical-stale" if market_stale else "closed-candle"
                return JSONResponse(data)
        except (ValueError,TypeError):pass
    return Response(content=r.content,status_code=r.status_code,headers={"Content-Type":ct})
