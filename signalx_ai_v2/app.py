"""SignalX AI v2 - isolated, paper-only research terminal."""
import asyncio, datetime as dt, json, math, os, secrets, time, hashlib, hmac
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import quote
from pydantic import BaseModel, StrictBool, Field
import httpx
import psycopg
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, RedirectResponse

ROOT = Path(__file__).parent
EXPLABS = os.getenv("EXPLABS_API_KEY", "").strip()
MARKET = os.getenv("TWELVE_DATA_API_KEY", "").strip()
PAID_KEY = os.getenv("EXPLABS_PAID_API_KEY", "").strip()
AI_SETTINGS = {"free":True,"paid":False,"discovery":True,"paid_day":"","paid_budget":0.0,"paid_ids":[],"ai_mode":"SMART"}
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
AUTO_SETTINGS = {"enabled":AUTO,"strategies":{k:True for k in ("ict","technical","classic","trendline","fibonacci","snr")}}
SESSION_COOKIE="signalx_session"
SESSION_SECONDS=7*86400
READY = bool(EXPLABS and MARKET and DB)
CATALOG = {"models": [], "updated": None, "error": None}
CATALOG_LOCK = asyncio.Lock()
ENGINE_VERSION = "smart-budget-v9"
MIN_AI_MODELS = 2
MODEL_BATCH = 4
MODEL_SCAN_SECONDS = 120
MIN_RANK_SAMPLES = 30
COOLDOWN = {}
SYMBOLS = ("XAU/USD", "BTC/USD")
IDS = {"XAU/USD": 1, "BTC/USD": 2}
LOCK = asyncio.Lock()
TIMEFRAMES = {"M1":("1min",60),"M5":("5min",300),"M15":("15min",900),"M30":("30min",1800),"M45":("45min",2700),"H1":("1h",3600),"H2":("2h",7200),"H4":("4h",14400),"H8":("8h",28800),"D1":("1day",86400),"W1":("1week",604800),"MN1":("1month",2678400)}
TF_CACHE = {}
BASE_CACHE = {}
AI_MODES = ("ECO","SMART","MAX_POWER")
FREE_QUOTA = {"available":False,"limit":None,"used":None,"remaining":None,"reset":None,"updated":None,"error":"Hali tekshirilmagan"}
QUOTA_LOCK = asyncio.Lock()
def new_state():
    return {"balance": 10000.0, "last_bar": 0, "last_scan": 0, "position": None,
         "pending": None, "votes": [], "features": {}, "signal": "WAIT", "note": "API setup required",
         "journal": [], "chart": [], "day": "", "day_start": 10000.0, "day_trades": 0,
         "halted": False, "updated": None, "last_poll": 0, "model_stats": {}, "model_trials": [], "model_rotation": 0,"strategy_timeframes":{},"strategy_scans":{}}
STATES = {symbol: new_state() for symbol in SYMBOLS}
STORE_OK = False

def utcnow():
    return dt.datetime.now(dt.timezone.utc)

def db_url():
    return DB.replace("postgresql+psycopg://", "postgresql://", 1)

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
        auto=conn.execute("SELECT payload FROM signalx_v2_state WHERE id=3").fetchone()
        if auto and isinstance(auto[0],dict):
            AUTO_SETTINGS["enabled"]=auto[0].get("enabled") is True
            saved=auto[0].get("strategies",{})
            if isinstance(saved,dict):
                for k in AUTO_SETTINGS["strategies"]:AUTO_SETTINGS["strategies"][k]=saved.get(k,True) is True
        settings=conn.execute("SELECT payload FROM signalx_v2_state WHERE id=0").fetchone()
        if settings and isinstance(settings[0],dict):
            for k in AI_SETTINGS:
                if k in settings[0]:AI_SETTINGS[k]=settings[0][k]
        for symbol, ident in IDS.items():
            row = conn.execute("SELECT payload FROM signalx_v2_state WHERE id=%s", (ident,)).fetchone()
            if row:
                STATES[symbol].update(row[0])
            state=STATES[symbol]
            # Migrate only actual retained answers with a recorded analysis time.
            # Never infer BUY/SELL from coverage counters or stale strategy votes.
            if not state.get("last_ai_snapshot"):
                remember_ai_snapshot(state,state.get("votes",[]),state.get("model_coverage",{}).get("updated"))
            if state.get("engine_version") != ENGINE_VERSION:
                state["votes"]=[]
                state["strategies"]={}
                state["signal"]="WAIT"
                state["note"]="Yangi AI tizimi: yopilgan M15 sham va katalog tekshirilmoqda"
                state["last_poll"]=0
        STORE_OK = True

def persist(symbol):
    with psycopg.connect(db_url(), connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (%s,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                     (IDS[symbol], json.dumps(STATES[symbol], allow_nan=False)))

def persist_settings(settings):
    with psycopg.connect(db_url(),connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (0,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",(json.dumps(settings,allow_nan=False),))

def autotrade_view():
    return {"enabled":AUTO_SETTINGS["enabled"],"strategies":dict(AUTO_SETTINGS["strategies"]),"paper_only":True,
            "operational":bool(READY and STORE_OK),"symbols":{k:bool(AUTO_SETTINGS["enabled"] and any(AUTO_SETTINGS["strategies"].values()) and READY and STORE_OK and not v["halted"]) for k,v in STATES.items()}}

def auto_allowed(keys):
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

def settings_view():
    return {**AI_SETTINGS,"ai_mode":ai_mode(),"free_quota":dict(FREE_QUOTA),"paid_active":paid_approved(),"owner_configured":len(TOKEN)>=MIN_OWNER_TOKEN_LENGTH,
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

async def candles(client, symbol):
    r = await client.get("https://api.twelvedata.com/time_series", params={
        "symbol": symbol, "interval": "5min", "outputsize": 2400, "timezone": "UTC", "apikey": MARKET})
    d = r.json()
    if r.status_code != 200 or not isinstance(d.get("values"), list):
        raise ValueError("Market feed unavailable")
    now = time.time()
    rows = {}
    for x in d["values"]:
        stamp = dt.datetime.fromisoformat(x["datetime"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        t = int(stamp.timestamp())
        o, h, l, c = [float(x[k]) for k in ("open", "high", "low", "close")]
        if all(math.isfinite(v) and v > 0 for v in (o,h,l,c)) and l <= min(o,c) <= max(o,c) <= h and t % 300 == 0 and t+300 <= now:
            rows[t] = [t,o,h,l,c]
    out = [rows[t] for t in sorted(rows)]
    if len(out) < 100 or now - (out[-1][0]+300) > 600:
        raise ValueError("No fresh closed market candle")
    return out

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

def configured_timeframes(state):
    return {k:state.get("strategy_timeframes",{}).get(k,"M15") if state.get("strategy_timeframes",{}).get(k,"M15") in TIMEFRAMES else "M15" for k in STRATEGIES}

def trend_context(frame):
    seconds=TIMEFRAMES[frame][1]
    if seconds<3600:return ("H1","H4")
    if seconds<14400:return ("H4","D1")
    if seconds<86400:return ("D1","W1")
    if frame=="D1":return ("W1","MN1")
    if frame=="W1":return ("W1","MN1")
    return ("MN1","MN1")

async def native_bars(client,symbol,frame):
    interval,seconds=TIMEFRAMES[frame]
    now=time.time()
    # Cache by interval. Market worker still polls at most every five minutes.
    bucket=int(now)//max(60,min(seconds,3600 if seconds>=86400 else seconds))
    key=(symbol,frame)
    old=TF_CACHE.get(key)
    if old and old[0]==bucket:return old[1:]
    resp=await client.get("https://api.twelvedata.com/time_series",params={"symbol":symbol,"interval":interval,"outputsize":180,"timezone":"UTC","apikey":MARKET},timeout=15)
    data=resp.json()
    if resp.status_code!=200 or not isinstance(data.get("values"),list):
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
            if end_ts<=now and all(math.isfinite(v) and v>0 for v in (o,h,l,c)) and l<=min(o,c)<=max(o,c)<=h:
                by_time[t]=([t,o,h,l,c],end_ts)
        except (ValueError,KeyError,TypeError,OverflowError):continue
    ordered=[by_time[t] for t in sorted(by_time)]
    if len(ordered)<24:raise ValueError("Not enough closed timeframe candles")
    rows=[x[0] for x in ordered];close_ts=ordered[-1][1]
    TF_CACHE[key]=(bucket,rows,close_ts)
    return rows,close_ts

async def timeframe_data(client,symbol,base,frames):
    tf={"M5":base}
    ends={"M5":base[-1][0]+300}
    for frame in sorted(frames|{"M15","H1","H4"},key=lambda k:TIMEFRAMES[k][1]):
        if frame=="M5":continue
        seconds=TIMEFRAMES[frame][1]
        # Reuse the existing M5 feed whenever it has enough complete bars.
        agg=aggregate(base,seconds) if 300<seconds<=14400 and seconds%300==0 else []
        if len(agg)>=24:
            tf[frame]=agg;ends[frame]=agg[-1][0]+seconds
        else:
            try:tf[frame],ends[frame]=await native_bars(client,symbol,frame)
            except (ValueError,httpx.HTTPError,KeyError,TypeError):continue
    return tf,ends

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
    "fibonacci": "Fibonacci Trade", "snr": "SNR Trade"
}

def strategy_set(tf, fs, entry_tf="M15", trend_frames=("H1","H4")):
    """Closed-candle research rules, not empirically ranked strategies."""
    bars = tf[entry_tf]
    c = bars[-1]
    close, atr = c[4], fs[entry_tf]["atr"]
    prev = bars[-21:-1]
    hi, lo = max(b[2] for b in prev), min(b[3] for b in prev)
    trend_a,trend_b=(fs[k]["trend"] for k in trend_frames)
    trend = trend_a if trend_a==trend_b else "WAIT"
    out = {}
    def put(key, side, reason, **levels):
        out[key] = {"name":STRATEGIES[key],"candidate":side,"signal":"WAIT",
                    "reason":reason,"levels":levels,"ai_confirmations":0}
    # ICT-inspired liquidity sweep followed by displacement and imbalance.
    sweep_hi = max(b[2] for b in bars[-23:-3])
    sweep_lo = min(b[3] for b in bars[-23:-3])
    a,b = bars[-3],bars[-2]
    buy = b[3]<sweep_lo and b[4]>sweep_lo and close>b[2] and c[3]>a[2] and close-c[1]>.5*atr
    sell = b[2]>sweep_hi and b[4]<sweep_hi and close<b[3] and c[2]<a[3] and c[1]-close>.5*atr
    put("ict","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Liquidity sweep + displacement + FVG + higher-timeframe trend",liquidity_high=sweep_hi,liquidity_low=sweep_lo)
    # Technical: EMA pullback and RSI momentum.
    closes=[b[4] for b in bars]; ds=[closes[i]-closes[i-1] for i in range(len(closes)-14,len(closes))]
    gains=sum(max(d,0) for d in ds); losses=sum(max(-d,0) for d in ds)
    rsi=100*gains/(gains+losses) if gains+losses else 50
    fast,slow=ema(closes[-80:],8),ema(closes[-80:],21)
    buy=fast>slow and c[3]<=fast and close>fast and 50<rsi<72
    sell=fast<slow and c[2]>=fast and close<fast and 28<rsi<50
    put("technical","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "EMA 8/21 pullback + RSI 14 + higher-timeframe trend",ema8=fast,ema21=slow,rsi=round(rsi,2))
    # Classic: breakout followed by retest of prior range.
    h0=max(b[2] for b in bars[-23:-3]); l0=min(b[3] for b in bars[-23:-3])
    buy=bars[-2][4]>h0 and c[3]<=h0+.15*atr and close>h0 and close>c[1]
    sell=bars[-2][4]<l0 and c[2]>=l0-.15*atr and close<l0 and close<c[1]
    put("classic","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Range breakout + retest + candle confirmation",resistance=h0,support=l0)
    # Trendline: two confirmed swing pivots, no future bars.
    def pivots(which):
        return [(i,bars[i][which]) for i in range(max(2,len(bars)-70),len(bars)-3)
            if (all(bars[i][which]<bars[j][which] for j in (i-2,i-1,i+1,i+2)) if which==3
                else all(bars[i][which]>bars[j][which] for j in (i-2,i-1,i+1,i+2)))]
    lows,highs=pivots(3),pivots(2)
    def projected(ps):
        if len(ps)<2:return None
        (i,a),(j,b)=ps[-2:];return b+(b-a)/(j-i)*(len(bars)-1-j)
    support,resistance=projected(lows),projected(highs)
    buy=support is not None and lows[-1][1]>lows[-2][1] and abs(c[3]-support)<=.3*atr and close>support and close>c[1]
    sell=resistance is not None and highs[-1][1]<highs[-2][1] and abs(c[2]-resistance)<=.3*atr and close<resistance and close<c[1]
    put("trendline","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Confirmed swing trendline + rejection",support=support,resistance=resistance)
    # Fibonacci: chronological impulse then 50–61.8% retracement.
    sample=bars[-41:-1]; imin=min(range(len(sample)),key=lambda i:sample[i][3]); imax=max(range(len(sample)),key=lambda i:sample[i][2])
    top,bot=sample[imax][2],sample[imin][3]; span=top-bot
    z1,z2=(top-.618*span,top-.5*span) if trend=="BUY" else (bot+.5*span,bot+.618*span)
    buy=trend=="BUY" and imin<imax and span>2*atr and z1<=c[3]<=z2 and close>c[1] and close>=z1
    sell=trend=="SELL" and imax<imin and span>2*atr and z1<=c[2]<=z2 and close<c[1] and close<=z2
    put("fibonacci","BUY" if buy else "SELL" if sell else "WAIT","50–61.8% impulse retracement + rejection",zone_low=z1,zone_high=z2,swing_high=top,swing_low=bot)
    # SNR: horizontal support/resistance rejection with repeated touches.
    lows_n=sum(abs(b[3]-lo)<.3*atr for b in prev); highs_n=sum(abs(b[2]-hi)<.3*atr for b in prev)
    buy=lows_n>=2 and abs(c[3]-lo)<.35*atr and close>lo and close>c[1] and close-c[3]>.5*atr
    sell=highs_n>=2 and abs(c[2]-hi)<.35*atr and close<hi and close<c[1] and c[2]-close>.5*atr
    put("snr","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Repeated support/resistance tests + rejection",support=lo,resistance=hi,support_touches=lows_n,resistance_touches=highs_n)
    return out

def text_model(row):
    arch=row.get("architecture") if isinstance(row.get("architecture"),dict) else {}
    output=arch.get("output_modalities") or row.get("output_modalities")
    if isinstance(output,list) and output and "text" not in output:
        return False
    kind=str(row.get("type","")).lower()
    return kind not in ("embedding","image","audio","video","rerank","speech","transcription")

async def refresh_catalog(client, force=False):
    async with CATALOG_LOCK:
        if not force and CATALOG["updated"] and (not AI_SETTINGS["discovery"] or time.time()-CATALOG["updated"]<900):
            return
        if not EXPLABS:return
        try:
            r=await client.get("https://api.experientiallabs.ai/v1/models",headers={"Authorization":"Bearer "+EXPLABS},timeout=15)
            r.raise_for_status()
            rows=r.json().get("data")
            if not isinstance(rows,list):raise ValueError("invalid catalog")
            found={}
            for row in rows:
                if not isinstance(row,dict):continue
                mid=row.get("id")
                if not isinstance(mid,str) or not mid or len(mid)>200:continue
                found[mid]={"id":mid,"label":str(row.get("name") or mid)[:160],"free":mid.endswith(":free"),"text":text_model(row)}
            CATALOG.update(models=sorted(found.values(),key=lambda x:x["id"]),updated=time.time(),error=None)
        except Exception as exc:
            CATALOG["error"]="Catalog unavailable: "+type(exc).__name__

def model_rank(state, mid, key):
    st=state.get("model_stats",{}).get(mid,{}).get(key,{})
    w,l=st.get("wins",0),st.get("losses",0)
    # Prior smooths small samples; untested models get exploration slots.
    return ((w+5)/(w+l+10) if w+l>=MIN_RANK_SAMPLES else 0.5,min(w+l,1000))

def unique_free():
    # Do not count bare and vendor-prefixed aliases of the same slug as separate votes.
    found={}
    for row in CATALOG["models"]:
        if row["free"] and row["text"]:
            canonical=row["id"].removesuffix(":free").split("/")[-1]
            if canonical not in found:found[canonical]=row["id"]
    return list(found.values())

def choose_models(state,strategies):
    # Oldest attempted first: every eligible model gets a turn even if a
    # single market scan cannot finish the entire catalog before its deadline.
    available=[m for m in unique_free() if COOLDOWN.get(m,0)<=time.time()] if AI_SETTINGS["free"] else []
    attempts=state.setdefault("model_attempts",{})
    return sorted(available,key=lambda m:(attempts.get(m,{}).get("time",0),m))

def model_identity(mid):
    return mid.removesuffix(":free").split("/")[-1]

def enabled_model_ids():
    ids=unique_free() if AI_SETTINGS["free"] else []
    found={model_identity(m):m for m in ids}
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

def record_trials(state, strategies, votes, atr, now):
    # Prospective independent shadow outcomes. No real orders, no history fitting.
    trials=state.setdefault("model_trials",[])
    for key,setup in strategies.items():
        if setup["candidate"]=="WAIT":continue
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

def ai_scope(fs,strategies):
    frames=set()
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
    await refresh_catalog(client)
    state=STATES[symbol]
    headers={"Authorization":"Bearer "+EXPLABS}
    base="https://api.experientiallabs.ai/v1"
    payload=json.dumps({"symbol":symbol,"closed_candle_features":ai_scope(fs,strategies),"rule_candidate":candidate,"strategies":{k:{f:v for f,v in setup.items() if f in ("candidate","reason","timeframe","trend_frames","levels","atr","candle_close")} for k,setup in strategies.items()}},separators=(",",":"),ensure_ascii=False)
    system=("Review paper-trading setups using only the supplied closed candles. No invented news or prices. "
        "Output ONLY a JSON object, without markdown. Keep reasoning short. "
        'Example: {"side":"WAIT","reason":"Tasdiq yo‘q","strategies":{"ict":"WAIT","technical":"WAIT","classic":"WAIT","trendline":"WAIT","fibonacci":"WAIT","snr":"WAIT"}}. '
        "Evaluate each strategy independently. Allowed choices: BUY, SELL, WAIT. Choose WAIT if unclear. Never invent missing data.")
    messages=[{"role":"system","content":system},{"role":"user","content":payload}]
    def decision_model(mid):
        slug=mid.removesuffix(":free").split("/")[-1]
        return slug in ("gpt-6-luna-decisions","gemini-decision-1")
    def parse(r,mid,billing):
        body=r.json()
        if decision_model(mid):
            answers=body.get("answers",[])
            sides={x.get("name"):x.get("choice") for x in answers if isinstance(x,dict) and x.get("type")=="choice"}
            reason="Decisions API orqali oltita strategiya alohida baholandi."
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
            reason=str(obj.get("reason",""))[:240]
            overall=obj.get("side","WAIT")
        def normalize(x):
            return x.strip().upper() if isinstance(x,str) else ""
        valid={k:normalize(sides.get(k)) for k in STRATEGIES if normalize(sides.get(k)) in ("BUY","SELL","WAIT")}
        if not valid:raise ValueError("no valid strategy votes")
        # Missing answers are never imputed as BUY, SELL or WAIT.
        return {"label":mid,"model":mid,"side":normalize(overall) if normalize(overall) in ("BUY","SELL","WAIT") else "WAIT","reason":reason,"billing":billing,"strategies":valid}
    async def ask(mid):
        try:
            if decision_model(mid):
                questions=[{"type":"choice","name":k,"instructions":"Assess "+(STRATEGIES.get(k) or "overall direction")+" using only the supplied data. Choose WAIT if the setup is unclear or invalid. This is a paper-trading review, not an order.","choices":[{"value":d} for d in ("BUY","SELL","WAIT")]} for k in list(STRATEGIES)+["overall"]]
                r=await client.post(base+"/decisions",headers=headers,json={"model":mid,"input":payload,"questions":questions},timeout=25)
            else:
                request={"model":mid,"messages":messages,"max_tokens":2500 if ai_mode()=="MAX_POWER" else 1000 if ai_mode()=="ECO" else 1500}
                deepseek=mid.removesuffix(":free").split("/")[-1]=="deepseek-v4.1-flash"
                if deepseek:
                    request.update(max_tokens=8192 if ai_mode()=="MAX_POWER" else 4096,reasoning_effort="high" if ai_mode()=="MAX_POWER" else "low")
                r=await client.post(base+"/chat/completions",headers=headers,json=request,timeout=40 if deepseek else 25)
            if r.status_code==200:
                try:return parse(r,mid,"FREE")
                except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
                    COOLDOWN[mid]=time.time()+300
                    return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"AI javobi: "+str(exc)[:100] if isinstance(exc,ValueError) and str(exc) in ("empty final content","missing strategy JSON","no valid strategy votes") else "AI javob formati mos emas","billing":"FREE"}
            try:
                error=r.json().get("error",{})
                code=error.get("code","") if isinstance(error,dict) else ""
            except ValueError:code=""
            if code in FREE_EXHAUSTED:
                COOLDOWN[mid]=time.time()+300
                return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"Bepul limit tugadi","billing":"APPROVAL_REQUIRED","error_code":code}
            COOLDOWN[mid]=time.time()+300
            safe_code=code if isinstance(code,str) and len(code)<80 and all(c.isalnum() or c in "_-" for c in code) else ""
            return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"API xatosi: "+str(r.status_code)+(" ("+safe_code+")" if safe_code else ""),"billing":"FREE","http_status":r.status_code}
        except (httpx.HTTPError,ValueError,TypeError,KeyError,IndexError,AttributeError):
            COOLDOWN[mid]=time.time()+300
            return {"label":mid,"model":mid,"side":"UNAVAILABLE","reason":"AI ulanishi yoki javob formati xatosi","billing":"FREE"}
    pool=choose_models(state,strategies)
    votes=[]
    attempted=state.setdefault("model_attempts",{})
    deadline=time.monotonic()+MODEL_SCAN_SECONDS
    stop_reason=""
    if pool:
        q=await refresh_free_quota(client,force=True)
        if not q["available"] or q["remaining"]<quota_reserve(payload,system,pool):
            stop_reason=q.get("error") or "Bepul token qoldig‘i to‘liq model tahlili uchun yetarli emas"
            pool=[]
    for i in range(0,len(pool),MODEL_BATCH):
        if time.monotonic()+45>deadline:
            stop_reason="Vaqt chegarasi; qolgan modellar keyingi tahlilda"
            break
        batch=pool[i:i+MODEL_BATCH]
        q=await refresh_free_quota(client,force=True)
        if not q["available"] or q["remaining"]<quota_reserve(payload,system,batch):
            stop_reason=q.get("error") or "Bepul token himoyasi: yangi so‘rov yuborilmadi"
            break
        # Record before request; oldest-first scheduling survives restarts.
        for mid in batch:
            prior=attempted.get(mid,{})
            attempted[mid]={**prior,"time":time.time(),"status":"PENDING","attempts":prior.get("attempts",0)+1}
        await asyncio.to_thread(persist,symbol)
        results=await asyncio.gather(*(ask(m) for m in batch))
        await refresh_free_quota(client,force=True)
        votes.extend(results)
        for v in results:
            rec=attempted[v["model"]]
            rec.update(status="OK" if v.get("strategies") else v.get("billing") if v.get("billing")=="APPROVAL_REQUIRED" else "UNAVAILABLE",reason=v.get("reason",""),successes=rec.get("successes",0)+int(bool(v.get("strategies"))))
        if any(v.get("billing")=="APPROVAL_REQUIRED" or v.get("http_status")==429 for v in results):
            stop_reason="API limitiga yetildi; qolgan modellar navbatda"
            break
    state["model_coverage"]={"eligible":len(unique_free()),"available":len(pool),"attempted":len(votes),"answered":sum(bool(v.get("strategies")) for v in votes),"ever_attempted":sum(m in attempted for m in unique_free()),"ever_answered":sum(attempted.get(m,{}).get("successes",0)>0 for m in unique_free()),"note":stop_reason,"updated":utcnow().isoformat()}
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
    STATE = STATES[symbol]
    advance_trials(STATE,bar,symbol)
    t,o,h,l,c=bar
    day=dt.datetime.fromtimestamp(t+300,dt.timezone.utc).date().isoformat()
    if STATE["day"]!=day:
        STATE.update(day=day,day_start=STATE["balance"],day_trades=0)
    p=STATE["position"]
    if p and t+300>p["entry_time"]:
        buy=p["side"]=="BUY"
        hit_sl=l<=p["sl"] if buy else h>=p["sl"]
        hit_tp=h>=p["tp"] if buy else l<=p["tp"]
        if hit_sl or hit_tp:
            # Stop wins an ambiguous bar; adverse opening gaps are included.
            price=(min(o,p["sl"]) if buy else max(o,p["sl"])) if hit_sl else p["tp"]
            cost = 0.30 if symbol == "XAU/USD" else (p["entry"]+price)*0.001
            pnl=((price-p["entry"])*(1 if buy else -1)-cost)*p["units"]
            STATE["balance"]=round(STATE["balance"]+pnl,2)
            entry(STATE,"SL" if hit_sl else "TP",side=p["side"],price=price,pnl=round(pnl,2),strategies=p.get("strategies",[]),timeframes=p.get("timeframes",{}))
            STATE["position"]=None
    pending=STATE["pending"]
    if pending and t+300>pending["after"]:
        STATE["pending"]=None
        if not auto_allowed(pending.get("strategies",[])):
            entry(STATE,"CANCEL",reason="AutoTrade o‘chirilgan")
        elif time.time()-(t+300)>600 or t+300-pending["after"]>900:
            entry(STATE,"CANCEL",reason="Entry expired")
        elif not STATE["position"] and STATE["balance"]>0 and STATE["day_trades"]<3 and STATE["balance"]>STATE["day_start"]*.98 and not STATE["halted"] and auto_allowed(pending.get("strategies",[])):
            d=max(pending["atr"]*1.5,0.50 if symbol == "XAU/USD" else c*0.001)
            cost=0.30 if symbol == "XAU/USD" else (2*c+d)*0.001
            qty=min(STATE["balance"]*.005/(d+cost),STATE["balance"]/c)
            buy=pending["side"]=="BUY"
            STATE["position"]={"side":pending["side"],"entry":c,"sl":round(c-d if buy else c+d,3),"tp":round(c+d*1.5 if buy else c-d*1.5,3),"units":round(qty,6),"entry_time":t+300,"strategies":pending.get("strategies",[]),"timeframes":pending.get("timeframes",{})}
            STATE["day_trades"]+=1
            entry(STATE,"OPEN",**STATE["position"])
    STATE["last_bar"]=t

async def tick(symbol):
    global STORE_OK
    STATE = STATES[symbol]
    async with LOCK:
        if not READY or not STORE_OK or STATE["halted"]:
            return
        poll_seconds=60 if "M1" in configured_timeframes(STATE).values() else 300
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
                    rows=await candles(client,symbol)
                    BASE_CACHE[symbol]=(base_bucket,rows)
                last=STATE["last_bar"]
                new=[b for b in rows if b[0]>last] if last else [rows[-1]]
                for b in new:
                    if last and b[0]-last!=300 and (STATE["position"] or STATE["pending"]):
                        STATE["halted"]=True
                        STATE["note"]="Market candle gap: paper execution halted for review"
                        entry(STATE,"HALT",reason=STATE["note"])
                        break
                    advance(b,symbol)
                    last=b[0]
                STATE["chart"]=[[b[0],b[4]] for b in rows[-100:]]
                if STATE["halted"]:
                    await asyncio.to_thread(persist,symbol)
                    return
                configured=configured_timeframes(STATE)
                frames=set(configured.values())
                for frame in list(frames):frames.update(trend_context(frame))
                tf,ends=await timeframe_data(client,symbol,rows,frames)
                fs={k:features(v) for k,v in tf.items() if len(v)>=24}
                STATE["features"]=fs
                previous=STATE.get("strategies",{})
                strategies={}
                due={}
                scans=STATE.setdefault("strategy_scans",{})
                now=time.time()
                changed=STATE.get("engine_version")!=ENGINE_VERSION
                for key,frame in configured.items():
                    context=trend_context(frame)
                    empty={"name":STRATEGIES[key],"candidate":"WAIT","signal":"WAIT","reason":"Timeframe ma’lumoti kutilmoqda","levels":{},"ai_confirmations":0,"timeframe":frame,"trend_frames":list(context)}
                    if frame not in fs or any(k not in fs for k in context):
                        strategies[key]=empty;continue
                    setup=strategy_set(tf,fs,frame,context)[key]
                    close_ts=ends[frame]
                    setup.update(timeframe=frame,trend_frames=list(context),candle_close=close_ts,atr=fs[frame]["atr"])
                    # M1 is sampled on the shared five-minute worker; longer frames
                    # have a conservative freshness window. No unclosed candles.
                    age=now-close_ts
                    fresh=0<=age<max(600,min(TIMEFRAMES[frame][1],7200))
                    old=previous.get(key,{})
                    is_new=scans.get(key,{}).get("close")!=close_ts or scans.get(key,{}).get("frame")!=frame
                    if fresh and (is_new or changed):
                        due[key]=setup
                        scans[key]={"frame":frame,"close":close_ts}
                    elif fresh and old.get("timeframe")==frame and old.get("candle_close")==close_ts:
                        setup=old
                    else:
                        setup["signal"]="WAIT";setup["reason"]="Yangi yopilgan "+frame+" sham kutilmoqda"
                    strategies[key]=setup
                STATE["strategies"]=strategies
                STATE["engine_version"]=ENGINE_VERSION
                STATE["signal"]="WAIT"
                if due:
                    q=await refresh_free_quota(client) if AI_SETTINGS["free"] else dict(FREE_QUOTA)
                    mode=ai_mode()
                    actionable={k:v for k,v in due.items() if v["candidate"] in ("BUY","SELL")}
                    # SMART/ECO skip WAIT; MAX reviews WAIT only while quota is healthy.
                    selected=due if mode=="MAX_POWER" and not quota_high(q) else actionable
                    if quota_high(q):
                        # Reserve final 10% for aligned independent technical setups.
                        counts={d:sum(v["candidate"]==d for v in actionable.values()) for d in ("BUY","SELL")}
                        selected={k:v for k,v in actionable.items() if counts[v["candidate"]]>=2}
                    if not selected:
                        for setup in due.values():
                            setup["reason"]+=" | AI so‘rovi tejaldi"
                            setup["ai_total"]=len(enabled_model_ids())
                            setup["ai_required"]=max(MIN_AI_MODELS,math.ceil(setup["ai_total"]*.8))
                        STATE["votes"]=[]
                        STATE["note"]="SMART AI: WAIT yoki ustuvorlik sharti; AI token sarflanmadi"
                        STATE["updated"]=utcnow().isoformat()
                        await asyncio.to_thread(persist,symbol)
                        return
                    due=selected
                    STATE["note"]="Tanlangan timeframe bo‘yicha AI tahlili"
                    await asyncio.to_thread(persist,symbol)
                    # Include only the newly due setups in the actionable vote set.
                    payload_set={k:due.get(k,{"candidate":"WAIT","timeframe":configured[k],"reason":"Not due; ignore"}) for k in STRATEGIES}
                    votes=await ai_votes(client,fs,"WAIT",symbol,payload_set) if AI_SETTINGS["free"] or paid_approved() else []
                    STATE["votes"]=votes
                    remember_ai_snapshot(STATE,votes,utcnow().isoformat(),{k:configured[k] for k in due})
                    approved=[]
                    total=len(enabled_model_ids())
                    required=max(MIN_AI_MODELS,math.ceil(total*0.8))
                    for key,setup in due.items():
                        side=setup["candidate"]
                        panel=selected_votes(STATE,key,votes)
                        replies=[v.get("strategies",{}).get(key) for v in panel]
                        count=sum(x==side for x in replies)
                        setup.update(ai_confirmations=count,ai_total=total,ai_required=required,ai_answered=len(replies))
                        setup["all_votes"]={d:sum(x==d for x in replies) for d in ("BUY","SELL","WAIT")}
                        if total>=MIN_AI_MODELS and side!="WAIT" and count>=required and not any(x in ("BUY","SELL") and x!=side for x in replies):
                            setup["signal"]=side;approved.append(key)
                        setup["ai_votes"]=[{"label":v["label"],"side":v.get("strategies",{}).get(key,"UNAVAILABLE"),"selected":any(z["model"]==v.get("model") for z in panel)} for v in votes]
                    record_trials(STATE,due,votes,0,int(time.time()))
                    directions={strategies[k]["signal"] for k in approved}
                    signal=next(iter(directions)) if len(directions)==1 else "WAIT"
                    STATE["signal"]=signal
                    STATE["note"]="AI tasdig‘i: "+", ".join(STRATEGIES[k]+" "+configured[k] for k in approved) if approved else "WAIT: tanlangan timeframe shartlari yoki AI tasdig‘i yetarli emas"
                    if len(directions)>1:STATE["note"]+=" | Qarama-qarshi signal bloklandi"
                    chosen_frames={k:configured[k] for k in approved}
                    entry(STATE,"SIGNAL",side=signal,reason=STATE["note"],strategies=approved,timeframes=chosen_frames)
                    auto_keys=[k for k in approved if AUTO_SETTINGS["strategies"].get(k,False)]
                    auto_directions={strategies[k]["signal"] for k in auto_keys}
                    if auto_allowed(auto_keys) and not changed and len(auto_directions)==1 and not STATE["position"] and not STATE["pending"] and STATE["day_trades"]<3 and STATE["balance"]>STATE["day_start"]*.98:
                        auto_signal=next(iter(auto_directions))
                        STATE["pending"]={"side":auto_signal,"atr":max(strategies[k]["atr"] for k in auto_keys),"after":int(time.time()),"strategies":auto_keys,"timeframes":{k:configured[k] for k in auto_keys}}
                elif not any(v.get("signal")!="WAIT" for v in strategies.values()):
                    STATE["note"]="Tanlangan timeframe bo‘yicha yangi yopilgan sham kutilmoqda"
                STATE["updated"]=utcnow().isoformat()
            await asyncio.to_thread(persist,symbol)
        except Exception as exc:
            STATE["signal"]="WAIT"
            STATE["note"]="Tahlil vaqtincha to‘xtadi: "+type(exc).__name__+" (bozor, AI yoki baza ulanishini tekshiring)"
            STATE["votes"]=[]
            for setup in STATE.get("strategies",{}).values():
                setup["signal"]="WAIT"
                setup["ai_confirmations"]=0
                setup["ai_votes"]=[]
            STATE["pending"]=None
            try:
                await asyncio.to_thread(persist,symbol)
            except Exception:
                STORE_OK=False

async def worker():
    while True:
        if EXPLABS:
            async with httpx.AsyncClient(timeout=15) as client:
                await refresh_catalog(client)
        if READY and STORE_OK:
            for symbol in SYMBOLS:
                await tick(symbol)
        if EXPLABS:
            async with httpx.AsyncClient(timeout=12) as client:
                await refresh_free_quota(client)
        await asyncio.sleep(10)

@asynccontextmanager
async def lifespan(app):
    try:
        await asyncio.to_thread(init_store)
    except Exception:
        for state in STATES.values():
            state["note"]="Database unavailable"
    task=asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)

app=FastAPI(title="SignalX AI 2.0",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
LOGIN_HTML="""<!doctype html><html lang="uz"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SignalX AI · Kirish</title><style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:radial-gradient(ellipse at 85% 0%,#93703d44,transparent 45%),radial-gradient(ellipse at 15% 75%,#31577a55,transparent 60%),#070c14;color:#e9eef7;font:15px system-ui,sans-serif}main{width:min(100%,400px);padding:30px;border:1px solid #a1b9d355;border-radius:22px;background:linear-gradient(145deg,#40587266,#172639bb 38%,#0b1422cc 78%,#9a713025);backdrop-filter:blur(22px) saturate(140%);-webkit-backdrop-filter:blur(22px) saturate(140%);box-shadow:inset 0 1px 0 #ffffff33,0 18px 65px #0008}h1{color:#f1ce83;font-size:27px}p{color:#a3b1c4}input,button{width:100%;padding:13px;border-radius:9px;font:inherit;border:1px solid #33435a;margin:7px 0}input{color:white;background:#0b1320}button{background:linear-gradient(145deg,#f5dfa0,#b98a40);color:#111827;font-weight:bold;cursor:pointer;box-shadow:inset 0 1px 0 #fff8,0 4px 20px #d1a25322}#message{min-height:20px;color:#ffb0a8;font-size:13px}</style></head><body><main><h1>SignalX AI</h1><p>Shaxsiy boshqaruv paneliga kirish</p><form id="login"><label for="password">Sayt paroli</label><input id="password" type="password" autocomplete="current-password" minlength="6" required autofocus><button id="submit" type="submit">Kirish</button><p id="message" role="status"></p></form><p style="font-size:12px">Virtual savdo · PAPER ONLY</p></main><script>document.getElementById('login').onsubmit=async e=>{e.preventDefault();const b=document.getElementById('submit'),m=document.getElementById('message'),p=document.getElementById('password');b.disabled=true;m.textContent='';try{const r=await fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:p.value})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Kirish muvaffaqiyatsiz.');p.value='';location.replace('/');}catch(e){p.value='';m.textContent=e.message;}finally{b.disabled=false;}};</script></body></html>"""

class LoginBody(BaseModel):
    password:str=Field(max_length=512)

@app.middleware("http")
async def private_site(request:Request,call_next):
    # All application pages and data require an opaque, HttpOnly session.
    # Same-origin checks apply to every mutation, including login/logout.
    path=request.url.path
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
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="same-origin"
    return response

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

@app.get("/api/health")
def health():
    view=autotrade_view()
    return {"ok":True,"mode":"PAPER_ONLY","configured":READY,"database_ready":STORE_OK,"auto_enabled":any(view["symbols"].values()),"symbols":list(SYMBOLS),"symbol_auto":view["symbols"],"autotrade":view}

class AutoControl(BaseModel):
    enabled:StrictBool
    strategies:dict[str,StrictBool]

@app.get("/api/autotrade")
def read_autotrade():
    return autotrade_view()

@app.post("/api/autotrade")
async def write_autotrade(body:AutoControl):
    if set(body.strategies)!=set(STRATEGIES):
        raise HTTPException(400,"Barcha 6 ta strategiya sozlamalari kerak")
    if not STORE_OK:raise HTTPException(503,"Baza mavjud emas")
    async with LOCK:
        updated={"enabled":body.enabled,"strategies":dict(body.strategies)}
        await asyncio.to_thread(persist_auto,updated)
        AUTO_SETTINGS.update(updated)
        for symbol,state in STATES.items():
            pending=state.get("pending")
            if pending and not auto_allowed(pending.get("strategies",[])):
                state["pending"]=None
                entry(state,"CANCEL",reason="AutoTrade sozlamasi o‘zgardi")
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
        view["strategies"]=s.get("strategies",{})
        view["model_stats"]=s.get("model_stats",{})
        view["model_coverage"]=s.get("model_coverage",{})
        view["last_ai_snapshot"]=s.get("last_ai_snapshot")
        view["autotrade"]=autotrade_view()
        view["strategy_timeframes"]=configured_timeframes(s)
        view["timeframes"]=list(TIMEFRAMES)
        view["ai_total"]=len(enabled_model_ids())
        view["ai_required"]=max(MIN_AI_MODELS,math.ceil(view["ai_total"]*0.8))
        return JSONResponse({**view,"symbol":symbol}, headers={"Cache-Control":"no-store"})

class TimeframeControl(BaseModel):
    symbol:str
    strategy:str
    timeframe:str

@app.post("/api/strategy-timeframe")
async def change_timeframe(body:TimeframeControl):
    if body.symbol not in STATES or body.strategy not in STRATEGIES or body.timeframe not in TIMEFRAMES:
        raise HTTPException(400,"Instrument, strategiya yoki timeframe noto‘g‘ri")
    async with LOCK:
        state=STATES[body.symbol]
        if configured_timeframes(state)[body.strategy]!=body.timeframe:
            state.setdefault("strategy_timeframes",{})[body.strategy]=body.timeframe
            state.setdefault("strategy_scans",{}).pop(body.strategy,None)
            state.get("strategies",{}).pop(body.strategy,None)
            if state.get("pending") and body.strategy in state["pending"].get("strategies",[]):
                state["pending"]=None
            state["signal"]="WAIT"
            state["last_poll"]=0
            state["note"]=STRATEGIES[body.strategy]+" "+body.timeframe+": yangi tahlil kutilmoqda"
            await asyncio.to_thread(persist,body.symbol)
        return {"ok":True,"strategy_timeframes":configured_timeframes(state)}

@app.get("/api/models")
async def model_catalog(symbol:str="XAU/USD"):
    if symbol not in STATES:raise HTTPException(400,"Unsupported symbol")
    return JSONResponse({"settings":settings_view(),"models":CATALOG["models"],"updated":CATALOG["updated"],"error":CATALOG["error"],"stats":STATES[symbol].get("model_stats",{}),"min_samples":MIN_RANK_SAMPLES,"panel_size":len(enabled_model_ids()),"coverage":STATES[symbol].get("model_coverage",{}),"attempts":STATES[symbol].get("model_attempts",{})},headers={"Cache-Control":"no-store"})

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
        updated={"free":body.free,"paid":body.paid,"discovery":body.discovery,"paid_day":today if body.paid else "","paid_budget":body.paid_budget if body.paid else 0.0,"paid_ids":paid_ids if body.paid else [],"ai_mode":body.ai_mode}
        await asyncio.to_thread(persist_settings,updated)
        AI_SETTINGS.update(updated)
        for symbol,state in STATES.items():
            state["pending"]=None
            state["signal"]="WAIT"
            state["votes"]=[]
            state["strategies"]={}
            state["engine_version"]=""
            state["strategy_scans"]={}
            state["last_poll"]=0
            state["note"]="AI sozlamalari yangilandi; keyingi tahlil kutilmoqda"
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
    await tick(symbol)
    return {"ok":True}
