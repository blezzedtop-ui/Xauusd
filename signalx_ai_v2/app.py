"""SignalX AI v2 - isolated, paper-only research terminal."""
import asyncio, datetime as dt, json, math, os, secrets, time, hashlib, hmac
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from technical_views import build_views, chart_context as views_chart_context, VERSION as VIEWS_VERSION
from research_backtest import run_research
import pro_pilot
import pro_strategy_engine
import analysis_terminal
import ict_smart_engine
from zoneinfo import ZoneInfo
from urllib.parse import quote
from pydantic import BaseModel, StrictBool, Field
import httpx
from websockets.asyncio.client import connect
import psycopg
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, RedirectResponse

ROOT = Path(__file__).parent
BOT_ONLY = os.getenv("SIGNALX_BOT_ONLY", "").strip().lower() in ("1", "true", "yes", "on")
EXPLABS = os.getenv("EXPLABS_API_KEY", "").strip()
MARKET = os.getenv("TWELVE_DATA_API_KEY", "").strip()
PAID_KEY = os.getenv("EXPLABS_PAID_API_KEY", "").strip()
AI_SETTINGS = {"free":True,"paid":False,"discovery":True,"paid_day":"","paid_budget":0.0,"paid_ids":[],"ai_mode":"SMART","disabled_experiential":[],"external_enabled":{}}
PAID_MODELS = []
PAID_DISCOVERED = 0
try:
    PAID_LIMIT = float(os.getenv("AI_PAID_DAILY_USD", "0"))
except ValueError:
    PAID_LIMIT = 0.0
PAID_LOCK = asyncio.Lock()
FREE_EXHAUSTED = {"free_limit_reached", "promo_credits_now"}

def paid_approved():
    return bool(STORE_OK and AI_SETTINGS["paid"] and PAID_KEY and PAID_KEY != EXPLABS
                and bool(AI_SETTINGS.get("paid_ids")) and AI_SETTINGS["paid_day"] == dt.datetime.now(dt.timezone.utc).date().isoformat()
                and math.isfinite(PAID_LIMIT) and 0 < AI_SETTINGS["paid_budget"] <= PAID_LIMIT)

async def paid_fallback(client, free_model, messages):
    # Only the owner can authorize via server env; the public UI cannot spend.
    if not paid_approved():
        return None, "Pullik rejim uchun egasining ruxsati kerak"
    async with PAID_LOCK:
        if not paid_approved():
            return None, "Pullik ruxsat muddati tugagan"
        headers = {"Authorization": "Bearer " + PAID_KEY}
        try:
            cap = await client.get("https://api.experientiallabs.ai/api/v1/key", headers=headers, timeout=10)
            cap.raise_for_status()
            info = cap.json()["data"]
            limit, remaining = info.get("limit"), info.get("limit_remaining")
            if (info.get("limit_reset") != "daily" or not isinstance(limit,(float,int))
                or isinstance(limit,bool) or not math.isfinite(limit) or not 0 < limit <= AI_SETTINGS["paid_budget"]
                or not isinstance(remaining,(int,float)) or not math.isfinite(remaining) or remaining <= 0):
                return None, "Provayderdagi kunlik xarajat limiti tekshiruvdan o‘tmadi"
            if not paid_approved():
                return None, "Pullik ruxsat muddati tugagan"
            paid_model = free_model.removesuffix(":free")
            # Only a platform-funded, pinned route is allowed. BYOK charges are
            # outside the gateway's credit budget, so never silently use them.
            routes=await client.get("https://api.experientiallabs.ai/api/models/"+quote(paid_model,safe="")+"/providers",headers=headers,timeout=10)
            routes.raise_for_status()
            rows=routes.json().get("providers",[])
            eligible=[x for x in rows if isinstance(x,dict) and x.get("status")=="active"
                and x.get("routable") is True and isinstance(x.get("route_id"),str) and x["route_id"]
                and x.get("billing_source") in ("platform_managed","platform_funded","platform")
                and not x.get("provider_connection_id") and not x.get("owning_org_id")]
            if not eligible:return None,"Xavfsiz pullik platforma yo‘nalishi topilmadi (BYOK bloklangan)"
            if not paid_approved():return None,"Pullik ruxsat tugadi"
            response = await client.post("https://api.experientiallabs.ai/v1/chat/completions",headers=headers,
                        json={"model":paid_model,"messages":messages,"max_tokens":1500,
                        "gateway":{"routing":{"route_id":eligible[0]["route_id"],"allow_fallbacks":False},"retry":{"max_total_attempts":1,"max_attempts_per_route":1}}},timeout=25)
            if response.status_code != 200:
                return None, "Pullik API xatosi: " + str(response.status_code)
            return response, None
        except Exception:
            return None, "Pullik so‘rov tekshiruvdan o‘tmadi yoki javob bermadi"
DB = os.getenv("DATABASE_URL", "").strip()
TOKEN = os.getenv("APP_TOKEN", "").strip()
MIN_OWNER_TOKEN_LENGTH = 6
AUTH_WINDOW_SECONDS = 1800
AUTH_MAX_FAILURES = 5
AUTO = os.getenv("PAPER_AUTO", "false").lower() == "true"
PAPER_LOT = 0.01
PAPER_XAU_CONTRACT_OZ = 100.0
AUTO_SETTINGS = {"enabled":True,"strategies":{k:k not in ("ai_trade","master_trade") for k in ("ict","technical","classic","trendline","fibonacci","snr","ob","views","ai_trade","master_trade")},"independent_paper_v1":True}
SESSION_COOKIE="signalx_session"
SESSION_SECONDS=7*86400
READY = bool(EXPLABS and MARKET and DB)
CATALOG_REFRESH_SECONDS = 300
CATALOG_RETRY_SECONDS = 30
CATALOG = {"models": [], "updated": None, "error": None, "attempted": 0.0}
CATALOG_LOCK = asyncio.Lock()
ENGINE_VERSION = pro_strategy_engine.VERSION
LIVE_TRENDLINE_VERSION = "smart-trendline-global-local-v5"
TRENDLINE_CONSENSUS_VERSION = 2

AI_TRADE_VERSION="smart-ai-trade-v1"
MASTER_TRADE_VERSION="master-trade-v1"

def live_engine_for(key):
    return MASTER_TRADE_VERSION if key=="master_trade" else AI_TRADE_VERSION if key=="ai_trade" else LIVE_TRENDLINE_VERSION if key=="trendline" else ict_smart_engine.VERSION if key=="ict" else pro_strategy_engine.engine_for(key)
MIN_AI_MODELS = 2
MODEL_BATCH = 4
MODEL_SCAN_SECONDS = 50
# Two core history requests per cycle (M5 and M1) fit within a
# Basic-sized quota when combined with the optional request allowance.
AI_REVIEW_INTERVAL_SECONDS = 300
MIN_RANK_SAMPLES = 30
COOLDOWN = {}
EXPLABS_RETRY_UNTIL=0.0
EXPLABS_PROBE_HISTORY={}
SYMBOLS = ("XAU/USD",)
IDS = {"XAU/USD": 1}
LOCK = asyncio.Lock()
TIMEFRAMES = {"M1":("1min",60),"M5":("5min",300),"M15":("15min",900),"M30":("30min",1800),"M45":("45min",2700),"H1":("1h",3600),"H2":("2h",7200),"H4":("4h",14400),"H8":("8h",28800),"D1":("1day",86400),"W1":("1week",604800),"MN1":("1month",2678400)}
TF_CACHE = {}
TRENDLINE_HISTORY_LIMIT=5000
ANALYSIS_HISTORY_TARGETS={"M5":5000,"M1":2000,"M15":3000,"M30":3000,"H1":3000,"H4":3000,"D1":2000}
HISTORY_ARCHIVE={}
HISTORY_BACKFILL_RETRY={}
HISTORY_BACKFILL_NEXT=0.0
HISTORY_ARCHIVE_NEXT_SAVE=0.0
TRENDLINE_HISTORY_RETRY={}
BASE_CACHE = {}
MARKET_RETRY_UNTIL=0.0
MARKET_REQUEST_LOCK=asyncio.Lock()
MARKET_NEXT=0.0
MARKET_OPTIONAL_HOURLY=8
MARKET_OPTIONAL_REQUESTS=deque()
DISPLAY_CANDLE_CACHE = {}
AI_MODES = ("ECO","SMART","MAX_POWER")
FREE_QUOTA = {"available":False,"limit":None,"used":None,"remaining":None,"reset":None,"updated":None,"error":"Hali tekshirilmagan"}
QUOTA_LOCK = asyncio.Lock()
def new_state():
    return {"balance": 10000.0, "last_bar": 0, "last_scan": 0, "position": None,
         "pending": None, "votes": [], "features": {}, "signal": "WAIT", "note": "API setup required",
         "journal": [], "chart": [], "day": "", "day_start": 10000.0, "day_trades": 0,
         "halted": False, "updated": None, "last_poll": 0, "model_stats": {}, "model_trials": [], "model_rotation": 0,"strategy_timeframes":{},"strategy_scans":{}}
STATES = {symbol: new_state() for symbol in SYMBOLS}

def analysis_enabled(symbol):
    return symbol in STATES and STATES[symbol].get("analysis_enabled", True) is True

def analysis_controls():
    return {symbol: analysis_enabled(symbol) for symbol in SYMBOLS}

STORE_OK = False
RESEARCH_RESULTS={}
RESEARCH_TASKS={}
RESEARCH_ATTEMPTS={}

def utcnow():
    return dt.datetime.now(dt.timezone.utc)

def db_url():
    return DB.replace("postgresql+psycopg://", "postgresql://", 1)

def gold_session_open(timestamp):
    # Standard spot gold session in New York local time (DST aware).
    local=dt.datetime.fromtimestamp(timestamp,ZoneInfo("America/New_York"))
    day,hour=local.weekday(),local.hour
    if day==5 or (day==4 and hour>=17) or (day==6 and hour<18):
        return False
    if day<4 and hour==17:return False
    return True

def valid_market_bar(symbol,start,end):
    if symbol!="XAU/USD":return True
    # Ignore provider-filled bars with an open/close during scheduled closure.
    # Higher intraday bars crossing the maintenance break are conservatively omitted.
    if not gold_session_open(start) or not gold_session_open(end-1):return False
    for t in range(start+3600,end,3600):
        if not gold_session_open(t):return False
    return True

def chart_ema_series(rows, period, limit=400):
    if len(rows)<period:return []
    value=rows[0][4];points=[]
    for i,b in enumerate(rows):
        if i:value+=(b[4]-value)*2/(period+1)
        if i>=period-1:points.append([b[0],value])
    return points[-limit:]

def save_strategy_chart_feed(state, tf, ends, configured):
    # Reuse the analysis feed: viewing charts never consumes additional market API calls.
    cache=state.setdefault("strategy_chart_feed",{})
    # Persist actual M5 history through deployments; do not alter analysis inputs.
    if tf.get("M5"):
        old=state.get("ict_m5_history",{})
        rows=merge_trendline_history(old.get("bars",[]),tf["M5"],2000)
        state["ict_m5_history"]={"bars":rows,"close":ends["M5"],"source":"native","updated":utcnow().isoformat()}
    for frame in set(configured.values()):
        rows=tf.get(frame)
        if rows:
            record={"bars":rows[-400:],"close":ends[frame],"updated":utcnow().isoformat()}
            if frame==configured["technical"]:
                record["ema"]={str(n):[[rows[i][0],pro_strategy_engine.technical_ema([x[4] for x in rows[max(0,i-399):i+1]],n)] for i in range(max(n-1,len(rows)-400),len(rows))] for n in (20,50,200)}
            cache[frame]=record
    for frame in list(cache):
        if frame not in configured.values():cache.pop(frame,None)

def update_technical_views(state,tf,ends):
    try:
        result=build_views(tf,ends)
        if result is not None:state["technical_views"]=result
    except (ValueError,KeyError,TypeError,ArithmeticError):
        # The independent report must not interrupt existing trading strategies.
        pass

def remember_strategy_signal(state,key,setup):
    # These are AI-confirmed technical signal plans, not fills or backtested trades.
    if setup.get("signal") not in ("BUY","SELL"):return
    lv=setup.get("levels",{})
    if not all(isinstance(lv.get(k),(int,float)) and math.isfinite(lv[k]) for k in ("entry","sl","tp1","tp2")):return
    frame=setup.get("timeframe")
    opened=setup.get("candle_open")
    if not opened or not frame:return
    history=state.setdefault("strategy_signal_history",{}).setdefault(key,{}).setdefault(frame,[])
    signal_id=f"{frame}:{opened}:{setup['signal']}" + (":LOCAL" if setup.get("trade_scope")=="LOCAL" else "")
    if any(x.get("id")==signal_id for x in history):return
    history.append({"id":signal_id,"time":opened,"candle_close":setup.get("candle_close"),"confirmed_at":utcnow().isoformat(),"engine":setup.get("engine"),"side":setup["signal"],"timeframe":frame,"levels":dict(lv),"atr":setup.get("atr"),"ai_confirmations":setup.get("ai_confirmations"),"ai_required":setup.get("ai_required"),"signal_origin":setup.get("signal_origin","TECHNICAL"),"trade_scope":setup.get("trade_scope","GLOBAL")})
    del history[:-60]

def remember_ai_snapshot(state, votes, timestamp, timeframes=None):
    # Display-only history. Never read this field in signal or order logic.
    if not timestamp or not isinstance(votes,list):
        return
    valid=[v for v in votes if isinstance(v,dict) and v.get("side") in ("BUY","SELL","WAIT") and v.get("strategies")]
    if not valid:
        return
    state["last_ai_snapshot"]={"updated":timestamp,"votes":[dict(v) for v in votes if isinstance(v,dict)],
                               "answered":len(valid),"attempted":len(votes),"timeframes":dict(timeframes or {})}

def init_store():
    global STORE_OK
    if not DB:
        return
    with psycopg.connect(db_url(), connect_timeout=8) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_v2_state (id integer PRIMARY KEY, payload jsonb NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_v2_auth_guard (id integer PRIMARY KEY, failures integer NOT NULL, window_start double precision NOT NULL, blocked_until double precision NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_v2_sessions (digest text PRIMARY KEY, expires double precision NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_v3_research (symbol text PRIMARY KEY, payload jsonb NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_history_archive (symbol text NOT NULL, frame text NOT NULL, payload jsonb NOT NULL, PRIMARY KEY(symbol,frame))")
        for symbol,frame,payload in conn.execute("SELECT symbol,frame,payload FROM signalx_history_archive"):
            if symbol in STATES and frame in ANALYSIS_HISTORY_TARGETS and isinstance(payload,dict) and isinstance(payload.get("bars"),list):
                HISTORY_ARCHIVE[(symbol,frame)]=payload["bars"][-ANALYSIS_HISTORY_TARGETS[frame]:]
        for symbol,payload in conn.execute("SELECT symbol,payload FROM signalx_v3_research"):
            if symbol in STATES and isinstance(payload,dict):RESEARCH_RESULTS[symbol]=payload
        auto=conn.execute("SELECT payload FROM signalx_v2_state WHERE id=3").fetchone()
        if auto and isinstance(auto[0],dict):
            AUTO_SETTINGS["enabled"]=auto[0].get("enabled") is True
            saved=auto[0].get("strategies",{})
            if isinstance(saved,dict):
                for k in AUTO_SETTINGS["strategies"]:AUTO_SETTINGS["strategies"][k]=saved.get(k,k not in ("ai_trade","master_trade")) is True
        if not auto or not isinstance(auto[0],dict) or not auto[0].get("independent_paper_v1"):
            AUTO_SETTINGS.update(enabled=True,strategies={k:k!="master_trade" for k in AUTO_SETTINGS["strategies"]})
            conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (3,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",(json.dumps(AUTO_SETTINGS),))
        settings=conn.execute("SELECT payload FROM signalx_v2_state WHERE id=0").fetchone()
        if settings and isinstance(settings[0],dict):
            for k in AI_SETTINGS:
                if k in settings[0]:AI_SETTINGS[k]=settings[0][k]
        pro_pilot.ENABLED.update({k:v for k,v in AI_SETTINGS.get("external_enabled",{}).items() if isinstance(v,bool)})
        for symbol, ident in IDS.items():
            row = conn.execute("SELECT payload FROM signalx_v2_state WHERE id=%s", (ident,)).fetchone()
            if row:
                STATES[symbol].update(row[0])
            state=STATES[symbol]
            state.pop("pro_report",None)
            # Discard old unfiltered display caches once; preserve trade journal and balance.
            if symbol=="XAU/USD" and not state.get("gold_session_filter_v1"):
                state["strategy_chart_feed"]={}
                state["chart"]=[]
                state["strategies"]={}
                state["votes"]=[]
                state["signal"]="WAIT"
                state["last_poll"]=0
                state["strategy_scans"]={}
                state["gold_session_filter_v1"]=True
                if not gold_session_open(time.time()):
                    state["pending"]=None
                    state["note"]="XAU/USD bozori yopiq · oxirgi haqiqiy sessiya shamlari tayyorlanmoqda"
            # New deployment may have no chart cache yet. Start the existing worker
            # immediately; strategy_scans still deduplicate AI requests by closed candle.
            if any(not state.get("strategy_chart_feed",{}).get(f,{}).get("bars") for f in configured_timeframes(state).values()):
                state["last_poll"]=0
            # Migrate only actual retained answers with a recorded analysis time.
            # Never infer BUY/SELL from coverage counters or stale strategy votes.
            if not state.get("last_ai_snapshot"):
                remember_ai_snapshot(state,state.get("votes",[]),state.get("model_coverage",{}).get("updated"))
            if state.get("engine_version") != ENGINE_VERSION:
                state["votes"]=[]
                state["strategies"]={}
                state["signal"]="WAIT"
                state["note"]="PRO algoritmlariga o‘tildi; yangi yopilgan sham kutilmoqda"
                state["last_poll"]=0
                state["strategy_scans"]={}
                state["strategy_chart_feed"]={}
                state["strategy_ai_history"]={}
                state["last_ai_snapshot"]={}
                state["pending"]=None
                state["model_trials"]=[]
                state["engine_version"]=ENGINE_VERSION
            if state.get("master_trade_engine")!=MASTER_TRADE_VERSION:
                for section in ("strategies","strategy_scans","strategy_ai_history"):state.get(section,{}).pop("master_trade",None)
                state["master_trade_engine"]=MASTER_TRADE_VERSION
                state["last_poll"]=0
            if state.get("ai_trade_engine")!=AI_TRADE_VERSION:
                for section in ("strategies","strategy_scans","strategy_ai_history"):state.get(section,{}).pop("ai_trade",None)
                state["ai_trade_engine"]=AI_TRADE_VERSION
                state["last_poll"]=0
            if state.get("views_engine")!=VIEWS_VERSION:
                state.pop("technical_views",None)
                for section in ("strategies","strategy_scans","strategy_ai_history"):
                    state.get(section,{}).pop("views",None)
                state["last_poll"]=0
                state["views_engine"]=VIEWS_VERSION
            if state.get("technical_engine")!=pro_strategy_engine.TECHNICAL_VERSION:
                for section in ("strategies","strategy_scans","strategy_ai_history"):
                    state.get(section,{}).pop("technical",None)
                state["model_trials"]=[t for t in state.get("model_trials",[]) if t.get("key")!="technical"]
                for stats in state.get("model_stats",{}).values():
                    if isinstance(stats,dict):stats.pop("technical",None)
                if state.get("pending") and "technical" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state.pop("chart_stale_base",None)
                state["technical_engine"]=pro_strategy_engine.TECHNICAL_VERSION
            if state.get("fibonacci_engine")!=pro_strategy_engine.FIB_VERSION:
                for section in ("strategies","strategy_scans","strategy_ai_history"):
                    state.get(section,{}).pop("fibonacci",None)
                state["model_trials"]=[t for t in state.get("model_trials",[]) if t.get("key")!="fibonacci"]
                for stats in state.get("model_stats",{}).values():
                    if isinstance(stats,dict):stats.pop("fibonacci",None)
                if state.get("pending") and "fibonacci" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state["fibonacci_engine"]=pro_strategy_engine.FIB_VERSION
            if state.get("classic_engine")!=pro_strategy_engine.CLASSIC_VERSION:
                for section in ("strategies","strategy_scans","strategy_ai_history"):
                    state.get(section,{}).pop("classic",None)
                state["model_trials"]=[t for t in state.get("model_trials",[]) if t.get("key")!="classic"]
                for stats in state.get("model_stats",{}).values():
                    if isinstance(stats,dict):stats.pop("classic",None)
                if state.get("pending") and "classic" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state["classic_engine"]=pro_strategy_engine.CLASSIC_VERSION
            if state.get("snr_engine")!=pro_strategy_engine.SNR_VERSION:
                for section in ("strategies","strategy_scans","strategy_ai_history"):
                    state.get(section,{}).pop("snr",None)
                state["model_trials"]=[t for t in state.get("model_trials",[]) if t.get("key")!="snr"]
                for stats in state.get("model_stats",{}).values():
                    if isinstance(stats,dict):stats.pop("snr",None)
                if state.get("pending") and "snr" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state["snr_engine"]=pro_strategy_engine.SNR_VERSION
            if state.get("ict_engine")!=ict_smart_engine.VERSION:
                state.get("strategies",{}).pop("ict",None)
                state.get("strategy_scans",{}).pop("ict",None)
                state.get("strategy_ai_history",{}).pop("ict",None)
                state["model_trials"]=[t for t in state.get("model_trials",[]) if t.get("key")!="ict"]
                for stats in state.get("model_stats",{}).values():
                    if isinstance(stats,dict):stats.pop("ict",None)
                if state.get("pending") and "ict" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state.pop("chart_stale_base",None)
                state["ict_engine"]=ict_smart_engine.VERSION
            if state.get("trendline_history_version")!=1:
                state.pop("trendline_chart_feed",None)
                state.pop("chart_stale_base",None)
                state["last_poll"]=0
                state["trendline_history_version"]=1
            if state.get("trendline_consensus_version")!=TRENDLINE_CONSENSUS_VERSION:
                state.get("strategies",{}).pop("trendline",None)
                state.get("strategy_scans",{}).pop("trendline",None)
                if state.get("pending") and "trendline" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state["trendline_consensus_version"]=TRENDLINE_CONSENSUS_VERSION
            if state.get("trendline_engine")!=LIVE_TRENDLINE_VERSION:
                state.get("strategies",{}).pop("trendline",None)
                state.get("strategy_scans",{}).pop("trendline",None)
                state.get("strategy_ai_history",{}).pop("trendline",None)
                state["model_trials"]=[t for t in state.get("model_trials",[]) if t.get("key")!="trendline"]
                if state.get("pending") and "trendline" in state["pending"].get("strategies",[]):state["pending"]=None
                state["last_poll"]=0
                state.pop("chart_stale_base",None)
                state["trendline_engine"]=LIVE_TRENDLINE_VERSION
            paper_book(state)
            if not state.get("minute_ai_review_v1"):
                state["strategy_scans"]={}
                state["last_poll"]=0
                state["ai_review"]={"status":"IDLE","interval_seconds":AI_REVIEW_INTERVAL_SECONDS}
                state["minute_ai_review_v1"]=True
            if not state.get("independent_ai_review_v1"):
                state["strategy_scans"]={}
                state["last_poll"]=0
                state["ai_review"]={"status":"IDLE"}
                state["independent_ai_review_v1"]=True
            if not state.get("technical_only_no_news_v1"):
                state["strategies"]={}
                state["strategy_scans"]={}
                state["last_poll"]=0
                state["signal"]="WAIT"
                state["note"]="Technical-only analysis · economic news filter disabled"
                state["technical_only_no_news_v1"]=True
                conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (%s,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",(ident,json.dumps(state,allow_nan=False)))
        STORE_OK = True

def persist(symbol):
    with psycopg.connect(db_url(), connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (%s,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                     (IDS[symbol], json.dumps(STATES[symbol], allow_nan=False)))

def persist_research(symbol,result):
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v3_research(symbol,payload) VALUES (%s,%s::jsonb) ON CONFLICT(symbol) DO UPDATE SET payload=excluded.payload",(symbol,json.dumps(result,allow_nan=False)))

def schedule_research(symbol,tf,configured):
    if not analysis_enabled(symbol):return
    # Separate bounded CPU task; the execution engine never consumes this output.
    cfg=dict(configured);now=time.time()
    signature=json.dumps(cfg,sort_keys=True)
    old=RESEARCH_RESULTS.get(symbol,{})
    task=RESEARCH_TASKS.get(symbol)
    if task and not task.done():return
    if old.get("config")==cfg and old.get("version")=="research-expanded-history-v1" and now-old.get("generated_ts",0)<86400:return
    attempt=RESEARCH_ATTEMPTS.get(symbol)
    if attempt and attempt[0]==signature and now-attempt[1]<3600:return
    RESEARCH_ATTEMPTS[symbol]=(signature,now)
    snapshot={k:list(v) for k,v in tf.items()}
    async def run():
        try:
            result=await asyncio.to_thread(run_research,symbol,snapshot,cfg,{k:v[1] for k,v in TIMEFRAMES.items()},trend_context,features,strategy_set,trendline_v5)
            result.update(config=cfg,generated_ts=time.time(),generated=utcnow().isoformat(),version="research-expanded-history-v1")
            await asyncio.to_thread(persist_research,symbol,result)
            RESEARCH_RESULTS[symbol]=result
        except Exception as exc:
            RESEARCH_RESULTS[symbol]={"status":"error","reason":type(exc).__name__,"config":cfg,"generated_ts":time.time()}
    RESEARCH_TASKS[symbol]=asyncio.create_task(run())

def persist_settings(settings):
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (0,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",(json.dumps(settings,allow_nan=False),))

def structural_plan(side,levels,entry_price,bar):
    d=1 if side=="BUY" else -1
    if side not in ("BUY","SELL"):return None
    try:sl,t1,t2=(float(levels[k]) for k in ("sl","tp1","tp2"))
    except (TypeError,KeyError,ValueError):return None
    if not all(math.isfinite(v) and v>0 for v in (entry_price,sl,t1,t2)):return None
    risk=(entry_price-sl)*d
    if risk<=0 or (t1-entry_price)*d<=0 or (t2-t1)*d<0 or (t2-entry_price)*d<risk:return None
    if (bar[3]<=sl or bar[2]>=t1) if d==1 else (bar[2]>=sl or bar[3]<=t1):return None
    return {"sl":sl,"tp1":t1,"tp2":t2,"tp":t2,"risk":risk,"partial_done":False}

def structural_exit(p,bar):
    t,o,h,l,c=bar;buy=p["side"]=="BUY"
    if (l<=p["sl"] if buy else h>=p["sl"]):return [("SL",min(o,p["sl"]) if buy else max(o,p["sl"]),1.0 if not p.get("partial_done") else .5)]
    hit1=h>=p["tp1"] if buy else l<=p["tp1"]
    hit2=h>=p["tp2"] if buy else l<=p["tp2"]
    exits=[]
    if hit1 and not p.get("partial_done"):exits.append(("TP1",p["tp1"],.5))
    if hit2:exits.append(("TP",p["tp2"],.5))
    return exits

def paper_book(state):
    # Migrate existing paper position/pending without resetting balance or history.
    if "paper_positions" not in state:
        state["paper_positions"]=[state["position"]] if state.get("position") else []
    if "paper_pending" not in state:
        state["paper_pending"]=[state["pending"]] if state.get("pending") else []
    state["position"]=state["paper_positions"][0] if state["paper_positions"] else None
    state["pending"]=state["paper_pending"][0] if state["paper_pending"] else None
    return state["paper_positions"],state["paper_pending"]

def cancel_paper_pending(state,reason,keep=None):
    _,pending=paper_book(state)
    remain=[]
    for order in pending:
        if keep and keep(order):remain.append(order)
        else:entry(state,"CANCEL",reason=reason,strategies=order.get("strategies",[]),signal_id=order.get("signal_id"))
    state["paper_pending"]=remain
    paper_book(state)

def queue_paper_signal(state,key,setup,frame,now):
    # Different strategies may hold BUY and SELL concurrently in the simulator.
    # The same strategy/candle/side may be queued only once, across restarts.
    positions,pending=paper_book(state)
    side=setup.get("signal")
    if not auto_allowed([key]) or side not in ("BUY","SELL"):return False
    if not setup.get("ai_approved") and not (setup.get("signal_origin")=="TECHNICAL_DEMO" and technical_demo_candidate(key,setup,now)):return False
    close=setup.get("candle_close")
    if not isinstance(close,(int,float)) or not math.isfinite(close):return False
    sid=f"{key}:{frame}:{int(close)}:{side}" + (":LOCAL" if setup.get("trade_scope")=="LOCAL" else "")
    seen=state.setdefault("paper_signal_ids",[])
    if sid in seen:return False
    if key=="master_trade" and (positions or pending):
        entry(state,"CANCEL",reason="Master Trade: mavjud virtual pozitsiya yoki navbat · takroriy risk bloklandi",strategies=[key],signal_id=sid)
        seen.append(sid);del seen[:-4000]
        return False
    levels=setup.get("levels") or {}
    try:sl,t1,t2=(float(levels[k]) for k in ("sl","tp1","tp2"))
    except (KeyError,TypeError,ValueError):entry(state,"CANCEL",reason="Signal SL/TP mavjud emas",strategies=[key],signal_id=sid);return False
    if not all(math.isfinite(v) and v>0 for v in (sl,t1,t2)) or (side=="BUY" and not sl<t1<=t2) or (side=="SELL" and not sl>t1>=t2):
        entry(state,"CANCEL",reason="Signal SL/TP noto‘g‘ri",strategies=[key],signal_id=sid);return False
    pending.append({"side":side,"after":int(now),"strategies":[key],"timeframes":{key:frame},"structural_levels":{"sl":sl,"tp1":t1,"tp2":t2},"signal_id":sid,"lot":PAPER_LOT,"signal_origin":setup.get("signal_origin","TECHNICAL"),"trade_scope":setup.get("trade_scope","GLOBAL")})
    seen.append(sid);del seen[:-4000]
    paper_book(state)
    entry(state,"QUEUED",side=side,strategies=[key],signal_id=sid,lot=PAPER_LOT,signal_origin=setup.get("signal_origin","TECHNICAL"),trade_scope=setup.get("trade_scope","GLOBAL"))
    return True

def autotrade_view():
    return {"enabled":AUTO_SETTINGS["enabled"],"strategies":dict(AUTO_SETTINGS["strategies"]),"paper_only":True,"research_locked":[],"lot":PAPER_LOT,"independent_signals":True,
            "operational":bool(READY and STORE_OK),"symbols":{k:bool(AUTO_SETTINGS["enabled"] and any(AUTO_SETTINGS["strategies"].values()) and READY and STORE_OK and analysis_enabled(k) and not v["halted"]) for k,v in STATES.items()}}

def auto_allowed(keys):
    # All execution here is virtual; real broker orders are never submitted.
    return bool(AUTO_SETTINGS["enabled"] and keys and all(AUTO_SETTINGS["strategies"].get(k,False) for k in keys))

def persist_auto(settings):
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (3,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",(json.dumps(settings,allow_nan=False),))

def session_digest(raw):
    return hmac.new(raw.encode("utf-8"),TOKEN.encode("utf-8"),hashlib.sha256).hexdigest()

def create_session():
    raw=secrets.token_urlsafe(32)
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("DELETE FROM signalx_v2_sessions WHERE expires<=%s",(time.time(),))
        conn.execute("INSERT INTO signalx_v2_sessions (digest,expires) VALUES (%s,%s)",(session_digest(raw),time.time()+SESSION_SECONDS))
    return raw

def session_valid(raw):
    if not STORE_OK or len(TOKEN)<MIN_OWNER_TOKEN_LENGTH or not raw or len(raw)>128:return False
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        return conn.execute("SELECT 1 FROM signalx_v2_sessions WHERE digest=%s AND expires>%s",(session_digest(raw),time.time())).fetchone() is not None

def revoke_session(raw):
    if raw and len(raw)<=128 and STORE_OK:
        with psycopg.connect(db_url(),connect_timeout=8) as conn:
            conn.execute("DELETE FROM signalx_v2_sessions WHERE digest=%s",(session_digest(raw),))

def ai_mode():
    return AI_SETTINGS.get("ai_mode") if AI_SETTINGS.get("ai_mode") in AI_MODES else "SMART"

def usage_record(day,gid,status,tokens):
    with psycopg.connect(db_url(),connect_timeout=4) as conn:
        conn.execute("SET LOCAL statement_timeout = '2000ms'")
        row=conn.execute("""INSERT INTO signalx_external_usage_day
          (day,provider,requests,success,tokens,missing_tokens) VALUES (%s,%s,1,%s,%s,%s)
          ON CONFLICT(day,provider) DO UPDATE SET requests=signalx_external_usage_day.requests+1,
          success=signalx_external_usage_day.success+excluded.success,
          tokens=signalx_external_usage_day.tokens+excluded.tokens,
          missing_tokens=signalx_external_usage_day.missing_tokens+excluded.missing_tokens
          RETURNING requests,success,tokens,missing_tokens""",(day,gid,int(status==200),tokens or 0,int(tokens is None))).fetchone()
        return dict(zip(("requests","success","tokens","missing_tokens"),row))

def init_external_usage():
    with psycopg.connect(db_url(),connect_timeout=5) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS signalx_external_usage_day
          (day text NOT NULL,provider text NOT NULL,requests bigint NOT NULL,success bigint NOT NULL,
          tokens bigint NOT NULL,missing_tokens bigint NOT NULL,PRIMARY KEY(day,provider))""")
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_external_usage_meta (id integer PRIMARY KEY,started_at timestamptz NOT NULL)")
        conn.execute("INSERT INTO signalx_external_usage_meta VALUES (1,now()) ON CONFLICT DO NOTHING")
        started=conn.execute("SELECT started_at FROM signalx_external_usage_meta WHERE id=1").fetchone()[0]
        rows=conn.execute("SELECT day,provider,requests,success,tokens,missing_tokens FROM signalx_external_usage_day WHERE day=%s",(pro_pilot.usage_day(),)).fetchall()
    pro_pilot.USAGE_CACHE={(d,p):dict(zip(("requests","success","tokens","missing_tokens"),vals)) for d,p,*vals in rows}
    pro_pilot.USAGE_TRACKING_SINCE=started.isoformat()
    pro_pilot.USAGE_RECORDER=usage_record
    pro_pilot.USAGE_READY=True

def settings_view():
    return {**AI_SETTINGS,"ai_mode":ai_mode(),"free_quota":dict(FREE_QUOTA),"external_quota":pro_pilot.quota_rows(),"paid_active":paid_approved(),"owner_configured":len(TOKEN)>=MIN_OWNER_TOKEN_LENGTH,
            "paid_key_configured":bool(PAID_KEY and PAID_KEY!=EXPLABS),
            "max_daily_usd":PAID_LIMIT if math.isfinite(PAID_LIMIT) and PAID_LIMIT>0 else 0,
            "utc_day":dt.datetime.now(dt.timezone.utc).date().isoformat()}

class AIControl(BaseModel):
    free:StrictBool
    paid:StrictBool
    discovery:StrictBool
    paid_budget:float=Field(default=0,ge=0)
    approve_today:StrictBool=False
    paid_ids:list[str]=Field(default_factory=list,max_length=20)
    ai_mode:str="SMART"

def check_owner_auth(auth):
    if len(TOKEN)<MIN_OWNER_TOKEN_LENGTH:return 401
    if not STORE_OK:return 503
    now=time.time()
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_auth_guard VALUES (1,0,%s,0) ON CONFLICT(id) DO NOTHING",(now,))
        failures,started,blocked=conn.execute("SELECT failures,window_start,blocked_until FROM signalx_v2_auth_guard WHERE id=1 FOR UPDATE").fetchone()
        now=time.time()
        if blocked>now:return 429
        if now-started>=AUTH_WINDOW_SECONDS or blocked:
            failures,started,blocked=0,now,0
        if secrets.compare_digest((auth or "").encode("utf-8"),("Bearer "+TOKEN).encode("utf-8")):
            conn.execute("UPDATE signalx_v2_auth_guard SET failures=0,window_start=%s,blocked_until=0 WHERE id=1",(now,))
            return 200
        failures+=1
        if failures>=AUTH_MAX_FAILURES:blocked=now+AUTH_WINDOW_SECONDS
        conn.execute("UPDATE signalx_v2_auth_guard SET failures=%s,window_start=%s,blocked_until=%s WHERE id=1",(failures,started,blocked))
        return 429 if blocked else 401

async def guard(auth):
    try:
        status=await asyncio.to_thread(check_owner_auth,auth)
    except Exception:
        raise HTTPException(503,"Parol himoyasi vaqtincha mavjud emas")
    if status==429:raise HTTPException(429,"Ko‘p noto‘g‘ri urinish. 30 daqiqalik blok.",headers={"Retry-After":str(AUTH_WINDOW_SECONDS)})
    if status==503:raise HTTPException(503,"Baza yoki parol himoyasi mavjud emas")
    if status!=200:raise HTTPException(401,"APP_TOKEN sozlanmagan yoki parol noto‘g‘ri")

def entry(STATE, kind, **fields):
    STATE["journal"] = ([{"time": utcnow().isoformat(), "kind": kind, **fields}] + STATE["journal"])[:150]

def take_optional_market_slot(now):
    while MARKET_OPTIONAL_REQUESTS and now-MARKET_OPTIONAL_REQUESTS[0]>=3600:
        MARKET_OPTIONAL_REQUESTS.popleft()
    if len(MARKET_OPTIONAL_REQUESTS)>=MARKET_OPTIONAL_HOURLY:return False
    MARKET_OPTIONAL_REQUESTS.append(now)
    return True

async def twelve_history(client,params,*,optional=False):
    global MARKET_RETRY_UNTIL,MARKET_NEXT
    async with MARKET_REQUEST_LOCK:
        if time.monotonic()<MARKET_RETRY_UNTIL:raise ValueError("Twelve Data quota cooldown")
        if optional and not take_optional_market_slot(time.monotonic()):
            raise ValueError("Optional market history allowance exhausted")
        delay=MARKET_NEXT-time.monotonic()
        if delay>0:await asyncio.sleep(delay)
        MARKET_NEXT=time.monotonic()+8
        response=await client.get("https://api.twelvedata.com/time_series",params=params,timeout=15)
        try:body=response.json()
        except ValueError:body={}
        if response.status_code==429 or str(body.get("code"))=="429":
            MARKET_RETRY_UNTIL=time.monotonic()+900
            print("MARKET_QUOTA_COOLDOWN Twelve Data HTTP 429; 900 seconds",flush=True)
        return response

async def candles(client,symbol):
    if symbol not in STATES:raise ValueError("Unsupported symbol")
    return await twelve_candles(client,symbol)

async def twelve_candles(client, symbol):
    if symbol not in STATES:raise ValueError("Unsupported symbol")
    previous=BASE_CACHE.get(symbol)
    previous_rows=previous[1] if previous else []
    archive=HISTORY_ARCHIVE.get((symbol,"M5"),[])
    if archive:
        previous_rows=merge_trendline_history(archive,previous_rows,5000) if previous_rows else archive
    incremental=len(previous_rows)>=100 and 0<=time.time()-previous_rows[-1][0]<120*300
    r = await twelve_history(client,{
        "symbol": symbol, "interval": "5min", "outputsize": 128 if incremental else 5000, "timezone": "UTC", "apikey": MARKET})
    d = r.json()
    if r.status_code != 200 or not isinstance(d.get("values"), list):
        print("MARKET_HISTORY "+symbol+" M5 HTTP="+str(r.status_code)+" code="+str(d.get("code","unknown"))[:12],flush=True)
        raise ValueError("Market feed unavailable")
    now = time.time()
    rows = {}
    for x in d["values"]:
        stamp = dt.datetime.fromisoformat(x["datetime"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        t = int(stamp.timestamp())
        o, h, l, c = [float(x[k]) for k in ("open", "high", "low", "close")]
        if all(math.isfinite(v) and v > 0 for v in (o,h,l,c)) and l <= min(o,c) <= max(o,c) <= h and t % 300 == 0 and t+300 <= now and valid_market_bar(symbol,t,t+300):
            rows[t] = [t,o,h,l,c]
    out = [rows[t] for t in sorted(rows)]
    if len(out) < (1 if incremental else 100):
        if incremental and previous_rows:return previous_rows
        raise ValueError("Not enough closed market candles")
    if incremental and out[-1][0]<previous_rows[-1][0]:return previous_rows
    result=merge_trendline_history(previous_rows,out,5000)
    if len(result)<100:raise ValueError("Insufficient overlapping M5 history")
    HISTORY_ARCHIVE[(symbol,"M5")]=result
    return result

def aggregate(rows, sec):
    groups = {}
    for b in rows:
        groups.setdefault(b[0]//sec*sec, []).append(b)
    out = []
    for t, g in sorted(groups.items()):
        if len(g) != sec//300 or g[0][0] != t or g[-1][0] != t+sec-300:
            continue
        out.append([t,g[0][1],max(x[2] for x in g),min(x[3] for x in g),g[-1][4]])
    return out

STRATEGY_DEFAULTS={"ict":"M5","technical":"M5","classic":"M5","trendline":"M5","fibonacci":"M5","ob":"M5","snr":"M5","views":"M5","ai_trade":"M5","master_trade":"M5"}

def configured_timeframes(state):
    saved=state.get("strategy_timeframes",{})
    return {k:"M5" if k in ("ict","technical","fibonacci","ob","snr","classic","views","trendline","ai_trade","master_trade") else saved.get(k,STRATEGY_DEFAULTS[k]) if saved.get(k,STRATEGY_DEFAULTS[k]) in TIMEFRAMES else STRATEGY_DEFAULTS[k] for k in STRATEGIES}

def trend_context(frame):
    seconds=TIMEFRAMES[frame][1]
    if seconds<3600:return ("H1","H4")
    if seconds<14400:return ("H4","D1")
    if seconds<86400:return ("D1","W1")
    if frame=="D1":return ("W1","MN1")
    if frame=="W1":return ("W1","MN1")
    return ("MN1","MN1")

async def native_bars(client,symbol,frame,limit=400,history_end=None,*,priority=False):
    if symbol not in STATES and symbol!="XAG/USD":raise ValueError("Unsupported symbol")
    interval,seconds=TIMEFRAMES[frame]
    now=time.time()
    # Cache by interval; the M1 AI review shares the same validated feed.
    bucket=int(now)//max(60,min(seconds,3600 if seconds>=86400 else seconds))
    key=(symbol,frame) if limit==400 else (symbol,frame,limit)
    old=TF_CACHE.get(key)
    if history_end is None and old and old[0]==bucket:return old[1:]
    archive=HISTORY_ARCHIVE.get((symbol,frame),[]) if limit==ANALYSIS_HISTORY_TARGETS.get(frame) else []
    previous=old[1] if old else []
    if archive:previous=merge_trendline_history(archive,previous,limit) if previous else archive
    incremental=bool(history_end is None and len(previous)>=100 and 0<=now-previous[-1][0]<120*seconds)
    params={"symbol":symbol,"interval":interval,"outputsize":128 if incremental else limit,"timezone":"UTC","apikey":MARKET}
    if history_end is not None:params["end_date"]=history_end
    resp=await twelve_history(client,params,optional=not priority)
    data=resp.json()
    if resp.status_code!=200 or not isinstance(data.get("values"),list):
        print("MARKET_HISTORY "+symbol+" "+frame+" HTTP="+str(resp.status_code)+" code="+str(data.get("code","unknown"))[:12],flush=True)
        raise ValueError("Selected timeframe feed unavailable")
    meta=data.get("meta") or {}
    zone=dt.timezone.utc
    if seconds>=86400:
        try:zone=ZoneInfo(meta.get("exchange_timezone") or "UTC")
        except Exception:zone=dt.timezone.utc
    by_time={}
    for x in data["values"]:
        try:
            stamp=dt.datetime.fromisoformat(x["datetime"].replace("Z","+00:00"))
            if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=zone)
            if seconds>=86400:
                date=stamp.date()
                if frame=="W1":date-=dt.timedelta(days=date.weekday())
                if frame=="MN1":date=date.replace(day=1)
                stamp=dt.datetime.combine(date,dt.time.min,tzinfo=zone)
                if frame=="MN1":
                    end=stamp.replace(year=stamp.year+(stamp.month==12),month=stamp.month%12+1)
                else:end=stamp+dt.timedelta(days=7 if frame=="W1" else 1)
                end_ts=int(end.timestamp())
            else:end_ts=int(stamp.timestamp())+seconds
            t=int(stamp.timestamp())
            o,h,l,c=[float(x[k]) for k in ("open","high","low","close")]
            session_ok=valid_market_bar(symbol,t,end_ts) if seconds<86400 else True
            if end_ts<=now and session_ok and all(math.isfinite(v) and v>0 for v in (o,h,l,c)) and l<=min(o,c)<=max(o,c)<=h:
                by_time[t]=([t,o,h,l,c],end_ts)
        except (ValueError,KeyError,TypeError,OverflowError):continue
    ordered=[by_time[t] for t in sorted(by_time)]
    if len(ordered)<(1 if incremental else 24):
        if incremental and old:return old[1:]
        raise ValueError("Not enough closed timeframe candles")
    rows=[x[0] for x in ordered];close_ts=ordered[-1][1]
    if history_end is not None:return rows,close_ts
    if previous and rows[-1][0]<previous[-1][0]:
        # Never replace a newer cached feed with an older vendor response.
        if old and old[1][-1][0]>=previous[-1][0]:return old[1:]
        raise ValueError("Provider history is older than archive")
    rows=merge_trendline_history(previous,rows,limit)
    if len(rows)<24:raise ValueError("Insufficient overlapping timeframe history")
    if limit==ANALYSIS_HISTORY_TARGETS.get(frame):HISTORY_ARCHIVE[(symbol,frame)]=rows
    TF_CACHE[key]=(bucket,rows,close_ts)
    return rows,close_ts

def configured_technical_frame(symbol):
    return configured_timeframes(STATES[symbol])["technical"]

async def timeframe_data(client,symbol,base,frames):
    tf={"M5":base}
    ends={"M5":base[-1][0]+300}
    for frame in sorted(frames|{"M15","H1","H4"},key=lambda k:(k=="M1",TIMEFRAMES[k][1])):
        if frame=="M5":continue
        seconds=TIMEFRAMES[frame][1]
        # Shared history, large enough for every strategy; no duplicate strategy requests.
        target=ANALYSIS_HISTORY_TARGETS.get(frame,400)
        agg=aggregate(base,seconds) if 300<seconds<=14400 and seconds%300==0 else []
        if len(agg)>=target:
            tf[frame]=agg[-target:];ends[frame]=agg[-1][0]+seconds
        else:
            try:tf[frame],ends[frame]=await native_bars(client,symbol,frame,target,priority=frame=="M1")
            except (ValueError,httpx.HTTPError,KeyError,TypeError):
                cached=TF_CACHE.get((symbol,frame,target)) or TF_CACHE.get((symbol,frame))
                if cached and cached[1] and (not agg or cached[2]>=agg[-1][0]+seconds):
                    tf[frame],ends[frame]=cached[1],cached[2]
                elif agg:tf[frame]=agg;ends[frame]=agg[-1][0]+seconds
                else:continue
    print("ANALYSIS_HISTORY "+json.dumps({"symbol":symbol,"counts":{f:len(v) for f,v in tf.items()},"closes":ends},separators=(",",":")),flush=True)
    # Share the exact validated candles with the original PRO modules. No duplicate vendor calls.
    DISPLAY_CANDLE_CACHE[symbol]={k:{"bars":v[-500:],"close":ends[k]} for k,v in tf.items() if v and k in ends}
    return tf,ends

def merge_trendline_history(previous, current, limit=2000):
    # Only actual closed candles. Current values take precedence on overlap.
    # Never splice a disjoint older series into the current series.
    if not current:return []
    current_times={b[0] for b in current}
    older=previous if any(b[0] in current_times for b in previous) else []
    by_time={b[0]:b for b in older}
    by_time.update({b[0]:b for b in current})
    return [by_time[t] for t in sorted(by_time)][-limit:]

def trendline_history_due(symbol,state,frame):
    old=state.get("trendline_chart_feed",{})
    return old.get("frame")!=frame or (old.get("source")!="native" and time.monotonic()>=TRENDLINE_HISTORY_RETRY.get((symbol,frame),0))

async def refresh_trendline_history(client,symbol,state,tf,ends,configured):
    frame=configured["trendline"];short=tf.get(frame,[]);close=ends.get(frame)
    old=state.get("trendline_chart_feed",{})
    if old.get("frame")!=frame:old={}
    key=(symbol,frame);now=time.monotonic()
    # The M5 direct market feed requests up to 5000 observations.
    native=[];native_close=None
    if frame=="M5" and short:
        native,native_close=short,close
    elif old.get("source")=="native" and close is not None and old.get("close")==close:
        return old
    elif now>=TRENDLINE_HISTORY_RETRY.get(key,0):
        TRENDLINE_HISTORY_RETRY[key]=now+300
        try:
            native,native_close=await native_bars(client,symbol,frame,2400 if symbol=="XAU/USD" else 2000)
        except (ValueError,httpx.HTTPError,KeyError,TypeError):
            pass
    # A delayed native response must not replace a newer valid closed bar.
    if native and (close is None or native_close>=close):
        current,close,source=native,native_close,"native"
    elif short:
        current,source=short,"fallback"
    elif old:
        return old
    else:return {}
    if old and old.get("close",0)>close:return old
    if old.get("source")=="native" and old.get("close")==close and source=="fallback":
        return old
    history=merge_trendline_history(old.get("bars",[]),current,TRENDLINE_HISTORY_LIMIT)
    record={"frame":frame,"bars":history,"close":close,"source":source,"updated":utcnow().isoformat(),
            "history_key":f"{close}:{history[0][0]}:{len(history)}"}
    state["trendline_chart_feed"]=record
    return record

def ema(values, n):
    v=values[0]
    for x in values[1:]:
        v += (x-v)*2/(n+1)
    return v

def features(rows):
    if len(rows)<24:
        raise ValueError("Not enough complete candles")
    closes=[x[4] for x in rows]
    e8,e21=ema(closes[-80:],8),ema(closes[-80:],21)
    prev=rows[-11:-1]
    hi,lo=max(x[2] for x in prev),min(x[3] for x in prev)
    bos="BUY" if closes[-1]>hi else "SELL" if closes[-1]<lo else "WAIT"
    previous="BUY" if ema(closes[:-1],8)>ema(closes[:-1],21) else "SELL"
    trend="BUY" if e8>e21 else "SELL" if e8<e21 else "WAIT"
    atr=sum(max(rows[i][2]-rows[i][3],abs(rows[i][2]-rows[i-1][4]),abs(rows[i][3]-rows[i-1][4])) for i in range(len(rows)-14,len(rows)))/14
    a,b,c=rows[-3:]
    fvg={"side":"BUY","zone":[a[2],c[3]]} if c[3]>a[2] else {"side":"SELL","zone":[c[2],a[3]]} if c[2]<a[3] else None
    ob=None
    if bos!="WAIT":
        for x in reversed(prev):
            if (bos=="BUY" and x[4]<x[1]) or (bos=="SELL" and x[4]>x[1]):
                ob={"side":bos,"zone":[x[3],x[2]]}; break
    return {"trend":trend,"close":closes[-1],"atr":round(atr,4),"bos":bos,
            "choch_proxy":bos!="WAIT" and bos!=previous,"fvg":fvg,"ob_proxy":ob,
            "support":lo,"resistance":hi,"recent_ohlc":rows[-8:]}

STRATEGIES = {
    "ict": "ICT Trade", "technical": "Technical Trade",
    "classic": "Classic Trade", "trendline": "Trendline Trade",
    "fibonacci": "Fibonacci Trade", "ob": "OB Trade", "snr": "SNR Trade", "views":"Technical Views", "ai_trade":"Smart AI Trade PRO V1", "master_trade":"Master Trade PRO V1"
}

def confirmed_pivots(bars, field, lookback=100):
    """Only pivots with two already closed bars on either side."""
    return [(i,bars[i][field]) for i in range(max(2,len(bars)-lookback),len(bars)-2)
            if all((bars[i][field]<bars[j][field] if field==3 else bars[i][field]>bars[j][field])
                   for j in (i-2,i-1,i+1,i+2))]

def momentum_indicators(bars):
    # Wilder RSI and ADX; EMA200 needs at least 200 observed closes.
    closes=[b[4] for b in bars]
    period=14
    changes=[b-a for a,b in zip(closes,closes[1:])]
    gains=[max(v,0) for v in changes]; losses=[max(-v,0) for v in changes]
    up=sum(gains[:period])/period; down=sum(losses[:period])/period
    for g,l in zip(gains[period:],losses[period:]):
        up=(up*(period-1)+g)/period;down=(down*(period-1)+l)/period
    rsi=100*up/(up+down) if up+down else 50
    tr=[];plus=[];minus=[]
    for a,b in zip(bars,bars[1:]):
        tr.append(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])))
        u,d=b[2]-a[2],a[3]-b[3]
        plus.append(u if u>max(0,d) else 0);minus.append(d if d>max(0,u) else 0)
    adx=None
    if len(tr)>=2*period-1:
        t,p,m=sum(tr[:period]),sum(plus[:period]),sum(minus[:period]);dx=[]
        for i in range(period-1,len(tr)):
            if i>=period:
                t=t-t/period+tr[i];p=p-p/period+plus[i];m=m-m/period+minus[i]
            dx.append(100*abs(p-m)/(p+m) if t>0 and p+m>0 else 0)
        adx=sum(dx[:period])/period
        for d in dx[period:]:adx=(adx*(period-1)+d)/period
    return ema(closes,20),ema(closes,50) if len(closes)>=50 else None,ema(closes,200) if len(closes)>=200 else None,rsi,adx

def select_active_trendline(bars, atr, trend):
    """Confirmed pivots only. Distance, recency and validity are mandatory."""
    if len(bars)<24 or not math.isfinite(atr) or atr<=0:return None
    n=len(bars);last=n-1;c=bars[last];close=c[4];candidates=[]
    for field,side in ((3,"SELL"),(2,"BUY")):
        # Rising support breaks SELL; falling resistance breaks BUY.
        d=1 if side=="BUY" else -1
        pivots=confirmed_pivots(bars[:-1],field,119)[-24:]
        for ai,(i,a) in enumerate(pivots[:-2]):
            for j,b in pivots[ai+1:-1]:
                if j-i<4 or (b-a)*(1 if field==3 else -1)<.35*atr:continue
                slope=(b-a)/(j-i)
                line=lambda k:a+slope*(k-i)
                now=line(last)
                if now<=0 or close<=0:continue
                distance=abs(close-now)/atr
                if distance>2.5 or abs(close-now)/close>.10:continue
                # First material close through the line is the only eligible break.
                breach=next((k for k in range(i+1,n) if (bars[k][4]-line(k))*d>.15*atr),None)
                if breach is not None:
                    if breach<=j+2 or last-breach>8:continue
                    br=bars[breach]
                    if (br[4]-br[1])*d<.4*atr:continue
                    if any((bars[k][4]-line(k))*d<-.25*atr for k in range(breach+1,n)):continue
                limit=breach-3 if breach is not None else last-3
                hits=[]
                for k,p in pivots:
                    if i<=k<=limit and abs(p-line(k))<=.25*atr and (not hits or k-hits[-1]>=3):
                        hits.append(k)
                if len(hits)<3 or j not in hits or hits[-1]<=j:continue
                recent=last-hits[-1]
                if recent>28:continue
                # Discard an unbroken line abandoned by a strong move away.
                if breach is None and any(abs(bars[k][4]-line(k))>4*atr and abs(bars[k][4]-bars[k][1])>=1.2*atr for k in range(hits[-1]+1,n)):continue
                stop_at=breach if breach is not None else n
                body_crosses=sum(1 for k in range(i+1,stop_at) if (bars[k][1]-line(k))*d>.2*atr or (bars[k][4]-line(k))*d>.1*atr)
                cleanliness=1-body_crosses/max(1,stop_at-i-1)
                if cleanliness<.90:continue
                o,h,l,p=c[1:];body=abs(p-o);span=h-l
                reject=span>0 and (p>o and p-l>=.55*span and min(o,p)-l>=.35*body if side=="BUY" else p<o and h-p>=.55*span and h-max(o,p)>=.35*body)
                retest=(abs(l-now)<=.25*atr and close>now if side=="BUY" else abs(h-now)<=.25*atr and close<now)
                valid=breach is not None and breach<last and side==trend and retest and reject
                score=35*(1-distance/2.5)+30*(1-recent/28)+15*cleanliness+15*min(len(hits),6)/6+5*(1-(last-breach)/8 if breach is not None else 0)
                levels={"anchor1_time":bars[i][0],"anchor1_price":a,"anchor2_time":bars[j][0],"anchor2_price":b,
                        "trendline_now":now,"touches":len(hits),"last_touch_time":bars[hits[-1]][0],
                        "distance_atr":round(distance,3),"quality_score":round(score,2),
                        "breakout_time":bars[breach][0] if breach is not None else None}
                candidates.append((valid,score,recent,distance,side,levels))
    if not candidates:return None
    valid,score,recent,distance,side,levels=max(candidates,key=lambda x:(x[0],x[1],-x[2],-x[3]))
    return {"side":side,"valid":valid,"levels":levels}

def strategy_set(tf, fs, entry_tf="M15", trend_frames=(), research_trend=None):
    return pro_strategy_engine.strategy_set(tf,fs,entry_tf,trend_frames,research_trend)

AI_FAMILIES={"ict":"STRUCTURE","ob":"STRUCTURE","fibonacci":"STRUCTURE","technical":"TREND","classic":"TREND","trendline":"TREND","snr":"LEVELS","views":"LEVELS"}
AI_REGIME_KEYS={"TREND":{"technical","classic","trendline","fibonacci"},"RANGE":{"snr","views"},"BREAKOUT":{"technical","trendline","snr","ict"},"TRANSITION":{"ict","ob","fibonacci","snr","views"}}

def master_wait(reason,ends=None,tf=None):
    rows=(tf or {}).get("M5",[])
    return {"name":"Master Trade PRO V1","engine":MASTER_TRADE_VERSION,"candidate":"WAIT","signal":"WAIT","reason":reason,"levels":{},"timeframe":"M5","trend_frames":["D1","H4","H1","M30","M15","M5"],"candle_close":(ends or {}).get("M5"),"candle_open":rows[-1][0] if rows else None,"atr":0,"ai_approved":False,"ai_confirmations":0}

def master_trade_decision(setups,votes,tf,ends,minute_close,total,now,feed_ready):
    """Aggregate final fresh source decisions. AI Trade is never a source.
    Model votes are derived once from existing replies, not separate inference.
    """
    result=master_wait("Master Trade: yangi manba tasdig‘i kutilmoqda",ends,tf)
    result["review_candle_close"]=minute_close
    close=ends.get("M5");rows=tf.get("M5",[])
    source_status={}
    eligible={}
    conflicts=set()
    for k,family in AI_FAMILIES.items():
        v=setups.get(k,{});side=v.get("signal","WAIT")
        fresh=bool(close and minute_close and v.get("candle_close")==close and v.get("review_candle_close")==minute_close)
        ok=fresh and v.get("ai_approved") is True and side in ("BUY","SELL")
        reason=str(v.get("reason","Tahlil kutilmoqda"))[:350]
        source_status[k]={"family":family,"side":side if fresh else "WAIT","fresh":fresh,"approved":bool(ok),"reason":reason,"origin":v.get("signal_origin","WAIT"),"ai_confirmations":v.get("ai_confirmations",0)}
        if ok:conflicts.add(side);eligible[k]=v
    lv=result["levels"];lv.update(source_status=source_status,buy_sources=sum(v["approved"] and v["side"]=="BUY" for v in source_status.values()),sell_sources=sum(v["approved"] and v["side"]=="SELL" for v in source_status.values()),fresh_sources=sum(v["fresh"] for v in source_status.values()),source_count=8)
    if not (feed_ready and close and minute_close and rows and rows[-1][0]+300==close and 0<=now-close<600 and 0<=now-minute_close<180):
        result["reason"]="Master Trade: jonli narx yoki M1/M5 ma’lumoti eskirgan";return result
    if len(conflicts)>1:result["reason"]="Master Trade: BUY va SELL manbalari qarama-qarshi · BLOCKED";return result
    if not eligible:result["reason"]="Master Trade: tasdiqlangan manba signali yo‘q";return result
    side=next(iter(conflicts));keys=list(eligible);families={AI_FAMILIES[k] for k in keys}
    lv.update(source_keys=keys,source_families=sorted(families),direction=side)
    if len(families)<2:result["reason"]="Master Trade: kamida 2 xil strategiya oilasi tasdig‘i kerak";return result
    at=trend_unit(rows);price=rows[-1][4];direction=1 if side=="BUY" else -1
    result["atr"]=at
    if at<=0 or len(rows)<15 or any(y[0]-x[0]!=300 for x,y in zip(rows[-12:-1],rows[-11:])):result["reason"]="Master Trade: M5 ATR yoki tarix uzilishi";return result
    valid=[]
    for k,v in eligible.items():
        z=v.get("levels",{})
        try:en,sl,t1,t2=(float(z[n]) for n in ("entry","sl","tp1","tp2"))
        except (KeyError,TypeError,ValueError):continue
        if not all(math.isfinite(p) and p>0 for p in (en,sl,t1,t2)):continue
        risk=(en-sl)*direction
        if not (.5*at<=risk<=4*at and abs(en-price)<=.3*at and (t1-en)*direction>=.75*risk and (t2-t1)*direction>0 and (t2-en)*direction>=risk):continue
        # Prefer a deterministic plan, then AI agreement and reward/risk.
        valid.append((v.get("signal_origin")=="TECHNICAL",int(v.get("ai_confirmations") or 0),min(3,(t2-en)*direction/risk),k,en,sl,t1,t2))
    if not valid:result["reason"]="Master Trade: xavfsiz manba ENTRY/SL/TP rejasi mavjud emas";return result
    _,_,_,chosen,en,sl,t1,t2=max(valid)
    risk=(en-sl)*direction
    lv.update(plan_source=chosen,entry=en,sl=sl,tp1=t1,tp2=t2,rr_tp1=abs(t1-en)/risk,rr_tp2=abs(t2-en)/risk)
    # Deduplicate by model identity, and require two different families per vote.
    panel=[];seen=set()
    for v in votes:
        mid=v.get("model")
        if not mid or mid in seen:continue
        seen.add(mid)
        reply=ai_fusion_model_vote(v,keys,side)
        if reply is None:continue
        panel.append({"label":v.get("label",mid),"side":reply,"selected":True,"reason":"Mavjud 8 manba AI ovozlaridan hisoblandi"})
    replies=[v["side"] for v in panel]
    result.update(candidate=side,signal_origin="MASTER_AGGREGATE",ai_votes=panel,all_votes={s:replies.count(s) for s in ("BUY","SELL","WAIT")})
    result.update(strategy_consensus("master_trade",side,replies,total))
    if not result["ai_approved"]:
        result["reason"]="Master Trade: kamida 3 mos AI, 80% va qarama-qarshi ovozsiz tasdiq kerak";return result
    result.update(signal=side,reason="Master Trade · "+side+" · "+str(len(keys))+"/8 manba · "+str(len(families))+" oila · reja: "+chosen)
    return result

def ai_trade_wait(reason,ends=None,tf=None):
    rows=(tf or {}).get("M5",[])
    return {"name":"Smart AI Trade PRO V1","engine":AI_TRADE_VERSION,"candidate":"WAIT","signal":"WAIT","reason":reason,"levels":{"quality_score":0},"timeframe":"M5","trend_frames":["D1","H4","H1","M30","M15","M5"],"candle_close":(ends or {}).get("M5"),"candle_open":rows[-1][0] if rows else None,"atr":0,"ai_confirmations":0}

def ai_fusion_sources(setups,close):
    # Group related strategies instead of pretending correlated signals are independent.
    eligible={}
    for k,family in AI_FAMILIES.items():
        v=setups.get(k,{})
        if v.get("candle_close")!=close or v.get("candidate") not in ("BUY","SELL"):continue
        lv=v.get("levels",{})
        try:
            if float(lv.get("quality_score",0))<84:continue
            if not all(math.isfinite(float(lv[n])) and float(lv[n])>0 for n in ("entry","sl","tp1","tp2")):continue
        except (KeyError,TypeError,ValueError):continue
        eligible[k]=v
    return eligible

def ai_fusion_model_vote(v,keys,side):
    # One model identity, one derived vote. No second inference or invented replies.
    observed={k:v.get("strategies",{}).get(k) for k in keys}
    if not any(x in ("BUY","SELL","WAIT") for x in observed.values()):return None
    opposite="SELL" if side=="BUY" else "BUY"
    if opposite in observed.values():return opposite
    families={AI_FAMILIES[k] for k,x in observed.items() if x==side}
    return side if len(families)>=2 else "WAIT"

def ai_trade_setup(setups,tf,ends):
    result=ai_trade_wait("AI Trade: haqiqiy yopilgan M5/M15/M30/H1/H4/D1 tarix kerak",ends,tf)
    base=tf.get("M5",[])
    if not base:return result
    ts=base[-1][0]+300
    if ends.get("M5")!=ts:return result
    periods={"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400,"D1":90000}
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=ts][-400:] for f,sec in periods.items()}
    if any(len(rows[f])<(220 if f in ("H1","H4") else 60) for f in periods):return result
    if any(ts-(rows[f][-1][0]+sec)>=sec for f,sec in periods.items() if f!="D1") or ts-rows["D1"][-1][0]>4*86400:return result
    m5=rows["M5"];at=trend_unit(m5);price=m5[-1][4]
    if at<=0 or any(y[0]-x[0]!=300 for x,y in zip(m5[-12:-1],m5[-11:])):return result
    result["atr"]=at
    def bias(f):
        c=[b[4] for b in rows[f]];fast=pro_strategy_engine.technical_ema(c,20 if f=="D1" else 50);slow=pro_strategy_engine.technical_ema(c,50 if f=="D1" else 200)
        return 1 if c[-1]>fast>slow else -1 if c[-1]<fast<slow else 0
    biases={f:bias(f) for f in ("D1","H4","H1")}
    mid=pro_strategy_engine.technical_indicators(pro_strategy_engine.candles(rows["M15"],400))
    prev=rows["M15"][-21:-1];last=rows["M15"][-1]
    breakout=last[4]>max(x[2] for x in prev) or last[4]<min(x[3] for x in prev)
    regime="BREAKOUT" if breakout else "TREND" if mid["adx"]>=25 and biases["H1"]==biases["H4"]!=0 else "RANGE" if mid["adx"]<20 else "TRANSITION"
    eligible=ai_fusion_sources(setups,ts)
    lv=result["levels"];lv.update(regime=regime,adx=mid["adx"],rsi=mid["rsi"],source_candidates={k:v.get("candidate","WAIT") for k,v in setups.items() if k in AI_FAMILIES},**{f.lower()+"_bias":"BUY" if v==1 else "SELL" if v==-1 else "WAIT" for f,v in biases.items()})
    sides={v["candidate"] for v in eligible.values()}
    if len(sides)!=1:result["reason"]="AI Trade: mustaqil nomzodlar qarama-qarshi yoki mavjud emas";return result
    side=next(iter(sides));direction=1 if side=="BUY" else -1
    keys=list(eligible);families={AI_FAMILIES[k] for k in keys}
    if len(families)<2:result["reason"]="AI Trade: kamida 2 xil strategiya oilasi kerak";return result
    # Actual setup bands only. Never turn the SL-to-entry interval into a zone.
    bands=[]
    for k,v in eligible.items():
        z=v["levels"]
        for l,h in (("setup_low","setup_high"),("zone_low","zone_high"),("fvg_low","fvg_high"),("ob_low","ob_high"),("ote_low","ote_high"),("pivot_low","pivot_high"),("ema_low","ema_high")):
            lo,hi=z.get(l),z.get(h)
            if isinstance(lo,(int,float)) and isinstance(hi,(int,float)) and math.isfinite(lo) and math.isfinite(hi) and 0<lo<hi and hi-lo<=6*at and lo<=price+2*at and hi>=price-2*at:
                bands.append((k,lo,hi))
    overlaps=[(max(x[1],y[1]),min(x[2],y[2])) for i,x in enumerate(bands) for y in bands[i+1:] if AI_FAMILIES[x[0]]!=AI_FAMILIES[y[0]] and max(x[1],y[1])<min(x[2],y[2])]
    if not overlaps:result["reason"]="AI Trade: mustaqil zonalar kesishishi tasdiqlanmadi";return result
    lo,hi=min(overlaps,key=lambda z:abs((z[0]+z[1])/2-price))
    aligned=biases["H4"]==biases["H1"]==direction and biases["D1"] in (0,direction)
    suitable=any(k in AI_REGIME_KEYS[regime] for k in keys)
    touched=m5[-1][3]<=hi and m5[-1][2]>=lo
    action=(m5[-1][4]-m5[-1][1])*direction>0 and (price-(hi if direction==1 else lo))*direction>0
    # Stop protects every contributing structural stop; no target projections.
    stops=[float(v["levels"]["sl"]) for v in eligible.values()]
    sl=min(stops) if direction==1 else max(stops)
    risk=(price-sl)*direction
    targets=[]
    for f in ("M15","M30","H1","H4"):
        src=rows[f]
        for i,p in confirmed_pivots(src,2 if direction==1 else 3,160):
            if (p-price)*direction>0 and not any((x[4]-p)*direction>0 for x in src[i+3:]):targets.append(p)
    targets=sorted(set(targets),key=lambda p:(p-price)*direction)
    t1=targets[0] if targets else None
    t2=next((p for p in targets[1:] if (p-price)*direction>=risk and (p-t1)*direction>=.25*risk),None) if t1 is not None else None
    plan=.5*at<=risk<=4*at and t1 is not None and (t1-price)*direction>=.75*risk and t2 is not None
    momentum=(mid["rsi"]>=50 if direction==1 else mid["rsi"]<=50) and m5[-1][2]-m5[-1][3]<=3*at
    score=15*aligned+15*suitable+20+15+10*touched+10*action+5*momentum+10*plan
    lv.update(quality_score=score,source_keys=keys,source_families=sorted(families),confluence_low=lo,confluence_high=hi,direction=side,setup_time=m5[-1][0])
    result["reason"]=f"AI Trade · {regime} · {score}/100 · "+", ".join(keys)
    if not (aligned and suitable and touched and action and momentum and plan and score>=84):return result
    lv.update(entry=price,sl=sl,tp1=t1,tp2=t2,rr_tp1=abs(t1-price)/risk,rr_tp2=abs(t2-price)/risk)
    result.update(candidate=side,reason=result["reason"]+" · Multi AI tasdig‘i kutilmoqda")
    return result

def ai_trade_chart_context(rows,frame):
    # Bounded display-only geometry, independent of the live candidate.
    rows=rows[-400:];out={"frame":frame,"zones":[],"confluence":[]}
    if len(rows)<30:return out
    at=trend_unit(rows);price=rows[-1][4]
    if at<=0:return out
    def add(kind,side,lo,hi,t,family):
        if side in ("BUY","SELL") and isinstance(lo,(int,float)) and isinstance(hi,(int,float)) and math.isfinite(lo) and math.isfinite(hi) and 0<lo<hi:
            out["zones"].append({"kind":kind,"side":side,"low":lo,"high":hi,"time":t,"family":family})
    for z in pro_strategy_engine.snr_chart_context(rows,frame)["zones"]:
        if z["status"] not in ("FRESH","ACTIVE","RBS","SBR"):continue
        side="BUY" if z["status"]=="RBS" else "SELL" if z["status"]=="SBR" else z["side"]
        add("SNR",side,z["low"],z["high"],z.get("flip_time") or z.get("confirmed_time"),"LEVELS")
    for z in pro_strategy_engine.ob_chart_context(rows,frame)["zones"]:
        if z["status"] in ("FRESH","MITIGATED"):add("OB",z["side"],z["low"],z["high"],z.get("bos_time"),"STRUCTURE")
    lv=pro_strategy_engine.fibonacci_chart_context(rows,frame)["levels"]
    for name,l,h,t in (("OTE","ote_low","ote_high","swing_end_time"),("FVG","fvg_low","fvg_high","fvg_time")):
        add(name,lv.get("direction"),lv.get(l),lv.get(h),lv.get(t),"STRUCTURE")
    cl=[x[4] for x in rows];e20=pro_strategy_engine.technical_ema(cl,20);e50=pro_strategy_engine.technical_ema(cl,50)
    if e20 is not None and e50 is not None and e20!=e50:add("EMA 20/50","BUY" if e20>e50 else "SELL",min(e20,e50),max(e20,e50),rows[-1][0],"TREND")
    zones=sorted(out["zones"],key=lambda z:abs((z["low"]+z["high"])/2-price))[:20];out["zones"]=zones
    for i,x in enumerate(zones):
        for y in zones[i+1:]:
            if x["family"]==y["family"] or x["side"]!=y["side"]:continue
            lo=max(x["low"],y["low"]);hi=min(x["high"],y["high"])
            if lo<hi:out["confluence"].append({"side":x["side"],"low":lo,"high":hi,"time":max(x["time"] or rows[-1][0],y["time"] or rows[-1][0]),"sources":[x["kind"],y["kind"]]})
    out["confluence"]=out["confluence"][:8]
    return out

def strategy_snapshot(key,frame,tf,ends,symbol):
    if key=="master_trade":return master_wait("Master Trade: yakuniy manba signallari kutilmoqda",ends,tf)
    if key=="ai_trade":return ai_trade_wait("AI Trade: sakkizta manba tahlili kutilmoqda",ends,tf)
    rows=tf.get(frame,[])
    atr=pro_strategy_engine.CORE["atr"](pro_strategy_engine.candles(rows,220)) if rows else 0
    result=trendline_v5(tf,symbol) if key=="trendline" else ict_smart_engine.evaluate(tf,ends,symbol) if key=="ict" else pro_strategy_engine.evaluate(key,tf,frame)
    result.update(timeframe=frame,trend_frames=["D1","H4","H1","M30","M15","M5","M1"] if key=="ict" else ["D1","H4","H1","M30","M15","M5"] if key in ("views","trendline") else ["H4","H1","M15","M5"] if key in ("technical","fibonacci","ob","snr","classic") else [],
                  candle_close=ends.get(frame),candle_open=rows[-1][0] if rows else None,atr=atr)
    return result

def historical_strategies(tf,ends,configured,symbol,trend_feed=None):
    setups={}
    for key,frame in configured.items():
        source_tf,source_ends=({**tf,frame:trend_feed["bars"]},{**ends,frame:trend_feed["close"]}) if key=="trendline" and trend_feed and trend_feed.get("bars") else (tf,ends)
        result=strategy_snapshot(key,frame,source_tf,source_ends,symbol)
        result["candidate"]="WAIT";result["signal"]="WAIT";result["historical"]=True
        result["reason"]="Tarixiy PRO tahlili · "+result["reason"]
        for k in ("entry","sl","tp1","tp2","rr_tp1","rr_tp2"):result["levels"].pop(k,None)
        setups[key]=result
    return setups

def text_model(row):
    arch=row.get("architecture") if isinstance(row.get("architecture"),dict) else {}
    output=arch.get("output_modalities") or row.get("output_modalities")
    if isinstance(output,list) and output and "text" not in output:
        return False
    kind=str(row.get("type","")).lower()
    return kind not in ("embedding","image","audio","video","rerank","speech","transcription")

async def refresh_catalog(client, force=False):
    async with CATALOG_LOCK:
        now=time.time()
        if not force:
            if CATALOG["updated"] and not AI_SETTINGS["discovery"]:
                return
            if CATALOG["attempted"] and now-CATALOG["attempted"]<CATALOG_RETRY_SECONDS:
                return
            if not CATALOG["error"] and CATALOG["updated"] and now-CATALOG["updated"]<CATALOG_REFRESH_SECONDS:
                return
        if not EXPLABS:return
        CATALOG["attempted"]=now
        try:
            r=await client.get("https://api.experientiallabs.ai/v1/models",headers={"Authorization":"Bearer "+EXPLABS},timeout=15)
            r.raise_for_status()
            payload=r.json()
            rows=payload.get("data") if isinstance(payload,dict) else None
            if not isinstance(rows,list):raise ValueError("invalid catalog")
            found={}
            for row in rows:
                if not isinstance(row,dict):continue
                mid=row.get("id")
                if not isinstance(mid,str) or not mid or len(mid)>200:continue
                found[mid]={"id":mid,"label":str(row.get("name") or mid)[:160],"free":mid.endswith(":free"),"text":text_model(row)}
            CATALOG.update(models=sorted(found.values(),key=lambda x:x["id"]),updated=time.time(),error=None)
        except Exception as exc:
            # Fail closed when current model grants cannot be verified.
            status=exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else None
            CATALOG.update(models=[],error="Catalog unavailable: "+("HTTP "+str(status) if status else type(exc).__name__))

async def free_catalog_worker():
    # Keep discovery independent of strategy scans and diagnostic queues.
    while True:
        if EXPLABS:
            async with httpx.AsyncClient(timeout=15) as client:
                await refresh_catalog(client)
        await asyncio.sleep(CATALOG_RETRY_SECONDS)

def model_rank(state, mid, key):
    st=state.get("model_stats",{}).get(mid,{}).get(key,{})
    w,l=st.get("wins",0),st.get("losses",0)
    # Prior smooths small samples; untested models get exploration slots.
    return ((w+5)/(w+l+10) if w+l>=MIN_RANK_SAMPLES else 0.5,min(w+l,1000))

def exp_model_key(mid):
    return mid.removesuffix(":free").split("/")[-1]

def exp_model_enabled(mid):
    return exp_model_key(mid) not in AI_SETTINGS.get("disabled_experiential",[])

def unique_free():
    # Do not count bare and vendor-prefixed aliases of the same slug as separate votes.
    found={}
    for row in CATALOG["models"]:
        if row["free"] and row["text"] and exp_model_enabled(row["id"]):
            canonical=exp_model_key(row["id"])
            if canonical not in found:found[canonical]=row["id"]
    return list(found.values())

def choose_models(state,strategies):
    # Oldest attempted first: every eligible model gets a turn even if a
    # single market scan cannot finish the entire catalog before its deadline.
    now=time.time()
    available=[m for m in unique_free() if COOLDOWN.get(m,0)<=now] if AI_SETTINGS["free"] and EXPLABS_RETRY_UNTIL<=now else []
    attempts=state.setdefault("model_attempts",{})
    def priority(m):
        a=attempts.get(m,{})
        last=a.get("time",0)
        # Recheck stale or previously unavailable models, otherwise prefer proven responses.
        return (0 if last and now-last>=600 else 1 if a.get("status")=="OK" else 2 if not last else 3,last,m)
    return sorted(available,key=priority)

def model_identity(mid):
    slug=mid.removesuffix(":free").split("/")[-1]
    if slug in ("deepseek-v4.1-flash-free","nvidia-deepseek-v4-1-flash"):return "deepseek-v4.1-flash"
    if slug=="qwen-qwen3.8-27b":return "qwen3.8-27b"
    return slug

def external_vote_models():
    # Known One AI aliases are fallback routes for the same underlying model.
    # Generic free routers remain Q&A-only.
    return [p for p in pro_pilot.providers() if p["enabled"] and p["id"] in {"groq","groq_qwen","gemini","mistral","cerebras","zai","seek100","sensenova","oneai_deepseek","oneai_qwen","oneai_glm","oneaiapikey"}] if AI_SETTINGS["free"] else []

def enabled_model_ids():
    ids=unique_free() if AI_SETTINGS["free"] else []
    found={model_identity(m):m for m in ids}
    for p in external_vote_models():found.setdefault(model_identity(p["model"]),p["model"])
    if paid_approved():
        for m in AI_SETTINGS.get("paid_ids",[]):
            if isinstance(m,str) and m and not m.endswith(":free"):
                found.setdefault(model_identity(m),m)
    return set(found)

def selected_votes(state,key,votes):
    allowed=enabled_model_ids()
    valid=[v for v in votes if v.get("strategies",{}).get(key) in ("BUY","SELL","WAIT") and v.get("model") and model_identity(v["model"]) in allowed]
    ranked=sorted(valid,key=lambda v:(-model_rank(state,v["model"],key)[0],-model_rank(state,v["model"],key)[1],v["model"]))
    unique={}
    for v in ranked:unique.setdefault(model_identity(v["model"]),v)
    return list(unique.values())

def paper_technical_only(now):
    # Fail closed on missing/invalid configuration; no indefinite bypass.
    try:until=int(os.getenv("SIGNALX_PAPER_TECHNICAL_UNTIL","0"))
    except ValueError:return False
    return 0<until-now<=86400


def technical_demo_candidate(key,setup,now):
    if key not in AI_FAMILIES or not paper_technical_only(now):return False
    side=setup.get("technical_candidate")
    if side not in ("BUY","SELL") or setup.get("candidate")!=side:return False
    levels=setup.get("levels",{})
    try:en,sl,t1,t2=(levels[k] for k in ("entry","sl","tp1","tp2"))
    except (KeyError,TypeError):return False
    if not all(type(p) in (float,int) and math.isfinite(p) and p>0 for p in (en,sl,t1,t2)):return False
    return sl<en<t1<=t2 if side=="BUY" else sl>en>t1>=t2


def strategy_consensus(key,side,replies,total):
    # Input has already been validated and deduplicated by model identity.
    valid=[v for v in replies if v in ("BUY","SELL","WAIT")]
    answered=len(valid)
    dynamic=True
    rate=.8
    required=max(3,math.ceil(answered*rate))
    count=sum(v==side for v in valid) if side in ("BUY","SELL") else 0
    conflict=any(v in ("BUY","SELL") and v!=side for v in valid)
    approved=side in ("BUY","SELL") and total>=MIN_AI_MODELS and count>=required and not conflict
    return {"ai_confirmations":count,"ai_total":total,"ai_required":required,"ai_answered":answered,
            "ai_policy":"answered" if dynamic else "enabled","ai_threshold_pct":80,
            "ai_conflict":conflict,"ai_approved":approved}

def record_trials(state, strategies, votes, atr, now):
    # Prospective independent shadow outcomes. No real orders, no history fitting.
    trials=state.setdefault("model_trials",[])
    for key,setup in strategies.items():
        if setup["candidate"]=="WAIT" or key in ("ict","technical","views","ai_trade"):continue
        for side in ("BUY","SELL"):
            mids=sorted({v["model"] for v in votes if v.get("model") and v.get("strategies",{}).get(key)==side})
            if mids:
                trials.append({"key":key,"side":side,"models":mids,"after":now,"atr":setup.get("atr",atr),"entry":None,"timeframe":setup.get("timeframe","M15")})
    # At most 24h of unresolved trials; old unresolved trials are not scored.
    state["model_trials"]=trials[-1200:]

def advance_trials(state,bar,symbol):
    t,o,h,l,c=bar
    last=state.get("last_bar",0)
    if last and t-last!=300:
        state["model_trials"]=[]
        return
    retained=[]
    for trial in state.get("model_trials",[]):
        if t+300<=trial["after"]:
            retained.append(trial);continue
        if t+300-trial["after"]>86400:continue
        if trial["entry"] is None:
            if t+300-trial["after"]>900:continue
            d=max(trial["atr"]*1.5,.50 if symbol=="XAU/USD" else c*.001)
            trial.update(entry=c,entry_time=t+300,sl=c-d if trial["side"]=="BUY" else c+d,tp=c+d*1.5 if trial["side"]=="BUY" else c-d*1.5)
            retained.append(trial);continue
        if t+300<=trial["entry_time"]:
            retained.append(trial);continue
        buy=trial["side"]=="BUY"
        stop=l<=trial["sl"] if buy else h>=trial["sl"]
        target=h>=trial["tp"] if buy else l<=trial["tp"]
        if not (stop or target):
            retained.append(trial);continue
        price=(min(o,trial["sl"]) if buy else max(o,trial["sl"])) if stop else trial["tp"]
        cost=.30 if symbol=="XAU/USD" else (trial["entry"]+price)*.001
        pnl=(price-trial["entry"])*(1 if buy else -1)-cost
        for mid in trial["models"]:
            stats=state.setdefault("model_stats",{}).setdefault(mid,{}).setdefault(trial["key"],{"wins":0,"losses":0})
            stats["wins" if pnl>0 else "losses"]+=1
    state["model_trials"]=retained

async def refresh_free_quota(client,force=False):
    # Read the actual organization shared allowance, never infer it from credits.
    async with QUOTA_LOCK:
        if not force and FREE_QUOTA["updated"] and time.time()-FREE_QUOTA["updated"]<60:
            return dict(FREE_QUOTA)
        try:
            r=await client.get("https://api.experientiallabs.ai/api/v1/credits",headers={"Authorization":"Bearer "+EXPLABS},timeout=10)
            r.raise_for_status()
            body=r.json()
            core=(body.get("data",body).get("plan") or {}).get("free_core")
            today=core["today"]
            limit,used,remaining=(today[k] for k in ("limit_tokens","used_tokens","remaining_tokens"))
            if not all(type(v) is int and v>=0 for v in (limit,used,remaining)) or not limit or remaining>limit:
                raise ValueError("invalid token quota")
            reset=today.get("resets_at")
            if not isinstance(reset,str) or not reset:raise ValueError("reset missing")
            FREE_QUOTA.update(available=True,limit=limit,used=used,remaining=remaining,reset=reset,updated=time.time(),error=None)
        except Exception:
            FREE_QUOTA.update(available=False,updated=time.time(),error="Provayder token qoldig‘i tasdiqlanmadi; bepul AI vaqtincha bloklandi")
        return dict(FREE_QUOTA)

def quota_high(q):
    return bool(q.get("available") and q["remaining"]<=q["limit"]*.1)

def quota_reserve(payload,system,models):
    # Deliberately conservative estimate, not a measured bill: UTF-8 bytes
    # plus protocol/question overhead and completion caps for every model.
    return sum(len(payload.encode("utf-8"))+len(system.encode("utf-8"))+4096+
               (8192 if ai_mode()=="MAX_POWER" else 4096) for _ in models)

def independent_ai_plans(tf,ends):
    # Paper-only discovery uses observed, already confirmed swing prices.
    # Never treat a generic independent plan as a passed strategy rule.
    cutoff=ends.get("M5")
    if not cutoff:return {}
    periods={"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400,"D1":90000}
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=cutoff][-2000:] for f,sec in periods.items()}
    if any(len(rows[f])<60 for f in ("M5","M15","H1","H4")):return {}
    if any(not ends.get(f) or ends[f]>cutoff or cutoff-ends[f]>periods[f] for f in ("M5","M15","H1","H4")):return {}
    if any(y[0]-x[0]!=300 for x,y in zip(rows["M5"][-12:-1],rows["M5"][-11:])):return {}
    price=rows["M5"][-1][4]
    unit=trend_unit(rows["M5"])
    if not math.isfinite(price) or price<=0 or not math.isfinite(unit) or unit<=0:return {}
    plans={}
    for side,d in (("BUY",1),("SELL",-1)):
        def observed(frames,field,lookback):
            out=[]
            for f in frames:
                a=rows[f]
                for i,p in confirmed_pivots(a,field,lookback):
                    if math.isfinite(p) and p>0:
                        out.append((p,f,a[i][0]))
            return out
        # A stop must be outside the current candle on the adverse side.
        adverse=observed(("M5","M15"),3 if d==1 else 2,160)
        stops=[x for x in adverse if (price-x[0])*d>=.5*unit and (rows["M5"][-1][3 if d==1 else 2]-x[0])*d>0]
        if not stops:continue
        stop=min(stops,key=lambda x:(price-x[0])*d)
        targets=observed(("M15","M30","H1","H4"),2 if d==1 else 3,400)
        targets=sorted((x for x in targets if (x[0]-price)*d>=.5*unit),key=lambda x:(x[0]-price)*d)
        if not targets:continue
        one=targets[0]
        two=next((x for x in targets[1:] if (x[0]-one[0])*d>=.25*unit),None)
        if not two:continue
        risk=abs(price-stop[0])
        plans[side]={"entry":price,"sl":stop[0],"tp1":one[0],"tp2":two[0],"rr_tp1":abs(one[0]-price)/risk,"rr_tp2":abs(two[0]-price)/risk,
                     "sl_source":{"frame":stop[1],"time":stop[2]},"tp1_source":{"frame":one[1],"time":one[2]},"tp2_source":{"frame":two[1],"time":two[2]}}
    return plans

def choose_independent_ai_signal(key,setup,replies,total):
    # Independent AI views are distinct from the deterministic candidate.
    if key=="ai_trade" or setup.get("candidate")!="WAIT":return None
    plans=setup.get("independent_plans",{})
    directions={x for x in replies if x in ("BUY","SELL")}
    if len(directions)!=1:return None
    side=next(iter(directions))
    if side not in plans or not strategy_consensus(key,side,replies,total)["ai_approved"]:return None
    return side

def ai_scope(fs,strategies):
    frames={"M1"}
    for setup in strategies.values():
        if setup.get("reason")=="Not due; ignore":continue
        frames.add(setup.get("timeframe","M15"))
        frames.update(setup.get("trend_frames",[]))
    out={}
    for k,v in fs.items():
        if k not in frames:continue
        item=dict(v)
        if ai_mode()=="ECO":item["recent_ohlc"]=item.get("recent_ohlc",[])[-3:]
        out[k]=item
    return out

async def ai_votes(client, fs, candidate, symbol, strategies):
    global EXPLABS_RETRY_UNTIL
    if not analysis_enabled(symbol):return []
    await refresh_catalog(client)
    state=STATES[symbol]
    headers={"Authorization":"Bearer "+EXPLABS}
    base="https://api.experientiallabs.ai/v1"
    payload=json.dumps({"symbol":symbol,"closed_candle_features":ai_scope(fs,strategies),"rule_candidate":candidate,"strategies":{k:{f:v for f,v in setup.items() if f in ("candidate","reason","timeframe","trend_frames","levels","atr","candle_close","review_candle_close","trendline_market_features","independent_plans")} for k,setup in strategies.items()}},separators=(",",":"),ensure_ascii=False)
    system=("Review all eight XAU/USD paper-trading strategies using the latest supplied closed M1 candle, existing M5 entry rules and higher-timeframe evidence. "
        "Use only supplied observed prices and technical evidence; economic news is not a criterion. "
        "The deterministic candidate is one source, not the only source. If candidate is BUY/SELL, confirm only that direction if its strategy evidence and plan are valid. "
        "If candidate is WAIT, independently look for BUY/SELL using that strategy's technical lens; select a direction only when the supplied independent_plans contains that direction and the closed candle evidence supports it. "
        "Independent views are exploratory paper-only signals, not claims that all deterministic strategy rules passed. Never invent a price, zone, geometry, indicator or missing confirmation. Choose WAIT when evidence is insufficient. "
        "ICT: liquidity sweep, MSS, displacement, FVG, premium/discount and HTF. Technical: EMA, trend, breakout/pullback, RSI/ADX/ATR. "
        "Classic: EMA, daily pivot, price action, SNR. Trendline: actual swings, geometry, bounce or break/retest. "
        "Fibonacci: BOS impulse, OTE, retracement and confluence. OB: actual displacement order blocks, retest, liquidity. "
        "SNR: confirmed support/resistance, first bounce or break/retest. Technical Views: real pivot, D1/H4/H1 context and M5 rejection. "
        "Output only JSON with a side and short reason, strategies mapping all eight keys ict,technical,classic,trendline,fibonacci,ob,snr,views to BUY/SELL/WAIT, and strategy_reasons explaining each actual decision. "
        "Do not fabricate missing data or recommend live orders.")
    messages=[{"role":"system","content":system},{"role":"user","content":payload}]
    def decision_model(mid):
        slug=mid.removesuffix(":free").split("/")[-1]
        return slug in ("gpt-6-luna-decisions","gemini-decision-1")
    def parse(r,mid,billing):
        body=r.json()
        strategy_reasons={}
        if decision_model(mid):
            answers=body.get("answers",[])
            sides={x.get("name"):x.get("choice") for x in answers if isinstance(x,dict) and x.get("type")=="choice"}
            reason="Decisions API orqali sakkizta strategiya mustaqil baholandi."
            overall=sides.get("overall","WAIT")
        else:
            message=body["choices"][0]["message"]
            answer=message.get("content")
            if isinstance(answer,list):
                answer="".join(x.get("text","") for x in answer if isinstance(x,dict) and isinstance(x.get("text"),str))
            if not isinstance(answer,str) or not answer.strip():raise ValueError("empty final content")
            # Decode the JSON object even when a model adds a markdown fence or preface.
            # Never derive a vote from hidden reasoning or incomplete text.
            obj=None
            decoder=json.JSONDecoder()
            for pos,ch in enumerate(answer):
                if ch!="{":continue
                try:
                    test,_=decoder.raw_decode(answer[pos:])
                    if isinstance(test,dict) and isinstance(test.get("strategies"),dict):
                        obj=test
                        break
                except (ValueError,TypeError):continue
            if obj is None:raise ValueError("missing strategy JSON")
            sides=obj["strategies"]
            reasons=obj.get("strategy_reasons",{})
            if isinstance(reasons,dict):strategy_reasons={k:v[:220] for k,v in reasons.items() if k in STRATEGIES and isinstance(v,str)}
            reason=str(obj.get("reason",""))[:240]
            overall=obj.get("side","WAIT")
        def normalize(x):
            return x.strip().upper() if isinstance(x,str) else ""
        valid={k:normalize(sides.get(k)) for k in AI_FAMILIES if normalize(sides.get(k)) in ("BUY","SELL","WAIT")}
        if not valid:raise ValueError("no valid strategy votes")
        # Missing answers are never imputed as BUY, SELL or WAIT.
        return {"label":mid,"model":mid,"side":normalize(overall) if normalize(overall) in ("BUY","SELL","WAIT") else "WAIT","reason":reason,"billing":billing,"strategies":valid,"strategy_reasons":strategy_reasons}
    async def ask(mid):
        started=time.monotonic();status=0
        try:
            if decision_model(mid):
                questions=[{"type":"choice","name":k,"instructions":"Assess "+(STRATEGIES.get(k) or "overall direction")+" using only supplied closed candles and strategy context. If rule candidate is BUY/SELL confirm that side only. If rule candidate is WAIT independently assess the technical lens; BUY/SELL is allowed only if the corresponding independent_plans side exists and evidence supports it. Choose WAIT if unclear or invalid. Paper only; do not invent prices.","choices":[{"value":d} for d in ("BUY","SELL","WAIT")]} for k in list(AI_FAMILIES)+["overall"]]
                r=await client.post(base+"/decisions",headers=headers,json={"model":mid,"input":payload,"questions":questions},timeout=25)
            else:
                request={"model":mid,"messages":messages,"max_tokens":2500 if ai_mode()=="MAX_POWER" else 1000 if ai_mode()=="ECO" else 1500}
                deepseek=mid.removesuffix(":free").split("/")[-1]=="deepseek-v4.1-flash"
                if deepseek:
                    request.update(max_tokens=8192 if ai_mode()=="MAX_POWER" else 4096,reasoning_effort="high" if ai_mode()=="MAX_POWER" else "low")
                r=await client.post(base+"/chat/completions",headers=headers,json=request,timeout=40 if deepseek else 25)
            status=r.status_code
            if status==200:
                try:
                    result=parse(r,mid,"FREE")
                    exp_diag_result(mid,None,200,round((time.monotonic()-started)*1000))
                    return result
                except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
                    exp_diag_result(mid,"INVALID_STRATEGY_RESPONSE",200,round((time.monotonic()-started)*1000))
                    return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"AI javobi: "+str(exc)[:100] if isinstance(exc,ValueError) and str(exc) in ("empty final content","missing strategy JSON","no valid strategy votes") else "AI javob formati mos emas","billing":"FREE"}
            try:
                error=r.json().get("error",{})
                code=error.get("code","") if isinstance(error,dict) else ""
            except ValueError:code=""
            if code in FREE_EXHAUSTED:
                exp_diag_result(mid,"FREE_QUOTA_EXHAUSTED",status,retry_after=pro_pilot.retry_after_seconds(r))
                return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"Bepul limit tugadi","billing":"APPROVAL_REQUIRED","error_code":code}
            exp_diag_result(mid,pro_pilot.diagnostic_reason(status),status,round((time.monotonic()-started)*1000),pro_pilot.retry_after_seconds(r))
            safe_code=code if isinstance(code,str) and len(code)<80 and all(c.isalnum() or c in "_-" for c in code) else ""
            return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"API xatosi: "+str(r.status_code)+(" ("+safe_code+")" if safe_code else ""),"billing":"FREE","http_status":r.status_code}
        except (httpx.HTTPError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
            reason=pro_pilot.diagnostic_reason(status,exc)
            exp_diag_result(mid,reason,status,round((time.monotonic()-started)*1000))
            return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":reason,"billing":"FREE"}
    pool=choose_models(state,strategies)
    votes=[]
    attempted=state.setdefault("model_attempts",{})
    deadline=time.monotonic()+(120 if paid_approved() else MODEL_SCAN_SECONDS)
    stop_reason=""
    if not pool and AI_SETTINGS["free"]:
        stop_reason=CATALOG.get("error") or ("Experiential bepul model katalogi bo‘sh" if not unique_free() else "Experiential bepul modellar cooldown/limitda")
    # Reserve time for a separate free-provider attempt without exceeding the M1 scan budget.
    external_window=(50 if paid_approved() else 24) if pro_pilot.available_routes(external_vote_models()) else 0
    async def ask_external(route):
        pid=route["id"];mid=route["model"]
        try:
            raw=await asyncio.wait_for(pro_pilot.external_raw(client,pid,messages,max_tokens=1500),timeout=min(35,max(1,deadline-time.monotonic())))
            if not raw:return None
            response=httpx.Response(200,json={"choices":[{"message":{"content":raw["text"]}}]})
            result=parse(response,raw.get("model") or mid,"FREE")
        except asyncio.TimeoutError:return None
        except Exception:
            pro_pilot.RESULTS[pid]={"status":"OFFLINE","reason":"Invalid strategy response"}
            pro_pilot.route_outcome(pid,False,format_error=True)
            return None
        result.update(provider=pid,label=route["label"]+" · "+result["model"])
        return result
    # Launch distinct free models concurrently, but keep alias routes for fallback.
    tried=set()
    parallel_routes=[];parallel_lanes=set();parallel_ids={model_identity(m) for m in pool}
    if not paid_approved():
        for route in pro_pilot.available_routes(external_vote_models()):
            pid=route["id"];identity=model_identity(route["model"]);lane=pro_pilot.provider_lane(pid)
            if identity in parallel_ids or lane in parallel_lanes:continue
            parallel_routes.append(route);parallel_lanes.add(lane);parallel_ids.add(identity);tried.add(pid)
            if len(parallel_routes)>=3:break
    parallel_task=asyncio.gather(*(ask_external(p) for p in parallel_routes)) if parallel_routes else None
    exp_deadline=deadline-(0 if parallel_task or not paid_approved() else external_window)
    for i in range(0,len(pool),MODEL_BATCH):
        if time.monotonic()+5>exp_deadline:
            stop_reason="Experiential navbati; boshqa provayderlarga vaqt ajratildi"
            break
        try:q=await asyncio.wait_for(refresh_free_quota(client,force=True),timeout=max(1,min(8,exp_deadline-time.monotonic())))
        except asyncio.TimeoutError:
            stop_reason="Experiential limit tekshiruvi vaqti tugadi";break
        if not q["available"]:
            stop_reason=q.get("error") or "Experiential qoldig‘i tasdiqlanmadi"
            break
        batch=pool[i:i+MODEL_BATCH]
        while batch and q["remaining"]<quota_reserve(payload,system,batch):
            batch=batch[:-1]
        if not batch:
            stop_reason="Experiential bepul token himoyasi"
            break
        for mid in batch:
            prior=attempted.get(mid,{})
            attempted[mid]={**prior,"time":time.time(),"status":"PENDING","attempts":prior.get("attempts",0)+1}
        await asyncio.to_thread(persist,symbol)
        async def bounded_ask(mid):
            try:return await asyncio.wait_for(ask(mid),timeout=max(1,min(42 if "deepseek" in mid.lower() else 32,exp_deadline-time.monotonic())))
            except asyncio.TimeoutError:
                exp_diag_result(mid,"REQUEST_DEADLINE")
                return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"REQUEST_DEADLINE","billing":"FREE"}
        results=await asyncio.gather(*(bounded_ask(m) for m in batch))
        votes.extend(results)
        for v in results:
            rec=attempted[v["model"]]
            rec.update(status="OK" if v.get("strategies") else v.get("billing") if v.get("billing")=="APPROVAL_REQUIRED" else "UNAVAILABLE",reason=v.get("reason",""),successes=rec.get("successes",0)+int(bool(v.get("strategies"))))
            if not v.get("strategies"):COOLDOWN[v["model"]]=max(COOLDOWN.get(v["model"],0),time.time()+120)
        if any(v.get("billing")=="APPROVAL_REQUIRED" or v.get("http_status")==429 for v in results):
            EXPLABS_RETRY_UNTIL=max(EXPLABS_RETRY_UNTIL,time.time()+300)
            stop_reason="Experiential limitiga yetildi; boshqa provayderlarga o‘tildi"
            break
        if len(batch)<min(MODEL_BATCH,len(pool)-i):break
    state["model_coverage"]={"eligible":len(unique_free()),"available":len(pool),"attempted":len(votes),"answered":sum(bool(v.get("strategies")) for v in votes),"ever_attempted":sum(m in attempted for m in unique_free()),"ever_answered":sum(attempted.get(m,{}).get("successes",0)>0 for m in unique_free()),"note":stop_reason,"updated":utcnow().isoformat()}
    # Healthy direct models first; use independent lanes in bounded parallel waves.
    # Known aliases may substitute for failed direct routes, without double-voting.
    already_external={model_identity(v["model"]) for v in votes if v.get("strategies")}
    if parallel_task:
        for result in await parallel_task:
            if result and model_identity(result["model"]) not in already_external:
                votes.append(result);already_external.add(model_identity(result["model"]))
    while time.monotonic()+3<deadline and len(tried)<8:
        wave=[];lanes=set();identities=set()
        for route in pro_pilot.available_routes(external_vote_models()):
            pid=route["id"];identity=model_identity(route["model"]);lane=pro_pilot.provider_lane(pid)
            if pid in tried or identity in already_external or identity in identities or lane in lanes:continue
            wave.append(route);lanes.add(lane);identities.add(identity);tried.add(pid)
            if len(wave)>=3 or len(tried)>=8:break
        if not wave:break
        for result in await asyncio.gather(*(ask_external(p) for p in wave)):
            if result and model_identity(result["model"]) not in already_external:
                votes.append(result);already_external.add(model_identity(result["model"]))
    state["model_coverage"]["external_attempted"]=len(tried)
    state["model_coverage"]["external_answered"]=sum(bool(v.get("provider")) for v in votes)
    state["model_coverage"]["answered"]=sum(bool(v.get("strategies")) for v in votes)
    state["model_coverage"]["attempted"]=len(votes)
    state["model_coverage"]["route_status"]=[{"provider":p["id"],"state":p.get("fallback_state"),"status":p.get("display_status"),"reason":p.get("reason")} for p in pro_pilot.providers() if p.get("configured")]
    if state["model_coverage"]["answered"]<3:
        state["model_coverage"]["note"]=(state["model_coverage"].get("note") or "")+" · AI javobi "+str(state["model_coverage"]["answered"])+"/3; limit, cooldown yoki provayder xatosi. Signal xavfsizlik uchun WAIT."
    # Explicit owner-approved paid mode supplements free votes, or works alone.
    if paid_approved() and time.monotonic()+30<deadline and (not AI_SETTINGS["free"] or not stop_reason):
        global PAID_MODELS, PAID_DISCOVERED
        try:
            if not PAID_MODELS or time.time()-PAID_DISCOVERED>=900:
                paid_catalog=await client.get(base+"/models",headers={"Authorization":"Bearer "+PAID_KEY},timeout=10)
                paid_catalog.raise_for_status()
                PAID_MODELS=[x["id"] for x in paid_catalog.json().get("data",[]) if isinstance(x,dict)
                    and isinstance(x.get("id"),str) and not x["id"].endswith(":free") and text_model(x)
                    and not decision_model(x["id"]) and isinstance(x.get("pricing"),dict)
                    and all(isinstance(x["pricing"].get(k),(int,float)) for k in ("input_nano_usd_per_million_tokens","output_nano_usd_per_million_tokens"))]
                PAID_DISCOVERED=time.time()
            already={v["model"].removesuffix(":free").split("/")[-1] for v in votes if v.get("strategies")}
            choices=sorted(set(PAID_MODELS).intersection(AI_SETTINGS.get("paid_ids",[])),key=lambda m:(attempted.get(m,{}).get("time",0),m))
            paid_count=0
            for mid in choices:
                if not paid_approved() or time.monotonic()+45>deadline or paid_count>=2:break
                if mid.split("/")[-1] in already or COOLDOWN.get(mid,0)>time.time():continue
                prior=attempted.get(mid,{})
                attempted[mid]={**prior,"time":time.time(),"status":"PENDING","attempts":prior.get("attempts",0)+1}
                await asyncio.to_thread(persist,symbol)
                paid_count+=1
                response,why=await paid_fallback(client,mid,messages)
                if response is None:
                    result={"label":mid,"model":mid,"side":"UNAVAILABLE","reason":why,"billing":"PAID_BLOCKED"}
                    COOLDOWN[mid]=time.time()+900
                else:
                    try:result=parse(response,mid,"PAID_AUTHORIZED")
                    except Exception:result={"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"Pullik AI javob formati mos emas","billing":"PAID_AUTHORIZED"}
                votes.append(result)
                rec=attempted[mid]
                rec.update(status="OK" if result.get("strategies") else "UNAVAILABLE",reason=result.get("reason",""),successes=rec.get("successes",0)+int(bool(result.get("strategies"))))
                if result.get("strategies"):already.add(mid.split("/")[-1])
        except Exception:
            state["model_coverage"]["note"]="Pullik katalog yoki xavfsizlik tekshiruvi bajarilmadi"
    return votes

def advance(bar, symbol):
    STATE=STATES[symbol]
    if analysis_enabled(symbol):advance_trials(STATE,bar,symbol)
    t,o,h,l,c=bar
    day=dt.datetime.fromtimestamp(t+300,dt.timezone.utc).date().isoformat()
    if STATE["day"]!=day:STATE.update(day=day,day_start=STATE["balance"],day_trades=0)
    positions,pending=paper_book(STATE)
    remaining=[]
    for p in positions:
        if t+300<=p["entry_time"]:
            remaining.append(p);continue
        if p.get("structural"):
            closed=False
            for kind,price,fraction in structural_exit(p,bar):
                cost=.30 if symbol=="XAU/USD" else (p["entry"]+price)*.001
                pnl=((price-p["entry"])*(1 if p["side"]=="BUY" else -1)-cost)*p["units"]*fraction
                STATE["balance"]=round(STATE["balance"]+pnl,2)
                p["realized_pnl"]=round(p.get("realized_pnl",0)+pnl,2)
                entry(STATE,kind,side=p["side"],price=price,pnl=round(pnl,2) if kind=="TP1" else p["realized_pnl"],strategies=p.get("strategies",[]),timeframes=p.get("timeframes",{}),candle_time=t,entry_time=p["entry_time"],structural=True,partial_pnl=round(pnl,2),signal_id=p.get("signal_id"),lot=p.get("lot"),trade_scope=p.get("trade_scope","GLOBAL"),entry=p["entry"])
                if kind=="TP1":p["partial_done"]=True
                else:closed=True
            if not closed:remaining.append(p)
        else:
            buy=p["side"]=="BUY"
            hit_sl=l<=p["sl"] if buy else h>=p["sl"]
            hit_tp=h>=p["tp"] if buy else l<=p["tp"]
            if not (hit_sl or hit_tp):
                remaining.append(p);continue
            price=(min(o,p["sl"]) if buy else max(o,p["sl"])) if hit_sl else p["tp"]
            cost=.30 if symbol=="XAU/USD" else (p["entry"]+price)*.001
            pnl=((price-p["entry"])*(1 if buy else -1)-cost)*p["units"]
            STATE["balance"]=round(STATE["balance"]+pnl,2)
            entry(STATE,"SL" if hit_sl else "TP",side=p["side"],price=price,pnl=round(pnl,2),strategies=p.get("strategies",[]),timeframes=p.get("timeframes",{}),candle_time=t,entry_time=p["entry_time"],signal_id=p.get("signal_id"),lot=p.get("lot"),trade_scope=p.get("trade_scope","GLOBAL"),entry=p["entry"])
    waiting=[]
    for order in pending:
        if t+300<=order["after"]:
            waiting.append(order);continue
        keys=order.get("strategies",[]);sid=order.get("signal_id")
        reason=None
        if not auto_allowed(keys) or not analysis_enabled(symbol):reason="AutoTrade yoki Analysis OFF"
        elif order.get("signal_origin")=="TECHNICAL_DEMO" and not paper_technical_only(time.time()):reason="Vaqtinchalik texnik demo rejimi tugadi"
        elif not paper_feed_ready(symbol,time.time()):reason="Eskirgan yoki uzilgan narx oqimi"
        elif time.time()-(t+300)>600 or t+300-order["after"]>900:reason="Entry expired"
        elif STATE["halted"]:reason="Ijro to‘xtatilgan"
        if reason:
            entry(STATE,"CANCEL",reason=reason,strategies=keys,signal_id=sid);continue
        side=order["side"];direction=1 if side=="BUY" else -1
        levels=order.get("structural_levels")
        if not levels:
            entry(STATE,"CANCEL",reason="Tasdiqlangan SL/TP mavjud emas",strategies=keys,signal_id=sid);continue
        try:sl,t1,t2=(float(levels[k]) for k in ("sl","tp1","tp2"))
        except (KeyError,TypeError,ValueError):
            entry(STATE,"CANCEL",reason="SL/TP noto‘g‘ri",strategies=keys,signal_id=sid);continue
        # No additional RR, daily trade count, loss percentage or position-count cap.
        # Still refuse an entry whose confirmed stop/target is already crossed.
        if not all(math.isfinite(v) and v>0 for v in (c,sl,t1,t2)) or (c-sl)*direction<=0 or (t1-c)*direction<=0 or (t2-t1)*direction<0 or ((l<=sl or h>=t1) if direction==1 else (h>=sl or l<=t1)):
            entry(STATE,"CANCEL",reason="Kirishdan oldin SL/TP buzilgan yoki narx rejadan chiqqan",strategies=keys,signal_id=sid);continue
        position={"side":side,"entry":c,"sl":sl,"tp":t2,"tp1":t1,"tp2":t2,"risk":abs(c-sl),"partial_done":False,"structural":True,
            "units":PAPER_LOT*PAPER_XAU_CONTRACT_OZ,"lot":PAPER_LOT,"entry_time":t+300,"strategies":keys,"timeframes":order.get("timeframes",{}),"signal_id":sid,"signal_origin":order.get("signal_origin","TECHNICAL"),"trade_scope":order.get("trade_scope","GLOBAL")}
        remaining.append(position);STATE["day_trades"]+=1
        entry(STATE,"OPEN",**position)
    STATE["paper_positions"]=remaining
    STATE["paper_pending"]=waiting
    paper_book(STATE)
    STATE["last_bar"]=t

DETERMINISTIC_SCAN_CACHE={}

def cached_strategy_snapshot(key,frame,tf,ends,symbol):
    signature=tuple((f,ends.get(f),len(rows),tuple(rows[-1]) if rows else ()) for f,rows in sorted(tf.items()) if f!="M1" or key=="ict")
    cache_key=(symbol,key,frame,live_engine_for(key))
    old=DETERMINISTIC_SCAN_CACHE.get(cache_key)
    if old and old[0]==signature:return json.loads(old[1])
    setup=strategy_snapshot(key,frame,tf,ends,symbol)
    DETERMINISTIC_SCAN_CACHE[cache_key]=(signature,json.dumps(setup,allow_nan=False))
    return setup

def emit_strategy_signal(state,key,setup,frame,now):
    # Shared by early demo publication and final AI results.
    sid=f"{key}:{frame}:{int(setup['candle_close'])}:{setup['signal']}" + (":LOCAL" if setup.get("trade_scope")=="LOCAL" else "")
    seen=state.setdefault("minute_signal_ids",[])
    if sid in seen:return
    remember_strategy_signal(state,key,setup)
    lv=setup.get("levels",{})
    entry(state,"SIGNAL",side=setup["signal"],reason=setup["reason"],strategies=[key],timeframes={key:frame},lot=PAPER_LOT,signal_origin=setup.get("signal_origin","TECHNICAL"),signal_id=sid,trade_scope=setup.get("trade_scope","GLOBAL"),entry=lv.get("entry"),sl=lv.get("sl"),tp1=lv.get("tp1"),tp2=lv.get("tp2"))
    seen.append(sid);del seen[:-4000]
    queue_paper_signal(state,key,setup,frame,now)


def local_strategy_setups(tf,ends,symbol,now):
    # Separate experimental local rules. Never relabel M1/M5 as H1/H4 or
    # modify the established global engines. All prices are closed observations.
    cutoff=ends.get("M5")
    out={k:{"name":k,"engine":"local-paper-v1","trade_scope":"LOCAL","candidate":"WAIT","signal":"WAIT","reason":"LOCAL: yopilgan M1/M5/M15 tarixi kutilmoqda","levels":{},"timeframe":"M5","trend_frames":["M1","M5","M15"],"candle_close":cutoff,"ai_approved":False} for k in AI_FAMILIES}
    if not cutoff or not 0<=now-cutoff<600:return out
    periods={"M1":60,"M5":300,"M15":900}
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=cutoff][-400:] for f,sec in periods.items()}
    if any(len(rows[f])<60 for f in periods):return out
    if any(not rows[f] or cutoff-(rows[f][-1][0]+sec)>=(120 if f=="M1" else sec) or any(y[0]-x[0]!=sec for x,y in zip(rows[f][-8:-1],rows[f][-7:])) for f,sec in periods.items()):return out
    m1,m5,m15=(rows[f] for f in ("M1","M5","M15"))
    t,o,h,l,price=m5[-1]
    at=trend_unit(m5)
    if not math.isfinite(at) or at<=0:return out
    def bias(a):
        v=[b[4] for b in a]
        fast,slow=ema(v,8),ema(v,21)
        return 1 if fast>slow else -1 if fast<slow else 0
    d=bias(m5)
    context={"m1_bias":bias(m1),"m5_bias":d,"m15_bias":bias(m15)}
    for v in out.values():
        v.update(candle_open=t,atr=at,levels=dict(context),reason="LOCAL: M1/M5/M15 tasdig‘i yoki strategiya triggeri kutilmoqda")
    # M1 is timing context, not a veto on a confirmed M5/M15 local setup.
    if not d or context["m15_bias"]!=d:
        for v in out.values():v["reason"]="LOCAL: M5/M15 trend mos emas"
        return out
    if (price-o)*d<.08*at:
        for v in out.values():v["reason"]="LOCAL: M5 tasdiqlovchi yopilish kutilmoqda"
        return out
    for v in out.values():v["reason"]="LOCAL: M5/M15 "+("BUY" if d==1 else "SELL")+" · M1 "+("BUY" if context["m1_bias"]==1 else "SELL" if context["m1_bias"]==-1 else "WAIT")+" · alohida strategiya triggeri kutilmoqda"
    side="BUY" if d==1 else "SELL"
    adverse=3 if d==1 else 2
    favorable=2 if d==1 else 3
    wick=l if d==1 else h
    def pivot_prices(a,field,n=160):
        return [(p,a[i][0]) for i,p in confirmed_pivots(a,field,n)]
    # Real local stop and two distinct local opposing swing targets.
    stops=[(p,tm,f) for f in ("M5","M15") for p,tm in pivot_prices(rows[f][:-1],adverse) if (wick-p)*d>0 and (price-p)*d>=.25*at]
    if not stops:
        for v in out.values():v["reason"]="LOCAL: haqiqiy swing SL topilmadi"
        return out
    stop,st,stf=min(stops,key=lambda x:(price-x[0])*d)
    targets=sorted([(p,tm,f) for f in ("M5","M15") for p,tm in pivot_prices(rows[f][:-1],favorable,300) if (p-price)*d>=.25*at],key=lambda x:(x[0]-price)*d)
    if not targets:
        for v in out.values():v["reason"]="LOCAL: haqiqiy swing TP topilmadi"
        return out
    one=targets[0];two=next((x for x in targets[1:] if (x[0]-one[0])*d>=.2*at),None)
    if not two:
        for v in out.values():v["reason"]="LOCAL: ikkinchi mustaqil swing TP topilmadi"
        return out
    risk=abs(price-stop)
    plan={"entry":price,"sl":stop,"tp1":one[0],"tp2":two[0],"rr_tp1":abs(one[0]-price)/risk,"rr_tp2":abs(two[0]-price)/risk,
          "sl_source":{"frame":stf,"time":st},"tp1_source":{"frame":one[2],"time":one[1]},"tp2_source":{"frame":two[2],"time":two[1]}}
    def accept(key,event,details=None):
        out[key].update(candidate=side,reason="LOCAL · "+event,levels={**context,**plan,**(details or {}),"local_event":event})
    def near_reject(level):
        return abs(wick-level)<=.35*at and (price-level)*d>=.12*at
    def crossed(level,bar):
        return (bar[1]-level)*d<=0 and (bar[4]-level)*d>.12*at
    old=m5[:-1]
    close=[b[4] for b in m5]
    # Technical: EMA20 continuation or closed Donchian break, with momentum.
    e20,e50,_,rsi,adx=momentum_indicators(m5)
    don=max(b[2] for b in old[-20:]) if d==1 else min(b[3] for b in old[-20:])
    if adx is not None and adx>=18 and (e20-e50)*d>0 and (rsi>=50 if d==1 else rsi<=50):
        if near_reject(e20) or (price-don)*d>.1*at:
            accept("technical","EMA pullback / Donchian continuation",{"ema20":e20,"ema50":e50,"rsi":rsi,"adx":adx})
    # Classic: fast/slow MA pullback or prior M15 pivot breakout and retest.
    e8,e21=ema(close,8),ema(close,21)
    prev=m15[-2];pivot=(prev[2]+prev[3]+prev[4])/3
    if near_reject(e21) and (e8-e21)*d>0 and (50<=rsi<=72 if d==1 else 28<=rsi<=50):
        accept("classic","EMA21 pullback",{"ema8":e8,"ema21":e21,"rsi":rsi})
    elif crossed(pivot,m5[-2]) and near_reject(pivot):
        accept("classic","M15 pivot breakout-retest",{"pivot":pivot})
    # ICT: sweep -> displacement/MSS -> actual FVG -> first closed retest.
    sweep,imp,gap,last=m5[-4:]
    pre=m5[-10:-4]
    swept=(sweep[adverse]- (min(b[3] for b in pre) if d==1 else max(b[2] for b in pre)))*d<0
    reclaimed=(sweep[4]- (min(b[3] for b in pre) if d==1 else max(b[2] for b in pre)))*d>0
    mss=(imp[4]-(max(b[2] for b in pre[-3:]) if d==1 else min(b[3] for b in pre[-3:])))*d>0
    lo,hi=(sweep[2],gap[3]) if d==1 else (gap[2],sweep[3])
    if swept and reclaimed and mss and (imp[4]-imp[1])*d>=.5*at and hi>lo and l<=hi and h>=lo and (price-(hi if d==1 else lo))*d>0:
        accept("ict","sweep / MSS / FVG retest",{"fvg_low":lo,"fvg_high":hi,"sweep_time":sweep[0]})
    # OB: opposite candle before a displacement, then first retest of its body.
    for i in range(len(m5)-7,len(m5)-2):
        ob,imp=m5[i],m5[i+1]
        if (ob[4]-ob[1])*d>=0 or (imp[4]-imp[1])*d<.55*at:continue
        boundary=max(x[2] for x in m5[i-5:i+1]) if d==1 else min(x[3] for x in m5[i-5:i+1])
        if (imp[4]-boundary)*d<=.1*at:continue
        lo,hi=sorted((ob[1],ob[4]))
        if hi<=lo or any(b[3]<=hi and b[2]>=lo for b in m5[i+2:-1]):continue
        if l<=hi and h>=lo and (price-(hi if d==1 else lo))*d>.08*at:
            accept("ob","displacement OB first retest",{"ob_low":lo,"ob_high":hi,"ob_time":ob[0]});break
    # Fibonacci: causal local swing impulse, OTE retracement and rejection.
    starts=confirmed_pivots(m5[:-1],adverse,100);finishes=confirmed_pivots(m5[:-1],favorable,100)
    if finishes:
        j,b=finishes[-1]
        a0=next(((i,a) for i,a in reversed(starts) if i<j),None)
        if a0 and (b-a0[1])*d>=2*at:
            a=a0[1];z1=b-(b-a)*.618;z2=b-(b-a)*.786;lo,hi=sorted((z1,z2))
            if lo<=wick<=hi and (price-(hi if d==1 else lo))*d>0:
                accept("fibonacci","confirmed swing OTE rejection",{"ote_low":lo,"ote_high":hi,"swing_start":a,"swing_end":b})
    # SNR: local pivot bounce, or a closed break and retest of the opposing level.
    levels=pivot_prices(m5[:-1],adverse,100)+pivot_prices(m15[:-1],adverse,100)
    opposing=pivot_prices(m5[:-2],favorable,100)+pivot_prices(m15[:-1],favorable,100)
    sr=next((p for p,_ in reversed(levels) if near_reject(p)),None)
    if sr is None:sr=next((p for p,_ in reversed(opposing) if crossed(p,m5[-2]) and near_reject(p)),None)
    if sr is not None:accept("snr","local SNR bounce / break-retest",{"snr_level":sr})
    # Trendline: reuse the existing strict geometry; no synthetic line anchors.
    line=trendline_trade_setup(m5,symbol,at)
    if line.get("candidate")==side and str(line.get("levels",{}).get("trade_group","")).startswith("LOCAL"):
        geometry={k:v for k,v in line["levels"].items() if k not in ("entry","sl","tp1","tp2","rr_tp1","rr_tp2")}
        accept("trendline","local three-touch line / retest",geometry)
    # Technical Views: actual M15 pivot with a closed M5 rejection/trigger.
    support=pivot_prices(m15[:-1],adverse,100)
    vp=next((p for p,_ in reversed(support) if near_reject(p)),None)
    if vp is not None and (price-m5[-2][4])*d>.1*at and (rsi>=50 if d==1 else rsi<=50):
        accept("views","M15 pivot / M5 rejection",{"pivot":vp,"rsi":rsi,"adx":adx})
    return out

def publish_local_demo(state,setups,symbol,now):
    # Local candidates remain visible, but only the existing time-limited paper
    # demo gate can publish/queue an unconfirmed signal. No real orders.
    ready=paper_technical_only(now) and paper_feed_ready(symbol,now)
    for key,v in setups.items():
        v["technical_candidate"]=v.get("candidate","WAIT")
        v["ai_confirmation_optional"]=bool(paper_technical_only(now))
        v["signal"]="WAIT"
        if ready and technical_demo_candidate(key,v,now):
            v.update(signal=v["candidate"],signal_origin="TECHNICAL_DEMO")
            emit_strategy_signal(state,key,v,"M5",now)
    state["local_strategies"]=setups
    state["local_active_signals"]=[{"strategy":key,"signal":v["signal"],"candle_close":v.get("candle_close"),"levels":dict(v.get("levels",{}))} for key,v in setups.items() if v["signal"] in ("BUY","SELL")]

def publish_technical_demo(state,setups,frames,closes,symbol,now):
    if not paper_technical_only(now):return []
    m5=closes.get("M5")
    fresh_m5=bool(m5 and 0<=now-m5<600)
    feed_ready=fresh_m5 and paper_feed_ready(symbol,now)
    signals=[]
    for key,setup in setups.items():
        if key not in AI_FAMILIES:continue
        setup["ai_confirmation_optional"]=True
        setup["technical_candidate"]=setup.get("candidate","WAIT")
        setup.update(signal="WAIT",ai_approved=False)
        close=setup.get("candle_close")
        frame=frames[key]
        if not (feed_ready and close and 0<=now-close<max(600,min(TIMEFRAMES[frame][1],7200))):continue
        if not technical_demo_candidate(key,setup,now):continue
        setup.update(signal=setup["technical_candidate"],signal_origin="TECHNICAL_DEMO")
        setup["reason"]+=" | DEMO · AI tasdig‘isiz"
        emit_strategy_signal(state,key,setup,frame,now)
        signals.append(key)
    return signals


async def tick(symbol):
    global STORE_OK
    if symbol not in STATES:return
    STATE = STATES[symbol]
    async with LOCK:
        if not READY or not STORE_OK or STATE["halted"]:
            return
        paused=not analysis_enabled(symbol)
        if paused and not (STATE.get("position") or STATE.get("paper_positions")):return
        # Cached charts and the quote stream remain independently available.
        if symbol=="XAU/USD" and not gold_session_open(time.time()) and time.monotonic()<MARKET_RETRY_UNTIL:
            return
        poll_seconds=AI_REVIEW_INTERVAL_SECONDS
        bucket=int(time.time())//poll_seconds
        if STATE["last_poll"]==bucket:
            return
        STATE["last_poll"]=bucket
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                base_bucket=int(time.time())//300
                cached=BASE_CACHE.get(symbol)
                if cached and cached[0]==base_bucket:rows=cached[1]
                else:
                    # Reuse the display history request if it has a genuinely recent official M5 close.
                    shared=TF_CACHE.get((symbol,"M5",5000 if symbol=="XAU/USD" else 2000))
                    if shared and time.time()-shared[2]<300 and len(shared[1])>=100:rows=shared[1]
                    else:
                        try:rows=await candles(client,symbol)
                        except (ValueError,httpx.HTTPError):
                            # A fetch error is not a new candle. Reuse only recent,
                            # already validated M5 history; freshness checks still run.
                            rows=cached[1] if cached and cached[1] else HISTORY_ARCHIVE.get((symbol,"M5"),[])
                            if len(rows)<100 or not 0<=time.time()-(rows[-1][0]+300)<600:raise
                    archive=HISTORY_ARCHIVE.get((symbol,"M5"),[])
                    rows=merge_trendline_history(archive,rows,5000)
                    HISTORY_ARCHIVE[(symbol,"M5")]=rows
                    BASE_CACHE[symbol]=(base_bucket,rows)
                STATE["market_source"]="Twelve Data"
                if paused:
                    # Preserve risk management for already open paper positions; no new analyses or entries.
                    if (symbol!="XAU/USD" or gold_session_open(time.time())) and time.time()-(rows[-1][0]+300)<=600:
                        last=STATE["last_bar"]
                        for b in ([b for b in rows if b[0]>last] if last else [rows[-1]]):
                            if last and b[0]-last!=300 and STATE.get("position"):
                                STATE["halted"]=True;entry(STATE,"HALT",reason="Market candle gap while analysis OFF");break
                            STATE["last_bar"]=b[0];last=b[0]  # analysis-only: no virtual execution
                    STATE["chart"]=[[b[0],b[4]] for b in rows[-100:]]
                    STATE["note"]="Analysis OFF · faqat ochiq virtual pozitsiya nazorati"
                    await asyncio.to_thread(persist,symbol)
                    return
                if symbol=="XAU/USD" and not gold_session_open(time.time()):
                    # Closed market is normal: never score weekend placeholder candles,
                    # evaluate entries, or spend AI tokens during the scheduled break.
                    cfg=configured_timeframes(STATE)
                    cache=STATE.get("strategy_chart_feed",{})
                    if trendline_history_due(symbol,STATE,cfg["trendline"]) or STATE.get("chart_stale_base")!=rows[-1][0] or any(not cache.get(f,{}).get("bars") for f in cfg.values()) or not STATE.get("technical_views") or not RESEARCH_RESULTS.get(symbol) or symbol not in DISPLAY_CANDLE_CACHE:
                        closed_tf,closed_ends=await timeframe_data(client,symbol,rows,set(cfg.values())|{"M30","H4","D1"})
                        save_strategy_chart_feed(STATE,closed_tf,closed_ends,cfg)
                        trend_feed=await refresh_trendline_history(client,symbol,STATE,closed_tf,closed_ends,cfg)
                        STATE["strategies"]=await asyncio.to_thread(historical_strategies,closed_tf,closed_ends,cfg,symbol,trend_feed)
                        update_technical_views(STATE,closed_tf,closed_ends)
                        schedule_research(symbol,closed_tf,cfg)
                        STATE["chart_stale_base"]=rows[-1][0]
                    STATE["chart"]=[[b[0],b[4]] for b in rows[-100:]]
                    STATE["signal"]="WAIT"
                    STATE["votes"]=[]
                    cancel_paper_pending(STATE,"Bozor yopiq")
                    for setup in STATE.get("strategies",{}).values():
                        setup["signal"]="WAIT";setup["candidate"]="WAIT";setup["ai_confirmations"]=0;setup["ai_votes"]=[]
                    STATE["note"]="XAU/USD bozori yopiq · oxirgi haqiqiy sessiya shamlari"
                    STATE["updated"]=utcnow().isoformat()
                    await asyncio.to_thread(persist,symbol)
                    return
                if time.time()-(rows[-1][0]+300)>600:
                    # Keep weekend/closed-market charts available without allowing stale execution.
                    cfg=configured_timeframes(STATE)
                    cached_feed=STATE.get("strategy_chart_feed",{})
                    if trendline_history_due(symbol,STATE,cfg["trendline"]) or STATE.get("chart_stale_base")!=rows[-1][0] or any(f not in cached_feed for f in cfg.values()) or symbol not in DISPLAY_CANDLE_CACHE:
                        stale_tf,stale_ends=await timeframe_data(client,symbol,rows,set(cfg.values())|{"M30","H4","D1"})
                        save_strategy_chart_feed(STATE,stale_tf,stale_ends,cfg)
                        trend_feed=await refresh_trendline_history(client,symbol,STATE,stale_tf,stale_ends,cfg)
                        STATE["strategies"]=await asyncio.to_thread(historical_strategies,stale_tf,stale_ends,cfg,symbol,trend_feed)
                        update_technical_views(STATE,stale_tf,stale_ends)
                        schedule_research(symbol,stale_tf,cfg)
                        STATE["chart_stale_base"]=rows[-1][0]
                    raise ValueError("No fresh closed market candle")
                last=STATE["last_bar"]
                new=[b for b in rows if b[0]>last] if last else [rows[-1]]
                for b in new:
                    if last and b[0]-last!=300 and (STATE["position"] or STATE["pending"]):
                        STATE["halted"]=True
                        STATE["note"]="Market candle gap: paper execution halted for review"
                        entry(STATE,"HALT",reason=STATE["note"])
                        break
                    STATE["last_bar"]=b[0]  # analysis-only: no virtual execution
                    last=b[0]
                STATE["chart"]=[[b[0],b[4]] for b in rows[-100:]]
                if STATE["halted"]:
                    await asyncio.to_thread(persist,symbol)
                    return
                configured=configured_timeframes(STATE)
                frames=set(configured.values())
                # PRO uses its own selected timeframe; ICT alone uses M30 and M5.
                tf,ends=await timeframe_data(client,symbol,rows,frames|{"M30","H4","D1","M1"})
                save_strategy_chart_feed(STATE,tf,ends,configured)
                trend_feed=await refresh_trendline_history(client,symbol,STATE,tf,ends,configured)
                update_technical_views(STATE,tf,ends)
                schedule_research(symbol,tf,configured)
                fs={k:features(v) for k,v in tf.items() if len(v)>=24}
                STATE["features"]=fs
                previous=STATE.get("strategies",{})
                strategies={}
                due={}
                scans=STATE.setdefault("strategy_scans",{})
                now=time.time()
                minute_close=ends.get("M1")
                minute_ready=bool(minute_close and "M1" in fs and minute_close%60==0 and 0<=now-minute_close<120)
                changed=STATE.get("engine_version")!=ENGINE_VERSION
                deterministic={}
                for key,frame in configured.items():
                    if key in ("ai_trade","master_trade"):continue
                    prior=previous.get(key,{})
                    long_history=key=="trendline" and trend_feed.get("frame")==frame and bool(trend_feed.get("bars"))
                    source_tf,source_ends=({**tf,frame:trend_feed["bars"]},{**ends,frame:trend_feed["close"]}) if long_history else (tf,ends)
                    # Never reissue an already scanned signal just because older history arrived.
                    # Rebuild the deterministic candidate for each M1 review; never reuse an AI-mutated candidate.
                    setup=await asyncio.to_thread(cached_strategy_snapshot,key,frame,source_tf,source_ends,symbol)
                    deterministic[key]=setup
                    if (frame not in fs and not long_history) or frame not in source_ends:
                        strategies[key]=setup;continue
                    close_ts=source_ends[frame]
                    # M1 is sampled on the shared five-minute worker; longer frames
                    # have a conservative freshness window. No unclosed candles.
                    age=now-close_ts
                    fresh=0<=age<max(600,min(TIMEFRAMES[frame][1],7200))
                    old=previous.get(key,{})
                    is_new=scans.get(key,{}).get("review_close")!=minute_close or scans.get(key,{}).get("close")!=close_ts or scans.get(key,{}).get("frame")!=frame or old.get("engine")!=live_engine_for(key)
                    if minute_ready and fresh and (is_new or changed):
                        setup["review_candle_close"]=minute_close
                        due[key]=setup
                        scans[key]={"frame":frame,"close":close_ts,"review_close":minute_close}
                    elif fresh and old.get("timeframe")==frame and old.get("candle_close")==close_ts and (old.get("signal_origin")!="TECHNICAL_DEMO" or paper_technical_only(now)):
                        setup=old
                    else:
                        setup["signal"]="WAIT";setup["reason"]="Yangi yopilgan "+frame+" sham kutilmoqda"
                    strategies[key]=setup
                fusion=await asyncio.to_thread(ai_trade_setup,deterministic,tf,ends)
                prior=previous.get("ai_trade",{})
                if minute_ready and ends.get("M5") and 0<=now-ends["M5"]<600 and scans.get("ai_trade",{}).get("review_close")!=minute_close:
                    fusion["review_candle_close"]=minute_close
                    due["ai_trade"]=fusion
                    scans["ai_trade"]={"frame":"M5","close":ends["M5"],"review_close":minute_close}
                elif prior.get("engine")==AI_TRADE_VERSION and prior.get("candle_close")==ends.get("M5") and ends.get("M5") and 0<=now-ends["M5"]<600:fusion=prior
                strategies["ai_trade"]=fusion
                strategies["master_trade"]=master_wait("Master Trade: joriy M1 manba ovozlari kutilmoqda",ends,tf)
                if not due:
                    old=previous.get("master_trade",{})
                    if old.get("engine")==MASTER_TRADE_VERSION and old.get("candle_close")==ends.get("M5") and old.get("review_candle_close")==minute_close and ends.get("M5") and 0<=now-ends["M5"]<600 and paper_feed_ready(symbol,now):
                        strategies["master_trade"]=old
                STATE["strategies"]=strategies
                local=await asyncio.to_thread(local_strategy_setups,tf,ends,symbol,time.time())
                publish_local_demo(STATE,local,symbol,time.time())
                STATE["engine_version"]=ENGINE_VERSION
                STATE["signal"]="WAIT"
                demo_at=time.time()
                if paper_technical_only(demo_at):
                    # Publish the latest deterministic analysis before spend, retries or AI quorum.
                    for key,setup in deterministic.items():strategies[key]=setup
                    demo_signals=publish_technical_demo(STATE,deterministic,configured,ends,symbol,demo_at)
                    demo_directions={strategies[k]["signal"] for k in demo_signals}
                    STATE["signal"]=next(iter(demo_directions)) if len(demo_directions)==1 else "WAIT"
                    STATE["note"]="DEMO · texnik tahlil yangilandi · "+(", ".join(STRATEGIES[k] for k in demo_signals) if demo_signals else "WAIT: yaroqli signal yo‘q")
                    STATE["updated"]=utcnow().isoformat()
                    await asyncio.to_thread(persist,symbol)
                    print("TECHNICAL_DEMO_DONE "+json.dumps({"symbol":symbol,"m5_close":ends.get("M5"),"m1_ready":minute_ready,"strategies":{k:{"candidate":s.get("candidate","WAIT"),"signal":s.get("signal","WAIT"),"reason":s.get("reason","")[:160]} for k,s in deterministic.items()},"signals":demo_signals},separators=(",",":")),flush=True)
                else:
                    demo_signals=[]
                if due:
                    # Review the latest fresh M1 close on the quote-budget cadence; M5 entry rules stay unchanged.
                    # Quota and provider cooldowns remain enforced inside ai_votes.
                    plans=independent_ai_plans(tf,ends)
                    for key,setup in due.items():
                        setup["technical_candidate"]=setup.get("candidate","WAIT")
                        if key!="ai_trade" and setup["technical_candidate"]=="WAIT":setup["independent_plans"]=plans
                    STATE["votes"]=[]
                    STATE["ai_review"]={"status":"RUNNING","started":utcnow().isoformat(),"candle_close":minute_close,"strategy_candle_close":ends.get("M5"),"interval_seconds":AI_REVIEW_INTERVAL_SECONDS,"strategies":list(due)}
                    if not paper_technical_only(time.time()):STATE["note"]="AI mustaqil M1 tahlil · 8 manba + AI Trade konsensus"
                    await asyncio.to_thread(persist,symbol)
                    # All newly closed strategy contexts, even WAIT, go to AI.
                    payload_set={k:due.get(k,{"candidate":"WAIT","timeframe":configured[k],"reason":"Not due; ignore"}) for k in AI_FAMILIES}
                    vote_fs=dict(fs)
                    if "trendline" in due and trend_feed.get("bars"):
                        # Separate context for the selected trendline timeframe;
                        # do not change another strategy's underlying features.
                        payload_set["trendline"]["trendline_market_features"]=features(trend_feed["bars"])
                        if configured["trendline"] not in vote_fs:vote_fs[configured["trendline"]]=payload_set["trendline"]["trendline_market_features"]
                    votes=await ai_votes(client,vote_fs,"WAIT",symbol,payload_set) if AI_SETTINGS["free"] or paid_approved() else []
                    # Reuse the eight-strategy reply; never send a ninth model request.
                    fusion=due.get("ai_trade",{})
                    side=fusion.get("candidate")
                    if side in ("BUY","SELL"):
                        keys=fusion.get("levels",{}).get("source_keys",[])
                        for v in votes:
                            derived=ai_fusion_model_vote(v,keys,side)
                            if derived is not None:
                                v["strategies"]["ai_trade"]=derived
                                v.setdefault("strategy_reasons",{})["ai_trade"]="Manba strategiyalaridan hisoblangan ovoz (yangi AI so‘rovi yo‘q)"
                    STATE["votes"]=votes
                    review_end=utcnow().isoformat()
                    answered=sum(bool(v.get("strategies")) for v in votes)
                    STATE["ai_review"].update(status="DONE" if answered else "NO_REPLY",finished=review_end,answered=answered,attempted=len(votes),note=STATE.get("model_coverage",{}).get("note",""))
                    remember_ai_snapshot(STATE,votes,review_end,{k:configured[k] for k in due})
                    approved=[k for k in demo_signals if k not in due and paper_technical_only(time.time())]
                    total=len(enabled_model_ids())
                    for key,setup in due.items():
                        side=setup["candidate"]
                        panel=selected_votes(STATE,key,votes)
                        replies=[v.get("strategies",{}).get(key) for v in panel]
                        demo_mode=key in AI_FAMILIES and paper_technical_only(time.time())
                        setup["ai_confirmation_optional"]=demo_mode
                        setup["signal"]="WAIT"
                        independent_side=None if demo_mode else choose_independent_ai_signal(key,setup,replies,total)
                        if independent_side:
                            side=independent_side
                            setup["candidate"]=side
                            setup["signal_origin"]="AI_INDEPENDENT"
                            setup["levels"]={**setup.get("levels",{}),**setup["independent_plans"][side]}
                            setup["reason"]+=" | Mustaqil AI virtual signal (texnik kandidat WAIT)"
                        else:
                            setup["signal_origin"]="TECHNICAL" if side in ("BUY","SELL") else "WAIT"
                        setup.update(strategy_consensus(key,side,replies,total))
                        setup["all_votes"]={d:sum(x==d for x in replies) for d in ("BUY","SELL","WAIT")}
                        checked_at=time.time()
                        if not paper_feed_ready(symbol,checked_at):
                            setup["ai_approved"]=False;setup["signal"]="WAIT";setup["reason"]+=" | Jonli narx oqimi eskirgan yoki uzilgan"
                        elif setup["ai_approved"]:
                            setup["signal"]=side;approved.append(key)
                        elif demo_mode and (key in demo_signals or checked_at-minute_close<180) and technical_demo_candidate(key,setup,checked_at):
                            setup.update(signal=side,signal_origin="TECHNICAL_DEMO")
                            if key not in demo_signals:setup["reason"]+=" | DEMO · AI tasdig‘isiz"
                            approved.append(key)
                        setup["ai_votes"]=[{"label":v["label"],"side":v.get("strategies",{}).get(key,"UNAVAILABLE"),"selected":any(z["model"]==v.get("model") for z in panel),"reason":v.get("strategy_reasons",{}).get(key,"")} for v in votes]
                        setup["ai_analyzed_at"]=review_end if setup["ai_answered"] else None
                        remember_strategy_signal(STATE,key,setup)
                        if any(x["side"] in ("BUY","SELL","WAIT") for x in setup["ai_votes"]):
                            STATE.setdefault("strategy_ai_history",{})[key]={"timeframe":configured[key],"updated":setup["ai_analyzed_at"],"candle_close":setup["candle_close"],"votes":setup["ai_votes"],"all_votes":setup["all_votes"],"candidate":setup["candidate"]}
                    master=master_trade_decision(due,votes,tf,ends,minute_close,total,time.time(),paper_feed_ready(symbol,time.time()))
                    strategies["master_trade"]=master
                    master["ai_analyzed_at"]=review_end if master.get("ai_answered") else None
                    if master.get("ai_approved"):approved.append("master_trade")
                    remember_strategy_signal(STATE,"master_trade",master)
                    if master.get("ai_votes"):
                        STATE.setdefault("strategy_ai_history",{})["master_trade"]={"timeframe":"M5","updated":master["ai_analyzed_at"],"candle_close":master["candle_close"],"votes":master["ai_votes"],"all_votes":master["all_votes"],"candidate":master["candidate"]}
                    record_trials(STATE,due,votes,0,int(time.time()))
                    directions={strategies[k]["signal"] for k in approved}
                    signal=next(iter(directions)) if len(directions)==1 else "WAIT"
                    STATE["signal"]=signal
                    technical_mode=paper_technical_only(time.time())
                    if technical_mode:
                        STATE["note"]="DEMO · texnik strategiyalarda AI tasdig‘i ixtiyoriy · "+(", ".join(STRATEGIES[k]+" "+configured[k] for k in approved) if approved else "WAIT: yaroqli yangi signal yo‘q")
                    else:
                        STATE["note"]="AI tasdig‘i: "+", ".join(STRATEGIES[k]+" "+configured[k] for k in approved) if approved else ("WAIT: AI javobi "+str(answered)+"/3 · "+(STATE.get("model_coverage",{}).get("note") or "limit/cooldown yoki provayder xatosi")) if answered<3 else "WAIT: mustaqil AI tasdig‘i yoki xavfsiz narx rejasi yetarli emas"
                    print("AI_REVIEW_DONE "+json.dumps({"symbol":symbol,"answered":answered,"attempted":len(votes),"approved":approved,"technical_demo":technical_mode,"review_close":minute_close,"status":STATE["ai_review"]["status"]},separators=(",",":")),flush=True)
                    if len(directions)>1:STATE["note"]+=" | BUY/SELL mustaqil virtual bitimlar"
                    for key in approved:
                        setup=strategies[key]
                        emit_strategy_signal(STATE,key,setup,configured[key],time.time())
                elif not minute_ready:
                    if not paper_technical_only(time.time()):STATE["note"]="AI M1: yangi haqiqiy yopilgan M1 sham kutilmoqda"
                    STATE["ai_review"]={**STATE.get("ai_review",{}),"status":"WAIT_M1","interval_seconds":AI_REVIEW_INTERVAL_SECONDS}
                elif not paper_technical_only(time.time()) and not any(v.get("signal")!="WAIT" for v in strategies.values()):
                    STATE["note"]="AI M1: yangi yopilgan sham kutilmoqda"
                STATE["updated"]=utcnow().isoformat()
            await asyncio.to_thread(persist,symbol)
        except Exception as exc:
            print("MARKET_WORKER "+symbol+" "+type(exc).__name__,flush=True)
            STATE["signal"]="WAIT"
            STATE["note"]=("XAU/USD bozori yopiq · tarixiy API limitda" if symbol=="XAU/USD" and not gold_session_open(time.time()) else "Market data / AI: "+("Twelve Data limit · cooldown" if time.monotonic()<MARKET_RETRY_UNTIL else type(exc).__name__))
            STATE["updated"]=utcnow().isoformat()
            STATE["votes"]=[]
            if STATE.get("ai_review",{}).get("status")=="RUNNING":STATE["ai_review"].update(status="ERROR",finished=utcnow().isoformat(),note=type(exc).__name__)
            for setup in STATE.get("strategies",{}).values():
                setup["signal"]="WAIT"
                setup["ai_confirmations"]=0
                setup["ai_votes"]=[]
            cancel_paper_pending(STATE,"Market data / AI xatosi")
            try:
                await asyncio.to_thread(persist,symbol)
            except Exception:
                STORE_OK=False

def claim_explabs_probe(nonce):
    # An explicitly requested test runs at most once per nonce, even after restart.
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_explabs_probe_once (nonce text PRIMARY KEY)")
        return conn.execute("INSERT INTO signalx_explabs_probe_once (nonce) VALUES (%s) ON CONFLICT DO NOTHING RETURNING nonce",(nonce,)).fetchone() is not None

def explabs_probe_model():
    preferred=("gpt-6-luna","deepseek-v4.1-flash","clef")
    free=unique_free()
    return next((m for slug in preferred for m in free if m.removesuffix(":free").split("/")[-1]==slug),
                next((m for m in free if exp_model_key(m) not in ("gpt-6-luna-decisions","gemini-decision-1","clef")),None))

async def run_explabs_probe_once():
    nonce=os.getenv("EXPLABS_PROBE_NONCE","").strip()
    if not nonce or len(nonce)>64:return
    def report(status,**fields):
        # Never log keys, response bodies, prompts, or arbitrary upstream text.
        print("EXPLABS_PROBE "+json.dumps({"status":status,**fields},ensure_ascii=True),flush=True)
    try:
        if not STORE_OK or not await asyncio.to_thread(claim_explabs_probe,nonce):return
        if not EXPLABS or not AI_SETTINGS["free"]:
            report("BLOCKED",reason="missing_key_or_free_disabled");return
        async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
            await refresh_catalog(client,force=True)
            model=explabs_probe_model()
            q=await refresh_free_quota(client,force=True)
            if not model or not q.get("available") or q.get("remaining",0)<8192:
                report("BLOCKED",reason="free_model_or_quota_unverified",quota_available=bool(q.get("available")));return
            r=await client.post("https://api.experientiallabs.ai/v1/chat/completions",headers={"Authorization":"Bearer "+EXPLABS},json={"model":model,"messages":[{"role":"user","content":"Reply with OK."}],"max_tokens":32},timeout=15)
            if r.status_code==200:
                body=r.json()
                answer=body["choices"][0]["message"]["content"]
                report("ONLINE" if isinstance(answer,str) and answer.strip() else "EMPTY",model=model,http_status=200,remaining_before=q["remaining"])
            else:
                code=""
                try:
                    raw=r.json().get("error",{}).get("code","")
                    if isinstance(raw,str) and len(raw)<80 and all(c.isalnum() or c in "_-" for c in raw):code=raw
                except Exception:pass
                COOLDOWN[model]=time.time()+300
                report("LIMITED" if r.status_code==429 else "OFFLINE",model=model,http_status=r.status_code,error_code=code,remaining_before=q["remaining"])
    except Exception as exc:
        report("ERROR",reason=type(exc).__name__)

async def run_external_probe_once():
    nonce=os.getenv("EXTERNAL_PROBE_NONCE","").strip()
    pid=os.getenv("EXTERNAL_PROBE_PROVIDER","").strip()
    if not nonce or len(nonce)>64 or pid not in pro_pilot.SUPPORTED:return
    def report(status,**fields):
        print("EXTERNAL_PROBE "+json.dumps({"provider":pid,"status":status,**fields},ensure_ascii=True),flush=True)
    try:
        if not STORE_OK or not await asyncio.to_thread(claim_explabs_probe,"external:"+nonce):return
        row=next((p for p in pro_pilot.providers() if p["id"]==pid),None)
        if not AI_SETTINGS["free"] or not row or not row["enabled"]:
            report("BLOCKED",reason="free_policy_or_disabled");return
        block=pro_pilot.route_block(pid)
        if block:
            report("BLOCKED",reason=block);return
        async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
            raw=await pro_pilot.external_raw(client,pid,[{"role":"user","content":"Reply with OK only."}],max_tokens=256)
        result=pro_pilot.RESULTS.get(pid,{})
        result={"model":raw["model"] if raw else result.get("model") or row["model"],"status":"ONLINE" if raw else result.get("status","UNAVAILABLE"),"http_status":200 if raw else result.get("http_status"),"reason":result.get("reason"),"checked_at":utcnow().isoformat()}
        pro_pilot.PROBE_HISTORY[pid]=result
        if pid in pro_pilot.RESULTS:pro_pilot.RESULTS[pid].update(checked_at=result["checked_at"])
        try:await asyncio.to_thread(persist_probe_result,pid,result["model"],result)
        except Exception:pass
        report(result["status"],model=result["model"],http_status=result["http_status"],reason=result["reason"])
    except Exception as exc:
        report("ERROR",reason=type(exc).__name__)

def init_probe_history():
    with psycopg.connect(db_url(),connect_timeout=5) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS signalx_model_probe_history
          (provider text NOT NULL,model text NOT NULL,result jsonb NOT NULL,PRIMARY KEY(provider,model))""")
        rows=conn.execute("SELECT provider,model,result FROM signalx_model_probe_history").fetchall()
    for provider,model,result in rows:
        if provider=="experiential":EXPLABS_PROBE_HISTORY[model]=result
        else:
            old=pro_pilot.PROBE_HISTORY.get(provider,{})
            if result.get("checked_at","")>=old.get("checked_at",""):pro_pilot.PROBE_HISTORY[provider]=result

def persist_probe_result(provider,model,result):
    with psycopg.connect(db_url(),connect_timeout=4) as conn:
        conn.execute("""INSERT INTO signalx_model_probe_history(provider,model,result) VALUES (%s,%s,%s::jsonb)
          ON CONFLICT(provider,model) DO UPDATE SET result=excluded.result""",(provider,model,json.dumps(result,ensure_ascii=True)))

async def run_all_free_probes_once():
    global EXPLABS_RETRY_UNTIL
    nonce=os.getenv("ALL_FREE_PROBE_NONCE","").strip()
    if not nonce or len(nonce)>64:return
    if not STORE_OK or not AI_SETTINGS["free"]:
        print("BATCH_MODEL_PROBE blocked: database or free AI disabled",flush=True);return
    try:
        if not await asyncio.to_thread(claim_explabs_probe,"batch:"+nonce):return
    except Exception as exc:
        print("BATCH_MODEL_PROBE claim error "+type(exc).__name__,flush=True);return
    # Preserve owner switches during probes.
    deadline=time.monotonic()+180
    async def report(provider,model,status,http_status=None,reason=None):
        result={"model":model,"status":status,"http_status":http_status,"reason":reason,"checked_at":utcnow().isoformat()}
        print("BATCH_MODEL_PROBE "+json.dumps({"provider":provider,**result},ensure_ascii=True),flush=True)
        if provider=="experiential":EXPLABS_PROBE_HISTORY[model]=result
        else:
            pro_pilot.PROBE_HISTORY[provider]=result
            if provider in pro_pilot.RESULTS:pro_pilot.RESULTS[provider].update(checked_at=result["checked_at"])
        try:await asyncio.to_thread(persist_probe_result,provider,model,result)
        except Exception:pass
    async def external_lane(rows):
        async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
            for row in rows:
                if not row["enabled"]:continue
                pid=row["id"];model=row["model"]
                wait=max(0,pro_pilot.NEXT_CALL.get(pro_pilot.provider_lane(pid),0)-time.monotonic())
                if wait and wait<=16 and time.monotonic()+wait<deadline:await asyncio.sleep(wait+.1)
                block=pro_pilot.route_block(pid)
                if block or time.monotonic()+2>=deadline:
                    await report(pid,model,"NOT_TESTED",reason=block or "BATCH_DEADLINE");continue
                try:
                    raw=await asyncio.wait_for(pro_pilot.external_raw(client,pid,[{"role":"user","content":"Reply with OK only."}],max_tokens=512),timeout=min(25,max(1,deadline-time.monotonic())))
                    result=pro_pilot.RESULTS.get(pid,{})
                    await report(pid,model,"ONLINE" if raw else result.get("status","UNAVAILABLE"),200 if raw else result.get("http_status"),None if raw else result.get("reason"))
                except asyncio.TimeoutError:await report(pid,model,"OFFLINE",reason="TIMEOUT")
                except Exception as exc:await report(pid,model,"ERROR",reason=type(exc).__name__)
    async def experiential_models():
        global EXPLABS_RETRY_UNTIL
        if not EXPLABS:return
        async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
            await refresh_catalog(client,force=True)
            models=unique_free()
            print("BATCH_MODEL_CATALOG "+json.dumps({"provider":"experiential","count":len(models),"models":models},ensure_ascii=True),flush=True)
            stopped=None
            for i,model in enumerate(models):
                if stopped or time.monotonic()+12>=deadline:
                    await report("experiential",model,"NOT_TESTED",reason=stopped or "BATCH_DEADLINE");continue
                if i:await asyncio.sleep(7)
                q=await refresh_free_quota(client,force=True)
                if not q.get("available") or q.get("remaining",0)<8192:
                    stopped="FREE_QUOTA_UNVERIFIED_OR_LOW"
                    await report("experiential",model,"NOT_TESTED",reason=stopped);continue
                if EXPLABS_RETRY_UNTIL>time.time():
                    stopped="PROVIDER_COOLDOWN"
                    await report("experiential",model,"NOT_TESTED",reason=stopped);continue
                try:
                    decision=model.removesuffix(":free").split("/")[-1] in ("gpt-6-luna-decisions","gemini-decision-1")
                    url="https://api.experientiallabs.ai/v1/"
                    if decision:
                        request={"model":model,"input":"Choose OK for this connection test.","questions":[{"type":"choice","name":"check","instructions":"Choose OK.","choices":[{"value":"OK"},{"value":"WAIT"}]}]}
                        url+="decisions"
                    else:
                        request={"model":model,"messages":[{"role":"user","content":"Reply with OK only."}],"max_tokens":1024}
                        url+="chat/completions"
                    resp=await client.post(url,headers={"Authorization":"Bearer "+EXPLABS},json=request,timeout=15)
                    code=resp.status_code
                    if code==200:
                        body=resp.json()
                        answer=body.get("answers",[]) if decision else body["choices"][0]["message"].get("content")
                        valid=bool(answer) if decision else isinstance(answer,str) and bool(answer.strip())
                        await report("experiential",model,"ONLINE" if valid else "EMPTY",200)
                        if not valid:COOLDOWN[model]=time.time()+120
                    else:
                        reason=None
                        try:
                            raw=resp.json().get("error",{}).get("code")
                            if isinstance(raw,str) and len(raw)<80 and all(c.isalnum() or c in "_-" for c in raw):reason=raw
                        except Exception:pass
                        COOLDOWN[model]=time.time()+300
                        await report("experiential",model,"LIMITED" if code==429 else "OFFLINE",code,reason)
                        if code in (401,403,429) or reason in FREE_EXHAUSTED:
                            EXPLABS_RETRY_UNTIL=time.time()+300
                            stopped="PROVIDER_LIMIT_OR_AUTH"
                except Exception as exc:
                    COOLDOWN[model]=time.time()+120
                    await report("experiential",model,"ERROR",reason=type(exc).__name__)
    rows=pro_pilot.providers()
    groups=[] if os.getenv("ALL_FREE_PROBE_SCOPE","").strip()=="experiential" else pro_pilot.probe_groups(rows)
    print("BATCH_MODEL_START "+json.dumps({"external_count":sum(map(len,groups)),"nonce":nonce}),flush=True)
    results=await asyncio.gather(experiential_models(),*(external_lane(group) for group in groups),return_exceptions=True)
    for result in results:
        if isinstance(result,BaseException):print("BATCH_MODEL_ERROR "+type(result).__name__,flush=True)
    print("BATCH_MODEL_END "+nonce,flush=True)

def history_archive_save(items):
    if not items:return
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        for (symbol,frame),rows in items.items():
            conn.execute("INSERT INTO signalx_history_archive (symbol,frame,payload) VALUES (%s,%s,%s::jsonb) ON CONFLICT(symbol,frame) DO UPDATE SET payload=excluded.payload",(symbol,frame,json.dumps({"bars":rows},allow_nan=False)))

def historical_page_end(rows,frame):
    # Request an overlap with the oldest retained confirmed bar. No invented candles.
    seconds=TIMEFRAMES[frame][1]
    boundary=dt.datetime.fromtimestamp(rows[0][0]+2*seconds,dt.timezone.utc)
    return boundary.strftime("%Y-%m-%d" if frame=="D1" else "%Y-%m-%dT%H:%M:%S")

def merge_older_page(current,page,limit):
    if not current or not page or page[0][0]>=current[0][0]:return current
    if not ({b[0] for b in current}&{b[0] for b in page}):return current
    # Prefer current provider observations on overlaps, preserve original timestamps.
    return merge_trendline_history(page,current,limit)

async def history_backfill_step():
    global HISTORY_BACKFILL_NEXT,HISTORY_ARCHIVE_NEXT_SAVE
    if not STORE_OK or not READY:return
    now=time.monotonic()
    if now>=HISTORY_ARCHIVE_NEXT_SAVE and HISTORY_ARCHIVE:
        HISTORY_ARCHIVE_NEXT_SAVE=now+900
        try:await asyncio.to_thread(history_archive_save,dict(HISTORY_ARCHIVE))
        except Exception as exc:print("HISTORY_ARCHIVE_SAVE "+type(exc).__name__,flush=True)
    # At most one older-page request per 15 minutes, only with spare time.
    # Normal M1 analysis, market rate limit and 429 cooldown take precedence.
    if now<HISTORY_BACKFILL_NEXT or now<MARKET_RETRY_UNTIL or MARKET_REQUEST_LOCK.locked() or time.time()%60>32:return
    candidates=[(symbol,frame,rows,ANALYSIS_HISTORY_TARGETS[frame]) for (symbol,frame),rows in HISTORY_ARCHIVE.items()
                if analysis_enabled(symbol) and len(rows)>=24 and len(rows)<ANALYSIS_HISTORY_TARGETS[frame] and now>=HISTORY_BACKFILL_RETRY.get((symbol,frame),0)]
    if not candidates:return
    symbol,frame,rows,target=max(candidates,key=lambda x:1-len(x[2])/x[3])
    key=(symbol,frame)
    HISTORY_BACKFILL_NEXT=now+900
    HISTORY_BACKFILL_RETRY[key]=now+600
    try:
        end=historical_page_end(rows,frame)
        async with httpx.AsyncClient(timeout=15) as client:
            page,_=await asyncio.wait_for(native_bars(client,symbol,frame,5000,history_end=end),timeout=22)
        current=HISTORY_ARCHIVE.get(key,rows)
        combined=merge_older_page(current,page,target)
        if len(combined)>len(current):
            HISTORY_ARCHIVE[key]=combined
            if frame=="M5":
                old=BASE_CACHE.get(symbol)
                if old:BASE_CACHE[symbol]=(old[0],merge_trendline_history(combined,old[1],target))
            else:
                cache_key=(symbol,frame,target);old=TF_CACHE.get(cache_key)
                if old:TF_CACHE[cache_key]=(old[0],merge_trendline_history(combined,old[1],target),old[2])
            HISTORY_BACKFILL_RETRY[key]=now+120
        else:HISTORY_BACKFILL_RETRY[key]=now+1800
        await asyncio.to_thread(history_archive_save,{key:HISTORY_ARCHIVE.get(key,current)})
        print("HISTORY_BACKFILL "+json.dumps({"symbol":symbol,"frame":frame,"before":len(current),"after":len(combined),"target":target},separators=(",",":")),flush=True)
    except Exception as exc:
        print("HISTORY_BACKFILL "+symbol+" "+frame+" "+type(exc).__name__,flush=True)

# Smart Diagnostics: free-only probes, no signal or position changes.
DIAG_QUEUE={}
DIAG_ACTIVE=set()
DIAG_LAST={}
DIAG_FAILURES={}
DIAG_AUTO_NEXT=0.0

def exp_diag_result(model,reason=None,status=0,latency_ms=None,retry_after=0):
    global EXPLABS_RETRY_UNTIL
    ok=reason is None
    failures=0 if ok else min(8,DIAG_FAILURES.get(model,0)+1)
    DIAG_FAILURES[model]=failures
    if ok:COOLDOWN.pop(model,None)
    else:
        base=900 if status in (401,403,404) else 300 if status in (402,429) or reason=="FREE_QUOTA_EXHAUSTED" else 120 if reason in ("INVALID_JSON","INVALID_RESPONSE_FORMAT","EMPTY_RESPONSE","INVALID_STRATEGY_RESPONSE") else 60
        delay=max(retry_after,min(3600,base*2**(failures-1)))
        COOLDOWN[model]=max(COOLDOWN.get(model,0),time.time()+delay)
        if status in (401,403,429,402) or reason=="FREE_QUOTA_EXHAUSTED":EXPLABS_RETRY_UNTIL=max(EXPLABS_RETRY_UNTIL,time.time()+delay)
    result={"model":model,"status":"ONLINE" if ok else "LIMITED" if status==429 or reason=="FREE_QUOTA_EXHAUSTED" else "OFFLINE","reason":reason,"checked_at":utcnow().isoformat(),"failures":failures}
    if status:result["http_status"]=status
    if latency_ms is not None:result["latency_ms"]=latency_ms
    EXPLABS_PROBE_HISTORY[model]=result
    return result

def diagnostic_targets():
    targets={(p["id"],p["model"]):p for p in pro_pilot.providers() if p["enabled"]}
    if EXPLABS:
        targets.update({("experiential",r["id"]):r for r in CATALOG["models"] if r["free"] and r["text"] and exp_model_enabled(r["id"])})
    return targets

def diag_block(key):
    provider,model=key
    if not AI_SETTINGS["free"]:return "FREE_OFF"
    if key not in diagnostic_targets():return "OFF_OR_FREE_POLICY"
    if provider=="experiential":
        if LOCK.locked():return "BUSY"
        if max(COOLDOWN.get(model,0),EXPLABS_RETRY_UNTIL)>time.time():return "COOLDOWN"
        if FREE_QUOTA.get("available") and FREE_QUOTA.get("remaining",0)<8192:return "FREE_QUOTA_LOW"
        return None
    return pro_pilot.route_block(provider)

def diag_info(provider,model):
    k=(provider,model)
    return {"queued":k in DIAG_QUEUE,"testing":k in DIAG_ACTIVE,"auto_recovery":True,"test_timeout":45 if provider!="experiential" else 15,"block":diag_block(k)}

async def run_diagnostic(key):
    provider,model=key
    started=time.monotonic();result=None
    if provider=="experiential":
        if LOCK.locked():return
        async with LOCK:
            if not AI_SETTINGS["free"] or key not in diagnostic_targets() or max(COOLDOWN.get(model,0),EXPLABS_RETRY_UNTIL)>time.time():return
            async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
                q=await refresh_free_quota(client,force=True)
                if not q.get("available") or q.get("remaining",0)<8192:return
                status=0
                try:
                    decision=exp_model_key(model) in ("gpt-6-luna-decisions","gemini-decision-1")
                    request={"model":model,"input":"Choose OK.","questions":[{"type":"choice","name":"check","instructions":"Choose OK.","choices":[{"value":"OK"},{"value":"WAIT"}]}]} if decision else {"model":model,"messages":[{"role":"user","content":"Reply with OK only."}],"max_tokens":512}
                    r=await client.post("https://api.experientiallabs.ai/v1/"+("decisions" if decision else "chat/completions"),headers={"Authorization":"Bearer "+EXPLABS},json=request,timeout=15)
                    status=r.status_code
                    if status!=200:result=exp_diag_result(model,pro_pilot.diagnostic_reason(status),status,round((time.monotonic()-started)*1000),pro_pilot.retry_after_seconds(r))
                    else:
                        body=r.json()
                        answer=body.get("answers",[]) if decision else body["choices"][0]["message"]["content"]
                        if isinstance(answer,list) and not decision:answer="".join(x.get("text","") for x in answer if isinstance(x,dict) and isinstance(x.get("text"),str))
                        valid=any(isinstance(x,dict) and x.get("name")=="check" and x.get("choice") in ("OK","WAIT") for x in answer) if decision and isinstance(answer,list) else isinstance(answer,str) and bool(answer.strip()) if not decision else False
                        result=exp_diag_result(model,None if valid else "EMPTY_RESPONSE",status,round((time.monotonic()-started)*1000))
                except Exception as exc:result=exp_diag_result(model,pro_pilot.diagnostic_reason(status,exc),status,round((time.monotonic()-started)*1000))
    else:
        if diag_block(key):return
        async with httpx.AsyncClient(timeout=45,follow_redirects=False) as client:
            try:await asyncio.wait_for(pro_pilot.external_raw(client,provider,[{"role":"user","content":"Reply with OK only."}],max_tokens=512,timeout=45),timeout=45)
            except asyncio.TimeoutError:pass
        result=pro_pilot.RESULTS.get(provider)
        if result:pro_pilot.PROBE_HISTORY[provider]=dict(result)
    if result and STORE_OK:
        try:await asyncio.to_thread(persist_probe_result,provider,result.get("model") or model,result)
        except Exception:pass

async def diagnostic_worker():
    global DIAG_AUTO_NEXT
    while True:
        try:
            if STORE_OK and AI_SETTINGS["free"]:
                targets=diagnostic_targets();now=time.monotonic()
                for key in list(DIAG_QUEUE):
                    if key not in targets or now-DIAG_QUEUE[key]>7200:DIAG_QUEUE.pop(key,None)
                ready=[k for k in DIAG_QUEUE if not diag_block(k) and now-DIAG_LAST.get(k,-1e9)>=60]
                if not ready and now>=DIAG_AUTO_NEXT:
                    for key in targets:
                        provider,model=key
                        last=EXPLABS_PROBE_HISTORY.get(model,{}) if provider=="experiential" else pro_pilot.last_test_for(provider,model) or {}
                        if last.get("status") in ("OFFLINE","LIMITED","ERROR","EMPTY","UNAVAILABLE","BLOCKED_FREE_POLICY","APPROVAL_REQUIRED") and not diag_block(key) and now-DIAG_LAST.get(key,-1e9)>=600:ready.append(key)
                    ready.sort(key=lambda k:DIAG_LAST.get(k,0))
                if ready:
                    key=ready[0]
                    DIAG_QUEUE.pop(key,None);DIAG_ACTIVE.add(key);DIAG_LAST[key]=now
                    DIAG_AUTO_NEXT=now+90
                    try:await run_diagnostic(key)
                    finally:DIAG_ACTIVE.discard(key)
        except asyncio.CancelledError:raise
        except Exception as exc:print("SMART_DIAGNOSTICS "+type(exc).__name__,flush=True)
        await asyncio.sleep(5)

async def worker():
    async with LOCK:
        if any(analysis_controls().values()):
            await run_explabs_probe_once()
            await run_external_probe_once()
            await run_all_free_probes_once()
    while True:
        if EXPLABS:
            async with httpx.AsyncClient(timeout=15) as client:
                await refresh_catalog(client)
        if READY and STORE_OK:
            for symbol in SYMBOLS:
                await tick(symbol)
            await history_backfill_step()
        if EXPLABS:
            async with httpx.AsyncClient(timeout=12) as client:
                await refresh_free_quota(client)
        await asyncio.sleep(10)

# Shared real-market stream. Live preview is read-only; confirmed signals and paper execution still require closed candles.
LIVE_QUOTES={}
LIVE_SECONDS={s:{} for s in SYMBOLS}
LIVE_MINUTES={s:{} for s in SYMBOLS}
LIVE_STATUS={s:"CONNECTING" for s in SYMBOLS}
LIVE_METRICS={s:{} for s in SYMBOLS}

def observe_live_tick(symbol,quote,now):
    # Observe accepted provider ticks only; diagnostics never modify the feed.
    m=LIVE_METRICS[symbol];t=quote["timestamp"];p=quote["price"]
    old_t=m.get("last_timestamp");old_p=m.get("last_price")
    m["accepted"]=m.get("accepted",0)+1
    age=max(0,now-t)
    if age<=30:m["fresh"]=m.get("fresh",0)+1
    else:m["stale"]=m.get("stale",0)+1
    if old_t is None or t>old_t:
        m["advances"]=m.get("advances",0)+1
        if old_t is not None:m["max_gap"]=max(m.get("max_gap",0),t-old_t)
    if old_p is not None and p!=old_p:m["price_changes"]=m.get("price_changes",0)+1
    m["last_timestamp"]=t;m["last_price"]=p

def live_health_window(now,elapsed):
    result={}
    for symbol,m in LIVE_METRICS.items():
        q=LIVE_QUOTES.get(symbol)
        age=round(max(0,now-q["timestamp"]),2) if q else None
        state=live_feed_status(symbol,q,now)
        result[symbol]={"status":state,"window_seconds":round(elapsed,1),
            "accepted_ticks":m.get("accepted",0),"fresh_ticks":m.get("fresh",0),
            "stale_ticks":m.get("stale",0),"timestamp_advances":m.get("advances",0),
            "price_changes":m.get("price_changes",0),"last_tick_age_seconds":age,
            "max_provider_gap_seconds":m.get("max_gap",0),
            "last_tick_timestamp":q["timestamp"] if q else None,
            "arrival_age_seconds":round(max(0,now-q.get("received_at",q["timestamp"])),2) if q else None,
            "minute_precision":bool(q and q.get("minute_precision"))}
        for key in ("accepted","fresh","stale","advances","price_changes","max_gap"):m[key]=0
    return result

async def live_health_worker():
    previous=time.monotonic()
    while True:
        await asyncio.sleep(30)
        current=time.monotonic()
        print("LIVE_CHART_HEALTH "+json.dumps(live_health_window(time.time(),current-previous),separators=(",",":")),flush=True)
        previous=current

def live_provider(symbol):
    return "twelve"


def record_live_second(symbol,price,now,provider):
    # Arrival-time OHLC only: no invented ticks or filled gaps. Independent of analysis.
    sec=int(now)
    state=LIVE_SECONDS[symbol]
    if state.get("provider")!=provider:
        state.clear();state["provider"]=provider;state["bars"]={}
    bars=state["bars"]
    if sec in bars:
        b=bars[sec];b[2]=max(b[2],price);b[3]=min(b[3],price);b[4]=price
    else:bars[sec]=[sec,price,price,price,price]
    for t in list(bars):
        if t<sec-179:del bars[t]

def live_second_history(symbol,now):
    state=LIVE_SECONDS.get(symbol,{})
    if state.get("provider")!=live_provider(symbol):return []
    return [b for t,b in sorted(state.get("bars",{}).items()) if int(now)-179<=t<=int(now)]

def record_live_tick(event,now):
    if event.get("event")!="price":return False
    symbol=event.get("symbol")
    if symbol not in LIVE_MINUTES:return False
    provider=event.get("provider","twelve")
    if provider!=live_provider(symbol):return False
    try:t=int(event["timestamp"]);p=float(event["price"])
    except (ValueError,KeyError,TypeError,OverflowError):return False
    if not math.isfinite(p) or p<=0 or t>now+5 or t<now-86400:return False
    if symbol=="XAU/USD" and not gold_session_open(t):return False
    prev=LIVE_QUOTES.get(symbol)
    if prev and prev.get("provider","twelve")!=provider:
        LIVE_MINUTES[symbol].clear();LIVE_METRICS[symbol].clear();prev=None
    if prev and t<prev["timestamp"]:return False
    # The provider sometimes emits different prices at the same minute
    # timestamp. Preserve that timestamp; never replace it with server time.
    changed=not prev or t>prev["timestamp"] or p!=prev["price"]
    minute_evidence=provider=="twelve" and t%60==0 and bool(prev) and prev["timestamp"]%60==0 and (
        (t==prev["timestamp"] and p!=prev["price"]) or
        (prev.get("minute_precision",False) and (t==prev["timestamp"] or t-prev["timestamp"]==60)))
    LIVE_QUOTES[symbol]={"price":p,"timestamp":t,"received_at":now,"provider":provider,
        "last_change_at":now if changed else prev.get("last_change_at",now),
        "minute_precision":minute_evidence}
    LIVE_STATUS[symbol]="STREAMING"
    record_live_second(symbol,p,now,provider)
    minute=t//60*60;bins=LIVE_MINUTES[symbol]
    if minute in bins:
        b=bins[minute];b[2]=max(b[2],p);b[3]=min(b[3],p);b[4]=p
    else:bins[minute]=[minute,p,p,p,p]
    for k in list(bins):
        if k<minute-172800:del bins[k]
    return True

def live_feed_status(symbol,q,now):
    state=LIVE_STATUS.get(symbol,"CONNECTING")
    if symbol=="XAU/USD" and not gold_session_open(now):return "MARKET_CLOSED"
    if q and q.get("provider","twelve")!=live_provider(symbol):return "CONNECTING"
    if state!="STREAMING" or not q:return state
    age=max(0,now-q["timestamp"])
    arrival_age=max(0,now-q.get("received_at",q["timestamp"]))
    if arrival_age>10:return "DELAYED"
    if q.get("minute_precision"):
        # Fresh messages with changing prices and minute-granularity timestamps.
        # This is streaming, not proof of exchange-level real-time latency.
        if age<=65 and now-q.get("last_change_at",q["timestamp"])<=10:return "STREAMING_MINUTE"
        return "DELAYED"
    return "LIVE" if age<=30 else "DELAYED"

def live_execution_ready(symbol,now):
    # Paper entries require a current second-precision provider timestamp.
    # Minute-granularity streams are display-only; never substitute arrival time.
    q=LIVE_QUOTES.get(symbol)
    return bool(q and live_feed_status(symbol,q,now)=="LIVE" and not q.get("minute_precision") and q["timestamp"]%60!=0 and 0<=now-q["timestamp"]<=5 and 0<=now-q.get("received_at",q["timestamp"])<=5)

def paper_feed_ready(symbol,now):
    # Paper-only execution may use the observed minute-labelled stream.
    # Do not label it verified second-precision data or use it for real orders.
    q=LIVE_QUOTES.get(symbol)
    if not q:return False
    status=live_feed_status(symbol,q,now)
    return status in ("LIVE","STREAMING_MINUTE") and 0<=now-q.get("received_at",q["timestamp"])<=10 and 0<=now-q["timestamp"]<=65

def live_chart_snapshot(symbol,frame,feed,now):
    result={"symbol":symbol,"timeframe":frame,"source":"Twelve Data","refresh_ms":1000,"server_time":int(now),"status":LIVE_STATUS.get(symbol,"CONNECTING"),"price":None,"timestamp":None,"forming":None,"ends_at":None}
    if symbol=="XAU/USD" and not gold_session_open(now):
        result["status"]="MARKET_CLOSED";return result
    q=LIVE_QUOTES.get(symbol)
    if not q:return result
    if q.get("provider","twelve")!=live_provider(symbol):
        result["status"]="CONNECTING";return result
    status=live_feed_status(symbol,q,now)
    result.update(status=status,timestamp=q["timestamp"],provider_age_seconds=round(max(0,now-q["timestamp"]),1),
                  arrival_age_seconds=round(max(0,now-q.get("received_at",q["timestamp"])),1))
    if status not in ("LIVE","STREAMING_MINUTE"):return result
    result.update(price=q["price"])
    rows=feed.get("bars",[]);closed=feed.get("close")
    sec=TIMEFRAMES[frame][1]
    if not rows or not closed or sec>86400:return result
    if q["timestamp"]<closed:return result
    # Use the last official candle's time grid; do not fabricate skipped bars.
    origin=rows[-1][0];start=origin+((q["timestamp"]-origin)//sec)*sec
    if start<closed or start<=origin or not start<=now<start+sec:return result
    bins=LIVE_MINUTES[symbol]
    obs=[bins[k] for k in sorted(bins) if start<=k<start+sec]
    if not obs:return result
    result.update(forming=[start,obs[0][1],max(b[2] for b in obs),min(b[3] for b in obs),obs[-1][4]],ends_at=start+sec,partial=True,missing_bars=max(0,(start-closed)//sec) if symbol!="XAU/USD" else 0)
    return result

async def live_quote_worker():
    if not MARKET:
        for s in SYMBOLS:
            if live_provider(s)=="twelve":LIVE_STATUS[s]="UNAVAILABLE"
        return
    delay=5
    while True:
        try:
            for s in SYMBOLS:
                if live_provider(s)=="twelve":LIVE_STATUS[s]="CONNECTING"
            async with connect("wss://ws.twelvedata.com/v1/quotes/price",additional_headers={"X-TD-APIKEY":MARKET},open_timeout=12,close_timeout=3,ping_interval=20,max_size=262144) as ws:
                await ws.send(json.dumps({"action":"subscribe","params":{"symbols":",".join(SYMBOLS)}}))
                deadline=time.monotonic()+10
                subscribed=False;seen_ticks=set()
                while True:
                    wait=max(.1,deadline-time.monotonic())
                    try:raw=await asyncio.wait_for(ws.recv(),timeout=wait)
                    except asyncio.TimeoutError:
                        await ws.send('{"action":"heartbeat"}');deadline=time.monotonic()+10;continue
                    event=json.loads(raw)
                    if not isinstance(event,dict):continue
                    if event.get("event")=="subscribe-status":
                        success={x.get("symbol") for x in event.get("success",[]) if isinstance(x,dict)}
                        for symbol in SYMBOLS:
                            if live_provider(symbol)=="twelve":LIVE_STATUS[symbol]="WAITING_TICK" if symbol in success else "UNAVAILABLE"
                        print("LIVE_CHART_SUBSCRIBE "+json.dumps({s:LIVE_STATUS[s] for s in SYMBOLS}),flush=True)
                        subscribed=bool(success)
                        if not subscribed:
                            delay=300;break
                    if record_live_tick(event,time.time()):
                        sym=event['symbol']
                        observe_live_tick(sym,LIVE_QUOTES[sym],time.time())
                        if sym not in seen_ticks and time.time()-LIVE_QUOTES[sym]['timestamp']<=30:
                            seen_ticks.add(sym);print('LIVE_CHART_FIRST_FRESH_TICK '+sym,flush=True)
                        if not subscribed:subscribed=True
                        delay=5
                    if time.monotonic()>=deadline:
                        await ws.send('{"action":"heartbeat"}');deadline=time.monotonic()+10
        except asyncio.CancelledError:raise
        except Exception as exc:
            # Never log provider messages/URLs containing credentials.
            print("LIVE_CHART_STREAM "+type(exc).__name__,flush=True)
            for s in SYMBOLS:
                if live_provider(s)=="twelve":LIVE_STATUS[s]="RECONNECTING"
            delay=min(300,max(10,delay*2))
        await asyncio.sleep(delay)

LIVE_PRICE_LEVELS={"entry","sl","tp1","tp2","tp3","ema20","ema50","ema200","support","resistance","sweep_price","mss","fvg_low","fvg_high","ob_low","ob_high","ote_low","ote_high","confluence_low","confluence_high","trendline_now","breakout_level","swing_start","swing_end"}
LIVE_ZONE_PAIRS=(("fvg_low","fvg_high"),("ob_low","ob_high"),("ote_low","ote_high"),("confluence_low","confluence_high"))

def live_preview(symbol,price,stamp):
    # Local arithmetic only. No LLM call, REST market request, trade, or signal mutation.
    if not analysis_enabled(symbol) or not isinstance(price,(int,float)) or not math.isfinite(price):return {}
    output={}
    for key,setup in STATES[symbol].get("strategies",{}).items():
        if key not in STRATEGIES or not isinstance(setup,dict):continue
        levels=setup.get("levels") or {}
        if not isinstance(levels,dict):continue
        values={k:v for k,v in levels.items() if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0 and (k in LIVE_PRICE_LEVELS or k.startswith("fib_") and k[4:].replace(".","",1).isdigit())}
        if not values:continue
        # Extrapolate confirmed trendline geometry at the actual provider timestamp.
        a,b=levels.get("anchor1_time"),levels.get("anchor2_time")
        x,y=levels.get("anchor1_price"),levels.get("anchor2_price")
        if key=="trendline" and all(isinstance(v,(int,float)) and math.isfinite(v) for v in (a,b,x,y,stamp)) and b>a:
            projected=y+(y-x)*(stamp-b)/(b-a)
            if math.isfinite(projected) and projected>0:values["trendline_now"]=projected
        nearest=min(values,key=lambda k:abs(price-values[k]))
        zones=[]
        for lo,hi in LIVE_ZONE_PAIRS:
            if lo in values and hi in values and values[lo]<=values[hi] and values[lo]<=price<=values[hi]:zones.append(lo.replace("_low","")+" zone")
        output[key]={"timeframe":setup.get("timeframe"),"candle_close":setup.get("candle_close"),"nearest":nearest,"level":values[nearest],"distance":round(price-values[nearest],4),"inside_zones":zones,"provisional":True}
    return output

from shokhprint_bot import CustomerWebhook, format_quote

def shokhprint_valid_answer(raw):
    if not isinstance(raw, str) or not raw.strip():
        return False
    try:
        return bool(format_quote(raw).strip())
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return False

def shokhprint_local_answer(messages):
    """Conservative offline quotes for common shop services; no guessed file page counts."""
    import re
    text = str(messages[-1].get("content", "")).lower().strip()
    text = re.sub(r"[’‘ʻʼ]", "'", text)
    ru = any("а" <= c <= "я" or c == "ё" for c in text)
    def say(uz, russian): return russian if ru else uz
    def response(reply="", items=None, options=None):
        return json.dumps({"reply":reply,"items":items or [],"options":options or []},ensure_ascii=False)
    def has(*words): return any(w in text for w in words)
    def quote(ids, qty=1):
        return response(items=[{"id":ids[0],"qty":qty}]) if len(ids)==1 else response(options=ids)
    if re.fullmatch(r"(?:assalomu alaykum|assalom alaykum|salom|assalom|здравствуйте|привет|добрый день)[!?. ]*",text):
        return response(say("Va alaykum assalom! Qanday xizmat kerak?","Здравствуйте! Чем могу помочь?"))
    if re.fullmatch(r"(?:rahmat|raxmat|tashakkur|спасибо|благодарю)[!?. ]*",text):
        return response(say("Arzimaydi!","Пожалуйста!"))
    if has("telefon","raqam","контакт","телефон") and not has("foto","rasm"):
        return response("Telefon: +998 95 024 00 45. Telegram: @exprintuz.")
    formats=list(dict.fromkeys(re.findall(r"\b[аa]\s*([1-5])\b",text)))
    pages=re.findall(r"\b(\d{1,6})\s*(bet|sahifa|varoq|varaq|list|страниц\w*|лист\w*)\b",text)
    copies=re.findall(r"\b(\d{1,5})\s*(?:dona|nusxa|ta\s+kitob|ta\s+nusxa|экземпляр\w*|шт\.?)\b",text)
    qtys=[int(v) for v in copies]+[int(v) for v,u in pages]
    qty=qtys[0] if len(qtys)==1 and 1<=qtys[0]<=100000 else 1
    printing=has("chiqar","bosma","chop","print","raspechat","pechat","печать","распечат")
    booklet=has("kitob","brosh","брош","книж","буклет")
    binding=has("pereplyot","tikish","tikib","tikish","перепл")
    no_binding=has("pereplyotsiz","tikmasdan","без перепл")
    if "5" in formats and (booklet or printing):
        if len(pages)==1 and len(copies)<=1:
            n,unit=pages[0]; n=int(n)
            count=int(copies[0]) if copies else 1
            if 1<=n<=100000 and 1<=count<=10000:
                return response(items=[{"id":"a5_sheets" if unit=="list" or unit.startswith("лист") else "a5_booklet","qty":n,"copies":count,"binding":not no_binding}])
        return response(say("A5 bosma: 1–10 list 1 000 so‘mdan, 11 listdan boshlab 800 so‘mdan. Pereplyot 5 000 so‘m. Nechta bet bor?","A5: 1–10 листов по 1 000 сум, от 11 листов по 800 сум. Переплёт 5 000 сум. Сколько страниц?"))
    # Multiple unrelated services or multiple counts need clarification, not an invented total.
    intents=[]
    if has("kser","xerox","kopiya","nusxa olish","ксер","копия","копии"): intents.append("copy")
    if has("lamin","ламин"): intents.append("lam")
    if has("skaner","skan","скан"): intents.append("scan")
    if has("3x4","3×4","3х4","3*4"): intents.append("photo")
    if has("referat","реферат"): intents.append("referat")
    if has("taklifnoma","приглас"): intents.append("invite")
    if has("mygov","my.gov","may.gov"): intents.append("mygov")
    if binding and not no_binding: intents.append("bind")
    if printing: intents.append("print")
    if len(intents)>1:
        return response(say("Qaysi xizmatni hisoblaymiz: "+", ".join(intents)+"?","Какую услугу рассчитать: "+", ".join(intents)+"?"))
    if len(intents)==1:
        service=intents[0]
        if len(qtys)>1 and service!="photo":
            return response(say("Aniq hisob uchun jami dona yoki bet sonini yozing.","Укажите общее количество листов или экземпляров."))
        if service=="copy":
            if has("optom","ulgurji","ko'p miqdor","оптом"):
                return quote(["copy_bulk"],qty)
            return quote(["copy"],qty)
        if service=="lam":
            return quote(["lam_a"+x for x in formats if x in ("3","4")] or ["lam_a4","lam_a3"],qty)
        if service=="scan":
            return quote(["scan_a"+x for x in formats if x in ("3","4")] or ["scan_a4","scan_a3"],qty)
        if service=="photo":
            n=re.search(r"\b(8|16)\s*(?:dona|ta|шт\.?)\b",text)
            return quote(["photo"+n.group(1)] if n else ["photo8","photo16"])
        if service=="referat": return quote(["referat"],qty)
        if service=="mygov": return quote(["mygov"],qty)
        if service=="bind":
            if has("qattiq","твёрд","тверд"): return quote(["hardcover"],int(copies[0]) if len(copies)==1 and 1<=int(copies[0])<=100000 else 1)
            return quote(["bind_a"+x for x in formats if x in ("3","4","5")] or ["bind_a5","bind_a4","bind_a3"],int(copies[0]) if len(copies)==1 and 1<=int(copies[0])<=100000 else 1)
        if service=="invite":
            n=re.search(r"(?:model|variant|модель|вариант)\s*[-№]?\s*(\d{1,2})\b",text)
            if n and 1<=int(n.group(1))<=24: return quote(["invite"+str(int(n.group(1)))],qty)
            return response(say("Taklifnoma narxi modelga bog‘liq. Katalogdan model raqamini tanlang: https://exprintuz.netlify.app","Цена приглашения зависит от модели: https://exprintuz.netlify.app"))
        if service=="print":
            if not formats or formats==["4"]:
                if has("300g","300 g","300гр"): return quote(["a4_300"],qty)
                if has("160g","160 g","160гр"): return quote(["a4_160"],qty)
                if has("glyans","глянц"): return quote(["a4_160","a4_300"])
                return quote(["print"],qty)
            ids=[]
            for n in formats:
                if n=="3": ids.extend(["a3_gloss"] if has("glyans","глянц") else ["a3_plain","a3_gloss"])
                if n=="2": ids.extend(["a2_gloss"] if has("glyans","глянц") else ["a2_plain","a2_gloss"])
                if n=="1": ids.extend(["a1_vatman"] if has("vatman","ватман") else ["a1_gloss"] if has("glyans","глянц") else ["a1_plain","a1_gloss"])
                if n=="4": ids.append("print")
            if ids:return quote(ids,qty)
    if has("dizayn","design","дизайн","banner","баннер","vizitka","flayer"):
        return response(say("Dizayn va banner narxi ish turiga qarab kelishiladi. Qanday dizayn kerak?","Стоимость дизайна и баннера зависит от работы. Какой дизайн нужен?"))
    return response(say("Xizmatlarimiz: 3×4 foto, raspechatka, kserokopiya, laminatsiya, skaner, pereplyot va referat. Qaysi biri kerak?","Услуги: фото 3×4, распечатка, копии, ламинация, сканирование, переплёт и рефераты. Какая услуга нужна?"))

async def shokhprint_explabs(client,messages):
    if not EXPLABS or not AI_SETTINGS["free"] or EXPLABS_RETRY_UNTIL > time.time():
        return None
    await refresh_catalog(client)
    pool = [m for m in unique_free() if m.endswith(":free") and COOLDOWN.get(m, 0) <= time.time() and m.removesuffix(":free").split("/")[-1] not in ("gpt-6-luna-decisions", "gemini-decision-1")]
    pool.sort(key=lambda m: ("reason" in m.lower() or "deepseek" in m.lower(), m))
    reserve = len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) + 8192
    for model in pool[:2]:
        q = await refresh_free_quota(client, force=True)
        if not q.get("available") or q.get("remaining", 0) < reserve:
            return None
        try:
            r = await client.post("https://api.experientiallabs.ai/v1/chat/completions", headers={"Authorization": "Bearer " + EXPLABS}, json={"model": model, "messages": messages, "max_tokens": 600}, timeout=6)
            if r.status_code in (401, 402, 403, 429):
                print("SHOKHPRINT_BOT: explabs HTTP "+str(r.status_code),flush=True)
                return None
            if r.status_code == 200:
                answer = r.json()["choices"][0]["message"]["content"]
                if shokhprint_valid_answer(answer):
                    return answer
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            continue
    return None

async def shokhprint_answer(messages):
    # Keep all provider attempts inside the webhook's 28-second deadline.
    if AI_SETTINGS["free"]:
        deadline=time.monotonic()+25
        async with httpx.AsyncClient(timeout=6) as client:
            try:
                answer=await asyncio.wait_for(shokhprint_explabs(client,messages),timeout=7)
                if shokhprint_valid_answer(answer):
                    print("SHOKHPRINT_BOT: reply provider=experiential",flush=True)
                    return answer
                print("SHOKHPRINT_BOT: experiential no eligible valid reply",flush=True)
            except Exception as exc:
                print("SHOKHPRINT_BOT: experiential unavailable ("+type(exc).__name__+")",flush=True)
            for pid in ("openrouter","zai","seek100"):
                remaining=deadline-time.monotonic()
                if remaining<1:break
                row=next((p for p in pro_pilot.providers() if p["id"]==pid),{})
                block=pro_pilot.route_block(pid)
                if row.get("status")!="READY" or block:
                    print("SHOKHPRINT_BOT: provider="+pid+" skipped="+str(block or row.get("status","UNKNOWN")),flush=True)
                    continue
                try:
                    raw=await asyncio.wait_for(pro_pilot.external_raw(client,pid,messages,max_tokens=1200,timeout=5),timeout=min(6,remaining))
                    answer=raw.get("text") if isinstance(raw,dict) else None
                    if shokhprint_valid_answer(answer):
                        print("SHOKHPRINT_BOT: reply provider="+pid,flush=True)
                        return answer
                    result=pro_pilot.RESULTS.get(pid,{})
                    print("SHOKHPRINT_BOT: provider="+pid+" result="+str(result.get("reason","INVALID_QUOTE" if raw else result.get("status","NO_REPLY")))+" http="+str(result.get("http_status","-")),flush=True)
                except Exception as exc:
                    print("SHOKHPRINT_BOT: provider unavailable="+pid+" ("+type(exc).__name__+")",flush=True)
    print("SHOKHPRINT_BOT: reply provider=local_tariff",flush=True)
    return shokhprint_local_answer(messages)


async def monitor_telegram(bot):
    if not bot.enabled:return
    async def inspect_hook():
        async with httpx.AsyncClient(timeout=10) as client:
            info=await bot.telegram(client,"getWebhookInfo",{})
        target="matched" if info.get("url")==bot.url else ("other" if info.get("url") else "empty")
        pending=int(info.get("pending_update_count",0))
        age=int(time.time())-int(info.get("last_error_date",0))
        err=info.get("last_error_message","").lower()
        reason=next((v for v in ("timeout","timed out","refused","403","404","503","502","500","ssl","connection reset") if v in err),"other" if err else "none")
        summary=(target,pending,reason,info.get("last_error_date"))
        if summary!=getattr(bot,"hook_summary",None):
            print(f"TG delivery target={target} pending={pending} error={reason} age={age if err else '-'}",flush=True)
            bot.hook_summary=summary
        return target
    try:await asyncio.wait_for(inspect_hook(),3)
    except Exception as exc:print("TG initial check",type(exc).__name__,flush=True)
    await bot.register()
    if not bot.ready:return
    while True:
        try:
            if await inspect_hook()=="empty":
                await bot.register()
        except Exception as exc:
            print("TG check",type(exc).__name__,flush=True)
        await asyncio.sleep(120)

async def initialize_storage():
    try:
        await asyncio.to_thread(init_store)
    except Exception:
        for state in STATES.values():
            state["note"]="Database unavailable"
    if STORE_OK:
        try:await asyncio.to_thread(init_external_usage)
        except Exception:pro_pilot.USAGE_READY=False
        try:await asyncio.to_thread(init_probe_history)
        except Exception:pass
    # Analysis-only product: no new paper orders, even after a saved setting is restored.
    AUTO_SETTINGS.update(enabled=False,strategies={k:False for k in AUTO_SETTINGS["strategies"]})

async def start_alerts_after_storage(bot):
    await initialize_storage()
    import xau_alerts
    await xau_alerts.run(bot)

@asynccontextmanager
async def lifespan(app):
    app.state.customer_webhook=CustomerWebhook(shokhprint_answer)
    bot=app.state.customer_webhook
    if BOT_ONLY:
        print("SIGNALX_MODE: bot-only; web and analysis disabled",flush=True)
        tasks=[asyncio.create_task(monitor_telegram(bot)),asyncio.create_task(start_alerts_after_storage(bot))]
    else:
        await initialize_storage()
        import xau_alerts
        tasks=[asyncio.create_task(run()) for run in
               (worker,free_catalog_worker,live_quote_worker,live_health_worker,diagnostic_worker)]
        tasks.extend((asyncio.create_task(monitor_telegram(bot)),asyncio.create_task(xau_alerts.run(bot))))
    import sx_links
    tasks.append(asyncio.create_task(sx_links.relay(bot)))
    tasks.append(asyncio.create_task(sx_links.startup_gpt_probe(bot)))
    try:
        yield
    finally:
        pending=[*tasks,*RESEARCH_TASKS.values()]
        for task in pending:task.cancel()
        await asyncio.gather(*pending,return_exceptions=True)

app=FastAPI(title="SignalX AI 2.0",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
LOGIN_HTML="""<!doctype html><html lang="uz"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SignalX AI · Kirish</title><style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:radial-gradient(ellipse at 85% 0%,#93703d44,transparent 45%),radial-gradient(ellipse at 15% 75%,#31577a55,transparent 60%),#070c14;color:#e9eef7;font:15px system-ui,sans-serif}main{width:min(100%,400px);padding:30px;border:1px solid #a1b9d355;border-radius:22px;background:linear-gradient(145deg,#40587266,#172639bb 38%,#0b1422cc 78%,#9a713025);backdrop-filter:blur(22px) saturate(140%);-webkit-backdrop-filter:blur(22px) saturate(140%);box-shadow:inset 0 1px 0 #ffffff33,0 18px 65px #0008}h1{color:#f1ce83;font-size:27px}p{color:#a3b1c4}input,button{width:100%;padding:13px;border-radius:9px;font:inherit;border:1px solid #33435a;margin:7px 0}input{color:white;background:#0b1320}button{background:linear-gradient(145deg,#f5dfa0,#b98a40);color:#111827;font-weight:bold;cursor:pointer;box-shadow:inset 0 1px 0 #fff8,0 4px 20px #d1a25322}#message{min-height:20px;color:#ffb0a8;font-size:13px}</style></head><body><main><h1>SignalX AI</h1><p>Shaxsiy boshqaruv paneliga kirish</p><form id="login"><label for="password">Sayt paroli</label><input id="password" type="password" autocomplete="current-password" minlength="6" required autofocus><button id="submit" type="submit">Kirish</button><p id="message" role="status"></p></form><p style="font-size:12px">Tahlil tizimi · ANALYSIS ONLY</p></main><script>document.getElementById('login').onsubmit=async e=>{e.preventDefault();const b=document.getElementById('submit'),m=document.getElementById('message'),p=document.getElementById('password');b.disabled=true;m.textContent='';try{const r=await fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:p.value})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Kirish muvaffaqiyatsiz.');p.value='';location.replace('/');}catch(e){p.value='';m.textContent=e.message;}finally{b.disabled=false;}};</script></body></html>"""

class LoginBody(BaseModel):
    password:str=Field(max_length=512)

@app.middleware("http")
async def private_site(request:Request,call_next):
    # All application pages and data require an opaque, HttpOnly session.
    # Same-origin checks apply to every mutation, including login/logout.
    path=request.url.path
    if path=="/api/alerts/tradingview" and request.method=="POST":
        import sx_links
        return await sx_links.webhook(request)
    if path=="/bot" and request.method in ("GET","HEAD"):
        ready=request.app.state.customer_webhook.ready
        status=("Telegram ulanishi tayyor." if ready else "Bot ishga tushmoqda. Bir oz kutib, sahifani yangilang.")
        return HTMLResponse('<!doctype html><html lang="uz"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>IAjavob</title><main style="font:18px system-ui;max-width:32em;margin:12vh auto;padding:20px"><h1>IAjavob</h1><p>'+status+'</p><a href="https://t.me/IAjavob_bot">Telegram botni ochish</a></main></html>',headers={"Cache-Control":"no-store"})
    if path=="/shokh" or path.startswith("/shokh/"):
        import shokh
        response=await shokh.handle(request)
        response.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer"})
        return response
    # Only the exact Telegram POST route bypasses browser-session/Origin checks.
    # The endpoint independently authenticates the Telegram secret header.
    if path==CustomerWebhook.path and request.method=="POST":
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        return response
    if BOT_ONLY:
        headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}
        if path in ("/","/login") and request.method in ("GET","HEAD"):
            return HTMLResponse('<!doctype html><html lang="uz"><meta charset="utf-8">'
                                '<title>SignalX PRO</title><h1>SignalX PRO vaqtincha o‘chirilgan</h1></html>',
                                status_code=503,headers=headers)
        return JSONResponse({"detail":"SignalX PRO vaqtincha o‘chirilgan"},status_code=503,headers=headers)
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin=request.headers.get("origin","")
        host=request.headers.get("host","")
        if not host or origin!="https://"+host:
            return JSONResponse({"detail":"Faqat saytning o‘zidan yuborilgan so‘rovlar"},status_code=403,headers={"Cache-Control":"no-store"})
    if path!="/login":
        try:valid=await asyncio.to_thread(session_valid,request.cookies.get(SESSION_COOKIE,""))
        except Exception:
            return JSONResponse({"detail":"Sessiya bazasi vaqtincha mavjud emas"},status_code=503,headers={"Cache-Control":"no-store"})
        if not valid:
            if path=="/" and request.method=="GET":
                return RedirectResponse("/login",status_code=303,headers={"Cache-Control":"no-store"})
            return JSONResponse({"detail":"Saytga kiring"},status_code=401,headers={"Cache-Control":"no-store"})
    response=await call_next(request)
    response.headers["Cache-Control"]="no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="SAMEORIGIN" if path=="/analysis-terminal" else "DENY"
    if path=="/analysis-terminal":response.headers["Content-Security-Policy"]="frame-ancestors 'self'"
    response.headers["Referrer-Policy"]="same-origin"
    return response

@app.post(CustomerWebhook.path)
async def telegram_customer_webhook(request:Request):
    bot=request.app.state.customer_webhook
    if not bot.authorized(request.headers.get("X-Telegram-Bot-Api-Secret-Token","")):
        raise HTTPException(403,"Forbidden")
    if not bot.ready:
        raise HTTPException(503,"Telegram webhook initializing")
    try:
        update=await request.json()
        if not isinstance(update,dict) or type(update.get("update_id")) is not int:
            raise ValueError("Invalid update")
    except (ValueError,TypeError):
        raise HTTPException(400,"Invalid Telegram update")
    try:
        incoming = update.get("business_message") or update.get("message")
        if incoming and incoming.get("date", 0) < bot.active_since:
            return {"ok": True}
        if update.get("message"):
            print("TG direct update received",flush=True)
        import xau_alerts
        if not await xau_alerts.command(bot,update):
            await bot.handle(update)
    except Exception as exc:
        print("SHOKHPRINT_BOT: webhook processing retry ("+type(exc).__name__+")",flush=True)
        raise HTTPException(503,"Telegram update temporarily unavailable")
    return {"ok":True}

@app.get("/login")
def login_page():
    return HTMLResponse(LOGIN_HTML,headers={"Cache-Control":"no-store"})

@app.post("/login")
async def login(body:LoginBody):
    await guard("Bearer "+body.password)
    raw=await asyncio.to_thread(create_session)
    response=JSONResponse({"ok":True})
    response.set_cookie(SESSION_COOKIE,raw,max_age=SESSION_SECONDS,httponly=True,secure=True,samesite="strict",path="/")
    return response

@app.post("/api/logout")
async def logout(request:Request):
    await asyncio.to_thread(revoke_session,request.cookies.get(SESSION_COOKIE,""))
    response=JSONResponse({"ok":True})
    response.delete_cookie(SESSION_COOKIE,path="/",secure=True,httponly=True,samesite="strict")
    return response

@app.get("/")
def home():
    return FileResponse(ROOT/"index.html",headers={"Cache-Control":"no-store, max-age=0"})

@app.get("/analysis-terminal")
def analysis_terminal_page():
    return FileResponse(ROOT/"analysis_terminal.html",headers={"Cache-Control":"no-store, max-age=0"})

CHART_AI_LAST=0.0
CHART_MANUAL_WAITERS=0
class ChartAIInput(BaseModel):
    prompt:str=Field(min_length=1,max_length=32000)
    symbol:str="XAU/USD"
    manual:bool=False
    experiential:bool=True

async def chart_shared_ai(body:ChartAIInput):
    global CHART_AI_LAST, CHART_MANUAL_WAITERS, EXPLABS_RETRY_UNTIL
    if body.symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    if not analysis_enabled(body.symbol):raise HTTPException(409,"Analysis OFF")
    base=BASE_CACHE.get(body.symbol)
    historical=(body.symbol=="XAU/USD" and not gold_session_open(time.time())) or not base or not base[1] or time.time()-(base[1][-1][0]+300)>600
    if historical and not body.manual:
        raise HTTPException(409,"Market closed or stale; historical analysis only")
    # Parent lock serializes token reservation with the main AI engine.
    if not STORE_OK or not AI_SETTINGS["free"] or not ((body.experiential and EXPLABS) or any(p["enabled"] for p in pro_pilot.providers())):
        raise HTTPException(429,"Shared free AI disabled")
    if not body.manual and (CHART_MANUAL_WAITERS or LOCK.locked() or time.monotonic()-CHART_AI_LAST<25):
        raise HTTPException(429,"Automatic AI deferred")
    if body.manual:CHART_MANUAL_WAITERS+=1
    try:
        try:await asyncio.wait_for(LOCK.acquire(),timeout=12 if body.manual else .2)
        except asyncio.TimeoutError:raise HTTPException(429,"Shared AI busy; retry later")
    finally:
        if body.manual:CHART_MANUAL_WAITERS-=1
    try:
        if not analysis_enabled(body.symbol):raise HTTPException(409,"Analysis OFF")
        # Local automatic throttling is not the provider's limit. Manual requests
        # share the quota and provider cooldown, but are not blocked for 25s.
        if not body.manual and time.monotonic()-CHART_AI_LAST<25:raise HTTPException(429,"Automatic AI cooldown")
        if body.manual:
            delay=max(0,5-(time.monotonic()-CHART_AI_LAST))
            if delay:await asyncio.sleep(delay)
        CHART_AI_LAST=time.monotonic()
        async with httpx.AsyncClient(timeout=18) as client:
            messages=[{"role":"system","content":"Respond to the supplied analysis prompt for "+body.symbol+" only. Do not invent market data. No orders or account actions. Return the requested format. "+("For market questions: market closed or feed stale, label data historical and do not issue a fresh trading signal. For greetings, reply normally." if historical else "Use the provided closed candle context.")},{"role":"user","content":body.prompt}]
            deadline=time.monotonic()+28
            async def try_experiential():
                global EXPLABS_RETRY_UNTIL
                if not body.experiential or not EXPLABS or EXPLABS_RETRY_UNTIL>time.time():return None
                model=None
                try:
                    await refresh_catalog(client)
                    pool=[m for m in choose_models(STATES[body.symbol],{}) if m.removesuffix(":free").split("/")[-1] not in ("gpt-6-luna-decisions","gemini-decision-1")]
                    pool.sort(key=lambda m:("deepseek" in m.lower() or "reason" in m.lower(),))
                    q=await refresh_free_quota(client,force=True)
                    if not pool or not q.get("available") or q["remaining"]<len(body.prompt.encode("utf-8"))+8192:return None
                    for model in pool:
                        if not exp_model_enabled(model):continue
                        if deadline-time.monotonic()<3:break
                        try:
                            resp=await client.post("https://api.experientiallabs.ai/v1/chat/completions",headers={"Authorization":"Bearer "+EXPLABS},json={"model":model,"messages":messages,"max_tokens":1800},timeout=min(8,max(1,deadline-time.monotonic())))
                            if resp.status_code==200:
                                answer=resp.json()["choices"][0]["message"]["content"]
                                if isinstance(answer,str) and answer.strip():
                                    exp_diag_result(model,None,200)
                                    return {"text":answer,"model":model,"provider":"experiential","historical":historical}
                            exp_diag_result(model,"EMPTY_RESPONSE" if resp.status_code==200 else pro_pilot.diagnostic_reason(resp.status_code),resp.status_code,retry_after=pro_pilot.retry_after_seconds(resp))
                            if resp.status_code in (401,403,429):
                                EXPLABS_RETRY_UNTIL=max(EXPLABS_RETRY_UNTIL,time.time()+300)
                                break
                        except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError) as exc:
                            exp_diag_result(model,pro_pilot.diagnostic_reason(0,exc))
                            continue
                except asyncio.CancelledError:
                    if model:exp_diag_result(model,"REQUEST_DEADLINE")
                    raise
                except Exception:
                    if model:exp_diag_result(model,"REQUEST_DEADLINE")
                return None
            try:
                primary=await asyncio.wait_for(try_experiential(),timeout=10 if pro_pilot.available_routes(pro_pilot.providers()) else 24)
            except asyncio.TimeoutError:primary=None
            if primary:return primary
            raw=await pro_pilot.first_external(client,messages,max_tokens=1800,max_attempts=4,deadline=deadline)
            if raw:return {**raw,"historical":historical}
            raise HTTPException(503,"No approved free AI provider responded")
    finally:LOCK.release()

@app.get("/api/health")
def health():
    view=autotrade_view()
    return {"ok":True,"mode":"PAPER_ONLY","technical_demo":paper_technical_only(time.time()),"configured":READY,"database_ready":STORE_OK,"auto_enabled":any(view["symbols"].values()),"symbols":list(SYMBOLS),"symbol_auto":view["symbols"],"autotrade":view,"analysis_enabled":analysis_controls()}

class AutoControl(BaseModel):
    enabled:StrictBool
    strategies:dict[str,StrictBool]

class AnalysisControl(BaseModel):
    symbol:str
    enabled:StrictBool

@app.get("/api/analysis-control")
def read_analysis_control():
    return {"symbols":analysis_controls()}

@app.post("/api/analysis-control")
async def write_analysis_control(body:AnalysisControl):
    if body.symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    if not STORE_OK:raise HTTPException(503,"Baza mavjud emas")
    async with LOCK:
        s=STATES[body.symbol]
        if analysis_enabled(body.symbol)==body.enabled:return {"symbols":analysis_controls()}
        before=dict(s)
        s.update(analysis_enabled=body.enabled,signal="WAIT",votes=[],features={},strategies={},pending=None,paper_pending=[],last_poll=0,strategy_scans={},note="Yangi yopilgan sham kutilmoqda" if body.enabled else "Analysis OFF · AI token sarflanmaydi")
        try:await asyncio.to_thread(persist,body.symbol)
        except Exception:
            s.clear();s.update(before);raise HTTPException(503,"Sozlama saqlanmadi")
        if not body.enabled:
            task=RESEARCH_TASKS.get(body.symbol)
            if task and not task.done():task.cancel()
        for key in list(CHART_AI_CACHE):
            if key[0]==body.symbol:CHART_AI_CACHE.pop(key,None)
        return {"symbols":analysis_controls()}

@app.get("/api/autotrade")
def read_autotrade():
    return autotrade_view()

@app.post("/api/autotrade")
async def write_autotrade(body:AutoControl):
    raise HTTPException(403,"Analysis-only: AutoTrade is permanently disabled")
    if set(body.strategies)!=set(STRATEGIES):
        raise HTTPException(400,f"Barcha {len(STRATEGIES)} ta strategiya sozlamalari kerak")
    if not STORE_OK:raise HTTPException(503,"Baza mavjud emas")
    async with LOCK:
        updated={"enabled":body.enabled,"strategies":dict(body.strategies),"independent_paper_v1":True}
        await asyncio.to_thread(persist_auto,updated)
        AUTO_SETTINGS.update(updated)
        for symbol,state in STATES.items():
            cancel_paper_pending(state,"AutoTrade sozlamasi o‘zgardi",lambda order:auto_allowed(order.get("strategies",[])))
            await asyncio.to_thread(persist,symbol)
        return autotrade_view()

@app.get("/api/state")
async def state(symbol:str="XAU/USD"):
    # Public, read-only paper dashboard. No credentials or private broker data.
    if symbol not in STATES:
        raise HTTPException(400,"Unsupported symbol")
    async with LOCK:
        s = STATES[symbol]
        view = {k: s[k] for k in ("balance","position","pending","votes","features","signal","note","journal","chart","updated","halted")}
        view["positions"]=s.get("paper_positions",[])
        view["pending_orders"]=s.get("paper_pending",[])
        view["strategies"]=s.get("strategies",{})
        view["local_strategies"]=s.get("local_strategies",{}) if analysis_enabled(symbol) else {}
        view["local_active_signals"]=s.get("local_active_signals",[]) if analysis_enabled(symbol) and paper_technical_only(time.time()) else []
        view["model_stats"]=s.get("model_stats",{})
        view["model_coverage"]=s.get("model_coverage",{})
        view["last_ai_snapshot"]=s.get("last_ai_snapshot")
        view["ai_review"]=s.get("ai_review",{}) if analysis_enabled(symbol) else {"status":"OFF"}
        view["autotrade"]=autotrade_view()
        view["analysis_enabled"]=analysis_enabled(symbol)
        if not view["analysis_enabled"]:
            view.update(signal="WAIT",votes=[],features={},strategies={},note="Analysis OFF · AI token sarflanmaydi",last_ai_snapshot=None,strategy_ai_history={})
        view["strategy_timeframes"]=configured_timeframes(s)
        view["strategy_ai_history"]=s.get("strategy_ai_history",{}) if analysis_enabled(symbol) else {}
        view["strategy_defaults"]=STRATEGY_DEFAULTS
        view["timeframes"]=list(TIMEFRAMES)
        view["ai_total"]=len(enabled_model_ids())
        view["ai_required"]=3
        view["technical_demo"]=paper_technical_only(time.time())
        view["trendline_ai_policy"]={"min_confirmations":3,"threshold_pct":80,"denominator":"answered"}
        return JSONResponse({**view,"symbol":symbol}, headers={"Cache-Control":"no-store"})

# Display-only AI trendline analysis. Reuses the shared free provider router,
# quota safeguards and closed market feed. Never modifies trade setup state.
CHART_AI_CACHE={}
CHART_AI_PENDING=set()
CHART_AI_RETRY={}

CHART_LINE_GROUPS=("GLOBAL_DESC","GLOBAL_ASC","LOCAL_DESC","LOCAL_ASC")

def chart_line_candidates(rows,symbol,visual=False):
    """Four independent directional groups; confirmed anchors only.
    A historical broken structure is drawn only up to its actual break,
    not rejected simply because current price moved far away.
    """
    n=len(rows)
    if n<24:return []
    trs=[max(rows[k][2]-rows[k][3],abs(rows[k][2]-rows[k-1][4]),abs(rows[k][3]-rows[k-1][4])) for k in range(1,n)]
    typical=sorted(trs)[len(trs)//2]
    if not math.isfinite(typical) or typical<=0:return []
    output=[]
    for group in CHART_LINE_GROUPS:
        global_scope=group.startswith("GLOBAL")
        up=group.endswith("ASC");field=3 if up else 2
        # Multiple pivot strengths are searched independently; broad lines
        # must span a meaningful fraction of the available timeframe history.
        windows=(12,8,5,3) if global_scope else (7,5,3,2)
        min_span=max(16,min(160,int(n*.12))) if global_scope else 4
        max_span=n-1 if global_scope else max(12,min(55,int(n*.28)))
        local_start=0 if global_scope else max(0,n-2000)
        candidates={}
        for w in windows:
            pivots=[]
            for i in range(max(w,local_start),n-w):
                v=rows[i][field]
                if all((rows[j][field]>=v if up else rows[j][field]<=v) and not (j<i and rows[j][field]==v) for j in range(i-w,i+w+1) if j!=i):
                    pivots.append(i)
            # For a long history, sample anchor candidates across the WHOLE
            # period, retaining extreme highs/lows per chronological segment.
            # Validate against every intervening candle, and count all pivots.
            anchors=pivots
            if global_scope and len(pivots)>56:
                chunk=math.ceil(len(pivots)/28)
                anchors=sorted({min(pivots[k:k+chunk],key=lambda q:rows[q][field]) if up else max(pivots[k:k+chunk],key=lambda q:rows[q][field]) for k in range(0,len(pivots),chunk)}|set(pivots[-16:])|{pivots[0],pivots[-1]})
            for ai,i in enumerate(anchors):
                for j in anchors[ai+1:]:
                    span=j-i
                    if span>max_span:break
                    if span<min_span:continue
                    v=rows[i][field];delta=rows[j][field]-v
                    local_trs=sorted(trs[max(0,i-1):j])
                    unit=max(typical*.4,local_trs[len(local_trs)//2] if local_trs else typical)
                    if (delta if up else -delta)<unit*.08:continue
                    slope=delta/span
                    def at(k):return v+slope*(k-i)
                    def body_violation(k):
                        bar=rows[k]
                        return at(k)-min(bar[1],bar[4]) if up else max(bar[1],bar[4])-at(k)
                    # A trendline must stay outside every candle body. A small
                    # wick tolerance only accommodates market noise; a true new
                    # lower low / higher high cannot be skipped by the line.
                    epsilon=max(abs(v)*1e-10,1e-9)
                    wick_tol=unit*.08
                    def wick_violation(k):
                        return at(k)-rows[k][3] if up else rows[k][2]-at(k)
                    def violation(k):
                        if body_violation(k)>epsilon:return "BODY"
                        if wick_violation(k)>wick_tol+epsilon:return "WICK"
                        return None
                    # No body crossings, even a single candle, between A and B.
                    if any(violation(k) for k in range(i,j+1)):continue
                    # Stop the historical geometry BEFORE its first invalid bar.
                    # This is a display invalidation, not a trading breakout.
                    breach=None;break_reason=None
                    for k in range(j+1,n):
                        why=violation(k)
                        if why:
                            breach=k;break_reason=why;break
                    end_idx=breach-1 if breach is not None else n-1
                    end=at(end_idx)
                    if not math.isfinite(end) or end<=0:continue
                    hits=[i]
                    for k in pivots:
                        if k<=i or k>=end_idx+1 or k==j:continue
                        if abs(rows[k][field]-at(k))<=unit*.25 and not violation(k) and all(abs(k-q)>=max(2,w//2) for q in hits+[j]):hits.append(k)
                    hits=sorted(hits+[j])
                    recent=n-1-hits[-1]
                    dist=abs(rows[-1][4]-at(n-1))/typical
                    # Prefer meaningful swing anchors and active geometry over
                    # a high touch count obtained from an outdated broken line.
                    score=(min(len(hits),6)*9+25+w*2.5+
                           (span/max(1,n-1)*60 if global_scope else max(0,30-recent*.65)+min(span,35)*.3)
                           +((14 if global_scope else 30) if breach is None else 0))
                    candidate={"group":group,"scope":"GLOBAL" if global_scope else "LOCAL","up":up,
                        "direction":"ASC" if up else "DESC","start":rows[i][0],"anchor2":rows[j][0],
                        "end":rows[end_idx][0],"price":v,"anchor2_price":rows[j][field],"price2":round(end,8),
                        "span_bars":span,"touches":len(hits),"touch_times":[rows[k][0] for k in hits],
                        "geometry_version":2,"body_crosses":0,"wick_tolerance":round(wick_tol,10),
                        "dist":round(dist,3),"score":round(score,2),"pivot_strength":w,
                        "status":"BROKEN" if breach is not None else "ACTIVE",
                        "break_time":rows[breach][0] if breach is not None else None,"break_reason":break_reason}
                    key=(i,j)
                    if key not in candidates or candidates[key]["score"]<score:candidates[key]=candidate
        ranked=sorted(candidates.values(),key=lambda c:c["score"],reverse=True)
        if visual:
            # Reserve independent pools so old or two-touch lines cannot crowd out live lines.
            active=[c for c in ranked if c["status"]=="ACTIVE"]
            broken=[c for c in ranked if c["status"]=="BROKEN"]
            ranked=active+broken
        else:
            ranked=ranked[:5]
        for k,c in enumerate(ranked,1):
            c["id"]=group+str(k);output.append(c)
    return output

def trendline_trade_setup(rows,symbol,atr):
    """Paper trade candidate from the SAME strict geometry as the chart.
    The existing independent AI vote gate is the sole final signal approval.
    """
    result={"name":"Trendline Trade","candidate":"WAIT","signal":"WAIT",
        "reason":"Strict AI trendline: yangi rejection yoki breakout/retest kutilmoqda",
        "levels":{},"ai_confirmations":0,"engine":LIVE_TRENDLINE_VERSION,"pro_signal":"WAIT"}
    if len(rows)<40 or not math.isfinite(atr) or atr<=0:return result
    n=len(rows);last=n-1;idx={b[0]:i for i,b in enumerate(rows)}
    _,o,h,l,c=rows[-1]
    if c<=0:return result
    candidates=chart_line_candidates(rows,symbol)
    result["reason"]+=f" · {len(candidates)} geometrik nomzod"
    setups=[]
    for line in candidates:
        a,b=idx[line["start"]],idx[line["anchor2"]]
        w=line["pivot_strength"];d=1 if line["up"] else -1
        slope=(line["anchor2_price"]-line["price"])/(b-a)
        def at(k):return line["price"]+slope*(k-a)
        def confirmed_before(k):
            return sum(idx[t]+w<k for t in line["touch_times"])
        def rejection(side):
            span=h-l
            if span<=0 or (c-o)*side<.10*atr:return False
            wick=min(o,c)-l if side==1 else h-max(o,c)
            return ((c-l if side==1 else h-c)>=.60*span and wick>=.15*abs(c-o))
        level=at(last)
        if level<=0 or abs(c-level)>1.5*atr:continue
        side=None;event=None;breakout=None
        if line["status"]=="ACTIVE":
            touch=l if d==1 else h
            if confirmed_before(last)>=3 and b+w<last and abs(touch-level)<=.20*atr and (c-level)*d>=.12*atr and rejection(d):
                side=d;event="BOUNCE"
        else:
            invalid=idx.get(line.get("break_time"))
            if invalid is None or invalid<last-8 or invalid>=last:continue
            # Geometry may be invalidated by a wick; a trade additionally
            # requires a decisive close break and a later confirmed retest.
            k=next((q for q in range(invalid,last) if (rows[q][4]-at(q))*d<-.15*atr),None)
            if k is None or b+w>=k or confirmed_before(k)<3:continue
            if (rows[k][1]-rows[k][4])*d<.40*atr:continue
            if any((rows[q][4]-at(q))*d>.15*atr for q in range(k+1,n)):continue
            touch=h if d==1 else l
            if abs(touch-level)<=.25*atr and (c-level)*d<=-.12*atr and rejection(-d):
                side=-d;event="BREAK_RETEST";breakout=rows[k][0]
        if side is None:continue
        direction="BUY" if side==1 else "SELL"
        risk=max(atr*1.5,.50 if symbol=="XAU/USD" else c*.001)
        sl=c-side*risk;tp1=c+side*risk*1.5;tp2=c+side*risk*2
        if min(sl,tp1,tp2)<=0:continue
        lv={"entry":c,"sl":sl,"tp1":tp1,"tp2":tp2,"rr_tp1":1.5,"rr_tp2":2.0,
            "anchor1_time":line["start"],"anchor1_price":line["price"],
            "anchor2_time":line["anchor2"],"anchor2_price":line["anchor2_price"],
            "trendline_now":level,"line_end_time":line["end"],"line_end_price":line["price2"],
            "touches":line["touches"],"distance_atr":abs(c-level)/atr,
            "body_crosses":line["body_crosses"],"trade_group":line["group"],"trade_event":event,
            "line_status":line["status"],"breakout_time":breakout}
        score=line["score"]-15*abs(c-level)/atr
        setups.append((direction,score,lv))
    if not setups:return result
    if len({x[0] for x in setups})>1:
        result["reason"]="Strict AI trendline: qarama-qarshi texnik tasdiqlar · WAIT";return result
    direction,_,lv=max(setups,key=lambda x:x[1])
    result.update(candidate=direction,pro_signal=direction,levels=lv,
        reason=f"Strict AI trendline · {lv['trade_group']} · {lv['trade_event']} · {lv['touches']} touch · 0 body cross · AI tasdig‘i kutilmoqda")
    return result

def trend_unit(rows):
    if len(rows)<15:return 0
    return sum(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(rows[-15:-1],rows[-14:]))/14

def trend_visual_context(rows,symbol,frame):
    limit={"M5":5000,"M15":3000,"M30":3000,"H1":1500,"H4":1500,"D1":1000}.get(frame,2000)
    rows=rows[-limit:]
    if len(rows)<24:return {"frame":frame,"lines":[],"old":[],"count":len(rows)}
    # Cache exact closed history only. Do not call AI to draw chart geometry.
    key=(symbol,frame,rows[0][0],rows[-1][0],len(rows),tuple(rows[-1]))
    cache=TREND_V5_VISUAL_CACHE
    if key in cache:return cache[key]
    unit=trend_unit(rows)
    candidates=chart_display_candidates(rows,symbol)
    def decorate(c):
        z=dict(c);z["frame"]=frame;z["zone_width"]=unit*(.25 if c["scope"]=="GLOBAL" else .15)
        z["status"]="CANDIDATE" if c["status"]=="ACTIVE" and c["touches"]<3 else c["status"]
        return z
    lines=[];old=[]
    for group in CHART_LINE_GROUPS:
        cs=[c for c in candidates if c["group"]==group]
        live=[c for c in cs if c["status"]=="ACTIVE" and not c.get("historical_only")]
        if live:lines.append(decorate(max(live,key=lambda c:(c["touches"]>=3,c["score"]))))
        retired=[c for c in cs if c["status"]=="BROKEN" or c.get("historical_only")]
        if retired:old.append(decorate(max(retired,key=lambda c:c["end"])))
    confluence=[]
    for direction in (True,False):
        g=next((c for c in lines if c["scope"]=="GLOBAL" and c["up"]==direction and c["status"]=="ACTIVE"),None)
        l=next((c for c in lines if c["scope"]=="LOCAL" and c["up"]==direction and c["status"]=="ACTIVE"),None)
        if g and l:
            lo=max(g["price2"]-g["zone_width"],l["price2"]-l["zone_width"]);hi=min(g["price2"]+g["zone_width"],l["price2"]+l["zone_width"])
            if lo<=hi:confluence.append({"side":"BUY" if direction else "SELL","low":lo,"high":hi,"time":rows[-1][0]})
    value={"frame":frame,"lines":lines,"old":old,"confluence":confluence,"count":len(rows)}
    if len(cache)>=24:cache.pop(next(iter(cache)),None)
    cache[key]=value
    return value

TREND_V5_VISUAL_CACHE={}

# V5.1 is a display-only engine; the trade worker continues to use V5.
TREND_MULTI_VISUAL_CACHE={}

def trend_multi_visual_context(rows,symbol,frame):
    limit={"M5":5000,"M15":3000,"M30":3000,"H1":1500,"H4":1500,"D1":1000}.get(frame,2000)
    rows=rows[-limit:]
    n=len(rows)
    empty={"frame":frame,"lines":[],"old":[],"confluence":[],"events":[],"count":n,"visual_version":"5.1"}
    if n<24:return empty
    key=(symbol,frame,rows[0][0],rows[-1][0],n,tuple(rows[-1]))
    cache=TREND_MULTI_VISUAL_CACHE
    if key in cache:return cache[key]
    unit=trend_unit(rows)
    if not math.isfinite(unit) or unit<=0:return empty
    idx={b[0]:i for i,b in enumerate(rows)}
    # Strict confirmed swing geometry, with a recent pass to preserve current
    # structures alongside the full-history global anchors.
    full=chart_line_candidates(rows,symbol,visual=True)
    recent=chart_line_candidates(rows[-400:],symbol,visual=True) if n>400 else []
    distinct={}
    for c in full+recent:
        k=(c["group"],c["start"],c["anchor2"])
        if k not in distinct or c["score"]>distinct[k]["score"]:distinct[k]=c
    lines=[];old=[];events=[]
    def decorate(c,i):
        z=dict(c);z["id"]=c["group"]+str(i);z["frame"]=frame
        z["zone_width"]=unit*(.25 if c["scope"]=="GLOBAL" else .15)
        z["status"]="CANDIDATE" if c["status"]=="ACTIVE" and c["touches"]<3 else c["status"]
        return z
    def slope(c):
        return (c["anchor2_price"]-c["price"])/max(1,idx[c["anchor2"]]-idx[c["start"]])
    def at(c,k):
        return c["price"]+slope(c)*(k-idx[c["start"]])
    def duplicates(c,d):
        a,b=idx[c["start"]],idx[c["anchor2"]]
        x,y=idx[d["start"]],idx[d["anchor2"]]
        left=max(a,x);right=min(idx[c["end"]],idx[d["end"]])
        if right-left<max(3,min(b-a,y-x)*.55):return False
        tol=unit*.20
        return abs(at(c,left)-at(d,left))<=tol and abs(at(c,right)-at(d,right))<=tol
    def diverse(pool,cap):
        chosen=[]
        for c in pool:
            if any(duplicates(c,d) for d in chosen):continue
            chosen.append(c)
            if len(chosen)>=cap:break
        return chosen
    for group in CHART_LINE_GROUPS:
        pool=[c for c in distinct.values() if c["group"]==group]
        active=[c for c in pool if c["status"]=="ACTIVE"]
        retired=[c for c in pool if c["status"]=="BROKEN"]
        active.sort(key=lambda c:(c["touches"]>=3,idx[c["touch_times"][-1]]>=n-100,c["score"],idx[c["touch_times"][-1]]),reverse=True)
        retired.sort(key=lambda c:(c["touches"]>=3,idx[c["end"]],c["score"]),reverse=True)
        current=diverse(active,12)
        historical=diverse(retired,12)
        lines.extend(decorate(c,i) for i,c in enumerate(current,1))
        for i,c in enumerate(historical,1):
            z=decorate(c,12+i);old.append(z)
            k=idx.get(c.get("break_time"))
            if k is None or c["touches"]<3:continue
            direction=1 if c["up"] else -1
            # A visual invalidation alone is not a confirmed close breakout.
            br=next((q for q in range(k,min(n,k+4)) if (rows[q][4]-at(c,q))*direction<-.15*unit),None)
            if br is None:continue
            events.append({"id":z["id"],"group":group,"kind":"BREAKOUT","time":rows[br][0],"price":at(c,br)})
            for q in range(br+1,min(n,br+13)):
                level=at(c,q)
                if (rows[q][4]-level)*direction>.15*unit:break
                if rows[q][3]-.25*unit<=level<=rows[q][2]+.25*unit and (rows[q][4]-level)*direction<-.10*unit:
                    events.append({"id":z["id"],"group":group,"kind":"RETEST","time":rows[q][0],"price":level})
                    break
    confluence=[]
    for direction in (True,False):
        gs=[c for c in lines if c["scope"]=="GLOBAL" and c["up"]==direction and c["status"]=="ACTIVE"]
        ls=[c for c in lines if c["scope"]=="LOCAL" and c["up"]==direction and c["status"]=="ACTIVE"]
        for g in gs:
            for l in ls:
                lo=max(g["price2"]-g["zone_width"],l["price2"]-l["zone_width"])
                hi=min(g["price2"]+g["zone_width"],l["price2"]+l["zone_width"])
                if lo<=hi and not any(z["side"]==("BUY" if direction else "SELL") and lo<=z["high"] and hi>=z["low"] for z in confluence):
                    confluence.append({"side":"BUY" if direction else "SELL","low":lo,"high":hi,"time":rows[-1][0],"groups":[g["group"],l["group"]]})
    value={**empty,"lines":lines,"old":old,"confluence":confluence,"events":events}
    if len(cache)>=24:cache.pop(next(iter(cache)),None)
    cache[key]=value
    return value

def trendline_v5(tf,symbol):
    base=tf.get("M5",[])
    result={"name":"Trendline Trade","candidate":"WAIT","signal":"WAIT","reason":"Trendline V5: M5/M15/M30/H1/H4/D1 yopilgan tarix kerak","levels":{},"ai_confirmations":0,"engine":LIVE_TRENDLINE_VERSION,"pro_signal":"WAIT"}
    if not base:return result
    cutoff=base[-1][0]+300
    periods={"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400,"D1":90000}
    limits={"M5":5000,"M15":3000,"M30":3000,"H1":1500,"H4":1500,"D1":1000}
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=cutoff][-limits[f]:] for f,sec in periods.items()}
    if any(len(rows[f])<(220 if f in ("H1","H4") else 50) for f in periods):return result
    if any(cutoff-(rows[f][-1][0]+sec)>=sec for f,sec in periods.items() if f!="D1") or cutoff-rows["D1"][-1][0]>4*86400:
        result["reason"]="Trendline V5: timeframe eskirgan";return result
    m5=rows["M5"];at=trend_unit(m5)
    if at<=0 or any(y[0]-x[0]!=300 for x,y in zip(m5[-12:-1],m5[-11:])):return result
    # Existing strict event finder uses actual candle indices, wick anchors and
    # zero body crossings. Its old fixed-R targets are never used by V5.
    core=trendline_trade_setup(m5,symbol,at)
    side=core["candidate"];lv=dict(core["levels"])
    if side not in ("BUY","SELL"):result["reason"]="Trendline V5 · "+core["reason"];return result
    d=1 if side=="BUY" else -1;c=m5[-1][4];idx={x[0]:i for i,x in enumerate(m5)}
    lv["quality_score"]=0
    for k in ("entry","sl","tp1","tp2","rr_tp1","rr_tp2"):lv.pop(k,None)
    result["levels"]=lv
    def bias(f):
        close=[b[4] for b in rows[f]]
        n=50 if f=="D1" else 200
        e=pro_strategy_engine.technical_ema(close,n)
        fast=pro_strategy_engine.technical_ema(close,20 if f=="D1" else 50)
        return 1 if close[-1]>fast>e else -1 if close[-1]<fast<e else 0
    aligned=all(bias(f)==d for f in ("D1","H4","H1"))
    lv.update({f.lower()+"_bias":"BUY" if bias(f)==1 else "SELL" if bias(f)==-1 else "WAIT" for f in ("D1","H4","H1")})
    if not aligned:result["reason"]="Trendline V5: global D1/H4/H1 trend mos emas";return result
    ai=idx.get(lv["anchor1_time"]);bi=idx.get(lv["anchor2_time"])
    if ai is None or bi is None or bi<=ai:return result
    slope=(lv["anchor2_price"]-lv["anchor1_price"])/(bi-ai)
    def line(i):return lv["anchor1_price"]+slope*(i-ai)
    # A break must be followed by its first eligible retest; bounce requires
    # separation from prior touches (no repeat signals on adjacent candles).
    n=len(m5);last=n-1
    if lv["trade_event"]=="BREAK_RETEST":
        k=idx.get(lv.get("breakout_time"),last)
        first=next((i for i in range(k+1,n) if abs(m5[i][3 if d==1 else 2]-line(i))<=.25*at),None)
        if first!=last:result["reason"]="Trendline V5: first retest o'tgan";return result
    elif any(abs(m5[i][3 if d==1 else 2]-line(i))<=.2*at for i in range(last-3,last)):
        result["reason"]="Trendline V5: takroriy bounce bloklandi";return result
    # Same-direction local structure must exist on M15 or M30. A broken
    # opposite line is not counted as an active support/resistance.
    local=False;global_near=False
    for f in ("M15","M30","H1","H4"):
        ctx=trend_visual_context(rows[f],symbol,f)
        for z in ctx["lines"]:
            if z["status"]!="ACTIVE" or z["up"]!=(d==1):continue
            if abs(c-z["price2"])<=max(2*trend_unit(rows[f]),at):
                if f in ("M15","M30") and z["scope"]=="LOCAL":local=True
                if f in ("H1","H4") and z["scope"]=="GLOBAL":global_near=True
    if not local:result["reason"]="Trendline V5: M15/M30 local kontekst mos emas";return result
    _,_,_,rsi,adx=momentum_indicators(m5[-220:])
    momentum=adx is not None and adx>=20 and (50<=rsi<=72 if d==1 else 28<=rsi<=50)
    extreme=min(m5[-1][3],line(last)) if d==1 else max(m5[-1][2],line(last))
    sl=extreme-d*.2*at;risk=(c-sl)*d
    targets=[]
    for f in ("M15","M30","H1","H4"):
        source=rows[f]
        for i,p in confirmed_pivots(source,2 if d==1 else 3,160):
            if (p-c)*d>0 and not any((x[4]-p)*d>0 for x in source[i+3:]):targets.append(p)
    targets=sorted(set(targets),key=lambda p:(p-c)*d)
    t1=targets[0] if targets else None
    t2=next((p for p in targets[1:] if (p-c)*d>=risk and (p-t1)*d>=.25*risk),None) if t1 is not None else None
    plan=.5*at<=risk<=3*at and t1 is not None and (t1-c)*d>=.75*risk and t2 is not None
    score=20+20+15+15*global_near+10+10+5*momentum+5*plan
    lv.update(quality_score=score,global_local_confluence=global_near,local_context=local,rsi=rsi,adx=adx,zone_low=line(last)-.15*at,zone_high=line(last)+.15*at,retest_time=m5[-1][0],direction=side)
    for k in ("entry","sl","tp1","tp2","rr_tp1","rr_tp2"):lv.pop(k,None)
    result["reason"]=f"Trendline V5 · {lv['trade_event']} · {score}/100 · filtr / target kutilmoqda"
    if not (plan and momentum and score>=84):return result
    lv.update(entry=c,sl=sl,tp1=t1,tp2=t2,rr_tp1=abs(t1-c)/risk,rr_tp2=abs(t2-c)/risk)
    result.update(candidate=side,pro_signal=side,reason=f"Trendline V5 · {lv['trade_event']} · {score}/100 · AI tasdig‘i kutilmoqda")
    return result

def chart_display_candidates(rows,symbol):
    """Keep full history available, but prefer major lines in current structure.
    Do not alter the worker's existing trade-candidate or risk logic."""
    full=chart_line_candidates(rows,symbol)
    recent=chart_line_candidates(rows[-400:],symbol) if len(rows)>400 else full
    idx={b[0]:i for i,b in enumerate(rows)}
    n=len(rows);out=[]
    for group in CHART_LINE_GROUPS:
        broad=[c for c in full if c["group"]==group]
        if group.startswith("LOCAL"):
            chosen=broad
        else:
            pool=[c for c in recent if c["group"]==group]
            # Keep older anchors if their meaningful touches or break are
            # recent, rather than preferring an unrelated old historical line.
            for c in broad:
                last_touch=idx.get(c["touch_times"][-1],-1)
                end=idx.get(c["end"],-1)
                if last_touch>=n-100 or (c["status"]=="BROKEN" and end>=n-100):
                    pool.append(c)
            distinct={}
            for c in pool:
                k=(c["start"],c["anchor2"])
                if k not in distinct or c["score"]>distinct[k]["score"]:distinct[k]=c
            def rank(c):
                latest=idx.get(c["touch_times"][-1],-1)
                end=idx.get(c["end"],-1)
                return (latest>=n-100 or (c["status"]=="BROKEN" and end>=n-100),
                        c["status"]=="ACTIVE",latest>=n-400,
                        min(c["touches"],6),latest,c["score"])
            chosen=sorted(distinct.values(),key=rank,reverse=True)[:5] or broad
            # If relevant current candidates exist, exclude obsolete structures
            # from the AI choice rather than forcing an old line on the chart.
            relevant=[c for c in chosen if rank(c)[0]]
            if relevant:chosen=relevant
        for i,c in enumerate(chosen,1):
            c=dict(c);c["id"]=group+str(i)
            c["historical_only"]=idx.get(c["touch_times"][-1],-1)<n-400 and not (c["status"]=="BROKEN" and idx.get(c["end"],-1)>=n-100)
            out.append(c)
    return out

def parse_chart_ai(answer,candidates):
    by_id={c["id"]:c for c in candidates}
    groups={g:{c["id"] for c in candidates if c["group"]==g} for g in CHART_LINE_GROUPS}
    for pos,ch in enumerate(answer):
        if ch!="{":continue
        try:obj,_=json.JSONDecoder().raw_decode(answer[pos:])
        except ValueError:continue
        selected=obj.get("selected") if isinstance(obj,dict) else None
        if not isinstance(selected,dict) or set(selected)!=set(CHART_LINE_GROUPS):continue
        if any((not isinstance(selected[g],str) or selected[g] not in groups[g]) if groups[g] else selected[g] is not None for g in CHART_LINE_GROUPS):continue
        return [by_id[selected[g]] for g in CHART_LINE_GROUPS if selected[g] is not None]
    raise ValueError("AI must independently select one candidate per available group")

@app.post("/api/strategy-chart/ai-trendlines")
async def ai_chart_trendlines(symbol:str="XAU/USD",timeframe:str="M15"):
    if symbol not in STATES or timeframe not in TIMEFRAMES:
        raise HTTPException(400,"Instrument or timeframe mismatch")
    if not analysis_enabled(symbol):return {"status":"ANALYSIS_OFF","lines":[]}
    key=(symbol,timeframe)
    state=STATES[symbol]
    def trend_feed():
        feed=display_source(symbol,timeframe)
        extended=state.get("trendline_chart_feed",{})
        if timeframe=="M5" and extended.get("frame")==timeframe and extended.get("bars") and extended.get("close",0)>=feed.get("close",0):return extended
        return feed
    feed=trend_feed()
    rows=feed.get("bars",[]);close=feed.get("close")
    if not rows or not close:return {"status":"NO_DATA","lines":[]}
    history_key=feed.get("history_key") or f"{close}:{rows[0][0]}:{len(rows)}"
    cached=CHART_AI_CACHE.get(key)
    if cached and cached.get("history_key")==history_key:return cached
    if key in CHART_AI_PENDING or time.monotonic()<CHART_AI_RETRY.get(key,0) or LOCK.locked():
        return {"status":"AI_WAIT","candle_close":close,"lines":[]}
    CHART_AI_PENDING.add(key)
    CHART_AI_RETRY[key]=time.monotonic()+90
    try:
        visual=await asyncio.to_thread(trend_multi_visual_context,rows,symbol,timeframe)
        candidates=[c for g in CHART_LINE_GROUPS for c in [x for x in visual["lines"] if x["group"]==g][:5]]
        if not candidates:
            result={"status":"NO_STRUCTURE","candle_close":close,"lines":[],"groups":{g:"NOT_FOUND" for g in CHART_LINE_GROUPS}}
        else:
            prompt=json.dumps({"task":"Rank four independent trendline groups using confirmed candle anchors. You MUST choose exactly one candidate ID from EACH nonempty group; null only for groups without candidates. GLOBAL_DESC: broad falling swing highs; GLOBAL_ASC: broad rising swing lows; LOCAL_DESC: recent falling highs; LOCAL_ASC: recent rising lows. Prefer the major swing low followed by higher lows for ASC and major swing high followed by lower highs for DESC. Prefer current market structure, recent confirmed touches and ACTIVE lines with meaningful clean anchors. The global group uses both full history and recent major swings; do not prefer obsolete structures merely because they are longer. Historical-only candidates are fallback, not current support/resistance. Do not select a weaker historical line merely for more touches. All candidates have zero body crossings. BROKEN is a historical geometry invalidation, not a current trade signal. Never invent anchors or prices. Return ONLY JSON with all four keys, e.g. {\"selected\":{\"GLOBAL_DESC\":\"GLOBAL_DESC1\",\"GLOBAL_ASC\":null,\"LOCAL_DESC\":\"LOCAL_DESC1\",\"LOCAL_ASC\":\"LOCAL_ASC1\"}}.","symbol":symbol,"timeframe":timeframe,"candidates":candidates,"global_ohlc_sample":rows[::max(1,math.ceil(len(rows)/80))],"recent_closed_ohlc":rows[-80:]},separators=(",",":"))
            raw=await chart_shared_ai(ChartAIInput(prompt=prompt,symbol=symbol,manual=True))
            lines=parse_chart_ai(raw["text"],candidates)
            result={"status":"AI_OK","candle_close":close,"lines":lines,"groups":{g:("FOUND" if any(c["group"]==g for c in lines) else "NOT_FOUND") for g in CHART_LINE_GROUPS},"model":raw.get("model"),"provider":raw.get("provider")}
        current=trend_feed()
        current_rows=current.get("bars",[])
        current_key=current.get("history_key") or (f"{current.get('close')}:{current_rows[0][0]}:{len(current_rows)}" if current_rows else None)
        if current_key!=history_key:return {"status":"AI_WAIT","candle_close":close,"lines":[]}
        result["history_key"]=history_key
        CHART_AI_CACHE[key]=result
        return result
    except (HTTPException,ValueError,TypeError,KeyError):
        return {"status":"AI_UNAVAILABLE","candle_close":close,"lines":[]}
    finally:
        CHART_AI_PENDING.discard(key)

# Shared display-only history, keyed by instrument and timeframe, not by strategy.
DISPLAY_HISTORY={}
DISPLAY_RETRY={}
DISPLAY_LOCK=asyncio.Lock()
DISPLAY_NEXT=0

def display_source(symbol,frame):
    state=STATES[symbol]
    choices=[state.get("strategy_chart_feed",{}).get(frame,{}),
             DISPLAY_CANDLE_CACHE.get(symbol,{}).get(frame,{})]
    trend=state.get("trendline_chart_feed",{})
    if trend.get("frame")==frame:choices.append(trend)
    if frame=="M5":
        choices.append(state.get("ict_m5_history",{}))
        base=BASE_CACHE.get(symbol)
        if base and base[1]:choices.append({"bars":base[1],"close":base[1][-1][0]+300,"source":"native"})
    base=BASE_CACHE.get(symbol)
    sec=TIMEFRAMES[frame][1]
    aggregate_source=base[1] if base and base[1] else state.get("ict_m5_history",{}).get("bars",[])
    if aggregate_source and 300<sec<=28800 and sec%300==0:
        rows=aggregate(aggregate_source,sec)
        if rows:choices.append({"bars":rows,"close":rows[-1][0]+sec,"source":"aggregate"})
    for key in ((symbol,frame,2400 if symbol=="XAU/USD" else 2000),(symbol,frame),*tuple(k for k in TF_CACHE if len(k)==3 and k[:2]==(symbol,frame))):
        native=TF_CACHE.get(key)
        if native and native[1]:choices.append({"bars":native[1],"close":native[2],"source":"native"})
    choices.append(DISPLAY_HISTORY.get((symbol,frame),{}))
    valid=[x for x in choices if x.get("bars") and x.get("close")]
    if not valid:return {}
    latest=max(valid,key=lambda x:(x["close"],len(x["bars"])))
    bars=latest["bars"][-2000:]
    for other in sorted(valid,key=lambda x:len(x["bars"]),reverse=True):
        bars=merge_trendline_history(other["bars"],bars,2000)
    return {**latest,"bars":bars,"source":"native" if any(x.get("source")=="native" and len(x["bars"])>=len(bars) for x in valid) else "fallback",
            "history_key":f"{latest['close']}:{bars[0][0]}:{len(bars)}"}

async def display_history(symbol,frame):
    global DISPLAY_NEXT
    key=(symbol,frame)
    feed=display_source(symbol,frame)
    now=time.monotonic()
    market_closed=symbol=="XAU/USD" and not gold_session_open(time.time())
    age=time.time()-feed.get("close",0)
    need=len(feed.get("bars",[]))<2000 or (not market_closed and age>=max(300,TIMEFRAMES[frame][1]+60))
    if MARKET and need and now>=DISPLAY_RETRY.get(key,0) and now>=DISPLAY_NEXT and not DISPLAY_LOCK.locked():
        async with DISPLAY_LOCK:
            DISPLAY_NEXT=time.monotonic()+10
            DISPLAY_RETRY[key]=time.monotonic()+(3600 if market_closed or TIMEFRAMES[frame][1]>=86400 else 300)
            try:
                async with httpx.AsyncClient(timeout=8) as client:
                    rows,close=await asyncio.wait_for(native_bars(client,symbol,frame,2400 if symbol=="XAU/USD" else 2000),timeout=9)
                old=display_source(symbol,frame)
                if not old or close>=old.get("close",0):
                    bars=merge_trendline_history(old.get("bars",[]),rows,2000)
                    DISPLAY_HISTORY[key]={"bars":bars,"close":close,"source":"native","updated":utcnow().isoformat()}
                else:
                    bars=merge_trendline_history(rows,old["bars"],2000)
                    DISPLAY_HISTORY[key]={**old,"bars":bars}
            except (ValueError,httpx.HTTPError,KeyError,TypeError,asyncio.TimeoutError):
                pass
            feed=display_source(symbol,frame)
    return feed

@app.get("/api/live-market")
async def live_market(symbol:str="XAU/USD"):
    if symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    result=live_chart_snapshot(symbol,"M5",{},time.time())
    result["analysis_enabled"]=analysis_enabled(symbol)
    result["execution_ready"]=paper_feed_ready(symbol,time.time())
    result["verified_second_timestamp"]=live_execution_ready(symbol,time.time())
    result["preview"]=live_preview(symbol,result.get("price"),result.get("timestamp"))
    return JSONResponse(result,headers={"Cache-Control":"no-store"})

@app.get("/api/strategy-chart/live")
async def strategy_chart_live(symbol:str="XAU/USD",timeframe:str="M15",strategy:str="trendline"):
    if symbol not in STATES or timeframe not in TIMEFRAMES or (strategy not in STRATEGIES and strategy not in ("chart","views")):
        raise HTTPException(400,"Instrument yoki timeframe noto‘g‘ri")
    state=STATES[symbol]
    if strategy in STRATEGIES and strategy not in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") and timeframe!=configured_timeframes(state)[strategy]:raise HTTPException(400,"Timeframe mismatch")
    # Views chart frame is independent from M5 entry.
    if strategy=="trendline":
        feed=state.get("trendline_chart_feed",{})
        if feed.get("frame")!=timeframe:feed=state.get("strategy_chart_feed",{}).get(timeframe,{})
    else:feed=display_source(symbol,timeframe)
    now=time.time()
    result=live_chart_snapshot(symbol,timeframe,feed,now)
    result["second_bars"]=live_second_history(symbol,now)
    result["second_time_basis"]="server_receive"
    result["preview"]=live_preview(symbol,result.get("price"),result.get("timestamp")).get(strategy)
    return JSONResponse(result,headers={"Cache-Control":"no-store"})

@app.get("/api/strategy-chart")
async def strategy_chart(symbol:str="XAU/USD",strategy:str="ict",timeframe:str|None=None):
    timeframe=timeframe or ("M5" if strategy in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") else "M15")
    if strategy=="master_trade":raise HTTPException(400,"Master Trade is analysis-only; no chart")
    if symbol not in STATES or (strategy not in STRATEGIES and strategy!="chart") or timeframe not in TIMEFRAMES:
        raise HTTPException(400,"Instrument yoki strategiya noto‘g‘ri")
    # The event loop serializes this synchronous snapshot; never block chart reads behind AI requests.
    s=STATES[symbol]
    frame=configured_timeframes(s)[strategy] if strategy in STRATEGIES and strategy not in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") else timeframe
    analysis_frame="M5" if strategy in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") else frame
    feed=s.get("strategy_chart_feed",{}).get(frame,{})
    extended=s.get("trendline_chart_feed",{})
    feed=await display_history(symbol,frame) or feed
    if strategy=="trendline" and frame=="M5" and extended.get("frame")==frame and extended.get("bars") and extended.get("close",0)>=feed.get("close",0):feed=extended
    if not analysis_enabled(symbol):
        return JSONResponse({"symbol":symbol,"strategy":strategy,"timeframe":frame,"market_closed":symbol=="XAU/USD" and not gold_session_open(time.time()),"bars":feed.get("bars",[]),"candle_close":feed.get("close"),"updated":feed.get("updated"),"history_key":feed.get("history_key"),"history_limit":5000 if strategy=="trendline" and frame=="M5" else 2000,"history_source":feed.get("source"),"ema":{},"setup":{"candidate":"WAIT","signal":"WAIT","reason":"Analysis OFF","levels":{}},"history":[],"outcomes":[],"ict_context":{},"fib_context":{},"ob_context":{},"snr_context":{},"classic_context":{},"analysis_timeframe":analysis_frame,"halted":s.get("halted",False),"source":s.get("market_source","Twelve Data"),"note":"Analysis OFF","analysis_enabled":False},headers={"Cache-Control":"no-store"})
    setup=s.get("strategies",{}).get(strategy,{})
    if strategy=="chart" or setup.get("timeframe")!=analysis_frame or setup.get("engine")!=live_engine_for(strategy):setup={}
    if strategy=="classic" and not setup:
        setup={"candidate":"WAIT","signal":"WAIT","reason":"Smart Classic AI · M5 tahlili kutilmoqda","levels":{},"engine":pro_strategy_engine.CLASSIC_VERSION,"timeframe":"M5"}
    if strategy=="snr" and not setup:
        setup={"candidate":"WAIT","signal":"WAIT","reason":"Smart SNR AI · M5 tahlili kutilmoqda","levels":{},"engine":pro_strategy_engine.SNR_VERSION,"timeframe":"M5"}
    if strategy=="ob" and not setup:
        setup={"candidate":"WAIT","signal":"WAIT","reason":"Smart OB AI · M5 tahlili kutilmoqda","levels":{},"engine":pro_strategy_engine.OB_VERSION,"timeframe":"M5"}
    if strategy=="fibonacci" and not setup:
        setup={"candidate":"WAIT","signal":"WAIT","reason":"Fibonacci Hybrid AI · M5 tahlili kutilmoqda","levels":{},"engine":pro_strategy_engine.FIB_VERSION,"timeframe":"M5"}
    ai_context={}
    if strategy=="ai_trade":
        ai_context=await asyncio.to_thread(ai_trade_chart_context,feed.get("bars",[]),frame)
        ai_context["higher"]=[]
        for f in ("H1","H4","D1"):
            if TIMEFRAMES[f][1]<=TIMEFRAMES[frame][1]:continue
            bars=display_source(symbol,f).get("bars",[])
            if bars:ai_context["higher"].append(await asyncio.to_thread(ai_trade_chart_context,bars,f))
        ai_context["trendlines"]=(await asyncio.to_thread(trend_visual_context,feed.get("bars",[]),symbol,frame)).get("lines",[])
        if not setup:setup=ai_trade_wait("AI Trade: manba tahlili kutilmoqda")
    trend_context_v5={}
    if strategy=="trendline":
        trend_context_v5=await asyncio.to_thread(trend_multi_visual_context,feed.get("bars",[]),symbol,frame)
        trend_context_v5["higher"]=[]
        for f in ("H1","H4"):
            if f==frame or TIMEFRAMES[f][1]<=TIMEFRAMES[frame][1]:continue
            higher=display_source(symbol,f).get("bars",[])
            if higher:trend_context_v5["higher"].append(await asyncio.to_thread(trend_multi_visual_context,higher,symbol,f))
        if not setup:setup={"candidate":"WAIT","signal":"WAIT","reason":"Trendline V5 · M5 tahlili kutilmoqda","levels":{},"engine":LIVE_TRENDLINE_VERSION,"timeframe":"M5"}
    technical_context=pro_strategy_engine.technical_chart_context(feed.get("bars",[]),frame) if strategy=="technical" else {}
    if strategy=="technical" and not setup:setup={"candidate":"WAIT","signal":"WAIT","reason":"Technical V4 · M5 tahlili kutilmoqda","levels":{},"engine":pro_strategy_engine.TECHNICAL_VERSION,"timeframe":"M5"}
    classic_context={}
    if strategy=="classic":
        pivots={}
        for f in ("D1","W1","MN1"):
            source=feed if f==frame else display_source(symbol,f)
            if f!=frame and (not source.get("bars") or time.time()-source.get("close",0)>TIMEFRAMES[f][1]+3600):
                source=await display_history(symbol,f) or source
            pivots[f]=source.get("bars",[])
        classic_context=pro_strategy_engine.classic_chart_context(feed.get("bars",[]),frame,pivots)
    snr_context={}
    if strategy=="snr":
        snr_context=pro_strategy_engine.snr_chart_context(feed.get("bars",[]),frame)
        snr_context["higher"]=[pro_strategy_engine.snr_chart_context(display_source(symbol,f).get("bars",[]),f) for f in ("H1","H4") if f!=frame]
    ob_context={}
    if strategy=="ob":
        ob_context=pro_strategy_engine.ob_chart_context(feed.get("bars",[]),frame)
        ob_context["higher"]=[pro_strategy_engine.ob_chart_context(display_source(symbol,f).get("bars",[]),f) for f in ("H1","H4") if f!=frame]
    fib_context=pro_strategy_engine.fibonacci_chart_context(feed.get("bars",[]),frame) if strategy=="fibonacci" else {}
    ict_context={}
    if strategy=="ict":
        day=display_source(symbol,"D1").get("bars",[])
        week=display_source(symbol,"W1").get("bars",[])
        if not week and symbol=="XAU/USD":week=(await display_history(symbol,"W1")).get("bars",[])
        ict_context=ict_smart_engine.chart_context(feed.get("bars",[]),TIMEFRAMES[frame][1],frame,day,week,display_source(symbol,"M15").get("bars",[]))
    if strategy=="ict" and not setup:
        setup={"candidate":"WAIT","signal":"WAIT","reason":("ICT V6 · M5 analysis pending; "+s.get("note","")) if frame=="M5" else "ICT V6 · grafik konteksti; M5 signal alohida","levels":{},"engine":ict_smart_engine.VERSION,"timeframe":"M5","research_only":True}
    market_closed=symbol=="XAU/USD" and not gold_session_open(time.time())
    if market_closed and not setup.get("historical"):setup={}
    history=s.get("strategy_signal_history",{}).get(strategy,{}).get(analysis_frame,[])
    if strategy in ("ict","fibonacci","snr","classic","technical","trendline","ai_trade") and frame!="M5":
        older=s.get("strategy_signal_history",{}).get(strategy,{}).get(frame,[])
        history=sorted({h["id"]:h for h in [*older,*history] if h.get("id")}.values(),key=lambda h:h["time"])
    if symbol=="XAU/USD" and TIMEFRAMES[frame][1]<86400:
        history=[h for h in history if valid_market_bar(symbol,h["time"],h.get("candle_close") or h["time"]+TIMEFRAMES.get(h.get("timeframe",frame),TIMEFRAMES[frame])[1])]
    outcomes=[{"time":e["candle_time"],"kind":e["kind"]+" HIT","side":e.get("side")} for e in s.get("journal",[]) if e.get("kind") in ("TP","SL") and isinstance(e.get("candle_time"),(int,float)) and (strategy=="chart" or (strategy in e.get("strategies",[]) and e.get("timeframes",{}).get(strategy)==analysis_frame))]
    return JSONResponse({"symbol":symbol,"strategy":strategy,"timeframe":frame,"market_closed":market_closed,
        "bars":feed.get("bars",[]),"candle_close":feed.get("close"),"updated":feed.get("updated"),
        "history_key":feed.get("history_key") or (f"{feed.get('close')}:{feed['bars'][0][0]}:{len(feed['bars'])}" if feed.get("bars") else None),"history_limit":5000 if strategy=="trendline" and frame=="M5" else 2000,"history_source":feed.get("source"),
        "ema":({str(n):[[b[0],pro_strategy_engine.technical_ema([x[4] for x in feed["bars"][max(0,i-399):i+1]],n)] for i,b in enumerate(feed.get("bars",[])) if i>=n-1] for n in (20,50,200)} if strategy in ("technical","classic") else {}),
        "setup":setup,"history":history,"outcomes":outcomes,"ict_context":ict_context,"fib_context":fib_context,"ob_context":ob_context,"snr_context":snr_context,"classic_context":classic_context,"technical_context":technical_context,"trend_context_v5":trend_context_v5,"ai_context":ai_context,"analysis_timeframe":"M5" if strategy in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") else frame,
        "halted":s.get("halted",False),"source":s.get("market_source","Twelve Data")+" closed OHLC","note":s.get("note","")},
        headers={"Cache-Control":"no-store"})

class FreeProviderControl(BaseModel):
    provider:str
    enabled:StrictBool

@app.post("/api/ai-providers/control")
async def free_provider_control(body:FreeProviderControl):
    if not STORE_OK:raise HTTPException(503,"Baza mavjud emas")
    async with LOCK:
        row=next((p for p in pro_pilot.providers() if p["id"]==body.provider),None)
        if not row or not row["eligible"]:raise HTTPException(400,"API key yoki bepul tarif tasdig‘i kerak")
        saved={**AI_SETTINGS.get("external_enabled",{}),body.provider:body.enabled}
        updated={**AI_SETTINGS,"external_enabled":saved}
        await asyncio.to_thread(persist_settings,updated)
        AI_SETTINGS.update(updated)
        pro_pilot.control(body.provider,body.enabled)
    return {"ok":True,"providers":pro_pilot.providers()}

@app.get("/api/research-backtest")
async def research_backtest(symbol:str="XAU/USD"):
    if symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    job=RESEARCH_TASKS.get(symbol)
    return JSONResponse({"symbol":symbol,"running":bool(job and not job.done()),"result":RESEARCH_RESULTS.get(symbol),"current_config":configured_timeframes(STATES[symbol])},headers={"Cache-Control":"no-store"})

@app.get("/api/technical-views")
async def technical_views_report(symbol:str="XAU/USD",timeframe:str="M30"):
    if symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    s=STATES[symbol]
    closed=symbol=="XAU/USD" and not gold_session_open(time.time())
    if timeframe not in TIMEFRAMES:raise HTTPException(400,"Timeframe mismatch")
    feed=await display_history(symbol,timeframe)
    enabled=analysis_enabled(symbol)
    report=s.get("technical_views") if enabled else None
    if report and report.get("version")!=VIEWS_VERSION:report=None
    setup=s.get("strategies",{}).get("views",{}) if enabled else {}
    if setup.get("engine")!=VIEWS_VERSION:setup={}
    if closed or s.get("halted") or time.time()-(setup.get("candle_close") or 0)>=600:setup={**setup,"signal":"WAIT","candidate":"WAIT"}
    hist=s.get("strategy_signal_history",{}).get("views",{}).get("M5",[]) if enabled else []
    journal=[x for x in s.get("journal",[]) if "views" in x.get("strategies",[]) and x.get("kind") in ("OPEN","TP1","TP","SL")] if enabled else []
    position=next((p for p in s.get("paper_positions",[]) if "views" in p.get("strategies",[])),None) if enabled else None
    return JSONResponse({"symbol":symbol,"market_closed":closed,"report":report,"analysis_enabled":enabled,"chart_feed":feed,"chart_context":views_chart_context(feed.get("bars",[]),timeframe) if enabled else {},"chart_frame":timeframe,"setup":setup,"history":hist[-60:],"journal":journal[-60:],"position":position,"autotrade":autotrade_view(),"halted":s.get("halted",False)},headers={"Cache-Control":"no-store"})

@app.get("/assets/technical-views.js")
def technical_views_script():
    return FileResponse(ROOT/"technical_views.js",media_type="application/javascript")

@app.get("/assets/live-seconds.js")
def live_seconds_script():
    return FileResponse(ROOT/"live_seconds.js",media_type="application/javascript")

@app.get("/assets/strategy-charts.js")
def strategy_chart_script():
    return FileResponse(ROOT/"strategy_charts.js",media_type="application/javascript")

@app.get("/assets/klinecharts.js")
def klinechart_script():
    return FileResponse(ROOT/"vendor"/"klinecharts.min.js",media_type="application/javascript")

@app.get("/assets/klinecharts-license")
def klinechart_license():
    return FileResponse(ROOT/"vendor"/"KLINECHARTS_LICENSE",media_type="text/plain")

@app.get("/assets/lightweight-charts.js")
def lightweight_chart_script():
    return FileResponse(ROOT/"vendor"/"lightweight-charts.standalone.production.js",media_type="application/javascript")

@app.get("/assets/lightweight-notice")
def lightweight_notice():
    return FileResponse(ROOT/"vendor"/"NOTICE",media_type="text/plain")

@app.get("/assets/lightweight-license")
def lightweight_license():
    return FileResponse(ROOT/"vendor"/"LICENSE",media_type="text/plain")

class TimeframeControl(BaseModel):
    symbol:str
    strategy:str
    timeframe:str

@app.post("/api/strategy-timeframe")
async def change_timeframe(body:TimeframeControl):
    if body.symbol not in STATES or body.strategy not in STRATEGIES or body.timeframe not in TIMEFRAMES:
        raise HTTPException(400,"Instrument, strategiya yoki timeframe noto‘g‘ri")
    if body.strategy in ("ict","technical","fibonacci","ob","snr","classic","views","trendline","ai_trade","master_trade") and body.timeframe!="M5":raise HTTPException(400,"Fixed M5 entry chart; multi-timeframe analysis is automatic")
    async with LOCK:
        state=STATES[body.symbol]
        if configured_timeframes(state)[body.strategy]!=body.timeframe:
            state.setdefault("strategy_timeframes",{})[body.strategy]=body.timeframe
            state.setdefault("strategy_scans",{}).pop(body.strategy,None)
            state.get("strategies",{}).pop(body.strategy,None)
            cancel_paper_pending(state,"Timeframe o‘zgardi",lambda order:body.strategy not in order.get("strategies",[]))
            state["signal"]="WAIT"
            state["last_poll"]=0
            state["note"]=STRATEGIES[body.strategy]+" "+body.timeframe+": yangi tahlil kutilmoqda"
            await asyncio.to_thread(persist,body.symbol)
        return {"ok":True,"strategy_timeframes":configured_timeframes(state)}

class ExperientialModelControl(BaseModel):
    model:str=Field(min_length=1,max_length=200)
    enabled:StrictBool

@app.post("/api/ai-models/control")
async def experiential_model_control(body:ExperientialModelControl):
    if not STORE_OK:raise HTTPException(503,"Baza mavjud emas")
    async with LOCK:
        if not any(r["id"]==body.model and r["free"] and r["text"] for r in CATALOG["models"]):
            raise HTTPException(400,"Faqat katalogdagi bepul matnli model")
        disabled=set(AI_SETTINGS.get("disabled_experiential",[]))
        key=exp_model_key(body.model)
        if body.enabled:disabled.discard(key)
        else:disabled.add(key)
        updated={**AI_SETTINGS,"disabled_experiential":sorted(disabled)}
        await asyncio.to_thread(persist_settings,updated)
        AI_SETTINGS.update(updated)
    return {"ok":True}

def experiential_model_rows(symbol):
    rows=[]
    attempts=STATES[symbol].get("model_attempts",{})
    now=time.time()
    for row in CATALOG["models"]:
        mid=row["id"]
        eligible=row["free"] and row["text"]
        enabled=eligible and exp_model_enabled(mid)
        probe=EXPLABS_PROBE_HISTORY.get(mid,{})
        attempt=attempts.get(mid,{})
        stamp=attempt.get("time",0) or 0
        try:probe_time=dt.datetime.fromisoformat(probe.get("checked_at","")).timestamp()
        except (ValueError,TypeError):probe_time=0
        if stamp>=probe_time and stamp:
            last={"status":"ONLINE" if attempt.get("status")=="OK" else attempt.get("status","READY"),"reason":attempt.get("reason"),"checked_at":dt.datetime.fromtimestamp(stamp,dt.timezone.utc).isoformat()}
        else:last=probe
        retry=max(0,math.ceil(max(COOLDOWN.get(mid,0),EXPLABS_RETRY_UNTIL)-now))
        reason=""
        if not eligible:status="BLOCKED_FREE_POLICY";reason="Bepul matnli model emas"
        elif not enabled:status="OFF";reason="Qo‘lda o‘chirilgan"
        elif not AI_SETTINGS["free"]:status="OFF";reason="Umumiy FREE rejimi OFF"
        elif not EXPLABS:status="KEY_REQUIRED";reason="API kalit mavjud emas"
        elif retry:status="COOLDOWN";reason=last.get("reason") or "Provayder vaqtincha cheklangan"
        elif last.get("status")=="PENDING" and now-stamp<90:status="BUSY";reason="Javob kutilmoqda"
        elif last.get("status")=="ONLINE":status="ONLINE";reason="Oxirgi muvaffaqiyatli javob"
        elif last.get("status") in ("OFFLINE","UNAVAILABLE","ERROR","EMPTY","LIMITED","APPROVAL_REQUIRED","BLOCKED_FREE_POLICY"):status=last["status"];reason=last.get("reason") or "Oxirgi urinish muvaffaqiyatsiz"
        else:status="READY";reason="Hali tasdiqlangan javob yo‘q"
        if last.get("http_status"):reason+=" · HTTP "+str(last["http_status"])
        rows.append({**row,"enabled":enabled,"eligible":eligible,"status":status,"reason":reason,"retry_seconds":retry if status=="COOLDOWN" else 0,"last_test":last})
    return rows

class DiagnosticRequest(BaseModel):
    provider:str=Field(min_length=1,max_length=60)
    model:str=Field(min_length=1,max_length=200)

@app.post("/api/ai-models/test")
async def request_diagnostic(body:DiagnosticRequest):
    if not STORE_OK:raise HTTPException(503,"Database unavailable")
    key=(body.provider,body.model)
    if not AI_SETTINGS["free"] or key not in diagnostic_targets():raise HTTPException(409,"Model OFF yoki bepul model siyosati")
    if key in DIAG_ACTIVE:return {"ok":True,"status":"TESTING"}
    if key not in DIAG_QUEUE and len(DIAG_QUEUE)>=64:raise HTTPException(429,"Test navbati to‘la")
    block=diag_block(key)
    if block in ("LOCAL_REQUEST_CAP","LOCAL_TOKEN_CAP","FREE_QUOTA_LOW"):raise HTTPException(429,block)
    DIAG_QUEUE.setdefault(key,time.monotonic())
    return {"ok":True,"status":"QUEUED","block":block}

@app.get("/api/models")
async def model_catalog(symbol:str="XAU/USD"):
    if symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    return JSONResponse({"settings":settings_view(),"models":[{**r,"diagnostics":diag_info("experiential",r["id"])} for r in experiential_model_rows(symbol)],"external_providers":[{**r,"diagnostics":diag_info(r["id"],r["model"])} for r in pro_pilot.providers()],"experiential_probes":EXPLABS_PROBE_HISTORY,"updated":CATALOG["updated"],"error":CATALOG["error"],"refresh_seconds":CATALOG_REFRESH_SECONDS,"free_text_count":len(unique_free()),"stats":STATES[symbol].get("model_stats",{}),"min_samples":MIN_RANK_SAMPLES,"panel_size":len(enabled_model_ids()),"coverage":STATES[symbol].get("model_coverage",{}),"attempts":STATES[symbol].get("model_attempts",{})},headers={"Cache-Control":"no-store"})

@app.get("/api/ai-settings")
async def read_ai_settings():
    return JSONResponse(settings_view(),headers={"Cache-Control":"no-store"})

@app.post("/api/ai-settings")
async def write_ai_settings(body:AIControl):
    if not STORE_OK:raise HTTPException(503,"Baza mavjud emas")
    async with LOCK:
        today=dt.datetime.now(dt.timezone.utc).date().isoformat()
        if body.ai_mode not in AI_MODES:raise HTTPException(400,"AI rejimi noto‘g‘ri")
        paid_ids=list(dict.fromkeys(m.strip() for m in body.paid_ids if isinstance(m,str) and m.strip()))
        if body.paid:
            if not paid_ids or any(len(m)>200 or m.endswith(":free") for m in paid_ids):raise HTTPException(400,"Pullik model API ID larini qo‘lda tanlang")
            if not body.approve_today:raise HTTPException(400,"Bugungi pullik xarajatni tasdiqlang")
            if not PAID_KEY or PAID_KEY==EXPLABS:raise HTTPException(400,"Render’da alohida EXPLABS_PAID_API_KEY kerak")
            if not math.isfinite(body.paid_budget) or not math.isfinite(PAID_LIMIT) or not 0<body.paid_budget<=PAID_LIMIT:
                raise HTTPException(400,"Kunlik summa Render dagi AI_PAID_DAILY_USD chegarasidan oshmasin")
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    r=await client.get("https://api.experientiallabs.ai/api/v1/key",headers={"Authorization":"Bearer "+PAID_KEY})
                    r.raise_for_status()
                    info=r.json()["data"]
                    catalog_response=await client.get("https://api.experientiallabs.ai/v1/models",headers={"Authorization":"Bearer "+PAID_KEY})
                    catalog_response.raise_for_status()
                    known={x["id"] for x in catalog_response.json().get("data",[]) if isinstance(x,dict) and isinstance(x.get("id"),str) and text_model(x)}
                    if not set(paid_ids)<=known:raise ValueError("model unavailable")
                    cap=info.get("limit")
                    if info.get("limit_reset")!="daily" or not isinstance(cap,(int,float)) or not 0<cap<=body.paid_budget:
                        raise ValueError("cap")
            except Exception:
                raise HTTPException(400,"Provayder kalitida mos kunlik xarajat chegarasi tasdiqlanmadi")
        updated={**AI_SETTINGS,"free":body.free,"paid":body.paid,"discovery":body.discovery,"paid_day":today if body.paid else "","paid_budget":body.paid_budget if body.paid else 0.0,"paid_ids":paid_ids if body.paid else [],"ai_mode":body.ai_mode}
        if updated==AI_SETTINGS:return settings_view()
        await asyncio.to_thread(persist_settings,updated)
        AI_SETTINGS.update(updated)
        for symbol,state in STATES.items():
            cancel_paper_pending(state,"AI sozlamalari o‘zgardi")
            state["signal"]="WAIT"
            state["votes"]=[]
            for setup in state.get("strategies",{}).values():
                setup.update(signal="WAIT",ai_approved=False,ai_confirmations=0,ai_votes=[],ai_answered=0,ai_analyzed_at=None)
                setup["reason"]="AI sozlamalari o‘zgardi · qayta tasdiq kutilmoqda"
            state["engine_version"]=""
            state["strategy_scans"]={}
            state["last_poll"]=0
            state["note"]="AI sozlamalari yangilandi; texnik analiz saqlandi, yangi tasdiq kutilmoqda"
            await asyncio.to_thread(persist,symbol)
    return settings_view()

@app.post("/api/ai-settings/discover")
async def discover_now():
    async with httpx.AsyncClient(timeout=15) as client:
        await refresh_catalog(client,force=True)
    return {"ok":not bool(CATALOG["error"]),"count":len(CATALOG["models"])}

@app.post("/api/scan")
async def scan(symbol:str="XAU/USD"):
    if not READY or not STORE_OK:
        raise HTTPException(503,"Configure market, AI, and database credentials")
    if symbol not in STATES:
        raise HTTPException(400,"Unsupported symbol")
    if not analysis_enabled(symbol):raise HTTPException(409,"Analysis OFF")
    await tick(symbol)
    return {"ok":True}


# Independent analysis terminal: market data only, no order or execution APIs.
ANALYSIS_TERMINAL_CACHE={}
TERMINAL_REPLAY_CACHE={}
TERMINAL_REPLAY_LOCK=asyncio.Lock()
TERMINAL_SMT_RETRY={}
TERMINAL_SMT_LOCK=asyncio.Lock()

def terminal_validate(strategy,frame):
    if strategy not in analysis_terminal.NAMES or frame not in analysis_terminal.FRAMES:
        raise HTTPException(400,"Unknown strategy or timeframe")

def terminal_freshness(frame,feed):
    now=time.time()
    if not feed.get("bars") or not feed.get("close"):return "DATA_UNAVAILABLE"
    if not gold_session_open(now):return "MARKET_CLOSED"
    age=now-feed["close"]
    if age<0 or age>max(180,TIMEFRAMES[frame][1]+120):return "STALE_CLOSED_HISTORY"
    return "FRESH"

def terminal_consensus(symbol,frames):
    values=[]
    for f in frames:
        feed=display_source(symbol,f)
        if terminal_freshness(f,feed)=="FRESH":values.append(analysis_terminal.bias(feed.get("bars",[])))
    sides=[v for v in values if v in ("BUY","SELL")]
    if len(sides)<2:return "UNAVAILABLE"
    for side in ("BUY","SELL"):
        if sides.count(side)>=2 and sides.count(side)>len(sides)/2:return side
    return "NEUTRAL"

async def terminal_peer(frame,refresh):
    key=("XAG/USD",frame)
    cached=TF_CACHE.get(key)
    now=time.monotonic()
    if refresh and MARKET and now>=TERMINAL_SMT_RETRY.get(frame,0) and not TERMINAL_SMT_LOCK.locked():
        async with TERMINAL_SMT_LOCK:
            TERMINAL_SMT_RETRY[frame]=time.monotonic()+max(300,min(TIMEFRAMES[frame][1],3600))
            try:
                async with httpx.AsyncClient(timeout=8) as client:
                    await asyncio.wait_for(native_bars(client,"XAG/USD",frame,400),timeout=10)
            except (ValueError,httpx.HTTPError,asyncio.TimeoutError,KeyError,TypeError):
                pass
            cached=TF_CACHE.get(key)
    return cached[1] if cached else []

@app.get("/api/analysis-terminal")
async def analysis_terminal_view(strategy:str="multi",timeframe:str="H1",enabled:str="snr,ict,smc,fibonacci,trendline,classic,technical,price_action,supply_demand,smt"):
    terminal_validate(strategy,timeframe)
    symbol="XAU/USD"
    feed=await display_history(symbol,timeframe)
    rows=feed.get("bars",[])
    selected=tuple(sorted(set(enabled.split(","))&set(analysis_terminal.FAMILY)))
    paired=await terminal_peer(timeframe,strategy=="smt") if strategy=="smt" or (strategy=="multi" and "smt" in selected) else []
    signature=(strategy,timeframe,selected if strategy=="multi" else (),feed.get("history_key"),tuple(rows[-1]) if rows else (),tuple(paired[-1]) if paired else ())
    result=ANALYSIS_TERMINAL_CACHE.get(signature)
    if result is None:
        result=await asyncio.to_thread(analysis_terminal.analyze,strategy,rows,timeframe,paired,selected)
        if len(ANALYSIS_TERMINAL_CACHE)>=96:ANALYSIS_TERMINAL_CACHE.clear()
        ANALYSIS_TERMINAL_CACHE[signature]=result
    result=dict(result)
    freshness=terminal_freshness(timeframe,feed)
    if freshness!="FRESH":
        result["signal"]="WAIT"
        result["confirmation"]="NO_CURRENT_CONFIRMATION: "+freshness
    if not analysis_enabled(symbol):
        result.update(signal="WAIT",zone=None,plan=None,status="ANALYSIS_OFF")
    result.update(version=analysis_terminal.VERSION,candle_close=feed.get("close"),freshness=freshness,
        global_trend=terminal_consensus(symbol,("H1","H4","D1")),
        local_trend=terminal_consensus(symbol,("M1","M5","M15","M30")),source=feed.get("source","unavailable"),auto_execution=False)
    return JSONResponse(result,headers={"Cache-Control":"no-store"})

@app.get("/api/analysis-terminal/backtest")
async def analysis_terminal_backtest(strategy:str="snr",timeframe:str="H1"):
    terminal_validate(strategy,timeframe)
    feed=display_source("XAU/USD",timeframe)
    key=(strategy,timeframe,feed.get("history_key"))
    if key in TERMINAL_REPLAY_CACHE:return TERMINAL_REPLAY_CACHE[key]
    if TERMINAL_REPLAY_LOCK.locked():raise HTTPException(429,"Research diagnostic busy")
    async with TERMINAL_REPLAY_LOCK:
        result=await asyncio.to_thread(analysis_terminal.replay,strategy,feed.get("bars",[]),timeframe)
        if len(TERMINAL_REPLAY_CACHE)>=48:TERMINAL_REPLAY_CACHE.clear()
        TERMINAL_REPLAY_CACHE[key]=result
    return result
